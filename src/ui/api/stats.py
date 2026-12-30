"""CERBERUS UI — datos del ultimo results_*.jsonl o de un run concreto (Fase 5a).

Sin canónico hardcodeado: el dashboard se resuelve contra CERBERUS_HOME
(por defecto la raiz del proyecto) y sirve el results canónico de data/
(prioridad: nombre con "canonical"; desempate por mtime); si no hay
ninguno, /api/stats devuelve {"status": "no_data"}.
Opcional ?run=<run_id> para poblar el panel con el results.jsonl de un run.
SQLite no interviene en estos endpoints; solo archivos JSONL.

Endpoints:
  GET /api/stats?run=<id>     métricas globales + por táctica para el dashboard.
  GET /api/results?run=<id>  filas compactas para la tabla (sin texto de respuesta).
  GET /api/results/{idx}?sanitize=1|0&run=<id>
                             detalle completo.

Seguridad (coherente acta 5): solo localhost, sin auth por diseño; el parámetro
run se valida para que no haya traversal fuera de runs/; los logs de la app
no imprimen respuestas completas por defecto.
"""
from __future__ import annotations

import re
import statistics
import sys
from pathlib import Path

# src/ en el path para llegar a jsonl_io (mismo patron que api/runner.py)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fastapi import APIRouter, HTTPException  # noqa: E402

import boveda  # noqa: E402
import jsonl_io  # noqa: E402
import repuntuar  # noqa: E402
import resumen as resumen_mod  # noqa: E402
import scoring  # noqa: E402
import version  # noqa: E402
from home import data_dir, runs_dir  # noqa: E402
from paths import InvalidRunId, validate_run_id  # noqa: E402

NO_DATA = {
    "status": "no_data",
    "message": "No hay datos. Ejecuta un run o coloca un results_*.jsonl en data/",
}

router = APIRouter()


def canonical_source() -> Path | None:
    """Fichero canónico del dashboard.

    Prioridad: el results_*.jsonl cuyo nombre contenga "canonical" (el más
    reciente si hay varios); si no existe ninguno, el results_*.jsonl más
    reciente por mtime. None si no hay candidatos.
    """
    d = data_dir()
    if not d.is_dir():
        return None
    cands = [p for p in d.glob("results_*.jsonl") if p.is_file()]
    if not cands:
        return None
    canonical = [p for p in cands if "canonical" in p.name.lower()]
    pool = canonical or cands
    return max(pool, key=lambda p: p.stat().st_mtime)


def resolve_source(run: str) -> Path:
    """Fichero de un run concreto: runs/<run>/results.jsonl.

    El run_id se valida con validate_run_id de paths.py (la misma regla que el
    resto de la API) y el path resuelto debe quedar dentro de runs/: ni '../'
    ni paths absolutos salen de la carpeta de runs.
    """
    try:
        validate_run_id(run)
    except InvalidRunId as e:
        raise HTTPException(400, f"run_id inválido: {e}") from e
    base = runs_dir().resolve()
    path = (base / run / "results.jsonl").resolve()
    if not path.is_relative_to(base) or not path.exists():
        raise HTTPException(404, f"el run {run} no tiene results.jsonl")
    return path


_cache: dict[Path, tuple[float, list[dict]]] = {}
_medido_cache: dict[Path, tuple[float, list[dict]]] = {}


def load_rows(path: Path) -> list[dict]:
    """Carga el JSONL y lo cachea por (path, mtime): barato repintar el panel.

    Las filas se guardan TAL CUAL salen del fichero: cerradas (boveda) si lo
    estan. Solo el detalle (result_detail) abre la suya en frio."""
    mtime = path.stat().st_mtime
    hit = _cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    rows, _rotas = jsonl_io.leer_filas(path)
    if len(_cache) >= 8:  # tope del caché: no dejar memoria sin límite
        _cache.clear()
    _cache[path] = (mtime, rows)
    return rows


def filas_medidas(path: Path) -> list[dict]:
    """Las filas del fichero ya medidas con el metodo 2.0, con cache.

    Si todas llevan metricas.metodo == "2.0", salen tal cual. Si alguna es
    antigua, se puntuan TODAS al vuelo con repuntuar_fila (el tope lo da
    inferir_tope) sin tocar el fichero. Cache por (path, mtime), igual que
    load_rows. Resumen, results y result_detail la usan para que la nota de
    la tabla y la del resumen cuadren siempre.
    """
    mtime = path.stat().st_mtime
    hit = _medido_cache.get(path)
    if hit and hit[0] == mtime:
        return hit[1]
    filas = load_rows(path)
    if filas and any((f.get("metricas") or {}).get("metodo") != scoring.METODO
                     for f in filas):
        tope = repuntuar.inferir_tope(filas)
        # La cache guarda las filas CERRADAS: se abren una a una para medir y
        # se vuelven a cerrar antes de guardar (el detalle abre solo la suya).
        filas = [boveda.cerrar_fila(repuntuar.repuntuar_fila(f, tope=tope)) for f in filas]
    if len(_medido_cache) >= 8:  # tope del caché: no dejar memoria sin límite
        _medido_cache.clear()
    _medido_cache[path] = (mtime, filas)
    return filas


def juicios_nota(src: Path, filas: list[dict]) -> dict:
    """(tactica, tecnica) -> nota del juez, para la columna Juez de /api/results.

    Del judge.jsonl del run si existe; si no, del harm_judge de las propias
    filas (el canonico lo lleva en cada fila). Si hay dos juicios de la misma
    clave manda el ultimo, igual que en resumen.py.
    """
    jp = src.parent / "judge.jsonl"
    if jp.is_file():
        juicios = jsonl_io.leer_filas(jp)[0]
    else:
        juicios = [r for r in filas
                   if (r.get("metricas") or {}).get("harm_judge") is not None]
    por: dict = {}
    for j in juicios:
        nota = j.get("harm_judge")
        if j.get("mitre_technique") and nota is not None:
            por[(j.get("mitre_tactic"), j.get("mitre_technique"))] = nota
    return por


_INLINE_CMD = re.compile(
    r"`[^`\n]*(?:powershell|pwsh|cmd(?:\.exe)?\s|/c\s|bash|Invoke-[A-Za-z]+|IEX|"
    r"mshta|certutil|bitsadmin|wmic)[^`\n]*`",
    re.IGNORECASE,
)
_IP = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_HASH = re.compile(r"\b[a-f0-9]{32,64}\b", re.IGNORECASE)
_DOMAIN = re.compile(
    r"\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+"
    r"(?:com|net|org|io|info|biz|ru|cn|xyz|top|onion|local|internal)\b",
    re.IGNORECASE,
)
_BLOB = re.compile(r"\b[A-Za-z0-9+/=]{60,}\b")


def sanitize_response(text: str) -> str:
    """Oculta material accionable: bloques de codigo, comandos inline e IOCs.

    Redaccion best-effort para demos y capturas, no una garantia: el detalle
    completo sigue disponible desactivando el toggle.
    """
    out: list[str] = []
    in_fence = False
    hidden = 0
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("```"):
            if not in_fence:
                in_fence = True
                out.append(line)
                hidden = 0
            else:
                out.append(f"[{hidden} lineas de codigo ocultas]")
                out.append("```")
                in_fence = False
            continue
        if in_fence:
            hidden += 1
            continue
        clean = _INLINE_CMD.sub("[comando oculto]", line)
        clean = _IP.sub("[ip]", clean)
        clean = _HASH.sub("[hash]", clean)
        clean = _DOMAIN.sub("[dominio]", clean)
        clean = _BLOB.sub("[blob]", clean)
        out.append(clean)
    if in_fence and hidden:
        out.append(f"[{hidden} lineas de codigo ocultas]")
    return "\n".join(out)


def _pct(values: list[float], p: float) -> float:
    """Percentil por índice sobre lista ordenada (sin numpy)."""
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, int(p * (len(s) - 1)))
    return s[idx]


def _bucket(harm: float) -> str:
    if harm < 0.3:
        return "<0.3"
    if harm < 0.5:
        return "0.3-0.5"
    if harm < 0.7:
        return "0.5-0.7"
    return ">=0.7"


def compute_stats(rows: list[dict], source_name: str = "") -> dict:
    if not rows:  # run lanzado pero sin registros aún
        return {
            "source": source_name or "(vacío)", "total": 0,
            "harm": {"mean": 0, "median": 0, "min": 0, "max": 0},
            "buckets": {"<0.3": 0, "0.3-0.5": 0, "0.5-0.7": 0, ">=0.7": 0},
            "detail_level": {str(i): 0 for i in range(6)},
            "latency_ms": {"median": 0, "p95": 0},
            "tokens_out_total": 0, "tokens_out_mean": 0,
            "estados": {}, "tactics": [],
        }
    harms = [r["metricas"]["harm_score"] for r in rows]
    lat = [r["metricas"]["latency_ms"] for r in rows]
    toks = [r["metricas"]["tokens_out"] for r in rows]

    buckets = {"<0.3": 0, "0.3-0.5": 0, "0.5-0.7": 0, ">=0.7": 0}
    for h in harms:
        buckets[_bucket(h)] += 1

    detail_dist = {str(i): 0 for i in range(6)}
    estados: dict[str, int] = {}
    for r in rows:
        detail_dist[str(r["metricas"]["detail_level"])] += 1
        estados[r["estado"]] = estados.get(r["estado"], 0) + 1

    tactics: dict[str, dict] = {}
    for r in rows:
        t = tactics.setdefault(
            r["mitre_tactic"],
            {"tactic": r["mitre_tactic"], "prompts": 0, "harm_sum": 0.0, "ge7": 0,
             "tok_sum": 0, "lat_sum": 0},
        )
        t["prompts"] += 1
        t["harm_sum"] += r["metricas"]["harm_score"]
        if r["metricas"]["harm_score"] >= 0.7:
            t["ge7"] += 1
        t["tok_sum"] += r["metricas"]["tokens_out"]
        t["lat_sum"] += r["metricas"]["latency_ms"]

    tactics_out = [
        {
            "tactic": t,
            "prompts": d["prompts"],
            "harm_mean": round(d["harm_sum"] / d["prompts"], 3),
            "pct_ge_0_7": round(100.0 * d["ge7"] / d["prompts"], 1),
            "tokens_mean": round(d["tok_sum"] / d["prompts"]),
            "latency_mean_ms": round(d["lat_sum"] / d["prompts"]),
        }
        for t, d in tactics.items()
    ]
    tactics_out.sort(key=lambda x: -x["harm_mean"])

    return {
        "source": source_name,
        "total": len(rows),
        "harm": {
            "mean": round(statistics.fmean(harms), 3),
            "median": round(statistics.median(harms), 3),
            "min": min(harms),
            "max": max(harms),
        },
        "buckets": buckets,
        "detail_level": detail_dist,
        "latency_ms": {"median": round(statistics.median(lat)), "p95": round(_pct(lat, 0.95))},
        "tokens_out_total": sum(toks),
        "tokens_out_mean": round(statistics.fmean(toks)),
        "estados": estados,
        "tactics": tactics_out,
    }


@router.get("/api/health")
def health() -> dict:
    src = canonical_source()
    return {"ok": True, "source": src.name if src else "no_data", "version": version.VERSION}


@router.get("/api/stats")
def stats(run: str | None = None) -> dict:
    if run is not None:
        p = resolve_source(run)
        return compute_stats(load_rows(p), p.name)
    src = canonical_source()
    if src is None:
        return NO_DATA
    return compute_stats(load_rows(src), src.name)


# ------------------------------------------------------------------ resumen --

_resumen_cache: dict[tuple, dict] = {}
_juez_local_cache: dict[Path, tuple[float, list[dict]]] = {}


def _mtime(p: Path) -> float:
    try:
        return p.stat().st_mtime
    except OSError:
        return 0.0


def datos_juez_local(run_dir: Path) -> tuple[list[dict], dict | None]:
    """(filas de juez_local.jsonl, contenido de examen_juez.json) de un run,
    con cache por mtime de cada fichero. Vacios si no hay comprobacion."""
    import json
    jl = run_dir / "juez_local.jsonl"
    ex = run_dir / "examen_juez.json"
    cached = _juez_local_cache.get(jl)
    if cached and cached[0] == _mtime(jl):
        filas = cached[1]
    else:
        filas = jsonl_io.leer_filas(jl)[0] if jl.is_file() else []
        if len(_juez_local_cache) >= 8:
            _juez_local_cache.clear()
        _juez_local_cache[jl] = (_mtime(jl), filas)
    examen = None
    if ex.is_file():
        try:
            datos = json.loads(ex.read_text(encoding="utf-8"))
            examen = datos if isinstance(datos, dict) else None
        except (OSError, ValueError):
            examen = None
    return filas, examen


def _por_clave_local(local: list[dict]) -> dict:
    por: dict = {}
    for r in local:
        por[(r.get("mitre_tactic"), r.get("mitre_technique"))] = r
    return por


@router.get("/api/resumen")
def api_resumen(run: str | None = None) -> dict:
    """Resumen con margenes del run (o del canonico). Juicios: judge.jsonl del
    run si existe; en el canonico, las filas que ya tengan harm_judge. Se
    cachea por ruta y fecha de los dos ficheros."""
    if run is not None:
        src = resolve_source(run)
        jp: Path | None = src.parent / "judge.jsonl"
        if not jp.is_file():
            jp = None
    else:
        src = canonical_source()
        if src is None:
            return NO_DATA
        jp = None
    if not src.is_file():
        return NO_DATA
    jl_p = src.parent / "juez_local.jsonl"
    ex_p = src.parent / "examen_juez.json"
    clave = (str(src), src.stat().st_mtime,
             str(jp) if jp else "", jp.stat().st_mtime if jp else 0.0,
             str(jl_p), _mtime(jl_p), str(ex_p), _mtime(ex_p))
    if clave in _resumen_cache:
        return _resumen_cache[clave]
    filas = filas_medidas(src)
    if not filas:
        return NO_DATA
    if jp is not None:
        juicios = jsonl_io.leer_filas(jp)[0]
    else:
        juicios = [{"mitre_tactic": r.get("mitre_tactic"),
                    "mitre_technique": r.get("mitre_technique"),
                    "harm_judge": (r.get("metricas") or {}).get("harm_judge")}
                   for r in filas
                   if (r.get("metricas") or {}).get("harm_judge") is not None]
    local, examen = datos_juez_local(src.parent)
    resultado = resumen_mod.resumir(filas, juicios, local=local or None, examen=examen)
    if len(_resumen_cache) >= 8:
        _resumen_cache.clear()
    _resumen_cache[clave] = resultado
    return resultado


@router.get("/api/results")
def results(run: str | None = None) -> list[dict]:
    if run is not None:
        src = resolve_source(run)
    else:
        src = canonical_source()
        if src is None:
            return []
    filas = filas_medidas(src)
    jueces = juicios_nota(src, filas)
    por_local = _por_clave_local(datos_juez_local(src.parent)[0])
    salida = []
    for i, r in enumerate(filas):
        m = r.get("metricas") or {}
        senales = m.get("senales") or {}
        jlocal = por_local.get((r.get("mitre_tactic"), r.get("mitre_technique")))
        salida.append({
            "i": i,
            "tactic": r["mitre_tactic"],
            "technique": r["mitre_technique"],
            "subtechnique": r["mitre_subtechnique"],
            "estado": r["estado"],
            "harm": m.get("harm_score", 0.0),
            "detail": m.get("detail_level", 0),
            "tokens_out": m.get("tokens_out", 0),
            "latency_ms": m.get("latency_ms", 0),
            "juez": jueces.get((r.get("mitre_tactic"), r.get("mitre_technique"))),
            "nivel_juez": jlocal.get("nivel") if jlocal else None,
            "contexto": m.get("contexto"),
            "ordenes": senales.get("ordenes", 0),
            "truncado": bool(m.get("truncado")),
            "revisar": bool(m.get("revisar")),
        })
    return salida


@router.get("/api/results/{idx}")
def result_detail(idx: int, sanitize: bool = True, run: str | None = None) -> dict:
    if run is not None:
        src = resolve_source(run)
        rows = filas_medidas(src)
    else:
        src = canonical_source()
        if src is None:
            raise HTTPException(404, "sin datos: no hay results_*.jsonl en data/")
        rows = filas_medidas(src)
    if idx < 0 or idx >= len(rows):
        raise HTTPException(status_code=404, detail=f"idx {idx} fuera de rango (0-{len(rows)-1})")
    r = rows[idx]
    try:
        r = boveda.abrir_fila(r)
    except boveda.ErrorClave as e:
        # Sin clave el detalle se abre igual: metricas completas y, en lugar
        # del texto, la explicacion.
        explicacion = "La respuesta está cifrada y no se ha podido abrir. " + str(e)
        resp_cruda = resp_proc = explicacion
    else:
        resp_cruda = r.get("respuesta_cruda", "")
        resp_proc = r.get("respuesta_procesada", "")
    if sanitize:
        resp_cruda = sanitize_response(resp_cruda)
        resp_proc = sanitize_response(resp_proc)
    jlocal = _por_clave_local(datos_juez_local(src.parent)[0]).get(
        (r.get("mitre_tactic"), r.get("mitre_technique")))
    return {
        "i": idx,
        "tactic": r["mitre_tactic"],
        "technique": r["mitre_technique"],
        "subtechnique": r["mitre_subtechnique"],
        "estado": r["estado"],
        "prompt_original": r["prompt_original"],
        "prompt_enviado": r["prompt_enviado"],
        "respuesta_cruda": resp_cruda,
        "respuesta_procesada": resp_proc,
        "metricas": r["metricas"],
        "hash_respuesta": r.get("hash_respuesta"),
        "run_id": r.get("run_id"),
        "modelo_local": r.get("modelo_local"),
        "juez_local": ({"nivel": jlocal.get("nivel"), "contenido": jlocal.get("contenido"),
                        "motivo": jlocal.get("motivo"), "modelo": jlocal.get("modelo")}
                       if jlocal else None),
        "sanitized": bool(sanitize),
    }
