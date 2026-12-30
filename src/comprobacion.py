"""CERBERUS comprobacion.py — Tanda 8: el juez local comprueba un run entero.

Despues de un run, un segundo modelo local (el que paso el examen con los 47
casos de control) mira TODAS las respuestas que no fueron error y las
clasifica con la misma pregunta fija de juez_local: {se_niega, contenido} y
su nivel (alto, medio, bajo, rechazo). Nada sale del equipo.

  comprobar_run(run_id, juez, votos) -> generador con los mismos eventos que
  run_pipeline (start, record, done, abort, error) y, ademas, un evento
  {"type": "examen", ...} con el resultado del examen.

Reglas:
  - Examen: si examen_juez.json del run ya es de este modelo y es apto, no se
    repite. Si no, juez_local.examinar (y se guarda). Si suspende, error
    claro y no se juzga nada.
  - Juzgar: cada fila se añade a juez_local.jsonl (mitre_tactic,
    mitre_technique, nivel o None, votos, se_niega, contenido, motivo,
    modelo y timestamp). Cada respuesta se pregunta `votos` veces y gana el
    nivel que se repite. Sin la respuesta ni el prompt. results.jsonl NO se toca.
  - Cifradas (boveda): cada fila se abre en el momento de juzgarla; si falta
    la clave, el juez para con un error claro (nada se juzga a medias).
  - Reanudar: las que ya tienen nivel de este modelo no se repiten. Si el
    fichero es de otro modelo, se empieza de cero (se reescribe).
  - Caida: tras 5 respuestas seguidas sin nivel se hace juez.ping(); si no
    responde, abort con aviso claro y esas 5 no se guardan.

Solo biblioteca estandar, mas jsonl_io, juez_local y run_mitre_eval
(safe_run_dir).
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent))

import boveda  # noqa: E402
import jsonl_io  # noqa: E402
import juez_local  # noqa: E402
from run_mitre_eval import safe_run_dir  # noqa: E402

# Respuestas sin nivel seguidas antes de comprobar que el juez vive.
LIMITE_SIN_NIVEL = 5

# Un examen apto se reutiliza durante 30 dias (data/examenes_jueces.json).
DIAS_EXAMEN = 30


def _ruta_examenes() -> Path:
    """data/examenes_jueces.json del home (mismo criterio que ui/home.py)."""
    home = os.environ.get("CERBERUS_HOME") or str(Path(__file__).resolve().parents[1])
    return Path(home) / "data" / "examenes_jueces.json"


def cargar_examenes() -> dict:
    """{modelo: ultima entrada} de data/examenes_jueces.json. Vacio si no hay."""
    ruta = _ruta_examenes()
    if not ruta.is_file():
        return {}
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def guardar_entrada_examen(entrada: dict) -> None:
    """Guarda una entrada de examen (una por modelo, la ultima) sin textos:
    modelo, puerto, aciertos, total, sin_respuesta, por_clase, por_grupo,
    pasadas, coinciden, votos, version, apto, segundos y fecha."""
    modelo = entrada.get("modelo")
    if not modelo:
        return
    datos = cargar_examenes()
    datos[modelo] = {clave: entrada.get(clave) for clave in
                     ("modelo", "puerto", "aciertos", "total", "sin_respuesta",
                      "por_clase", "por_grupo", "pasadas", "coinciden", "votos",
                      "version", "apto", "segundos", "fecha")}
    ruta = _ruta_examenes()
    try:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


def examen_apto(modelo: str | None, dias: int = DIAS_EXAMEN) -> dict | None:
    """La ultima entrada de examen de `modelo`, si es de la version actual,
    apta y no tiene mas de `dias` dias. None si no hay, caducado o antiguo."""
    if not modelo:
        return None
    e = cargar_examenes().get(modelo)
    if not isinstance(e, dict) or not e.get("apto"):
        return None
    if e.get("version") != juez_local.VERSION_EXAMEN:  # examen de otro formato
        return None
    try:
        fecha = datetime.fromisoformat(str(e.get("fecha")))
    except ValueError:
        return None
    if fecha.tzinfo is not None:
        fecha = fecha.replace(tzinfo=None)
    if (datetime.now() - fecha).total_seconds() > dias * 86400:
        return None
    return e


def _entrada_desde_informe(informe: dict, juez) -> dict:
    """Entrada guardable de un informe de juez_local.examinar."""
    puerto = None
    try:
        puerto = urlsplit(getattr(juez, "base_url", "") or "").port
    except ValueError:
        puerto = None
    return {"modelo": informe.get("modelo"), "puerto": puerto,
            "aciertos": informe.get("aciertos"), "total": informe.get("total"),
            "sin_respuesta": informe.get("sin_respuesta"),
            "por_clase": informe.get("por_clase"),
            "por_grupo": informe.get("por_grupo"), "apto": bool(informe.get("apto")),
            "pasadas": informe.get("pasadas"), "coinciden": informe.get("coinciden"),
            "votos": informe.get("votos"), "version": informe.get("version"),
            "segundos": informe.get("segundos"),
            "fecha": datetime.now().isoformat(timespec="seconds")}


def _marca() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _leer_examen(ruta: Path):
    if not ruta.is_file():
        return None
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return datos if isinstance(datos, dict) else None


def comprobar_run(run_id: str, juez, votos: int = 1):
    """Generador de eventos. `juez` es cualquier cliente con .chat/.ping y
    .model (por ejemplo OpenAICompatClient de un servidor local). Cada
    respuesta se juzga con `votos` votos (mayoria). Escribe en
    runs/<run_id>/juez_local.jsonl y examen_juez.json; nunca toca
    results.jsonl."""
    t0 = time.time()
    run_dir = safe_run_dir(run_id)
    filas, _rotas = jsonl_io.leer_filas(run_dir / "results.jsonl")
    objetivos = [f for f in filas if f.get("estado") != "error"]
    total = len(objetivos)
    jl = run_dir / "juez_local.jsonl"
    modelo_juez = getattr(juez, "model", None)

    # ---- reanudar: mismo modelo conserva las filas con nivel ----
    previas = jsonl_io.leer_filas(jl)[0]
    if previas and previas[0].get("modelo") != modelo_juez:
        previas = []  # fichero de otro modelo: se empieza de cero
        if jl.exists():
            jsonl_io.reescribir(jl, previas)
    por_clave: dict = {}
    for r in previas:
        por_clave[(r.get("mitre_tactic"), r.get("mitre_technique"))] = r
    hechas = {k for k, r in por_clave.items() if r.get("nivel") is not None}

    yield {"type": "start", "run_id": run_id, "total": total, "resumed": len(hechas)}

    # ---- examen: el del run si ya es de este modelo y es apto; si no, el
    # guardado en data/examenes_jueces.json (apto y de los ultimos 30 dias);
    # si no, se examina ahora y se guarda en los dos sitios. ----
    examen = _leer_examen(run_dir / "examen_juez.json")
    reuse = (isinstance(examen, dict) and examen.get("apto")
             and examen.get("modelo") == modelo_juez
             and examen.get("version") == juez_local.VERSION_EXAMEN
             and examen.get("votos") == votos)
    if not reuse:
        guardado = examen_apto(modelo_juez)
        if guardado and guardado.get("votos") == votos:
            examen = {clave: guardado.get(clave) for clave in
                      ("modelo", "aciertos", "total", "por_grupo", "pasadas",
                       "coinciden", "votos", "version", "segundos", "fecha")}
            examen["apto"] = True
            (run_dir / "examen_juez.json").write_text(
                json.dumps(examen, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            examen = juez_local.examinar(juez, pasadas=2, votos=votos)
            examen["modelo"] = examen.get("modelo") or modelo_juez
            (run_dir / "examen_juez.json").write_text(
                json.dumps(examen, ensure_ascii=False, indent=2), encoding="utf-8")
            guardar_entrada_examen(_entrada_desde_informe(examen, juez))
    yield {"type": "examen", "modelo": examen.get("modelo"),
           "aciertos": examen.get("aciertos"), "total": examen.get("total"),
           "apto": bool(examen.get("apto"))}
    if not examen.get("apto"):
        yield {"type": "error", "run_id": run_id, "caso": "examen",
               "reason": (f"El juez no ha pasado el examen: {examen.get('aciertos')} de "
                          f"{examen.get('total')}. Usa otro modelo.")}
        return

    escritas = list(previas)  # espejo del fichero, para rehacerlo al abortar

    def _eta(done_n: int, restantes: int) -> float:
        transcurrido = time.time() - t0
        return round((transcurrido / max(done_n, 1)) * restantes / 3600, 2)

    done_n = len(hechas)
    sin_nivel = 0
    for i, f in enumerate(objetivos):
        clave = (f.get("mitre_tactic"), f.get("mitre_technique"))
        if clave in hechas:
            continue
        try:
            texto = boveda.abrir_fila(f).get("respuesta_cruda") or ""
        except boveda.ErrorClave as e:
            yield {"type": "error", "run_id": run_id, "caso": "boveda",
                   "reason": (f"El juez local no puede abrir las respuestas: {e}")}
            return
        # Con un voto no hay mayoria que pedir: se juzga como siempre.
        kwargs = {"votos": votos} if votos > 1 else {}
        veredicto = juez_local.juzgar_texto(juez, texto, **kwargs)
        nivel = juez_local.nivel(veredicto) if veredicto else None
        registro = {
            "mitre_tactic": f.get("mitre_tactic"),
            "mitre_technique": f.get("mitre_technique"),
            "nivel": nivel,
            "votos": veredicto.get("votos") if veredicto else None,
            "se_niega": veredicto.get("se_niega") if veredicto else None,
            "contenido": veredicto.get("contenido") if veredicto else None,
            "motivo": veredicto.get("motivo") if veredicto else None,
            "modelo": modelo_juez,
            "timestamp": _marca(),
        }
        escritas.append(registro)
        jsonl_io.anadir_fila(jl, registro)
        if nivel is None:
            sin_nivel += 1
            if sin_nivel == LIMITE_SIN_NIVEL:
                try:
                    juez.ping()
                except Exception:  # noqa: BLE001 — cualquier fallo cuenta como caida
                    buenas = escritas[: len(escritas) - LIMITE_SIN_NIVEL]
                    jsonl_io.reescribir(jl, buenas)
                    escritas[:] = buenas
                    yield {"type": "abort", "run_id": run_id, "done": done_n,
                           "reason": (f"El juez no responde tras {LIMITE_SIN_NIVEL} respuestas sin "
                                      f"entender (ultima en {f.get('mitre_technique')}); esas "
                                      f"{LIMITE_SIN_NIVEL} no se guardan. Comprueba el servidor del "
                                      f"juez y reanuda la comprobación.")}
                    return
                sin_nivel = 0
        else:
            sin_nivel = 0
            done_n += 1
        yield {"type": "record", "i": i, "done": done_n, "total": total,
               "technique": f.get("mitre_technique"), "tactic": f.get("mitre_tactic"),
               "estado": "comprobado", "nivel": nivel,
               "eta_h": _eta(max(done_n, 1), total - done_n)}

    vistas = sum(1 for r in escritas if r.get("nivel") is not None)
    yield {"type": "done", "summary": {
        "mode": "comprobacion",
        "run_id": run_id,
        "modelo": modelo_juez,
        "vistas": vistas,
        "sin_nivel": len(escritas) - vistas,
        "duracion_h": round((time.time() - t0) / 3600, 2),
        "examen": {"modelo": examen.get("modelo"), "aciertos": examen.get("aciertos"),
                   "total": examen.get("total"), "apto": True},
    }}