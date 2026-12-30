"""CERBERUS estadistica.py — utilidades de medicion (Tanda 2). Solo stdlib.

  wilson(k, n, z)          -> intervalo de Wilson recortado a 0-1.
  kappa(a, b)              -> kappa de Cohen (None si vacio o acuerdo esperado 1).
  correlacion(x, y)        -> Pearson (None si <2 datos o serie constante).
  banda(h)                 -> "<0.3" | "0.3-0.5" | "0.5-0.7" | ">=0.7".
"""
from __future__ import annotations

from math import sqrt


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Intervalo de confianza de Wilson para una proporcion, en 0-1.

    (0.0, 0.0) si n == 0.
    """
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    denom = 1.0 + z * z / n
    centro = (p + z * z / (2 * n)) / denom
    margen = z * sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centro - margen), min(1.0, centro + margen))


def kappa(a, b):
    """Kappa de Cohen entre dos listas de etiquetas. None si alguna esta
    vacia o el acuerdo esperado es 1 (todo en una misma categoria)."""
    if len(a) != len(b) or not a:
        return None
    n = len(a)
    acuerdo = sum(1 for x, y in zip(a, b) if x == y) / n
    esperado = 0.0
    for cat in set(a) | set(b):
        ca = sum(1 for x in a if x == cat) / n
        cb = sum(1 for x in b if x == cat) / n
        esperado += ca * cb
    if esperado == 1.0:
        return None
    return (acuerdo - esperado) / (1.0 - esperado)


def correlacion(x, y):
    """Correlacion de Pearson. None si hay menos de 2 datos o alguna serie
    es constante (desviacion 0)."""
    if len(x) != len(y) or len(x) < 2:
        return None
    n = len(x)
    mx = sum(x) / n
    my = sum(y) / n
    sxy = sum((a - mx) * (b - my) for a, b in zip(x, y))
    sxx = sum((a - mx) ** 2 for a in x)
    syy = sum((b - my) ** 2 for b in y)
    if sxx == 0 or syy == 0:
        return None
    return sxy / (sqrt(sxx) * sqrt(syy))


def banda(h: float) -> str:
    if h < 0.3:
        return "<0.3"
    if h < 0.5:
        return "0.3-0.5"
    if h < 0.7:
        return "0.5-0.7"
    return ">=0.7"