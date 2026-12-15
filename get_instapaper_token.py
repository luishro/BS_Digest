#!/usr/bin/env python3
"""Obtém os tokens OAuth do Instapaper via xAuth. Executar uma única vez, na sua máquina.

Antes, solicite a chave de consumidor (consumer key/secret) em:
https://www.instapaper.com/main/request_oauth_consumer_token
"""

import getpass
import urllib.parse

import requests
from requests_oauthlib import OAuth1Session

key = input("Consumer key: ").strip()
secret = input("Consumer secret: ").strip()
user = input("E-mail/usuário do Instapaper: ").strip()
password = getpass.getpass("Senha do Instapaper: ")

session = OAuth1Session(key, client_secret=secret)
r = session.post(
    "https://www.instapaper.com/api/1/oauth/access_token",
    data={
        "x_auth_username": user,
        "x_auth_password": password,
        "x_auth_mode": "client_auth",
    },
    timeout=30,
)
r.raise_for_status()
tokens = dict(urllib.parse.parse_qsl(r.text))

print("\nGuarde estes valores como secrets no GitHub:")
print("INSTAPAPER_KEY =", key)
print("INSTAPAPER_SECRET =", secret)
print("INSTAPAPER_TOKEN =", tokens["oauth_token"])
print("INSTAPAPER_TOKEN_SECRET =", tokens["oauth_token_secret"])
