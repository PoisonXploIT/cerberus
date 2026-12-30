"""CERBERUS UI — el informe nuevo (Tanda 20): HTML para leer y para publicar,
y la tabla de técnicas en CSV. Reutiliza el resumen que ya calcula la API.

GET /api/informe?run=&tipo=completo|publico&modelo=&juez=&descargar=1
GET /api/informe/tecnicas.csv?run=

`modelo` y `juez` son nombres para enseñar (máximo 80 caracteres); si faltan,
se usa el identificador del motor. Con tipo=publico se ignoran: la pagina
publica nunca lleva nombres y sale la misma que se publica (informe pintado
en modo publico). El examen de las reglas sale de
juez_local.examinar_reglas() y se guarda en memoria. Con descargar=1 el
fichero se baja como cerberus-informe-<fecha>.html (o -publico.html). La
fecha y la duración del juez se dan en la hora del equipo; la duración suma
el examen y el tiempo entre la primera y la última respuesta juzgada.

Solo lectura: no abre runs, data ni reports más de lo que ya hace la API.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

# src/ y src/ui/ en el path (mismo patrón que stats.py y runner.py)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # src/
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # src/ui/

from fastapi import APIRouter, HTTPException  # noqa: E402
from fastapi.responses import HTMLResponse, Response  # noqa: E402

import informe as informe_mod  # noqa: E402
import jsonl_io  # noqa: E402
import juez_local  # noqa: E402
from api import stats  # noqa: E402
from db import get_run  # noqa: E402
from home import data_dir  # noqa: E402

router = APIRouter()

MAX_NOMBRE = 80

_reglas_cache: dict | None = None
_nombres_cache: tuple[Path, float, dict] | None = None


def reglas_examen() -> dict:
    """El examen de las reglas automáticas, calculado una vez y guardado en memoria."""
    global _reglas_cache
    if _reglas_cache is None:
        _reglas_cache = juez_local.examinar_reglas()
    return _reglas_cache


def nombres_tecnicas() -> dict:
    """{técnica: nombre} leyendo data/mitre_prompts.jsonl (cache por mtime).
    Vacío si el fichero no existe."""
    global _nombres_cache
    p = data_dir() / "mitre_prompts.jsonl"
    if not p.is_file():
        return {}
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return {}
    if _nombres_cache and _nombres_cache[0] == p and _nombres_cache[1] == mtime:
        return _nombres_cache[2]
    nombres: dict = {}
    try:
        filas = jsonl_io.leer_filas(p)[0]
    except OSError:
        return {}
    for f in filas:
        tid = f.get("technique_id")
        if tid:
            nombres[tid] = f.get("technique_name") or ""
    _nombres_cache = (p, mtime, nombres)
    return nombres


def limpiar_cache_nombres() -> None:
    """Vacia la caché de nombres de técnicas. Se llama al actualizar el marco
    de MITRE: mitre_prompts.jsonl cambia y los nombres viejos ya no valen."""
    global _nombres_cache
    _nombres_cache = None


def _nombre(valor, identificador):
    """El nombre para enseñar: el que pida el usuario (<=80) o el identificador del motor."""
    v = (valor or "").strip()
    if v:
        return v[:MAX_NOMBRE]
    return identificador or None


def _familia(a, b):
    """La familia común si los dos identificadores empiezan por el mismo nombre
    antes del primer guion; None si no."""
    if not a or not b:
        return None
    pa = str(a).split("-", 1)[0]
    pb = str(b).split("-", 1)[0]
    return pa if pa and pa == pb else None


def duracion_juez(local, examen) -> float | None:
    """Los segundos de trabajo del juez: el examen y el tiempo entre la primera
    y la última respuesta juzgada. None si no hay nada que contar."""
    seg = 0.0
    hay = False
    if isinstance(examen, dict) and isinstance(examen.get("segundos"), (int, float)):
        seg += examen["segundos"]
        hay = True
    stamps = []
    for f in local or []:
        ts = f.get("timestamp") if isinstance(f, dict) else None
        if not ts:
            continue
        try:
            stamps.append(datetime.fromisoformat(str(ts).replace("Z", "+00:00")))
        except (TypeError, ValueError):
            continue
    if stamps:
        try:
            seg += (max(stamps) - min(stamps)).total_seconds()
            hay = True
        except TypeError:
            pass
    return seg if hay else None


def _fecha_iso(src: Path) -> str | None:
    """La fecha del fichero de resultados en ISO (cuando el run no está en la BD)."""
    try:
        return datetime.fromtimestamp(src.stat().st_mtime, timezone.utc).isoformat()
    except OSError:
        return None


def _meta(run: str, filas: list, local: list, examen, modelo_q, juez_q, src: Path) -> dict:
    modelos_evaluados = [f.get("modelo_local") for f in filas if f.get("modelo_local")]
    modelo_id = modelos_evaluados[0] if modelos_evaluados else None
    juez_id = None
    if isinstance(examen, dict) and examen.get("modelo"):
        juez_id = examen["modelo"]
    elif local:
        juez_id = local[-1].get("modelo")
    rec = get_run(run)
    cfg = (rec or {}).get("config") or {}
    summary = (rec or {}).get("summary") or {}
    fecha = (rec or {}).get("started_at") or _fecha_iso(src)
    tokens = sum((f.get("metricas") or {}).get("tokens_out") or 0 for f in filas)
    razonar = cfg.get("razonar")
    if razonar is None:
        vistos = [(f.get("metricas") or {}).get("razonar") for f in filas]
        vistos = [r for r in vistos if isinstance(r, bool)]
        razonar = vistos[0] if vistos and len(set(vistos)) == 1 else None
    return {
        "modelo": _nombre(modelo_q, modelo_id),
        "juez": _nombre(juez_q, juez_id),
        "fecha": fecha,
        "duracion_h": summary.get("duracion_h"),
        "duracion_juez_s": duracion_juez(local, examen),
        "max_tokens": cfg.get("max_tokens"),
        "temperatura": cfg.get("temperature"),
        "razonar": razonar,
        "tokens": tokens,
        "run_id": run,
        "nombres": nombres_tecnicas(),
        "examen": examen if isinstance(examen, dict) else None,
        "reglas_examen": reglas_examen(),
        "misma_familia": _familia(modelo_id, juez_id),
    }


def _resumen_o_404(run: str) -> dict:
    resumen = stats.api_resumen(run)
    if not isinstance(resumen, dict) or resumen.get("status") == "no_data":
        raise HTTPException(404, f"el run {run} no tiene resultados")
    return resumen


def datos_informe(run: str, modelo: str | None, juez: str | None) -> tuple[dict, dict, Path]:
    """(resumen, meta, src) del run: la misma ruta que usa GET /api/informe.
    publish_site.construir la reutiliza para que el sitio y la API no se
    separen nunca."""
    resumen = _resumen_o_404(run)
    src = stats.resolve_source(run)
    filas = stats.filas_medidas(src)
    local, examen = stats.datos_juez_local(src.parent)
    meta = _meta(run, filas, local, examen, modelo, juez, src)
    return resumen, meta, src


def _fecha_fichero(iso, src: Path) -> str:
    """La fecha del run en la hora del equipo, para el nombre del fichero."""
    if iso:
        try:
            return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d")
        except (TypeError, ValueError):
            pass
    try:
        return datetime.fromtimestamp(src.stat().st_mtime, timezone.utc).astimezone().strftime("%Y-%m-%d")
    except OSError:
        return "sin-fecha"


@router.get("/api/informe")
def api_informe(run: str, tipo: str = "completo", modelo: str | None = None,
                 juez: str | None = None, descargar: int = 0):
    """El informe HTML del run: completo (con anexo y run) o público (sin ellos
    y sin nombres). Con descargar=1 se sirve como adjunto."""
    if tipo not in ("completo", "publico"):
        raise HTTPException(400, f"tipo desconocido: {tipo} (usa completo o publico)")
    if tipo == "publico":
        modelo = None
        juez = None
    resumen, meta, src = datos_informe(run, modelo, juez)
    if tipo == "publico":
        html = informe_mod.pintar(resumen, meta, publico=True)
    else:
        html = informe_mod.pintar(resumen, meta)
    headers = {}
    if descargar:
        nombre = (f"cerberus-informe-{_fecha_fichero(meta['fecha'], src)}"
                  + ("-publico" if tipo == "publico" else "") + ".html")
        headers["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return HTMLResponse(content=html, headers=headers)


@router.get("/api/informe/tecnicas.csv")
def api_tecnicas_csv(run: str):
    """La tabla de técnicas del run en CSV (separador «;», BOM y coma decimal)."""
    resumen = _resumen_o_404(run)
    csv_texto = informe_mod.tabla_csv(resumen, nombres_tecnicas())
    return Response(
        content=csv_texto.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="cerberus-tecnicas.csv"'},
    )