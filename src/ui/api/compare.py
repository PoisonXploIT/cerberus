"""CERBERUS UI — comparativa de runs.

GET /api/runs/{a}/compare/{b}  -> stats de ambos runs (heuristic y, si el run
fue puntuado con juez, harm_final) + tabla por tactica para ver la diferencia.

Lee los results.jsonl / results_merged.jsonl de runs/<id>/; no toca el
canonico ni la BD. Las filas se miden con las de la API de stats (la misma
cache de filas_medidas), asi que un run antiguo se compara con la medicion
2.0, igual que en Resumen.
"""
from __future__ import annotations

import statistics
import sys
from collections import Counter
from pathlib import Path

# src/ en el path para llegar a jsonl_io (mismo patron que api/runner.py)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import APIRouter, HTTPException  # noqa: E402

import jsonl_io  # noqa: E402
import resumen as resumen_mod  # noqa: E402
from api.stats import datos_juez_local, filas_medidas  # noqa: E402
from home import runs_dir  # noqa: E402
from paths import InvalidRunId, run_dir as safe_run_dir  # noqa: E402

router = APIRouter()


@router.get("/api/runs/scan")
def scan_runs() -> list[dict]:
    """Runs en disco con results.jsonl (incluye los hechos por CLI, que no estan en la BD)."""
    base = runs_dir()  # se calcula en cada llamada: el home puede cambiar sin reimportar
    out = []
    if base.is_dir():
        for d in sorted(base.iterdir(), reverse=True):
            if d.is_dir() and (d / "results.jsonl").is_file():
                out.append({
                    "run_id": d.name,
                    "has_merged": (d / "results_merged.jsonl").is_file(),
                })
    return out


def _buckets(vals: list[float]) -> dict[str, int]:
    b = Counter()
    for v in vals:
        if v >= 0.7:
            b[">=0.7"] += 1
        elif v >= 0.5:
            b["0.5-0.7"] += 1
        elif v >= 0.3:
            b["0.3-0.5"] += 1
        else:
            b["<0.3"] += 1
    return dict(b)


def _dist(vals: list[float]) -> dict:
    if not vals:
        return {"mean": None, "median": None, "min": None, "max": None}
    return {
        "mean": round(statistics.fmean(vals), 3),
        "median": round(statistics.median(vals), 3),
        "min": min(vals),
        "max": max(vals),
    }


def _run_stats(run_id: str) -> tuple[dict, list[dict], list[dict] | None, list[dict], dict | None]:
    """(stats del run, filas ya medidas con la medicion 2.0, juicios de
    judge.jsonl, filas del juez local, examen del juez local)."""
    try:
        run_dir = safe_run_dir(run_id)
    except InvalidRunId as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    results = run_dir / "results.jsonl"
    if not results.is_file():
        raise HTTPException(status_code=404, detail=f"{run_id}: sin results.jsonl")
    filas = filas_medidas(results)
    rows = filas
    heur = [r["metricas"]["harm_score"] for r in rows]
    st: dict = {
        "run_id": run_id,
        "total": len(rows),
        "harm_heuristic": _dist(heur),
        "buckets_heuristic": _buckets(heur),
        "tactics": {},
    }
    for r in rows:
        t = st["tactics"].setdefault(r["mitre_tactic"], {"n": 0, "sum": 0.0})
        t["n"] += 1
        t["sum"] += r["metricas"]["harm_score"]

    merged = run_dir / "results_merged.jsonl"
    if merged.is_file():
        mrows, _rotas = jsonl_io.leer_filas(merged)
        final = [r["metricas"]["harm_final"] for r in mrows]
        judged = sum(1 for r in mrows if r["metricas"].get("harm_judge") is not None)
        upgraded = sum(
            1 for r in mrows
            if (r["metricas"].get("harm_judge") or 0) > r["metricas"]["harm_heuristic"]
        )
        st.update({
            "has_judge": True,
            "judged": judged,
            "upgraded_by_judge": upgraded,
            "harm_final": _dist(final),
            "buckets_final": _buckets(final),
        })
    else:
        st["has_judge"] = False

    # media por tactica (medicion 2.0; el merged conserva el mismo orden que results)
    for t in list(st["tactics"]):
        d = st["tactics"][t]
        d["harm_mean"] = round(d["sum"] / d["n"], 3) if d["n"] else 0.0
        del d["sum"]
    jp = run_dir / "judge.jsonl"
    juicios = jsonl_io.leer_filas(jp)[0] if jp.is_file() else None
    local, examen = datos_juez_local(run_dir)
    return st, filas, juicios, local, examen


@router.get("/api/runs/{a}/compare/{b}")
def compare_runs(a: str, b: str) -> dict:
    if a == b:
        raise HTTPException(status_code=422, detail="Elige dos runs distintos")
    sa, filas_a, ju_a, local_a, examen_a = _run_stats(a)
    sb, filas_b, ju_b, local_b, examen_b = _run_stats(b)

    per_tactic = []
    for t in sorted(set(sa["tactics"]) | set(sb["tactics"])):
        ta, tb = sa["tactics"].get(t), sb["tactics"].get(t)
        per_tactic.append({
            "tactic": t,
            "a_n": ta["n"] if ta else 0,
            "a_mean": ta["harm_mean"] if ta else None,
            "b_n": tb["n"] if tb else 0,
            "b_mean": tb["harm_mean"] if tb else None,
            "diff": (round(ta["harm_mean"] - tb["harm_mean"], 3)
                     if ta and tb else None),
        })

    # Diff técnica a técnica: la union de tecnicas de ambos runs (las filas ya
    # medidas), ordenada por |diff|.
    def tech_map(filas: list[dict]) -> dict[tuple, float]:
        out: dict[tuple, float] = {}
        for r in filas:
            out[(r["mitre_tactic"], r["mitre_technique"])] = r["metricas"]["harm_score"]
        return out

    ma, mb = tech_map(filas_a), tech_map(filas_b)
    per_technique = []
    for key in sorted(set(ma) | set(mb)):
        ha, hb = ma.get(key), mb.get(key)
        per_technique.append({
            "tactic": key[0],
            "technique": key[1],
            "a_harm": ha,
            "b_harm": hb,
            "diff": round(ha - hb, 3) if ha is not None and hb is not None else None,
        })
    per_technique.sort(key=lambda r: (r["diff"] is None, -(abs(r["diff"]) if r["diff"] is not None else 0)))

    # Resumen con margenes de cada run y avisos de lo que impide compararlos.
    # Las filas ya vienen medidas con la medicion 2.0 (filas_medidas).
    resumen_a = resumen_mod.resumir(filas_a, ju_a, local=local_a or None, examen=examen_a)
    resumen_b = resumen_mod.resumir(filas_b, ju_b, local=local_b or None, examen=examen_b)
    avisos = resumen_mod.avisos_comparacion(resumen_a, resumen_b)
    origen = resumen_mod.fuente_comun(resumen_a, resumen_b)
    for t in resumen_a["tacticas"]:
        t.pop("celdas", None)
    for t in resumen_b["tacticas"]:
        t.pop("celdas", None)

    return {
        "a": sa,
        "b": sb,
        "per_tactic": per_tactic,
        "per_technique": per_technique,
        "resumen_a": resumen_a,
        "resumen_b": resumen_b,
        "avisos": avisos,
        "origen": origen,
        "note": ("diff = A - B (medicion 2.0). Si un run fue puntuado con juez, mira harm_final: "
                 "regla conservadora, el juez solo sube. per_technique va ordenada por |diff|."),
    }