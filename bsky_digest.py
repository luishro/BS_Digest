#!/usr/bin/env python3
"""Gera uma edição diária com os posts recentes dos seguidos no Bluesky.

Uso:
  python bsky_digest.py        gera a edição em docs/ e marca a URL como pendente
  python bsky_digest.py send   espera a URL ficar online e envia ao Instapaper

Variáveis de ambiente:
  BSKY_HANDLE                 seu handle, ex.: voce.bsky.social
  SITE_URL                    URL pública da pasta docs/, ex.: https://usuario.github.io/bsky-digest
  INSTAPAPER_KEY, INSTAPAPER_SECRET, INSTAPAPER_TOKEN, INSTAPAPER_TOKEN_SECRET
                              opcionais; sem elas, o envio ao Instapaper é pulado
"""

import datetime as dt
import html
import json
import os
import sys
import time
from pathlib import Path

import requests
from requests_oauthlib import OAuth1Session

API = "https://public.api.bsky.app/xrpc"
MAX_POSTS_PER_AUTHOR = 30
STATE = Path("state.json")
DOCS = Path("docs")
INSTAPAPER_VARS = ("INSTAPAPER_KEY", "INSTAPAPER_SECRET", "INSTAPAPER_TOKEN", "INSTAPAPER_TOKEN_SECRET")


def get(endpoint, **params):
    for attempt in range(4):
        r = requests.get(f"{API}/{endpoint}", params=params, timeout=30)
        if r.status_code == 429:
            time.sleep(10 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()
    r.raise_for_status()
    raise RuntimeError("limite de requisições excedido")


def parse_time(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def all_follows(actor):
    cursor = None
    while True:
        params = {"actor": actor, "limit": 100}
        if cursor:
            params["cursor"] = cursor
        data = get("app.bsky.graph.getFollows", **params)
        yield from data["follows"]
        cursor = data.get("cursor")
        if not cursor:
            return


def recent_posts(did, since):
    posts, cursor = [], None
    while len(posts) < MAX_POSTS_PER_AUTHOR:
        params = {"actor": did, "limit": 50, "filter": "posts_no_replies"}
        if cursor:
            params["cursor"] = cursor
        data = get("app.bsky.feed.getAuthorFeed", **params)
        reached_old = False
        for item in data["feed"]:
            # Reposts e posts fixados têm "reason"; ignoramos para não repetir conteúdo antigo.
            if "reason" in item:
                continue
            post = item["post"]
            if parse_time(post["record"]["createdAt"]) < since:
                reached_old = True
                break
            posts.append(post)
        cursor = data.get("cursor")
        if reached_old or not cursor:
            break
    return posts[:MAX_POSTS_PER_AUTHOR]


def render_edition(sections, now):
    parts = []
    for handle, name, posts in sections:
        parts.append(f"<h2>{html.escape(name)} <small>@{html.escape(handle)}</small></h2>")
        for post in posts:
            text = html.escape(post["record"].get("text", "")).replace("\n", "<br>")
            when = parse_time(post["record"]["createdAt"]).strftime("%d/%m %H:%M")
            rkey = post["uri"].split("/")[-1]
            link = f"https://bsky.app/profile/{post['author']['handle']}/post/{rkey}"
            imgs = "".join(
                f'<img src="{html.escape(img["fullsize"])}" alt="{html.escape(img.get("alt", ""))}">'
                for img in post.get("embed", {}).get("images", [])
            )
            parts.append(
                f'<article><p>{text}</p>{imgs}'
                f'<p class="meta">{when} · <a href="{link}">original</a></p></article>'
            )
    body = "\n".join(parts)
    return f"""<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<title>Bluesky — {now:%d/%m/%Y %H:%M}</title>
<style>
body {{ font-family: Georgia, serif; font-size: 1.1em; line-height: 1.5; margin: 1em; }}
h2 {{ border-bottom: 1px solid #000; padding-bottom: .2em; margin-top: 1.5em; }}
small {{ font-weight: normal; font-size: .7em; }}
article {{ margin-bottom: 1.2em; }}
img {{ max-width: 100%; height: auto; }}
.meta {{ font-size: .8em; color: #555; }}
</style>
</head>
<body>
<h1>Bluesky — {now:%d/%m/%Y %H:%M} UTC</h1>
{body}
</body>
</html>
"""


def generate():
    now = dt.datetime.now(dt.timezone.utc)
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    since = parse_time(state["last_run"]) if "last_run" in state else now - dt.timedelta(days=1)

    sections = []
    for follow in all_follows(os.environ["BSKY_HANDLE"]):
        posts = recent_posts(follow["did"], since)
        if posts:
            posts.sort(key=lambda p: p["record"]["createdAt"])
            sections.append((follow["handle"], follow.get("displayName") or follow["handle"], posts))
        time.sleep(0.2)

    state = {"last_run": now.isoformat()}
    if not sections:
        print("Nenhum post novo.")
        STATE.write_text(json.dumps(state))
        return

    DOCS.mkdir(exist_ok=True)
    name = f"{now:%Y-%m-%d-%H%M}.html"
    (DOCS / name).write_text(render_edition(sections, now), encoding="utf-8")
    url = f"{os.environ['SITE_URL'].rstrip('/')}/{name}"
    state["pending_url"] = url
    STATE.write_text(json.dumps(state))
    print("Edição gerada:", url)


def wait_until_live(url, timeout=600):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if requests.head(url, timeout=15, allow_redirects=True).status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(20)
    raise RuntimeError(f"{url} não ficou disponível a tempo")


def send_to_instapaper(url, title):
    session = OAuth1Session(
        os.environ["INSTAPAPER_KEY"],
        client_secret=os.environ["INSTAPAPER_SECRET"],
        resource_owner_key=os.environ["INSTAPAPER_TOKEN"],
        resource_owner_secret=os.environ["INSTAPAPER_TOKEN_SECRET"],
    )
    r = session.post(
        "https://www.instapaper.com/api/1/bookmarks/add",
        data={"url": url, "title": title},
        timeout=30,
    )
    r.raise_for_status()


def send_pending():
    if not all(k in os.environ for k in INSTAPAPER_VARS):
        print("Instapaper não configurado; envio pulado.")
        return
    state = json.loads(STATE.read_text())
    url = state.get("pending_url")
    if not url:
        print("Nada pendente.")
        return
    wait_until_live(url)
    send_to_instapaper(url, f"Bluesky — {dt.date.today():%d/%m/%Y}")
    del state["pending_url"]
    STATE.write_text(json.dumps(state))
    print("Enviado ao Instapaper:", url)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "send":
        send_pending()
    else:
        generate()
