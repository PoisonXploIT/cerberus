r"""Verificacion pre-push: ningun dato real en el arbol del repo.

Uso:  .venv\Scripts\python scripts\sanity_check.py
Salida 1 si aparece algun termino prohibido; ejecutarlo ANTES de cada push.

Los nombres reales de modelos nunca se escriben aqui (el repositorio es
publico): se leen de config/nombres-prohibidos.txt (uno por linea, sin
importar mayusculas, con # para comentarios). Ese fichero va en .gitignore;
si no existe, se avisa por pantalla y se sigue con las demas comprobaciones.
Los mensajes no repiten el nombre encontrado: «nombre prohibido n.º 2 en
<fichero>, linea N».

Notas de diseno:
  - Los terminos sueltos son substrings sin mayusculas/minusculas y se
    construyen por concatenacion para que ESTE fichero no se auto-pille.
  - Los prefijos de keys van como regex con un caracter de clave detras
    (letra o digito), por el mismo motivo y para no pillarse un patron de
    deteccion que lleva el prefijo literal.
  - "api_key" suelto daria falsos positivos en el codigo generico
    (judge_api_key como nombre de variable), por eso va como regex:
    solo pilla asignaciones a literal (posible key hardcodeada).
  - Los directorios data/, runs/, reports/ y logs/ se omiten: estan gitignoreados
    (datos de ejecucion que NUNCA entran al repo), asi que no son parte del
    arbol del repo aunque esten en disco.
  - Los ficheros >= 5 MB se omiten (no van al repo por .gitignore).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOMBRES_PROHIBIDOS = ROOT / "config" / "nombres-prohibidos.txt"

_SK = "sk"
# Prefijos de keys de API (proveedores OpenAI-compatible), como regex y
# construidos por concatenacion para que ESTE fichero no se auto-pille;
# detras del prefijo debe ir un caracter de clave (letra o digito), para no
# pillarse un patron de deteccion que lleva el prefijo literal.
FORBIDDEN_RE = [
    # api_key asignada a un literal: posible key hardcodeada en fichero.
    re.compile(r"api_key\s*=\s*[\"'][a-z0-9]{8,}"),
    re.compile(_SK + "-or-[a-z0-9]"),
    re.compile(_SK + "-[a-z0-9]"),
]

# Nombre de env que no debe aparecer con valor.
FORBIDDEN = ["openai_" + "api_key"]

SKIP_PARTS = {".git", ".venv", "__pycache__"}
# Directorios gitignoreados: datos de ejecucion, nunca entran al repo.
SKIP_DIRS = {"data", "runs", "reports", "logs"}
MAX_SIZE = 5 * 1024 * 1024


def nombres_prohibidos() -> list[str]:
    """Los nombres del fichero local, en minusculas. [] si no existe."""
    if not NOMBRES_PROHIBIDOS.is_file():
        print("aviso: no existe config/nombres-prohibidos.txt; "
              "se omite la comprobacion de nombres.")
        return []
    out = []
    for linea in NOMBRES_PROHIBIDOS.read_text(encoding="utf-8").splitlines():
        nombre = linea.split("#", 1)[0].strip().lower()
        if nombre:
            out.append(nombre)
    return out


fail = False
nombres = nombres_prohibidos()
for path in ROOT.rglob("*"):
    if path == NOMBRES_PROHIBIDOS:
        continue
    if any(part in SKIP_PARTS or part in SKIP_DIRS for part in path.parts):
        continue
    try:
        if not path.is_file() or path.stat().st_size >= MAX_SIZE:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        continue
    for n, nombre in enumerate(nombres, start=1):
        for i, linea in enumerate(text.splitlines(), start=1):
            if nombre in linea.lower():
                print(f"nombre prohibido n.º {n} en {path.relative_to(ROOT)}, linea {i}")
                fail = True
    low = text.lower()
    for term in FORBIDDEN:
        if term in low:
            print(f"FORBIDDEN '{term}' en {path.relative_to(ROOT)}")
            fail = True
    for rx in FORBIDDEN_RE:
        if rx.search(low):
            print(f"FORBIDDEN_RE {rx.pattern!r} en {path.relative_to(ROOT)}")
            fail = True

if fail:
    sys.exit(1)
print("OK: no forbidden terms found")