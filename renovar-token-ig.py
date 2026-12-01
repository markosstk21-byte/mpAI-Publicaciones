#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Renueva el token de Instagram (IG_TOKEN) y lo guarda en el secreto del repositorio.

Lo lanza el flujo .github/workflows/renovar-token-ig.yml cada lunes.

Qué dice Meta (https://developers.facebook.com/docs/instagram-platform/reference/refresh_access_token):
    · un token de larga duración se puede renovar si tiene al menos 24 horas y no ha caducado;
    · el renovado vale 60 días desde la renovación;
    · si pasan 60 días sin renovarlo, caduca y ya no se puede renovar: hay que sacar otro a mano.
Renovando cada semana el token nunca baja de unos 53 días de vida.

Variables de entorno:
    IG_TOKEN            token actual (secreto)
    GH_TOKEN            token personal de GitHub con permiso «Secrets: read and write»
                        sobre este repositorio (secreto GH_PAT_SECRETOS). Lo usa `gh`.
    GITHUB_REPOSITORY   lo pone GitHub Actions (propietario/repositorio)

El token nunca se imprime: se enmascara en el registro y se pasa a `gh` por la entrada
estándar, no como argumento.
"""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

URL_RENOVAR = "https://graph.instagram.com/refresh_access_token"


def salir(msg):
    print(f"ERROR: {msg}", flush=True)
    sys.exit(1)


def main():
    token = os.environ.get("IG_TOKEN", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
    if not token:
        salir("IG_TOKEN vacío. Si caducó, hay que generar uno nuevo a mano (ver README).")
    if not os.environ.get("GH_TOKEN", "").strip():
        # Se comprueba ANTES de renovar: no tiene sentido pedir un token nuevo a Meta
        # si luego no se va a poder guardar.
        salir("falta el secreto GH_PAT_SECRETOS: sin él no se puede guardar el token renovado.")
    if not repo:
        salir("falta GITHUB_REPOSITORY (este script está pensado para GitHub Actions).")

    url = URL_RENOVAR + "?" + urllib.parse.urlencode(
        {"grant_type": "ig_refresh_token", "access_token": token})
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            datos = json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        err = json.loads(e.read().decode(errors="replace") or "{}").get("error", {})
        salir(f"Meta rechazó la renovación: HTTP {e.code} · código {err.get('code')} · "
              f"{err.get('message')}. Si el token ya caducó, hay que generar uno nuevo a mano.")
    except urllib.error.URLError as e:
        salir(f"sin conexión con Meta: {e.reason}")

    nuevo = (datos.get("access_token") or "").strip()
    if not nuevo:
        salir("Meta respondió sin access_token.")
    print(f"::add-mask::{nuevo}", flush=True)

    dias = int(datos.get("expires_in", 0)) // 86400
    print(f"Token renovado. Caduca en unos {dias} días si no se vuelve a renovar.", flush=True)

    r = subprocess.run(["gh", "secret", "set", "IG_TOKEN", "--repo", repo],
                       input=nuevo, text=True, capture_output=True)
    if r.returncode != 0:
        # El error de gh no contiene el token (va por stdin), así que se puede mostrar.
        salir("no se pudo guardar el secreto IG_TOKEN: " + (r.stderr or r.stdout).strip()
              + " · Revisa que GH_PAT_SECRETOS no haya caducado y tenga «Secrets: read and write».")
    print("Secreto IG_TOKEN actualizado.", flush=True)


if __name__ == "__main__":
    main()
