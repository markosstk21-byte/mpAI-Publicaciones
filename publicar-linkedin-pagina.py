#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Publicador de carruseles en la PÁGINA DE EMPRESA de LinkedIn, a través de Buffer.

Va aparte de publicar-linkedin.py (perfil personal) porque LinkedIn no deja publicar
como página con el permiso w_member_social: exige w_organization_social, que solo
concede tras revisar la empresa y la aplicación. Buffer ya tiene esa integración.

Lee el mismo calendario-linkedin.json. Si una pieza lleva «texto_pagina», usa ese
texto; si no, el mismo que el perfil.

Uso:
    python publicar-linkedin-pagina.py --comprobar   # valida la clave y la página
    python publicar-linkedin-pagina.py --prueba      # no publica: enseña qué haría
    python publicar-linkedin-pagina.py               # publica (si PUBLICAR_DE_VERDAD=1)

Variables de entorno:
    BUFFER_API_KEY      clave de API de Buffer. Permisos: account:read, posts:read,
                        posts:write, assets:read y assets:write
    BUFFER_CHANNEL_ID   opcional; solo hace falta si hay más de una página conectada
    PUBLICAR_DE_VERDAD  "1" para publicar; cualquier otra cosa = modo revisión
    FECHA_FORZAR        opcional, "AAAA-MM-DD"

Documentación: https://developers.buffer.com
"""

import base64
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.request

from validar_pie import problemas_del_pie

API = "https://api.buffer.com"
API_SUBIDAS = "https://uploads.buffer.com/uploads"

TIEMPO_ESPERA = 60
REINTENTOS = 3
ESPERA_BASE = 5              # se duplica en cada reintento
MAX_IMAGENES = 20            # límite de LinkedIn y de Buffer por publicación
CONSULTAS_ESTADO = 12        # veces que se pregunta si ya ha salido
PAUSA_ESTADO = 15            # segundos entre preguntas

RAIZ = os.path.dirname(os.path.abspath(__file__))
CALENDARIO = os.path.join(RAIZ, "calendario-linkedin.json")
REGISTRO = os.path.join(RAIZ, "registro-linkedin-pagina.json")


class ErrorBuffer(RuntimeError):
    """Buffer ha rechazado la petición: seguro que no se ha publicado."""


class ErrorTemporal(ErrorBuffer):
    """Fallo de red, límite o servidor: la petición puede haberse ejecutado."""


# ── Utilidades ──────────────────────────────────────────────────────────────────
def log(msg):
    ahora = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ahora}] {msg}", flush=True)


def error_y_salir(msg, codigo=1):
    log(f"ERROR: {msg}")
    sys.exit(codigo)


def cargar_json(ruta, por_defecto):
    if not os.path.exists(ruta):
        return por_defecto
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def guardar_json(ruta, datos):
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)


# ── Peticiones a Buffer ─────────────────────────────────────────────────────────
def _enviar(url, clave, datos, cabeceras):
    req = urllib.request.Request(url, data=datos, method="POST")
    req.add_header("Authorization", f"Bearer {clave}")
    for nombre, valor in cabeceras.items():
        req.add_header(nombre, valor)
    try:
        with urllib.request.urlopen(req, timeout=TIEMPO_ESPERA) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        cuerpo = e.read().decode(errors="replace")[:300]
        if e.code == 401:
            raise ErrorBuffer("401: Buffer no acepta la clave. Revisa BUFFER_API_KEY.")
        if e.code == 403:
            raise ErrorBuffer(f"403: a la clave de Buffer le falta algún permiso: {cuerpo}")
        if e.code == 429 or e.code >= 500:
            raise ErrorTemporal(f"Buffer respondió {e.code}: {cuerpo}")
        raise ErrorBuffer(f"Buffer respondió {e.code}: {cuerpo}")
    except (OSError, ValueError) as e:
        # OSError cubre red y tiempo agotado; ValueError, una respuesta que no es JSON.
        raise ErrorTemporal(f"sin respuesta válida de Buffer: {e}")


def con_reintentos(funcion):
    """Reintenta solo los fallos temporales. No usar para crear publicaciones."""
    espera = ESPERA_BASE
    for intento in range(1, REINTENTOS + 1):
        try:
            return funcion()
        except ErrorTemporal as e:
            log(f"  {e} (intento {intento}/{REINTENTOS})")
            if intento == REINTENTOS:
                raise
        time.sleep(espera)
        espera *= 2


def graphql(clave, consulta, variables=None):
    cuerpo = json.dumps({"query": consulta, "variables": variables or {}}).encode()
    r = _enviar(API, clave, cuerpo, {"Content-Type": "application/json"})
    # GraphQL devuelve 200 aunque falle: el error viene dentro de la respuesta.
    if r.get("errors"):
        fallo = r["errors"][0]
        codigo = (fallo.get("extensions") or {}).get("code", "")
        mensaje = f"{codigo} {fallo.get('message', '')}".strip()
        if codigo in ("UNEXPECTED", "RATE_LIMIT_EXCEEDED"):
            raise ErrorTemporal(mensaje)
        raise ErrorBuffer(mensaje)
    return r["data"]


def leer(clave, consulta, variables=None):
    return con_reintentos(lambda: graphql(clave, consulta, variables))


# ── La página ───────────────────────────────────────────────────────────────────
def buscar_pagina(clave):
    """Devuelve el canal de la página de empresa. Nunca devuelve un perfil personal."""
    organizaciones = leer(clave, "{ account { organizations { id name } } }")
    canales = []
    for org in organizaciones["account"]["organizations"]:
        r = leer(clave, """
            query Canales($org: OrganizationId!) {
              channels(input: { organizationId: $org }) {
                id name displayName service type organizationId isDisconnected isLocked
              }
            }""", {"org": org["id"]})
        canales += r["channels"]

    paginas = [c for c in canales
               if c["service"].lower() == "linkedin" and c["type"].lower() == "page"]
    elegido = os.environ.get("BUFFER_CHANNEL_ID", "").strip()
    if elegido:
        paginas = [c for c in paginas if c["id"] == elegido]
    if not paginas:
        raise ErrorBuffer(
            "no encuentro la página de empresa en Buffer. Conéctala en Buffer → "
            "Channels (hay que ser superadministrador de la página)"
            + (" y revisa BUFFER_CHANNEL_ID." if elegido else "."))
    if len(paginas) > 1:
        lista = ", ".join(f"{c['name']} ({c['id']})" for c in paginas)
        raise ErrorBuffer("hay varias páginas de LinkedIn en Buffer; pon en la variable "
                          f"BUFFER_CHANNEL_ID la que quieras usar: {lista}")
    pagina = paginas[0]
    if pagina["isDisconnected"]:
        raise ErrorBuffer("Buffer ha perdido la conexión con la página. Entra en "
                          "Buffer → Channels y pulsa Refresh.")
    if pagina["isLocked"]:
        raise ErrorBuffer("la página está bloqueada en Buffer (límite del plan).")
    return pagina


# ── Imágenes y publicación ──────────────────────────────────────────────────────
def subir_imagen(clave, org, ruta):
    with open(ruta, "rb") as f:
        datos = f.read()

    def b64(texto):
        return base64.b64encode(texto.encode()).decode()

    r = con_reintentos(lambda: _enviar(API_SUBIDAS, clave, datos, {
        "Tus-Resumable": "1.0.0",
        "Content-Type": "application/offset+octet-stream",
        "Upload-Length": str(len(datos)),
        "Upload-Metadata": f"filename {b64(os.path.basename(ruta))},organizationId {b64(org)}",
    }))
    if r.get("status") != "ready":
        raise ErrorBuffer(f"Buffer no ha dejado lista la imagen {os.path.basename(ruta)}: {r}")
    return r["id"]


CAMPOS = "id text status externalLink error { message }"


def crear_publicacion(clave, canal, texto, ids, tema):
    """Una sola petición, sin reintentos: repetirla podría publicar dos veces."""
    r = graphql(clave, """
        mutation Publicar($entrada: CreatePostInput!) {
          createPost(input: $entrada) {
            ... on PostActionSuccess { post { %s } }
            ... on MutationError { message }
          }
        }""" % CAMPOS, {"entrada": {
            "channelId": canal,
            "text": texto,
            "schedulingType": "automatic",
            "mode": "shareNow",
            "assets": [{"image": {"id": i, "metadata": {
                "altText": f"{tema} — {n}/{len(ids)}"}}}
                for n, i in enumerate(ids, 1)],
        }})["createPost"]
    if not r.get("post"):
        raise ErrorBuffer(f"Buffer rechaza la publicación: {r.get('message')}")
    return r["post"]


def huella(texto):
    """Comienzo del texto sin enlaces, porque Buffer puede acortarlos."""
    return " ".join(texto.split("http")[0].split())[:200]


def buscar_ya_creada(clave, pagina, texto):
    """Busca en Buffer esta misma pieza, por si se creó y no llegó a apuntarse."""
    desde = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=2)
    r = leer(clave, """
        query Recientes($entrada: PostsInput!) {
          posts(first: 50, input: $entrada) { edges { node { %s } } }
        }""" % CAMPOS, {"entrada": {
            "organizationId": pagina["organizationId"],
            "filter": {"channelIds": [pagina["id"]],
                       "startDate": desde.strftime("%Y-%m-%dT%H:%M:%S.000Z")},
        }})
    for arista in r["posts"]["edges"] or []:
        post = arista["node"]
        if post["status"] != "error" and huella(post["text"]) == huella(texto):
            return post
    return None


def consultar(clave, id_post):
    return leer(clave, "query Estado($id: PostId!) { post(input: { id: $id }) { %s } }"
                % CAMPOS, {"id": id_post})["post"]


def esperar_salida(clave, post):
    """Buffer publica en segundo plano: que acepte la pieza no significa que haya salido."""
    for _ in range(CONSULTAS_ESTADO):
        if post["status"] in ("sent", "error"):
            break
        time.sleep(PAUSA_ESTADO)
        post = consultar(clave, post["id"])
    return post


def motivo(post):
    return (post.get("error") or {}).get("message") or "sin detalle"


# ── Registro ────────────────────────────────────────────────────────────────────
def apuntar(registro, fecha, pieza, post):
    registro[fecha] = {
        "id": post["id"],
        "dia": pieza.get("dia"),
        "tema": pieza.get("tema"),
        "estado": "publicado" if post["status"] == "sent" else "pendiente",
        "enlace": post.get("externalLink"),
        "apuntado": datetime.datetime.now().isoformat(timespec="seconds"),
    }
    guardar_json(REGISTRO, registro)


def revisar_pendientes(clave, registro):
    """Cierra lo que quedó pendiente en otra ejecución. Devuelve las fechas fallidas."""
    fallidas = []
    for fecha, entrada in list(registro.items()):
        if entrada.get("estado") != "pendiente":
            continue
        post = consultar(clave, entrada["id"])
        if post["status"] == "sent":
            apuntar(registro, fecha, entrada, post)
            log(f"La pieza del {fecha} ya ha salido: {post.get('externalLink')}")
        elif post["status"] == "error":
            log(f"La pieza del {fecha} falló en Buffer: {motivo(post)}")
            # Se borra del registro para que se pueda volver a publicar esa fecha.
            del registro[fecha]
            guardar_json(REGISTRO, registro)
            fallidas.append(fecha)
        else:
            log(f"La pieza del {fecha} sigue en Buffer en estado «{post['status']}».")
    return fallidas


# ── Programa principal ──────────────────────────────────────────────────────────
def publicar(clave, hoy, pieza, texto, rutas, registro):
    fallidas = [f for f in revisar_pendientes(clave, registro) if f != hoy]

    if pieza and hoy not in registro:
        pagina = buscar_pagina(clave)
        log(f"Página: {pagina.get('displayName') or pagina['name']}")
        post = buscar_ya_creada(clave, pagina, texto)
        if post:
            log("Esta pieza ya estaba en Buffer. No la repito.")
        else:
            ids = []
            for n, ruta in enumerate(rutas, 1):
                ids.append(subir_imagen(clave, pagina["organizationId"], ruta))
                log(f"  {n}/{len(rutas)} subida")
            log("Publicando...")
            post = crear_publicacion(clave, pagina["id"], texto, ids, pieza.get("tema"))
        # Se apunta antes de esperar: si algo se corta aquí, no se duplica.
        apuntar(registro, hoy, pieza, post)
        post = esperar_salida(clave, post)
        if post["status"] == "error":
            del registro[hoy]
            guardar_json(REGISTRO, registro)
            raise ErrorBuffer(f"LinkedIn o Buffer han rechazado la pieza: {motivo(post)}")
        apuntar(registro, hoy, pieza, post)
        if post["status"] == "sent":
            log(f"PUBLICADO en la página: {post.get('externalLink') or post['id']}")
        else:
            log(f"Buffer la tiene en estado «{post['status']}». "
                "La próxima ejecución comprobará si ha salido.")

    if fallidas:
        raise ErrorBuffer("no salieron en la página las piezas de: " + ", ".join(fallidas)
                          + ". Para recuperarlas, lanza el flujo a mano con esa fecha.")


def main():
    clave = os.environ.get("BUFFER_API_KEY", "").strip()

    if "--comprobar" in sys.argv:
        if not clave:
            error_y_salir("falta el secreto BUFFER_API_KEY")
        try:
            pagina = buscar_pagina(clave)
        except ErrorBuffer as e:
            error_y_salir(str(e))
        log(f"Clave válida. Página conectada: {pagina.get('displayName') or pagina['name']}")
        return

    de_verdad = os.environ.get("PUBLICAR_DE_VERDAD") == "1" and "--prueba" not in sys.argv
    hoy = os.environ.get("FECHA_FORZAR", "").strip() or datetime.date.today().isoformat()
    log(f"Página de empresa · fecha: {hoy} · modo: "
        f"{'PUBLICAR' if de_verdad else 'REVISIÓN (no publica)'}")

    calendario = cargar_json(CALENDARIO, None)
    if calendario is None:
        error_y_salir("no encuentro calendario-linkedin.json")
    registro = cargar_json(REGISTRO, {})

    pieza = calendario.get(hoy)
    texto, rutas = "", []
    if not pieza:
        log("Hoy no toca publicación en la página.")
    elif registro.get(hoy, {}).get("estado") == "publicado":
        log("La pieza de hoy ya se publicó en la página. No repito.")
    else:
        texto = pieza.get("texto_pagina") or pieza.get("texto", "")
        problemas = problemas_del_pie(texto, "linkedin")
        if problemas:
            error_y_salir("el texto no se publica: " + "; ".join(problemas))
        rutas = [os.path.join(RAIZ, img) for img in pieza.get("imagenes") or []]
        if not 1 <= len(rutas) <= MAX_IMAGENES:
            error_y_salir(f"la pieza tiene {len(rutas)} imágenes; valen de 1 a {MAX_IMAGENES}")
        faltan = [os.path.relpath(r, RAIZ) for r in rutas if not os.path.isfile(r)]
        if faltan:
            error_y_salir("faltan imágenes en el repositorio: " + ", ".join(faltan))
        log(f"Pieza: día {pieza.get('dia')} — {pieza.get('tema')} · {len(rutas)} imágenes")
        log(f"Texto ({len(texto)} caracteres):")
        log("  " + texto.replace("\n", "\n  "))

    if not de_verdad:
        log("Modo revisión: no se publica nada en la página.")
        return
    if not clave:
        error_y_salir("falta el secreto BUFFER_API_KEY")

    try:
        publicar(clave, hoy, pieza, texto, rutas, registro)
    except ErrorBuffer as e:
        error_y_salir(str(e))


if __name__ == "__main__":
    main()
