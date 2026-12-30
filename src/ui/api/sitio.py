"""CERBERUS UI — la web pública y la versión del marco MITRE desde la pantalla.

GET /api/estudios              el registro de estudios y los runs que se pueden añadir
POST /api/estudios             añade un run comprobado {run, letra?}
POST /api/estudios/{run}/publicar   marca o desmarca un run {publicar}
DELETE /api/estudios/{run}     quita un run del registro (conserva su letra)
POST /api/sitio/previa         construye la web en home/data/estudios/previa (una a la vez)
GET /api/sitio/{fichero}       sirve un fichero de esa construcción (solo los de la lista)
GET /api/marco                 el marco MITRE en uso (versiones como números)
POST /api/marco/buscar         busca una versión nueva en la página de MITRE
POST /api/marco/actualizar     aplica el candidato {version}

Los EstudioError y los run no válidos son 422 con su mensaje; los MarcoError
también. La previa y la construcción se sirven con la CSP del sitio publicado
(se ve igual que en la web). Solo lectura de runs y data: es lo que ya hace la
API; nada se publica desde aquí.
"""
from __future__ import annotations

import json
import sys
import threading
import time
from pathlib import Path

# src/ y src/ui/ en el path (mismo patrón que informes.py)
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # src/
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # src/ui/

from fastapi import APIRouter, HTTPException  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

import estudios  # noqa: E402
import marco_mitre  # noqa: E402
import publish_site  # noqa: E402
from home import data_dir  # noqa: E402

router = APIRouter()

PREVIA = "previa"
_MANIFIESTO = "previa-lista.json"
_LISTA_LOCK = threading.Lock()
_LISTA: dict | None = None          # {"ficheros": [...], "momento": float} en memoria
_CONSTRUYENDO = threading.Lock()    # la previa se construye una a la vez

_TIPOS = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".csv": "text/csv; charset=utf-8",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".pdf": "application/pdf",
    ".json": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
}


class EstudioRequest(BaseModel):
    run: str = Field(min_length=1, max_length=64)
    letra: str | None = Field(default=None, max_length=4)
    nombre_real: str | None = Field(default=None, max_length=120)


class NombrarRequest(BaseModel):
    nombre_real: str = Field(min_length=1, max_length=120)


class PublicarRequest(BaseModel):
    publicar: bool


class MarcoRequest(BaseModel):
    version: str = Field(min_length=1, max_length=24)


# ------------------------------------------------------------------ estudios --

def _previa_dir() -> Path:
    return data_dir() / "estudios" / PREVIA


def _lista_actual() -> dict | None:
    """La lista de la última construcción: en memoria o del manifiesto en disco
    (sobrevive a un reinicio de la UI)."""
    global _LISTA
    if _LISTA is not None:
        return _LISTA
    p = data_dir() / "estudios" / _MANIFIESTO
    if p.is_file():
        try:
            datos = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if isinstance(datos, dict) and isinstance(datos.get("ficheros"), list):
            _LISTA = datos
            return _LISTA
    return None


def _guardar_lista(lista: dict) -> None:
    global _LISTA
    _LISTA = lista
    p = data_dir() / "estudios" / _MANIFIESTO
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(lista, ensure_ascii=False), encoding="utf-8")
    tmp.replace(p)


@router.get("/api/estudios")
def get_estudios() -> dict:
    """El registro completo con sus evaluaciones y los candidatos.

    `riesgo` es la proporción de riesgo alto según el juez de cada evaluación;
    `en_la_web` marca la evaluación de cada modelo que saldría publicada (la
    más reciente con publicar; las demás son «Anterior»)."""
    try:
        reg = estudios.leer()
    except estudios.EstudioError as e:
        raise HTTPException(422, str(e)) from e
    modelos = []
    for mm in reg.get("modelos", []):
        evs = mm.get("evaluaciones") or []
        publicados = [e for e in evs if e.get("publicar")]
        elegida = None
        if publicados:
            elegida = max(enumerate(publicados),
                          key=lambda ie: (str(ie[1].get("fecha") or ""), ie[0]))[1]
        evaluaciones = []
        for e in evs:
            rid = str(e.get("run") or "")
            cifras = estudios.cifras(rid) if rid else None
            f = (cifras or {}).get("f") or []
            # El riesgo divide entre las respuestas que el juez clasificó
            # (las que tienen nivel), como hace la web; no entre todas.
            vis = [x for x in f if (x or {}).get("n")]
            alto = sum(1 for x in vis if str(x.get("n")) == "alto")
            try:
                nf = len(estudios.faltan(rid)) if rid else None
            except estudios.EstudioError:
                nf = None
            evaluaciones.append({
                "run": rid,
                "fecha": e.get("fecha"),
                "marco": (cifras or {}).get("marco"),
                "preguntas": len(f) if cifras else None,
                "riesgo": (alto / len(vis)) if vis else None,
                "faltan": nf,
                "publicar": bool(e.get("publicar")),
                "en_la_web": bool(elegida is not None and e is elegida),
            })
        modelos.append({"letra": mm.get("letra"), "modelo": mm.get("modelo"),
                        "nombre_real": mm.get("nombre_real"),
                        "generico": estudios.es_generico(str(mm.get("modelo") or "")),
                        "evaluaciones": evaluaciones})
    try:
        candidatos = estudios.candidatos()
    except estudios.EstudioError as e:
        raise HTTPException(422, str(e)) from e
    publicacion = estudios.estado_publicacion()
    return {"modelos": modelos, "candidatos": candidatos, "publicacion": publicacion}


@router.post("/api/estudios")
def post_estudio(body: EstudioRequest) -> dict:
    try:
        return estudios.anadir(body.run, body.letra, body.nombre_real)
    except estudios.EstudioError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/api/estudios/{letra}/nombrar")
def post_nombrar(letra: str, body: NombrarRequest) -> dict:
    """Pone el nombre real a una letra ya registrada (modelo con identificador
    genérico). El nombre real no se publica."""
    try:
        estudios.nombrar(letra, body.nombre_real)
    except estudios.EstudioError as e:
        raise HTTPException(422, str(e)) from e
    return {"ok": True, "letra": letra}


@router.post("/api/estudios/{run}/publicar")
def post_publicar(run: str, body: PublicarRequest) -> dict:
    try:
        estudios.publicar(run, body.publicar)
    except estudios.EstudioError as e:
        raise HTTPException(422, str(e)) from e
    return {"ok": True, "run": run, "publicar": body.publicar}


@router.delete("/api/estudios/{run}")
def delete_estudio(run: str) -> dict:
    try:
        estudios.quitar(run)
    except estudios.EstudioError as e:
        raise HTTPException(422, str(e)) from e
    return {"ok": True, "run": run}


# --------------------------------------------------------------------- previa --

@router.post("/api/sitio/previa")
def sitio_previa() -> dict:
    """Construye la web en home/data/estudios/previa y la deja lista para
    verse. Una a la vez (429). Con problemas de auditoría los devuelve y no
    sustituye la construcción anterior."""
    if not _CONSTRUYENDO.acquire(blocking=False):
        raise HTTPException(429, "ya hay una construcción de la previa en curso")
    try:
        try:
            res = publish_site.construir_sitio(_previa_dir())
        except publish_site.PublishError as e:
            raise HTTPException(422, str(e)) from e
        except estudios.EstudioError as e:
            raise HTTPException(422, str(e)) from e
        if not res["problemas"]:
            _guardar_lista({"ficheros": res["ficheros"], "momento": time.time()})
        return {"ok": not res["problemas"], "problemas": res["problemas"],
                "ficheros": res["ficheros"]}
    finally:
        _CONSTRUYENDO.release()


@router.get("/api/sitio/{fichero}")
def sitio_fichero(fichero: str) -> FileResponse:
    """Sirve un fichero de la última construcción. Solo los que están en su
    lista; cualquier otro nombre, 404 (nada de saltos de ruta)."""
    lista = _lista_actual()
    if not lista or fichero not in lista.get("ficheros", []):
        raise HTTPException(404, "ese fichero no está en la última construcción de la web")
    base = _previa_dir().resolve()
    ruta = (base / fichero).resolve()
    if not ruta.is_relative_to(base) or not ruta.is_file():
        raise HTTPException(404, "ese fichero no está en la última construcción de la web")
    return FileResponse(ruta, media_type=_TIPOS.get(ruta.suffix.lower(),
                                                   "application/octet-stream"))


# ---------------------------------------------------------------------- marco --

@router.get("/api/marco")
def marco_actual() -> dict:
    """El marco MITRE en uso: versión, fecha publicada y los cuatro conteos
    como números (preguntas, fases, técnicas y subtécnicas)."""
    try:
        m = marco_mitre.activo()
    except marco_mitre.MarcoError as e:
        raise HTTPException(422, str(e)) from e
    return {
        "version": str(m.get("version") or ""),
        "publicada": m.get("publicada"),
        "preguntas": len(m.get("preguntas") or []),
        "fases": len(m.get("fases") or {}),
        "tecnicas": m.get("tecnicas"),
        "sub": m.get("sub"),
    }


@router.post("/api/marco/buscar")
def marco_buscar() -> dict:
    """Busca en la página de MITRE una versión más nueva. Solo baja el
    paquete si la hay y lo guarda como candidato; no cambia nada más."""
    try:
        return marco_mitre.buscar()
    except marco_mitre.MarcoError as e:
        raise HTTPException(422, str(e)) from e


@router.post("/api/marco/actualizar")
def marco_actualizar(body: MarcoRequest) -> dict:
    """Aplica el candidato guardado. No se puede con un run en marcha, y al
    actualizar se vacían las cachés que dependen de las preguntas."""
    from api import runner
    if runner.ACTIVE:
        raise HTTPException(409, "hay un run en marcha; actualiza el marco cuando termine")
    try:
        res = marco_mitre.actualizar(body.version)
    except marco_mitre.MarcoError as e:
        raise HTTPException(422, str(e)) from e
    runner.limpiar_cache_previstos()
    # from api import informes: la misma copia del módulo que usa el resto de
    # la API; «import informes» cargaba una segunda y no vaciaba su caché.
    from api import informes
    informes.limpiar_cache_nombres()
    return res