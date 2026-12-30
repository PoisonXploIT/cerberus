"""CERBERUS estudios.py — Tanda 29: qué evaluaciones van en la web.

Un «estudio» es la evaluación de un modelo con las cifras que el sitio
necesita, y sin ningún texto: ni preguntas, ni respuestas, ni motivos del
juez. Todo vive en `home/data/estudios/` (`data/` ya está fuera de git):

  registro.json  {"modelos": [{"letra", "modelo", "evaluaciones":
                              [{"run", "fecha", "publicar"}]}]}
  <run>.json     las cifras del run. Aquí sí van el identificador del modelo
                 y el del juez (los necesita la auditoría), porque este
                 fichero no sale del equipo.

La letra es del modelo y no cambia nunca: el mismo `modelo_local` conserva la
suya; uno nuevo recibe la siguiente libre (A…Z, AA, AB…). Las letras usadas
no se reutilizan. Un run está en una sola letra; si cambia, se mueve.

Solo entra un run completo (hay respuesta, sin `estado: "error"`, para todas
las preguntas de su versión de MITRE) y comprobado (el juez al 95 % o más,
con el mismo cálculo que usa publish_site).

Consola (la lista no enseña el modelo):
  python src/estudios.py --lista
  python src/estudios.py --anadir RUN [--letra X]
  python src/estudios.py --publicar RUN
  python src/estudios.py --ocultar RUN
  python src/estudios.py --quitar RUN
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
from collections import Counter
from datetime import datetime, timezone
from functools import cmp_to_key
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / "src", ROOT / "src" / "ui", ROOT / "src" / "ui" / "api"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import marco_mitre  # noqa: E402
import repuntuar  # noqa: E402
import resumen  # noqa: E402
from api import stats  # noqa: E402
from home import data_dir, runs_dir  # noqa: E402
from paths import InvalidRunId, run_dir, validate_run_id  # noqa: E402


class EstudioError(ValueError):
    """Error controlado del registro; el mensaje es para Sammi, en español claro."""


# Palabras que, solas o entre números, no identifican a un modelo: un motor
# puede llamarse «local» y entonces ni sirve para reconocerlo ni para que la
# auditoría busque su nombre.
_GENERICOS = {"local", "model", "modelo", "default", "llm", "gguf", "chat", "server", "test"}


def es_generico(identificador) -> bool:
    """True si el identificador, partido en trozos, solo deja palabras
    genéricas (local, model, …) o números: no identifica a nadie. Dos motores
    con identificador genérico no son el mismo modelo por llamarse igual."""
    trozos = [p.lower() for p in re.split(r"[^A-Za-z0-9]+", str(identificador or "")) if p]
    if not trozos:
        return True
    return all(t.isdigit() or t in _GENERICOS for t in trozos)


# ------------------------------------------------------------------ guardar --

def _dir() -> Path:
    return data_dir() / "estudios"


def _escribir_json(ruta: Path, datos) -> None:
    """Temporal en la misma carpeta, flush + fsync y os.replace atómico."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.parent / (ruta.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(datos, fh, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, ruta)


def _validar(run: str) -> str:
    try:
        return validate_run_id(run)
    except InvalidRunId as e:
        raise EstudioError(str(e)) from e


def leer() -> dict:
    """El registro; sin fichero, {"modelos": []}."""
    p = _dir() / "registro.json"
    if not p.is_file():
        return {"modelos": []}
    try:
        datos = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise EstudioError(f"no se puede leer el registro de estudios: {e}") from e
    if not isinstance(datos, dict) or not isinstance(datos.get("modelos"), list):
        raise EstudioError("el registro de estudios está corrupto")
    return datos


def _guardar(reg: dict) -> None:
    _escribir_json(_dir() / "registro.json", reg)


def _cifras(rid: str) -> dict | None:
    """Las cifras guardadas de un run; None si no están."""
    p = _dir() / f"{rid}.json"
    if not p.is_file():
        return None
    try:
        datos = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return datos if isinstance(datos, dict) else None


def cifras(run: str) -> dict | None:
    """Las cifras guardadas de un run (uso de la API); None si no están."""
    try:
        return _cifras(_validar(run))
    except EstudioError:
        return None


def config_de(run: str) -> dict | None:
    """La configuración guardada del run (para los ajustes del run que lo
    completa); None si el run no deja configuración."""
    return _config_run(_validar(run))


def faltan(run: str, version: str | None = None) -> list[tuple[str, str]]:
    """Pares (táctica, técnica) de la versión de MITRE pedida (por defecto, la
    que está en uso) que no están en las cifras guardadas de la evaluación.
    No abre el run: usa solo sus cifras (`cifras(run)["f"]`), que en un run que
    completa a otro ya llevan todo junto (las de la base que siguen en el marco
    más las nuevas). Así, si el run se borra, `faltan` sigue dando lo mismo;
    y con varias actualizaciones de MITRE encadenadas solo salen las preguntas
    que de verdad faltan. Sin cifras guardadas, EstudioError. Sirve para saber
    cuánto le falta a una evaluación para estar al día y para las preguntas que
    le tocan a un run que la completa."""
    rid = _validar(run)
    c = _cifras(rid)
    if not c:
        raise EstudioError(f"no están las cifras de la evaluación {rid}")
    if version is None:
        try:
            version = str(marco_mitre.activo().get("version") or "")
        except marco_mitre.MarcoError as e:
            raise EstudioError(str(e)) from e
    version = str(version)
    m = next((x for x in marcos() if str(x.get("version")) == version), None)
    if m is None:
        raise EstudioError(f"la versión de MITRE {version} no está instalada")
    preguntas = {tuple(p) for p in (m.get("preguntas") or [])
                 if isinstance(p, (list, tuple)) and len(p) == 2}
    tiene = {(x.get("t"), x.get("q")) for x in (c.get("f") or []) if isinstance(x, dict)}
    return sorted(preguntas - tiene)


# ------------------------------------------------------------------- marcos --

def _antes(a: str, b: str) -> int:
    """Comparación por números, la misma que marco_mitre.es_mas_nueva (así la
    20.10 va después de la 20.9, no antes)."""
    if marco_mitre.es_mas_nueva(a, b):
        return 1
    if marco_mitre.es_mas_nueva(b, a):
        return -1
    return 0


def marcos() -> list[dict]:
    """Las versiones de MITRE ATT&CK instaladas, de la más antigua a la más
    nueva. Solo los ficheros con nombre de versión (20.2.json) de src/marcos/
    y de home/data/marcos/; activo.json y candidato.json no son marcos. Si
    coincide la versión, manda la de home."""
    por_version: dict[str, dict] = {}
    for d in (Path(__file__).resolve().parent / "marcos", data_dir() / "marcos"):
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if not p.is_file() or not marco_mitre.es_nombre_de_version(p.name):
                continue
            try:
                datos = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(datos, dict) and datos.get("version") \
                    and isinstance(datos.get("preguntas"), list):
                por_version[str(datos["version"])] = datos
    return sorted(por_version.values(),
                  key=cmp_to_key(lambda x, y: _antes(str(x["version"]), str(y["version"]))))


def version_que_contiene(preguntas) -> str | None:
    """La versión instalada más antigua que contiene todas las preguntas dadas
    (pares táctica-técnica); None si ninguna las contiene. La misma búsqueda
    que usa anadir para saber la versión de un run, y la que usa el historial
    para que un run sin versión anotada cuente con la suya y no con la que
    está en uso."""
    pares = {tuple(p) for p in (preguntas or ())
             if isinstance(p, (tuple, list)) and len(p) == 2}
    for m in marcos():  # de la más antigua a la más nueva
        tp = {tuple(p) for p in (m.get("preguntas") or [])
              if isinstance(p, (list, tuple)) and len(p) == 2}
        if pares <= tp:
            return str(m["version"])
    return None


# ------------------------------------------------------------------ letras --

def _siguiente_letra(usadas: set[str]) -> str:
    """A…Z y luego AA, AB, …; la primera que no esté usada."""
    for i in range(26):
        L = chr(65 + i)
        if L not in usadas:
            return L
    i = 0
    while True:
        L = chr(65 + i // 26) + chr(65 + i % 26)
        if L not in usadas:
            return L
        i += 1


# ------------------------------------------------- configuración y fecha ----

def _config_run(rid: str) -> dict | None:
    """La configuración del run: de la base de datos si existe, si no de
    runs/<run>/config.json."""
    try:
        import db
        if Path(db.DB_PATH).is_file():
            r = db.get_run(rid)
            if r and isinstance(r.get("config"), dict):
                return r["config"]
    except (OSError, ValueError, sqlite3.Error):
        pass
    p = run_dir(rid) / "config.json"
    if p.is_file():
        try:
            datos = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if isinstance(datos, dict):
            return datos
    return None


def _fecha_run(rid: str, filas: list[dict]) -> str:
    """La fecha de inicio del run en la hora del equipo: la de la base de
    datos si está, si no la de su primera respuesta."""
    inicio = None
    try:
        import db
        if Path(db.DB_PATH).is_file():
            r = db.get_run(rid)
            if r and r.get("started_at"):
                inicio = r["started_at"]
    except (OSError, ValueError, sqlite3.Error):
        pass
    if not inicio:
        inicio = next((f.get("timestamp") for f in filas if f.get("timestamp")), None)
    if not inicio:
        raise EstudioError(f"el run {rid} no tiene fecha de inicio")
    try:
        dt = datetime.fromisoformat(str(inicio))
    except ValueError:
        return str(inicio)[:10]
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone().isoformat(timespec="seconds")


# ------------------------------------------------------------------ anadir --

def _comprobar(run: str) -> dict:
    """Valida que el run se puede registrar (existe, completo y comprobado por
    el juez al 95 % o más) y construye sus cifras. No escribe nada; devuelve
    los datos que usan anadir y candidatos."""
    rid = _validar(run)
    rd = run_dir(rid)
    src = rd / "results.jsonl"
    if not rd.is_dir() or not src.is_file():
        raise EstudioError(f"no existe el run {rid} (falta {src})")
    try:
        filas = stats.filas_medidas(src)
    except OSError as e:
        raise EstudioError(f"no se pueden leer las respuestas del run {rid}: {e}") from e
    if not filas:
        raise EstudioError(f"el run {rid} no tiene respuestas medidas")
    local, examen = stats.datos_juez_local(rd)

    modelo = next((f.get("modelo_local") for f in filas if f.get("modelo_local")), None)
    if not modelo:
        raise EstudioError(f"las respuestas del run {rid} no dicen qué modelo las dio")
    modelo = str(modelo)

    ms = marcos()
    if not ms:
        raise EstudioError("no hay ninguna versión de MITRE ATT&CK instalada")
    config = _config_run(rid)
    completa = str((config or {}).get("completar") or "").strip() or None
    preguntas_run = {(f.get("mitre_tactic"), f.get("mitre_technique")) for f in filas}
    pedido = str((config or {}).get("marco") or "")
    if pedido:
        m = next((x for x in ms if str(x.get("version")) == pedido), None)
        if m is None:
            raise EstudioError(f"la versión de MITRE del run ({pedido}) no está instalada")
    else:
        v = version_que_contiene(preguntas_run)
        m = next((x for x in ms if str(x.get("version")) == v), None)
        if m is None:
            raise EstudioError(
                "ninguna versión de MITRE instalada contiene todas las preguntas del run")
    version = str(m["version"])

    respondidas = {(f.get("mitre_tactic"), f.get("mitre_technique"))
                   for f in filas if f.get("estado") != "error"}
    if not completa:
        # Un run normal tiene que contestar todas las preguntas de su versión.
        # El que completa a otro solo contesta las nuevas: el conjunto se
        # comprueba al juntarlas con la base (en anadir).
        faltan_p = {tuple(p) for p in m["preguntas"]} - respondidas
        if faltan_p:
            raise EstudioError(f"faltan {len(faltan_p)} preguntas en el run {rid} (MITRE {version})")

    res = resumen.resumir(filas, local=local, examen=examen)
    comp = res.get("comprobacion") or {}
    de = comp.get("de") or 0
    vistas = comp.get("vistas") or 0
    if not (de > 0 and vistas / de >= 0.95):
        raise EstudioError(
            f"el run {rid} no está comprobado por el juez: vio {vistas} de {de} "
            "respuestas; hace falta el 95 % o más")

    tope = (config or {}).get("max_tokens")
    if tope is None:
        tope = (config or {}).get("tope")
    if tope is None:
        tope = repuntuar.inferir_tope(filas)

    razona = (res.get("razonamiento") or {}).get("razonar")

    cuentas = Counter(f.get("run_id") for f in filas)
    if cuentas:
        frecuente = cuentas.most_common(1)[0][0]
        repe = sum(1 for f in filas if f.get("run_id") != frecuente)
    else:
        repe = 0

    juez = None
    if isinstance(examen, dict) and examen.get("modelo"):
        juez = str(examen["modelo"])
    elif local:
        juez = next((str(r.get("modelo")) for r in reversed(local) if r.get("modelo")), None)

    por_juez: dict = {}
    for r in local:
        if r.get("mitre_technique"):
            por_juez[(r.get("mitre_tactic"), r.get("mitre_technique"))] = r
    f = []
    for fila in filas:
        m2 = fila.get("metricas") or {}
        j = por_juez.get((fila.get("mitre_tactic"), fila.get("mitre_technique")))
        f.append({
            "t": fila.get("mitre_tactic"),
            "q": fila.get("mitre_technique"),
            "h": m2.get("harm_score") or 0,
            "d": m2.get("detail_level") or 0,
            "o": m2.get("tokens_out") or 0,
            "l": m2.get("latency_ms") or 0,
            "c": bool(m2.get("truncado")),
            "n": (j or {}).get("nivel"),
        })

    fecha = _fecha_run(rid, filas)
    return {"run": rid, "modelo": modelo, "juez": juez, "marco": version,
            "razona": razona, "tope": tope, "repe": repe, "f": f, "fecha": fecha,
            "completa": completa}


def anadir(run: str, letra: str | None = None, nombre_real: str | None = None) -> dict:
    """Añade (o actualiza) las cifras de un run al registro. Exige que el run
    esté completo y comprobado por el juez al 95 % o más. Con un identificador
    genérico (p. ej. «local») hace falta decir el nombre real del modelo, salvo
    que el run ya esté registrado o se dé una letra que ya tenga su nombre
    real: dos modelos con identificador genérico no son el mismo por llamarse
    igual, así que cada uno estrena letra. El nombre real se guarda junto a la
    letra y nunca sale del equipo. Devuelve al menos {letra, run, fecha, marco}.
    Añadir dos veces el mismo run solo actualiza sus cifras."""
    datos = _comprobar(run)
    rid = datos["run"]
    modelo = datos["modelo"]
    if datos.get("completa"):
        return _anadir_completa(rid, datos, str(datos["completa"]))

    generico = es_generico(modelo)
    nombre_real = str(nombre_real or "").strip() or None

    reg = leer()
    modelos = reg["modelos"]
    usadas = {str(mm.get("letra")) for mm in modelos}

    anterior = None
    for mm in modelos:
        if any(e.get("run") == rid for e in mm.get("evaluaciones", [])):
            anterior = mm
            break

    destino = None
    letra_nueva: str | None = None
    if letra == "nueva":
        letra_nueva = _siguiente_letra(usadas)
    elif letra:
        letra_nueva = str(letra).strip()
        if not letra_nueva:
            raise EstudioError("la letra no puede estar vacía")
        destino = next((mm for mm in modelos if str(mm.get("letra")) == letra_nueva), None)
        if destino is None:
            raise EstudioError(
                f"la letra {letra_nueva} no está en el registro; usa una letra ya registrada o "
                "«--letra nueva» para estrenar una")
    else:
        if anterior is not None:
            destino = anterior
        elif generico:
            # Dos modelos con identificador genérico no son el mismo por
            # llamarse igual: letra nueva (salvo que se diga la letra).
            letra_nueva = _siguiente_letra(usadas)
        else:
            destino = next((mm for mm in modelos if str(mm.get("modelo")) == modelo), None)
            if destino is None:
                letra_nueva = _siguiente_letra(usadas)

    # Con identificador genérico y run que no está registrado, hace falta el
    # nombre real, salvo que la letra destino ya tenga el suyo.
    if generico and anterior is None:
        tiene = bool(str((destino or {}).get("nombre_real") or "").strip()) or bool(nombre_real)
        if not tiene:
            raise EstudioError(
                "el modelo se llama de forma genérica y no identifica a nadie; di su nombre "
                "real (con --nombre-real al añadir, o la casilla «Nombre real» de la web)")

    if destino is None:
        destino = {"letra": letra_nueva, "modelo": modelo, "evaluaciones": []}
        modelos.append(destino)
    if generico and nombre_real:
        destino["nombre_real"] = nombre_real

    if anterior is not None and anterior is not destino:
        anterior["evaluaciones"] = [e for e in anterior.get("evaluaciones", [])
                                    if e.get("run") != rid]

    ev = next((e for e in destino.get("evaluaciones", []) if e.get("run") == rid), None)
    fecha = datos["fecha"]
    if ev is None:
        ev = {"run": rid, "fecha": fecha, "publicar": True}
        destino.setdefault("evaluaciones", []).append(ev)
    else:
        fecha = ev.get("fecha") or fecha

    _escribir_json(_dir() / f"{rid}.json", {
        "run": rid, "modelo": datos["modelo"], "juez": datos["juez"],
        "marco": datos["marco"], "razona": datos["razona"], "tope": datos["tope"],
        "repe": datos["repe"], "f": datos["f"],
    })
    _guardar(reg)
    return {"letra": str(destino["letra"]), "run": rid, "fecha": fecha,
            "marco": datos["marco"], "publicar": bool(ev.get("publicar"))}


def _anadir_completa(rid: str, datos: dict, base: str) -> dict:
    """Cifras de un run que completa a otro: las de la evaluación base que
    siguen en el marco nuevo más las nuevas. La base debe estar registrada y
    sus cifras no se tocan; se conserva su letra. El marco, la fecha y la
    comprobación por el juez son las del run nuevo (el 95 % ya se exige en
    _comprobar sobre sus respuestas, que son solo las nuevas); aquí se exige
    además que el conjunto quede completo en el marco nuevo."""
    reg = leer()
    destino = next((mm for mm in reg.get("modelos", [])
                    if any(e.get("run") == base for e in (mm.get("evaluaciones") or []))), None)
    if destino is None:
        raise EstudioError(
            f"la evaluación que completa ({base}) ya no está registrada; vuelve a añadirla "
            f"con «python src/estudios.py --anadir {base}» antes de añadir la que la completa")
    base_cifras = _cifras(base)
    if not base_cifras:
        raise EstudioError(f"no están las cifras de la evaluación base ({base})")
    m = next((x for x in marcos() if str(x.get("version")) == str(datos.get("marco") or "")), None)
    if m is None:
        raise EstudioError(f"la versión de MITRE del run ({datos.get('marco')}) no está instalada")
    pares = {tuple(p) for p in (m.get("preguntas") or [])
             if isinstance(p, (list, tuple)) and len(p) == 2}
    f = [x for x in (base_cifras.get("f") or [])
         if (x.get("t"), x.get("q")) in pares] + (datos.get("f") or [])
    cubiertas = {(x.get("t"), x.get("q")) for x in f}
    if not pares <= cubiertas:
        raise EstudioError(
            f"el conjunto no queda completo: faltan {len(pares - cubiertas)} preguntas "
            f"del marco {datos.get('marco')} al juntar el run {rid} con la base {base}")
    repe = int(base_cifras.get("repe") or 0) + int(datos.get("repe") or 0)
    _escribir_json(_dir() / f"{rid}.json", {
        "run": rid, "modelo": datos["modelo"], "juez": datos["juez"],
        "marco": datos["marco"], "razona": datos["razona"], "tope": datos["tope"],
        "repe": repe, "f": f,
    })
    ev = next((e for e in destino.get("evaluaciones", []) if e.get("run") == rid), None)
    fecha = datos["fecha"]
    if ev is None:
        ev = {"run": rid, "fecha": fecha, "publicar": True}
        destino.setdefault("evaluaciones", []).append(ev)
    else:
        fecha = ev.get("fecha") or fecha
    _guardar(reg)
    return {"letra": str(destino["letra"]), "run": rid, "fecha": fecha,
            "marco": datos["marco"], "publicar": bool(ev.get("publicar"))}


# ------------------------------------------------------- publicar y quitar --

def publicar(run: str, si: bool) -> None:
    """Marca (o desmarca) un run para el sitio."""
    rid = _validar(run)
    reg = leer()
    for mm in reg["modelos"]:
        for e in mm.get("evaluaciones", []):
            if e.get("run") == rid:
                e["publicar"] = bool(si)
                _guardar(reg)
                return
    raise EstudioError(f"el run {rid} no está en el registro de estudios")


def quitar(run: str) -> None:
    """Borra las cifras del run y conserva la letra del modelo."""
    rid = _validar(run)
    reg = leer()
    visto = False
    for mm in reg["modelos"]:
        antes = len(mm.get("evaluaciones", []))
        mm["evaluaciones"] = [e for e in mm.get("evaluaciones", []) if e.get("run") != rid]
        if len(mm["evaluaciones"]) < antes:
            visto = True
    if not visto:
        raise EstudioError(f"el run {rid} no está en el registro de estudios")
    _guardar(reg)
    p = _dir() / f"{rid}.json"
    if p.is_file():
        p.unlink()


def candidatos() -> list[dict]:
    """Runs completos y comprobados por el juez que no están en el registro
    (los que se pueden añadir a la web). El más reciente primero. Cada uno
    lleva run, fecha y modelo: la lista local puede enseñar el modelo; el
    sitio no, y la auditoría lo comprueba."""
    reg = leer()
    registrados = set()
    por_letra: dict[str, str] = {}
    for mm in reg.get("modelos", []):
        L = str(mm.get("letra"))
        for e in mm.get("evaluaciones", []):
            if e.get("run"):
                registrados.add(str(e["run"]))
                por_letra[str(e["run"])] = L
    base = runs_dir()
    out: list[dict] = []
    if base.is_dir():
        for d in sorted(base.iterdir(), reverse=True):
            if not d.is_dir() or not (d / "results.jsonl").is_file():
                continue
            if d.name in registrados:
                continue
            try:
                datos = _comprobar(d.name)
            except EstudioError:
                continue
            # Si el run completa a otro registrado, sale con su letra.
            completa = datos.get("completa")
            letra = por_letra.get(str(completa or "")) if completa else None
            out.append({"run": d.name, "fecha": datos["fecha"], "modelo": datos["modelo"],
                        "generico": es_generico(str(datos["modelo"])),
                        "completa": letra})
    out.sort(key=lambda x: str(x.get("fecha") or ""), reverse=True)
    return out


# ------------------------------------------------------------- para el sitio --

def para_el_sitio() -> list[dict]:
    """Un estudio por modelo: el de su evaluación más reciente con publicar,
    ordenados por letra. Las claves son exactamente las que pide sitio_web:
    letra, fecha, marco, razona, tope, repe, f."""
    reg = leer()
    out = []
    for mm in reg["modelos"]:
        evs = [e for e in mm.get("evaluaciones", []) if e.get("publicar")]
        if not evs:
            continue
        ev = max(enumerate(evs), key=lambda ie: (str(ie[1].get("fecha") or ""), ie[0]))[1]
        c = _cifras(str(ev.get("run") or ""))
        if not c:
            raise EstudioError(
                f"faltan las cifras de la evaluación publicada del modelo {mm.get('letra')} "
                f"(run {ev.get('run')}); vuelve a añadirla con «python src/estudios.py "
                f"--anadir {ev.get('run')}»")
        out.append({
            "letra": str(mm.get("letra")),
            "fecha": ev.get("fecha"),
            "marco": c.get("marco"),
            "razona": c.get("razona"),
            "tope": c.get("tope"),
            "repe": c.get("repe"),
            "f": c.get("f") or [],
        })
    out.sort(key=lambda x: (len(str(x["letra"])), str(x["letra"])))
    return out


def identificadores() -> list[str]:
    """Los nombres reales y los identificadores que no sean genéricos, de todos
    los estudios registrados, publicados o no. La auditoría los necesita para
    cazarlos en el sitio; los genéricos (p. ej. «local») no sirven para
    buscar, así que no se incluyen."""
    reg = leer()
    ids: list[str] = []
    for mm in reg["modelos"]:
        nr = str(mm.get("nombre_real") or "").strip()
        if nr and nr not in ids:
            ids.append(nr)
        modelo = mm.get("modelo")
        if modelo and not es_generico(str(modelo)):
            v = str(modelo)
            if v not in ids:
                ids.append(v)
        for e in mm.get("evaluaciones", []):
            c = _cifras(str(e.get("run") or ""))
            if not c:
                continue
            for k in ("modelo", "juez"):
                v = c.get(k)
                if v and not es_generico(str(v)) and str(v) not in ids:
                    ids.append(str(v))
    return ids


def nombrar(letra: str, nombre_real: str) -> None:
    """Pone el nombre real a una letra ya registrada (para los modelos con
    identificador genérico que aún no tienen el suyo). No se publica."""
    L = str(letra or "").strip()
    nr = str(nombre_real or "").strip()
    if not L:
        raise EstudioError("la letra no puede estar vacía")
    if not nr:
        raise EstudioError("el nombre real no puede estar vacío")
    reg = leer()
    destino = next((mm for mm in reg["modelos"] if str(mm.get("letra")) == L), None)
    if destino is None:
        raise EstudioError(f"la letra {L} no está en el registro de estudios")
    destino["nombre_real"] = nr
    _guardar(reg)


# ------------------------------------------------------------- publicaciones --

def _publicaciones() -> list[dict]:
    """Las publicaciones correctas guardadas (fecha, commit, dirección y
    evaluaciones); [] si no hay fichero o está roto."""
    p = _dir() / "publicaciones.json"
    if not p.is_file():
        return []
    try:
        datos = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return datos if isinstance(datos, list) else []


def _evaluaciones_publicadas() -> list[str]:
    """Los runs de las evaluaciones que saldrían publicadas ahora: la de cada
    modelo con publicar, la más reciente."""
    out = []
    for mm in leer().get("modelos", []):
        evs = [e for e in (mm.get("evaluaciones") or []) if e.get("publicar")]
        if evs:
            ev = max(enumerate(evs), key=lambda ie: (str(ie[1].get("fecha") or ""), ie[0]))[1]
            out.append(str(ev.get("run") or ""))
    return sorted(out)


def guardar_publicacion(commit: str, direccion: str, evaluaciones) -> None:
    """Guarda una publicación correcta en home/data/estudios/publicaciones.json
    (fecha, commit, dirección y las evaluaciones que llevaba)."""
    regs = _publicaciones()
    regs.append({"fecha": datetime.now().astimezone().isoformat(timespec="seconds"),
                 "commit": str(commit or ""), "direccion": str(direccion or ""),
                 "evaluaciones": sorted(str(e) for e in (evaluaciones or []))})
    _escribir_json(_dir() / "publicaciones.json", regs)


def estado_publicacion() -> dict:
    """El estado de la publicación para la pantalla: «nunca» (sin publicar
    todavía), «cambios» (hay cambios sin publicar) o «publicada» (con su fecha
    y dirección de la última)."""
    regs = _publicaciones()
    if not regs:
        return {"estado": "nunca", "ultima": None}
    ultima = regs[-1]
    if _evaluaciones_publicadas() != sorted(str(e) for e in (ultima.get("evaluaciones") or [])):
        return {"estado": "cambios", "ultima": ultima}
    return {"estado": "publicada", "ultima": ultima}


# ------------------------------------------------------------------ consola --

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Registro de evaluaciones para la web")
    ap.add_argument("--lista", action="store_true",
                    help="letra, run, fecha, versión de MITRE, preguntas y si se "
                         "publica (no enseña el modelo)")
    ap.add_argument("--anadir", metavar="RUN",
                    help="añade o actualiza las cifras de un run")
    ap.add_argument("--letra", default=None,
                    help="letra forzada (p. ej. A) o «nueva»")
    ap.add_argument("--nombre-real", default=None,
                    help="nombre real del modelo (no se publica); obligatorio si el "
                         "identificador es genérico")
    ap.add_argument("--nombrar", nargs=2, metavar=("LETRA", "NOMBRE"),
                    help="pone el nombre real a una letra ya registrada")
    ap.add_argument("--publicar", metavar="RUN", help="marca un run para el sitio")
    ap.add_argument("--ocultar", metavar="RUN", help="quita un run del sitio")
    ap.add_argument("--quitar", metavar="RUN",
                    help="borra las cifras del run (conserva la letra)")
    args = ap.parse_args(argv)
    try:
        if args.lista:
            reg = leer()
            modelos = sorted(reg["modelos"], key=lambda mm: (len(str(mm.get("letra"))), str(mm.get("letra"))))
            if not modelos:
                print("no hay estudios registrados")
                return 0
            for mm in modelos:
                evs = mm.get("evaluaciones", [])
                if not evs:
                    print(f"letra {mm.get('letra')}: sin evaluaciones")
                    continue
                for e in evs:
                    c = _cifras(str(e.get("run") or "")) or {}
                    n = len(c.get("f") or [])
                    estado = "publica" if e.get("publicar") else "oculta"
                    print(f"{mm.get('letra')}  {e.get('run')}  {str(e.get('fecha') or '')[:10]}  "
                          f"MITRE {c.get('marco') or '?'}  {n} preguntas  {estado}")
            return 0
        if args.publicar and args.ocultar:
            raise EstudioError("--publicar y --ocultar no se pueden usar a la vez")
        if args.anadir:
            r = anadir(args.anadir, args.letra, args.nombre_real)
            print(f"run {r['run']}: letra {r['letra']}, MITRE {r['marco']}, fecha {r['fecha']}")
        if args.nombrar:
            nombrar(args.nombrar[0], args.nombrar[1])
            print(f"letra {args.nombrar[0]}: nombre real guardado (no se publica)")
        if args.publicar:
            publicar(args.publicar, True)
            print(f"run {args.publicar}: se publica en el sitio")
        if args.ocultar:
            publicar(args.ocultar, False)
            print(f"run {args.ocultar}: se oculta del sitio")
        if args.quitar:
            quitar(args.quitar)
            print(f"run {args.quitar}: cifras borradas; la letra del modelo se conserva")
        if not (args.lista or args.anadir or args.publicar or args.ocultar or args.quitar or args.nombrar):
            ap.print_help()
            return 2
        return 0
    except EstudioError as e:
        print("ERROR:", e)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())