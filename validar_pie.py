# -*- coding: utf-8 -*-
"""
Comprobaciones del texto que acompaña a una publicación (pie en Instagram, texto en LinkedIn).

Lo usan publicar.py, publicar-reels.py, publicar-linkedin.py y comprobar-calendarios.py.
Devuelve una lista de problemas; vacía = se puede publicar.

Por qué existe: el 28-nov-2026 el reel del CRM salió con el archivo de textos entero como
pie (cabecera «# Reel CRM MPAI · textos para publicar», nombre del vídeo, «**Pie:**»,
separadores y hasta el bloque de LinkedIn). Esto detecta ese tipo de texto antes de que
llegue al muro.
"""

import re

# Marcadores de texto sin terminar (los que ya usaban los publicadores).
MARCADORES = ("ACCIÓN DE CONVERSIÓN", "variante A o B", "[PENDIENTE", "[AQUÍ VA")

# Límites de cada red.
# Instagram: 2.200 caracteres de pie (referencia de IG Media de Meta) y 5 hashtags
# por publicación desde el 18-dic-2025 (anuncio de @creators).
# LinkedIn: 3.000 caracteres en una publicación.
LIMITES = {
    "instagram": {"caracteres": 2200, "hashtags": 5},
    "linkedin": {"caracteres": 3000, "hashtags": None},
}

# Señales de que se ha pegado un documento de trabajo en vez del pie.
# Los hashtags (#palabra) no cuentan como título: un título lleva espacio tras las #.
SENALES_DOCUMENTO = [
    (re.compile(r"^\s{0,3}#{1,6}\s+\S", re.M), "una línea de título en Markdown («# …»)"),
    (re.compile(r"^\s*\*\*[^*\n]{1,40}:\*\*", re.M), "una etiqueta de documento («**Pie:**», «**Texto:**»…)"),
    (re.compile(r"^\s*(-{3,}|={3,}|\*{3,})\s*$", re.M), "una línea separadora («---»)"),
    (re.compile(r"`"), "comillas de código («`»)"),
    (re.compile(r"\b[\w-]+\.(mp4|mov|srt|md|png|jpe?g|txt|json)\b", re.I), "un nombre de archivo (.mp4, .srt…)"),
]

HASHTAG = re.compile(r"(?<![\w#])#\w+")


def problemas_del_pie(texto, red="instagram"):
    """Lista de motivos por los que este texto no debería publicarse en `red`."""
    problemas = []
    if not (texto or "").strip():
        return ["está vacío"]

    for m in MARCADORES:
        if m in texto:
            problemas.append(f"tiene texto sin terminar: «{m}»")

    for patron, descripcion in SENALES_DOCUMENTO:
        if patron.search(texto):
            problemas.append(f"parece un documento de trabajo, no un pie: tiene {descripcion}")

    limite = LIMITES[red]
    if len(texto) > limite["caracteres"]:
        problemas.append(f"tiene {len(texto)} caracteres y {red} admite {limite['caracteres']}")
    if limite["hashtags"] is not None:
        n = len(HASHTAG.findall(texto))
        if n > limite["hashtags"]:
            problemas.append(f"tiene {n} hashtags y {red} admite {limite['hashtags']}")

    return problemas
