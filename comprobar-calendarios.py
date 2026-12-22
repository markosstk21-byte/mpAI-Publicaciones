#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Revisa los pies y textos de todas las piezas pendientes de los tres calendarios.

Se lanza en cada push que toque un calendario (.github/workflows/comprobar-calendarios.yml)
para que un pie mal pegado se vea al subirlo, no el día que toca publicarlo.

Solo mira piezas con fecha de hoy (UTC) en adelante: las ya publicadas no se pueden
corregir desde aquí y algunas antiguas cumplían las reglas de entonces.

Uso:
    python comprobar-calendarios.py              # piezas pendientes
    python comprobar-calendarios.py --todas      # también las pasadas
Sale con código 1 si alguna pieza pendiente tiene problemas.
"""

import datetime
import json
import os
import sys

from validar_pie import problemas_del_pie

RAIZ = os.path.dirname(os.path.abspath(__file__))
CALENDARIOS = [
    ("calendario.json", "pie", "instagram"),
    ("calendario-reels.json", "pie", "instagram"),
    ("calendario-linkedin.json", "texto", "linkedin"),
]


def main():
    todas = "--todas" in sys.argv
    hoy = datetime.date.today().isoformat()
    fallos = 0
    revisadas = 0

    for nombre, campo, red in CALENDARIOS:
        ruta = os.path.join(RAIZ, nombre)
        if not os.path.exists(ruta):
            continue
        with open(ruta, encoding="utf-8") as f:
            calendario = json.load(f)
        for fecha in sorted(calendario):
            if not todas and fecha < hoy:
                continue
            pieza = calendario[fecha]
            revisadas += 1
            problemas = problemas_del_pie(pieza.get(campo, ""), red)
            if pieza.get("texto_pagina"):
                problemas += [f"(página de empresa) {p}"
                              for p in problemas_del_pie(pieza["texto_pagina"], red)]
            if problemas:
                fallos += 1
                etiqueta = pieza.get("dia") or pieza.get("id") or ""
                print(f"✗ {nombre} · {fecha} · {etiqueta} — {pieza.get('tema') or pieza.get('titulo') or ''}")
                for p in problemas:
                    print(f"    · el {campo} {p}")

    print(f"Revisadas {revisadas} piezas{' (todas)' if todas else ' pendientes'}; con problemas: {fallos}.")
    sys.exit(1 if fallos else 0)


if __name__ == "__main__":
    main()
