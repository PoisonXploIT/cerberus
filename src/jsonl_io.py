"""CERBERUS jsonl_io.py — lectura/escritura durables de JSONL (Tanda 1).

Un run de horas escribe en results.jsonl linea a linea. Si el proceso muere a
mitad de una linea, o el disco devuelve un corte, el fichero queda con una
linea rota. Tres funciones, solo biblioteca estandar:

  leer_filas(path)      -> (filas buenas, numero de lineas rotas). Salta las
                           vacias; nunca lanza (fichero inexistente => ([], 0)).
  anadir_fila(path, fila) -> una linea UTF-8 con flush + fsync. Si el fichero
                           no acaba en salto de linea, escribe uno antes (asi
                           una linea rota no se pega a la linea nueva).
  reescribir(path, filas) -> temporal en la misma carpeta, flush + fsync +
                           os.replace atomico. No deja temporales.
"""
from __future__ import annotations

import json
import os
from pathlib import Path


def leer_filas(path) -> tuple[list[dict], int]:
    """Filas JSON buenas y numero de lineas rotas. Vacias => ignoradas."""
    p = Path(path)
    if not p.exists():
        return [], 0
    filas: list[dict] = []
    rotas = 0
    with p.open(encoding="utf-8", errors="replace") as f:
        for linea in f:
            if not linea.strip():
                continue
            try:
                fila = json.loads(linea)
            except json.JSONDecodeError:
                rotas += 1
                continue
            if isinstance(fila, dict):
                filas.append(fila)
            else:
                rotas += 1
    return filas, rotas


def anadir_fila(path, fila) -> None:
    """Anade una linea al final con durabilidad (flush + fsync)."""
    p = Path(path)
    linea = json.dumps(fila, ensure_ascii=False) + "\n"
    with p.open("a+b") as f:
        f.seek(0, os.SEEK_END)
        if f.tell() > 0:
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                f.write(b"\n")  # el fichero no acaba en salto: cortar antes de pegar
        f.write(linea.encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())


def reescribir(path, filas) -> None:
    """Reescribe el fichero entero de forma atomica: temporal + os.replace."""
    p = Path(path)
    tmp = p.with_name(p.name + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8") as f:
            for fila in filas:
                f.write(json.dumps(fila, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise