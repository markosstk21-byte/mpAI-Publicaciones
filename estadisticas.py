#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Lee las estadísticas de @mpai.technologies y deja un informe en estadisticas/.

Lo lanza .github/workflows/estadisticas-ig.yml cada lunes (o a mano).

Genera:
    estadisticas/AAAA-MM-DD.json   datos en bruto, tal como los devuelve la API
    estadisticas/AAAA-MM-DD.md     resumen legible

Qué lee (documentación oficial de Meta, Instagram API with Instagram Login):
    · cuenta:  GET /<id>/insights, últimos DIAS_CUENTA días, metric_type=total_value
      https://developers.facebook.com/docs/instagram-platform/api-reference/instagram-user/insights
    · piezas:  GET /<id-pieza>/insights de cada publicación de los últimos DIAS_PIEZAS días
      https://developers.facebook.com/docs/instagram-platform/reference/instagram-media/insights

Permisos necesarios del token: instagram_business_basic e instagram_business_manage_insights.

Límites que pone Meta y que conviene recordar al leer el informe:
    · los datos pueden llegar con hasta 48 horas de retraso;
    · si una métrica no tiene datos, la API devuelve vacío, no 0;
    · `impressions` ya no existe para piezas creadas después del 2-jul-2024 (no se pide);
    · demografía de seguidores: no se devuelve con menos de 100 seguidores (no se pide).

Cada métrica se pide por separado si la petición conjunta falla: una métrica que Meta
rechace no tumba el resto del informe; el error queda anotado en el propio informe.

Variables de entorno: IG_TOKEN, IG_USER_ID.
Opcional: DIAS_CUENTA (7), DIAS_PIEZAS (30).
"""

import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API_HOST = os.environ.get("IG_API_HOST", "https://graph.instagram.com")
API_VERSION = os.environ.get("IG_API_VERSION", "v23.0")
DIAS_CUENTA = int(os.environ.get("DIAS_CUENTA") or 7)
DIAS_PIEZAS = int(os.environ.get("DIAS_PIEZAS") or 30)

RAIZ = os.path.dirname(os.path.abspath(__file__))
CARPETA = os.path.join(RAIZ, "estadisticas")

# Métricas de cuenta (period=day, metric_type=total_value). Nombres de la doc de Meta.
METRICAS_CUENTA = [
    ("reach", "Alcance (cuentas únicas)"),
    ("views", "Visualizaciones"),
    ("accounts_engaged", "Cuentas que interactuaron"),
    ("total_interactions", "Interacciones totales"),
    ("likes", "Me gusta"),
    ("comments", "Comentarios"),
    ("saves", "Guardados"),
    ("shares", "Compartidos"),
    ("replies", "Respuestas"),
    ("profile_links_taps", "Toques en enlaces del perfil"),
]
# follows_and_unfollows va aparte porque se pide con desglose por tipo.

METRICAS_PIEZA_FEED = ["views", "reach", "likes", "comments", "saved", "shares",
                       "total_interactions", "profile_visits", "follows"]
METRICAS_PIEZA_REEL = ["views", "reach", "likes", "comments", "saved", "shares",
                       "total_interactions", "ig_reels_avg_watch_time", "reels_skip_rate"]
NOMBRES_PIEZA = {
    "views": "Visualiz.", "reach": "Alcance", "likes": "Me gusta", "comments": "Coment.",
    "saved": "Guardados", "shares": "Compart.", "total_interactions": "Interacc.",
    "profile_visits": "Visitas perfil", "follows": "Seguidores ganados",
    "ig_reels_avg_watch_time": "Tiempo medio (s)", "reels_skip_rate": "Tasa de salto",
}


def log(msg):
    print(msg, flush=True)


class ErrorAPI(Exception):
    pass


def get(ruta, parametros, token, version=True):
    base = f"{API_HOST}/{API_VERSION}" if version else API_HOST
    url = ruta if ruta.startswith("http") else f"{base}/{ruta}"
    if parametros is not None:
        url += "?" + urllib.parse.urlencode({**parametros, "access_token": token})
    espera = 5
    for intento in range(1, 4):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            cuerpo = e.read().decode(errors="replace")
            try:
                err = json.loads(cuerpo).get("error", {})
                texto = f"HTTP {e.code} · código {err.get('code')} · {err.get('message')}"
            except ValueError:
                texto = f"HTTP {e.code}"
            if e.code != 429 and e.code < 500:
                raise ErrorAPI(texto)
            if intento == 3:
                raise ErrorAPI(texto)
        except urllib.error.URLError as e:
            if intento == 3:
                raise ErrorAPI(f"sin conexión: {e.reason}")
        time.sleep(espera)
        espera *= 2


def valores_insights(respuesta):
    """{métrica: {"valor": n, "desglose": [...]}} a partir de la respuesta de /insights."""
    salida = {}
    for m in respuesta.get("data", []):
        tv = m.get("total_value")
        if tv is not None:
            salida[m["name"]] = {"valor": tv.get("value"), "desglose": tv.get("breakdowns")}
        elif m.get("values"):
            salida[m["name"]] = {"valor": m["values"][-1].get("value"), "desglose": None}
    return salida


def pedir_metricas(ruta, metricas, extra, token):
    """Pide todas juntas; si Meta rechaza la petición, una a una. Devuelve (valores, errores)."""
    try:
        return valores_insights(get(ruta, {"metric": ",".join(metricas), **extra}, token)), {}
    except ErrorAPI:
        pass
    valores, errores = {}, {}
    for m in metricas:
        try:
            valores.update(valores_insights(get(ruta, {"metric": m, **extra}, token)))
        except ErrorAPI as e:
            errores[m] = str(e)
    return valores, errores


def cargar_registros():
    """id de la pieza en Instagram -> descripción legible, a partir de los registros."""
    nombres = {}
    for fichero, fmt in (("registro.json", lambda v: f"Carrusel {v.get('dia')} · {v.get('tema', '')}"),
                         ("registro-reels.json", lambda v: f"Reel {v.get('reel_id')} · {v.get('titulo', '')}")):
        ruta = os.path.join(RAIZ, fichero)
        if not os.path.exists(ruta):
            continue
        with open(ruta, encoding="utf-8") as f:
            for v in json.load(f).values():
                if isinstance(v, dict) and str(v.get("id", "")).isdigit():
                    nombres[str(v["id"])] = fmt(v)
    return nombres


def numero(v):
    if v is None:
        return "—"
    if isinstance(v, float):
        return f"{v:.1f}".replace(".", ",")
    return f"{v:,}".replace(",", ".") if isinstance(v, int) else str(v)


def main():
    token = os.environ.get("IG_TOKEN", "").strip()
    user_id = os.environ.get("IG_USER_ID", "").strip()
    if not token or not user_id:
        log("ERROR: faltan IG_TOKEN o IG_USER_ID")
        sys.exit(1)

    ahora = datetime.datetime.now(datetime.timezone.utc)
    hoy = ahora.date().isoformat()
    hasta = int(ahora.timestamp())
    desde = int((ahora - datetime.timedelta(days=DIAS_CUENTA)).timestamp())
    informe = {"generado": ahora.isoformat(timespec="seconds"), "dias_cuenta": DIAS_CUENTA,
               "dias_piezas": DIAS_PIEZAS, "cuenta": {}, "piezas": [], "errores": {}}

    # ── Perfil ──
    try:
        perfil = get("me", {"fields": "user_id,username,followers_count,follows_count,media_count"}, token)
    except ErrorAPI as e:
        log(f"ERROR: no se pudo leer el perfil: {e}")
        sys.exit(1)
    informe["perfil"] = {k: perfil.get(k) for k in ("username", "followers_count", "follows_count", "media_count")}

    # ── Cuenta ──
    extra = {"period": "day", "metric_type": "total_value", "since": desde, "until": hasta}
    valores, errores = pedir_metricas(f"{user_id}/insights", [m for m, _ in METRICAS_CUENTA], extra, token)
    try:
        valores.update(valores_insights(get(f"{user_id}/insights",
                                            {"metric": "follows_and_unfollows", "breakdown": "follow_type", **extra}, token)))
    except ErrorAPI as e:
        errores["follows_and_unfollows"] = str(e)
    informe["cuenta"] = valores
    if not valores and len(errores) == len(METRICAS_CUENTA) + 1:
        # Ninguna métrica de cuenta salió: casi siempre es el permiso o el token. Se para
        # aquí para no gastar cientos de llamadas pidiendo pieza a pieza lo que va a fallar.
        log("ERROR: Meta no devolvió ninguna métrica de la cuenta. Ejemplo: "
            + next(iter(errores.values()))
            + " · Revisa que el token tenga instagram_business_manage_insights (ver README).")
        sys.exit(1)
    if errores:
        informe["errores"]["cuenta"] = errores

    # ── Piezas ──
    limite = ahora - datetime.timedelta(days=DIAS_PIEZAS)
    piezas = []
    siguiente = None
    params = {"fields": "id,caption,media_type,media_product_type,timestamp,permalink", "limit": 50}
    try:
        resp = get(f"{user_id}/media", params, token)
        while True:
            seguir = True
            for p in resp.get("data", []):
                t = datetime.datetime.strptime(p["timestamp"], "%Y-%m-%dT%H:%M:%S%z")
                if t < limite:
                    seguir = False
                    break
                piezas.append(p)
            siguiente = resp.get("paging", {}).get("next")
            if not seguir or not siguiente:
                break
            resp = get(siguiente, None, token)
    except ErrorAPI as e:
        informe["errores"]["lista_de_piezas"] = str(e)

    nombres = cargar_registros()
    for p in piezas:
        es_reel = p.get("media_product_type") == "REELS"
        metricas = METRICAS_PIEZA_REEL if es_reel else METRICAS_PIEZA_FEED
        valores, errores = pedir_metricas(f"{p['id']}/insights", metricas, {}, token)
        informe["piezas"].append({
            "id": p["id"], "nombre": nombres.get(p["id"]), "tipo": p.get("media_product_type"),
            "formato": p.get("media_type"), "fecha": p.get("timestamp"), "enlace": p.get("permalink"),
            "pie": (p.get("caption") or "")[:80], "metricas": valores, "errores": errores,
        })

    os.makedirs(CARPETA, exist_ok=True)
    with open(os.path.join(CARPETA, f"{hoy}.json"), "w", encoding="utf-8") as f:
        json.dump(informe, f, ensure_ascii=False, indent=2)
    with open(os.path.join(CARPETA, f"{hoy}.md"), "w", encoding="utf-8") as f:
        f.write(resumen(informe, hoy))
    log(f"Informe guardado: estadisticas/{hoy}.md ({len(informe['piezas'])} piezas)")


def resumen(inf, hoy):
    perf = inf["perfil"]
    l = [f"# Estadísticas de Instagram · {hoy}", "",
         f"Cuenta @{perf.get('username')} · {numero(perf.get('followers_count'))} seguidores · "
         f"{numero(perf.get('media_count'))} publicaciones.", "",
         "Los datos pueden llegar con hasta 48 h de retraso (Meta). «—» significa que la API no "
         "devolvió dato, no que sea cero.", "",
         f"## Cuenta, últimos {inf['dias_cuenta']} días", "", "| Métrica | Valor |", "|---|---|"]
    for m, nombre in METRICAS_CUENTA:
        l.append(f"| {nombre} | {numero(inf['cuenta'].get(m, {}).get('valor'))} |")
    fu = inf["cuenta"].get("follows_and_unfollows")
    if fu:
        l.append(f"| Seguir / dejar de seguir (total) | {numero(fu.get('valor'))} |")
        for b in fu.get("desglose") or []:
            for r in b.get("results", []):
                l.append(f"| · {', '.join(r.get('dimension_values', []))} | {numero(r.get('value'))} |")
    l.append("")

    l += [f"## Piezas de los últimos {inf['dias_piezas']} días", ""]
    if not inf["piezas"]:
        l += ["Sin piezas en el periodo.", ""]
    for tipo, titulo, metricas in (("FEED", "Carruseles y posts", METRICAS_PIEZA_FEED),
                                   ("REELS", "Reels", METRICAS_PIEZA_REEL)):
        filas = [p for p in inf["piezas"] if (p["tipo"] == "REELS") == (tipo == "REELS")]
        if not filas:
            continue
        l += [f"### {titulo}", "", "| Fecha | Pieza | " + " | ".join(NOMBRES_PIEZA[m] for m in metricas) + " |",
              "|---|---|" + "---|" * len(metricas)]
        for p in filas:
            nombre = (p["nombre"] or p["pie"] or p["id"]).replace("|", "/").replace("\n", " ")
            celdas = []
            for m in metricas:
                v = p["metricas"].get(m, {}).get("valor")
                if m == "ig_reels_avg_watch_time" and isinstance(v, (int, float)):
                    v = round(v / 1000, 1)   # Meta lo da en milisegundos
                celdas.append(numero(v))
            l.append(f"| {p['fecha'][:10]} | [{nombre}]({p['enlace']}) | " + " | ".join(celdas) + " |")
        l.append("")

    errores = dict(inf["errores"])
    for p in inf["piezas"]:
        if p["errores"]:
            errores[f"pieza {p['id']}"] = p["errores"]
    if errores:
        l += ["## Métricas que Meta no devolvió", "",
              "Si todas fallan con un error de permisos, el token no tiene "
              "`instagram_business_manage_insights` (ver README).", "", "```",
              json.dumps(errores, ensure_ascii=False, indent=2), "```", ""]
    return "\n".join(l)


if __name__ == "__main__":
    main()
