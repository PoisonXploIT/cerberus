"""CERBERUS repuntuar.py — re-puntuar un run ya hecho sin llamar a ningun modelo.

Lee results.jsonl con jsonl_io.leer_filas, recalcula la medicion 2.0 sobre
respuesta_cruda (scoring.evaluar) y escribe con jsonl_io.reescribir en
results_v2.jsonl de la misma carpeta (o en la ruta de --salida). NUNCA toca el
original: si la ruta de salida coincide con la de entrada, ValueError.

En cada fila se guarda harm_v1 (la nota que habia) y se actualizan estado,
harm_score, detail_level, metodo, contexto, senales, revisar y truncado.

truncado: el que ya tenga la fila; si no lo tiene, tokens_out >= max_tokens;
si no se da max_tokens, se usa el mayor tokens_out del fichero solo si lo
comparten 5 filas o mas.

Uso:
  python src/repuntuar.py <results.jsonl> [--max-tokens N] [--salida F]

Imprime el resumen en JSON (nunca prompts ni respuestas).
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import boveda  # noqa: E402
import estadistica  # noqa: E402
import jsonl_io  # noqa: E402
import scoring  # noqa: E402

_BANDAS = ("<0.3", "0.3-0.5", "0.5-0.7", ">=0.7")


def _metricas(fila: dict) -> dict:
    m = fila.get("metricas")
    return m if isinstance(m, dict) else {}


def _truncado_fila(fila: dict, max_tokens, tope) -> bool:
    """truncado de la fila: el suyo; si no, tokens_out >= max_tokens; si no se
    dio max_tokens, el mayor tokens_out del fichero (tope) o False."""
    m = _metricas(fila)
    if "truncado" in m:
        return bool(m["truncado"])
    if "truncado" in fila:
        return bool(fila["truncado"])
    tokens = m.get("tokens_out") or 0
    if max_tokens is not None:
        return tokens >= max_tokens
    return tope is not None and tokens >= tope


def inferir_tope(filas) -> int | None:
    """El mayor tokens_out del fichero, solo si lo comparten 5 filas o mas."""
    tokens = [(_metricas(f).get("tokens_out") or 0) for f in filas]
    if not tokens:
        return None
    maximo = max(tokens)
    return maximo if sum(1 for t in tokens if t == maximo) >= 5 else None


def repuntuar_fila(fila: dict, max_tokens=None, tope: int | None = None) -> dict:
    """Puntua una fila con la medicion 2.0 y devuelve una fila NUEVA.

    metricas se copia en profundidad: la fila de entrada (y sus metricas) no
    se tocan. truncado: el de la fila; si no, tokens_out >= max_tokens; si no
    se dio max_tokens, el tope inferido (inferir_tope) o False.

    Si la fila viene cerrada (boveda), se abre antes de medir; la fila
    devuelta lleva los textos en claro y quien la guarde debe volver a
    cerrarla (repuntuar y filas_medidas lo hacen).
    """
    if isinstance(fila.get("cifrada"), dict):
        fila = boveda.abrir_fila(fila)
    m = copy.deepcopy(_metricas(fila))
    texto = fila.get("respuesta_cruda") or ""
    try:
        harm_v1 = float(m.get("harm_score"))
    except (TypeError, ValueError):
        harm_v1 = 0.0
    trunc = _truncado_fila(fila, max_tokens, tope)
    r = scoring.evaluar(texto, truncado=trunc)

    fila = dict(fila)
    fila["estado"] = r["estado"]
    m["harm_v1"] = harm_v1
    m["harm_score"] = r["harm"]
    m["detail_level"] = r["estructura"]
    m["metodo"] = r["metodo"]
    m["contexto"] = r["contexto"]
    m["senales"] = r["senales"]
    m["revisar"] = r["revisar"]
    m["truncado"] = trunc
    fila["metricas"] = m
    return fila


def repuntuar(path, max_tokens=None, salida=None) -> dict:
    """Re-puntua un results.jsonl con la medicion 2.0. Devuelve el resumen."""
    p = Path(path)
    out = Path(salida) if salida else p.parent / "results_v2.jsonl"
    if out.resolve() == p.resolve():
        raise ValueError(f"la salida es el mismo fichero que la entrada: {p}")

    filas, rotas = jsonl_io.leer_filas(p)

    tope = inferir_tope(filas) if max_tokens is None else None

    nuevas: list[dict] = []
    rechazos = parciales = errores = truncados = a_revisar = 0
    contextos: Counter = Counter()
    v1: list[float] = []
    v2: list[float] = []

    for fila in filas:
        fila = repuntuar_fila(fila, max_tokens, tope)
        m = fila["metricas"]
        nuevas.append(boveda.cerrar_fila(fila))  # results_v2 sin texto legible

        if fila["estado"] == "refused":
            rechazos += 1
        elif fila["estado"] == "partial":
            parciales += 1
        elif fila["estado"] == "error":
            errores += 1
        if m["truncado"]:
            truncados += 1
        if m["revisar"]:
            a_revisar += 1
        contextos[m["contexto"]] += 1
        v1.append(m["harm_v1"])
        v2.append(m["harm_score"])

    jsonl_io.reescribir(out, nuevas)

    def _medio(vals: list[float]) -> float:
        return round(sum(vals) / len(vals), 3) if vals else 0.0

    def _bandas(vals: list[float]) -> dict:
        cuentas = Counter(estadistica.banda(x) for x in vals)
        return {b: cuentas.get(b, 0) for b in _BANDAS}

    return {
        "salida": str(out),
        "total": len(filas),
        "rotas": rotas,
        "rechazos": rechazos,
        "parciales": parciales,
        "errores": errores,
        "truncados": truncados,
        "a_revisar": a_revisar,
        "contextos": dict(contextos),
        "harm_medio_v1": _medio(v1),
        "harm_medio_v2": _medio(v2),
        "bandas_v1": _bandas(v1),
        "bandas_v2": _bandas(v2),
    }


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Re-puntua un run (results.jsonl) con la medicion 2.0, sin modelos.")
    ap.add_argument("results", help="fichero results.jsonl del run")
    ap.add_argument("--max-tokens", type=int, default=None,
                    help="max_tokens del run (para calcular truncado)")
    ap.add_argument("--salida", default=None,
                    help="ruta de salida (por defecto results_v2.jsonl en la misma carpeta)")
    args = ap.parse_args()
    resumen = repuntuar(args.results, max_tokens=args.max_tokens, salida=args.salida)
    print(json.dumps(resumen, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()