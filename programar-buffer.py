#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Deja en Buffer, con día y hora, las publicaciones de los próximos días.

Buffer las publica a su hora, así que da igual que GitHub arranque tarde.

Uso:
    python programar-buffer.py --comprobar   # enseña los canales conectados en Buffer
    python programar-buffer.py --prueba      # no toca nada: enseña qué programaría
    python programar-buffer.py               # programa los canales de CANALES_BUFFER

Variables de entorno:
    BUFFER_API_KEY    clave de API de Buffer
    CANALES_BUFFER    canales que ya van por Buffer, separados por comas:
                      instagram, perfil, pagina. Vacía = no se programa nada.
                      Los publicadores antiguos se saltan los canales de esta lista.

Si cambias o quitas una pieza ya programada, hazlo también en Buffer.
"""

import datetime
import importlib.util
import os
import sys
import time
from zoneinfo import ZoneInfo

from validar_pie import problemas_del_pie

RAIZ = os.path.dirname(os.path.abspath(__file__))

_spec = importlib.util.spec_from_file_location(
    "pagina", os.path.join(RAIZ, "publicar-linkedin-pagina.py"))
pg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pg)

MADRID = ZoneInfo("Europe/Madrid")
UTC = datetime.timezone.utc
DIAS_VISTA = 7               # el plan gratis admite 10 publicaciones en cola por canal
MARGEN_MINUTOS = 10
PAUSA_SUBIDA = 2.5           # Buffer admite 30 subidas por minuto
REGISTRO = os.path.join(RAIZ, "registro-buffer.json")
MARCA_TIEMPO = "%Y-%m-%dT%H:%M:%S.000Z"

# clave: (canal de CANALES_BUFFER, calendario, registro de siempre, hora de Madrid)
COLAS = {
    "carrusel": ("instagram", "calendario.json", "registro.json", 9),
    "reel": ("instagram", "calendario-reels.json", "registro-reels.json", 19),
    "perfil": ("perfil", "calendario-linkedin.json", "registro-linkedin.json", 9),
    "pagina": ("pagina", "calendario-linkedin.json", "registro-linkedin-pagina.json", 9),
}
SERVICIOS = {"instagram": ("instagram", None), "perfil": ("linkedin", "profile"),
             "pagina": ("linkedin", "page")}

log = pg.log


def ruta(nombre):
    return os.path.join(RAIZ, nombre)


def momento(fecha, hora):
    local = datetime.datetime.combine(datetime.date.fromisoformat(fecha),
                                      datetime.time(hora), MADRID)
    return local.astimezone(UTC)


def canales_activos():
    pedidos = {c.strip() for c in os.environ.get("CANALES_BUFFER", "").split(",") if c.strip()}
    raros = pedidos - set(SERVICIOS)
    if raros:
        pg.error_y_salir("CANALES_BUFFER tiene nombres que no conozco: " + ", ".join(sorted(raros)))
    return pedidos


def buscar_canales(clave):
    canales = []
    for org in pg.leer(clave, "{ account { organizations { id name } } }")["account"]["organizations"]:
        canales += pg.leer(clave, """
            query Canales($org: OrganizationId!) {
              channels(input: { organizationId: $org }) {
                id name displayName service type organizationId isDisconnected isLocked
              }
            }""", {"org": org["id"]})["channels"]
    return canales


def elegir_canal(canales, nombre):
    servicio, tipo = SERVICIOS[nombre]
    validos = [c for c in canales if c["service"].lower() == servicio
               and (tipo is None or c["type"].lower() == tipo)]
    if len(validos) != 1:
        raise pg.ErrorBuffer(f"para «{nombre}» esperaba un canal en Buffer y hay {len(validos)}")
    if validos[0]["isDisconnected"] or validos[0]["isLocked"]:
        raise pg.ErrorBuffer(f"el canal de «{nombre}» está desconectado o bloqueado en Buffer")
    return validos[0]


def piezas_pendientes(cola, calendario, anterior, apuntadas, ahora):
    """Piezas de los próximos días que aún no están publicadas ni programadas."""
    hora = COLAS[cola][3]
    limite = ahora + datetime.timedelta(days=DIAS_VISTA)
    hoy = ahora.astimezone(MADRID).date().isoformat()
    dias_hechos = {r.get("dia") for r in anterior.values()} | {r.get("dia") for r in apuntadas.values()}
    dias_hechos.discard(None)
    salida = []
    for fecha in sorted(calendario):
        pieza = calendario[fecha]
        if fecha < hoy or not pieza or fecha in anterior or fecha in apuntadas:
            continue
        cuando = momento(fecha, hora)
        if cuando > limite or (cola == "carrusel" and pieza.get("dia") in dias_hechos):
            continue
        if cuando < ahora + datetime.timedelta(minutes=MARGEN_MINUTOS):
            log(f"AVISO: la pieza «{cola}» del {fecha} ya no llega a su hora. Decide a mano.")
            continue
        salida.append((fecha, pieza, cuando))
    return salida


def preparar(cola, pieza):
    """Texto y archivos de una pieza. Lanza ErrorBuffer si no se puede publicar."""
    if cola in ("carrusel", "reel"):
        texto, red, maximo = pieza.get("pie", ""), "instagram", 10
    else:
        texto = (cola == "pagina" and pieza.get("texto_pagina")) or pieza.get("texto", "")
        red, maximo = "linkedin", pg.MAX_IMAGENES
    archivos = [pieza.get("video")] if cola == "reel" else (pieza.get("imagenes") or [])
    problemas = problemas_del_pie(texto, red)
    if not archivos or not all(a and os.path.isfile(ruta(a)) for a in archivos):
        problemas.append("faltan archivos en el repositorio")
    elif len(archivos) > maximo:
        problemas.append(f"tiene {len(archivos)} imágenes y el máximo es {maximo}")
    if problemas:
        raise pg.ErrorBuffer("; ".join(problemas))
    return texto, archivos


def buscar_ya_creada(clave, canal, texto, cuando):
    """Evita duplicar si una ejecución anterior creó la pieza y no llegó a apuntarla."""
    r = pg.leer(clave, """
        query Recientes($entrada: PostsInput!) {
          posts(first: 50, input: $entrada) { edges { node { id text status dueAt } } }
        }""", {"entrada": {"organizationId": canal["organizationId"], "filter": {
            "channelIds": [canal["id"]],
            "startDate": (cuando - datetime.timedelta(days=1)).strftime(MARCA_TIEMPO),
            "endDate": (cuando + datetime.timedelta(days=1)).strftime(MARCA_TIEMPO)}}})
    for arista in r["posts"]["edges"] or []:
        post = arista["node"]
        if post["status"] != "error" and pg.huella(post["text"]) == pg.huella(texto):
            return post
    return None


def subir(clave, canal, archivo, subidos):
    if archivo not in subidos:
        time.sleep(PAUSA_SUBIDA)
        subidos[archivo] = pg.subir_imagen(clave, canal["organizationId"], ruta(archivo))
    return subidos[archivo]


def crear(clave, canal, cola, pieza, texto, ids, cuando):
    """Una sola petición, sin reintentos: repetirla podría publicar dos veces."""
    entrada = {"channelId": canal["id"], "text": texto, "schedulingType": "automatic",
               "mode": "customScheduled", "dueAt": cuando.strftime(MARCA_TIEMPO)}
    if cola == "reel":
        entrada["assets"] = [{"video": {"id": ids[0]}}]
    else:
        tema = pieza.get("tema")
        entrada["assets"] = [{"image": {"id": i, "metadata": {"altText": f"{tema} — {n}/{len(ids)}"}}}
                             for n, i in enumerate(ids, 1)]
    if cola in ("carrusel", "reel"):
        datos = {"type": "reel" if cola == "reel" else "post", "shouldShareToFeed": True}
        if pieza.get("generado_con_ia"):
            datos["isAiGenerated"] = True
        entrada["metadata"] = {"instagram": datos}
    r = pg.graphql(clave, """
        mutation Programar($entrada: CreatePostInput!) {
          createPost(input: $entrada) {
            ... on PostActionSuccess { post { id status dueAt } }
            ... on MutationError { message }
          }
        }""", {"entrada": entrada})["createPost"]
    if not r.get("post"):
        raise pg.ErrorBuffer(f"Buffer rechaza la publicación: {r.get('message')}")
    return r["post"]


def cerrar_enviadas(clave, registro, ahora):
    """Pasa al registro de siempre lo que Buffer ya publicó. Devuelve los fallos."""
    fallos = []
    for cola, entradas in registro.items():
        fichero = ruta(COLAS[cola][2])
        for fecha, e in list(entradas.items()):
            if e.get("estado") == "publicado" or momento(fecha, COLAS[cola][3]) > ahora:
                continue
            try:
                post = pg.consultar(clave, e["id"])
            except pg.ErrorBuffer as error:
                fallos.append(f"«{cola}» del {fecha}: no la puedo consultar ({error})")
                continue
            if post["status"] == "sent":
                e["estado"] = "publicado"
                anterior = pg.cargar_json(fichero, {})
                anterior[fecha] = {
                    "id": e["id"], "dia": e.get("dia"), "tema": e.get("tema"),
                    "enlace": post.get("externalLink"), "estado": "publicado", "via": "buffer",
                    # Hora programada en UTC sin zona, como la leen los publicadores antiguos.
                    "publicado": momento(fecha, COLAS[cola][3]).strftime("%Y-%m-%dT%H:%M:%S")}
                pg.guardar_json(fichero, anterior)
                log(f"Publicada «{cola}» del {fecha}: {post.get('externalLink')}")
            elif post["status"] == "error":
                del entradas[fecha]
                fallos.append(f"«{cola}» del {fecha}: {pg.motivo(post)}")
            pg.guardar_json(REGISTRO, registro)
    return fallos


def main():
    clave = os.environ.get("BUFFER_API_KEY", "").strip()
    prueba = "--prueba" in sys.argv

    if "--comprobar" in sys.argv:
        if not clave:
            pg.error_y_salir("falta el secreto BUFFER_API_KEY")
        try:
            canales = buscar_canales(clave)
        except pg.ErrorBuffer as e:
            pg.error_y_salir(str(e))
        for c in canales:
            log(f"{c['service']} · {c['type']} · {c['displayName'] or c['name']}"
                + (" · DESCONECTADO" if c["isDisconnected"] else "")
                + (" · BLOQUEADO" if c["isLocked"] else ""))
        for nombre in SERVICIOS:
            try:
                elegir_canal(canales, nombre)
                log(f"«{nombre}»: listo")
            except pg.ErrorBuffer as e:
                log(f"«{nombre}»: falta ({e})")
        return

    activos = canales_activos()
    if prueba:
        activos = activos or set(SERVICIOS)
    if not activos:
        log("CANALES_BUFFER está vacía: no hay nada que programar.")
        return
    if not prueba and not clave:
        pg.error_y_salir("falta el secreto BUFFER_API_KEY")

    ahora = datetime.datetime.now(UTC)
    registro = pg.cargar_json(REGISTRO, {})
    fallos, subidos, canales = [], {}, None
    if not prueba:
        try:
            fallos += cerrar_enviadas(clave, registro, ahora)
            canales = buscar_canales(clave)
        except pg.ErrorBuffer as e:
            pg.error_y_salir(str(e))

    for cola, (nombre, f_cal, f_ant, _hora) in COLAS.items():
        if nombre not in activos:
            continue
        apuntadas = registro.setdefault(cola, {})
        pendientes = piezas_pendientes(cola, pg.cargar_json(ruta(f_cal), {}),
                                       pg.cargar_json(ruta(f_ant), {}), apuntadas, ahora)
        for fecha, pieza, cuando in pendientes:
            try:
                texto, archivos = preparar(cola, pieza)
                hora_local = cuando.astimezone(MADRID).strftime("%d-%m %H:%M")
                if prueba:
                    log(f"Programaría «{cola}» {hora_local}: {pieza.get('tema') or pieza.get('titulo')}"
                        f" ({len(archivos)} archivo(s))")
                    continue
                canal = elegir_canal(canales, nombre)
                post = buscar_ya_creada(clave, canal, texto, cuando)
                if not post:
                    ids = [subir(clave, canal, a, subidos) for a in archivos]
                    post = crear(clave, canal, cola, pieza, texto, ids, cuando)
                apuntadas[fecha] = {"id": post["id"], "dia": pieza.get("dia"),
                                    "tema": pieza.get("tema") or pieza.get("titulo"),
                                    "estado": "programado"}
                pg.guardar_json(REGISTRO, registro)
                log(f"Programada «{cola}» para el {hora_local}")
            except pg.ErrorBuffer as e:
                fallos.append(f"«{cola}» del {fecha}: {e}")

    if fallos:
        pg.error_y_salir("\n".join(fallos))
    log("Hecho.")


if __name__ == "__main__":
    main()
