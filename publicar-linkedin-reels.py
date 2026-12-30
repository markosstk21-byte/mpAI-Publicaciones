#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Publica en LinkedIn los mismos vídeos que salen como reel en Instagram, el mismo día.

Lee calendario-reels.json. Usa «texto_linkedin» si la pieza lo lleva y, si no, el pie.
Va aparte de los carruseles, con sus propios registros, porque un mismo día puede
tener carrusel y vídeo.

Uso:
    python publicar-linkedin-reels.py perfil [--prueba]   # perfil personal (API de LinkedIn)
    python publicar-linkedin-reels.py pagina [--prueba]   # página de empresa (Buffer)

Las variables de entorno son las de publicar-linkedin.py y publicar-linkedin-pagina.py.
"""

import datetime
import importlib.util
import os
import sys
import time

from validar_pie import problemas_del_pie

RAIZ = os.path.dirname(os.path.abspath(__file__))
CALENDARIO = os.path.join(RAIZ, "calendario-reels.json")
# Los vídeos anteriores a esta fecha solo salieron en Instagram: no se recuperan.
DESDE = "2026-12-31"


def _modulo(nombre, archivo):
    spec = importlib.util.spec_from_file_location(nombre, os.path.join(RAIZ, archivo))
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


perfil = _modulo("perfil", "publicar-linkedin.py")
pg = _modulo("pagina", "publicar-linkedin-pagina.py")
log, error_y_salir = perfil.log, perfil.error_y_salir


# ── Perfil personal ─────────────────────────────────────────────────────────────
def publicar_en_perfil(hoy, pieza, texto, ruta, registro_ruta):
    registro = perfil.cargar_json(registro_ruta, {})
    if hoy in registro:
        log(f"El vídeo de hoy ya se publicó en el perfil (id {registro[hoy].get('id')}). No repito.")
        return

    token = os.environ.get("LI_TOKEN", "").strip()
    persona = os.environ.get("LI_PERSON_URN", "").strip()
    if not token or not persona.startswith("urn:li:person:"):
        error_y_salir("faltan LI_TOKEN o LI_PERSON_URN, o no tienen la forma esperada")

    try:
        r, _ = perfil.peticion_json(perfil.API_REGISTRO, token, {"registerUploadRequest": {
            "recipes": ["urn:li:digitalmediaRecipe:feedshare-video"],
            "owner": persona,
            "serviceRelationships": [{"relationshipType": "OWNER",
                                      "identifier": "urn:li:userGeneratedContent"}],
        }})
        valor = r["value"]
        destino = valor["uploadMechanism"][
            "com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest"]["uploadUrl"]
        with open(ruta, "rb") as f:
            perfil.subir_binario(token, destino, f.read())
        log("Vídeo subido. Publicando...")
        time.sleep(30)  # margen para que LinkedIn lo procese
        r, cabeceras = perfil.peticion_json(perfil.API_PUBLICAR, token, {
            "author": persona,
            "lifecycleState": "PUBLISHED",
            "specificContent": {"com.linkedin.ugc.ShareContent": {
                "shareCommentary": {"text": texto},
                "shareMediaCategory": "VIDEO",
                "media": [{"status": "READY", "media": valor["asset"],
                           "title": {"text": pieza.get("titulo", "MPAI-Technologies")}}],
            }},
            "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
        })
    except KeyError as e:
        error_y_salir(f"respuesta inesperada de LinkedIn, falta {e}")
    except RuntimeError as e:
        error_y_salir(f"no se ha publicado el vídeo. {e}")

    publicacion_id = cabeceras.get("x-restli-id") or r.get("id") or "(sin id)"
    registro[hoy] = {"id": publicacion_id, "reel_id": pieza.get("id"),
                     "publicado": datetime.datetime.now().isoformat(timespec="seconds")}
    perfil.guardar_json(registro_ruta, registro)
    log(f"PUBLICADO el vídeo en el perfil. Id: {publicacion_id}")


# ── Página de empresa ───────────────────────────────────────────────────────────
def crear_publicacion_video(clave, canal, texto, ids, tema):
    """Una sola petición, sin reintentos: repetirla podría publicar dos veces."""
    r = pg.graphql(clave, """
        mutation Publicar($entrada: CreatePostInput!) {
          createPost(input: $entrada) {
            ... on PostActionSuccess { post { %s } }
            ... on MutationError { message }
          }
        }""" % pg.CAMPOS, {"entrada": {
            "channelId": canal,
            "text": texto,
            "schedulingType": "automatic",
            "mode": "shareNow",
            "assets": [{"video": {"id": ids[0]}}],
        }})["createPost"]
    if not r.get("post"):
        raise pg.ErrorBuffer(f"Buffer rechaza el vídeo: {r.get('message')}")
    return r["post"]


def publicar_en_pagina(hoy, pieza, texto, ruta, registro_ruta):
    clave = os.environ.get("BUFFER_API_KEY", "").strip()
    if not clave:
        error_y_salir("falta el secreto BUFFER_API_KEY")
    # Se reutiliza todo el recorrido de los carruseles (pendientes, duplicados y
    # registro), cambiando solo dónde se apunta y qué se adjunta.
    pg.REGISTRO = registro_ruta
    pg.crear_publicacion = crear_publicacion_video
    registro = pg.cargar_json(registro_ruta, {})
    datos = None
    if pieza:
        datos = dict(pieza)
        datos.setdefault("tema", pieza.get("titulo"))
    try:
        pg.publicar(clave, hoy, datos, texto, [ruta] if ruta else [], registro)
    except pg.ErrorBuffer as e:
        error_y_salir(str(e))


# ── Programa principal ──────────────────────────────────────────────────────────
def main():
    destino = sys.argv[1] if len(sys.argv) > 1 else ""
    if destino not in ("perfil", "pagina"):
        error_y_salir("indica el destino: perfil o pagina")
    de_verdad = os.environ.get("PUBLICAR_DE_VERDAD") == "1" and "--prueba" not in sys.argv
    hoy = os.environ.get("FECHA_FORZAR", "").strip() or datetime.date.today().isoformat()
    log(f"Vídeo en LinkedIn ({destino}) · fecha: {hoy} · modo: "
        f"{'PUBLICAR' if de_verdad else 'REVISIÓN (no publica)'}")

    calendario = perfil.cargar_json(CALENDARIO, None)
    if calendario is None:
        error_y_salir("no encuentro calendario-reels.json")

    pieza = calendario.get(hoy) if hoy >= DESDE else None
    texto, ruta = "", ""
    if not pieza:
        log("Hoy no toca vídeo en LinkedIn.")
    else:
        texto = pieza.get("texto_linkedin") or pieza.get("pie", "")
        problemas = problemas_del_pie(texto, "linkedin")
        if problemas:
            error_y_salir("el texto no se publica: " + "; ".join(problemas))
        ruta = os.path.join(RAIZ, pieza.get("video") or "")
        if not os.path.isfile(ruta):
            error_y_salir(f"falta el vídeo en el repositorio: {pieza.get('video')}")
        log(f"Pieza: {pieza.get('titulo')} · {pieza.get('video')} "
            f"({os.path.getsize(ruta) / 1e6:.1f} MB)")
        log("  " + texto.replace("\n", "\n  "))

    if not de_verdad:
        log("Modo revisión: no se publica nada.")
        return

    sufijo = "" if destino == "perfil" else "-pagina"
    registro_ruta = os.path.join(RAIZ, f"registro-linkedin{sufijo}-videos.json")
    if destino == "pagina":
        # También sin pieza hoy: hay que cerrar lo que quedara pendiente.
        publicar_en_pagina(hoy, pieza, texto, ruta, registro_ruta)
    elif pieza:
        publicar_en_perfil(hoy, pieza, texto, ruta, registro_ruta)


if __name__ == "__main__":
    main()
