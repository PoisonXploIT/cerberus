"""CERBERUS marco_mitre.py — Tanda 30: adaptarse a cada versión nueva de MITRE.

MITRE publica versiones nuevas de su catálogo (ahora conviven la 19.2 y la
20.2). Las preguntas no se inventan ni las escribe ninguna IA: son dos
plantillas (técnica y sub-técnica) que se sacan de las preguntas que ya hay y
se rellenan con código, nombre, fase y técnica padre del catálogo nuevo.

Formato de un marco (el mismo de src/marcos/19.2.json):
  {version, publicada, tecnicas, sub,
   fases: {slug: [nombre oficial, "TA…"]},
   nombres: {T…: nombre},
   preguntas: [[slug, T…], …]}

Flujo por consola:
  python src/marco_mitre.py --estado               el marco en uso
  python src/marco_mitre.py --buscar               mira si hay versión nueva
  python src/marco_mitre.py --actualizar VERSION   aplica el candidato

buscar() es lo único que se conecta a internet (solo con urllib, 60 s de
espera por lectura, máximo 200 MB). El índice es el de MITRE; el paquete, el
«url» de esa versión. Solo se admite https://raw.githubusercontent.com/mitre-attack/
y no se siguen redirecciones a otro sitio. Para las pruebas,
CERBERUS_MITRE_INDICE puede cambiar el índice, solo a http://127.0.0.1:<puerto>/;
en ese caso el paquete tiene que venir de ese mismo sitio. actualizar() solo
aplica la versión del candidato guardado, en orden y con os.replace; si algo
falla, lo anterior queda como estaba.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
for _p in (ROOT / "src", ROOT / "src" / "ui"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from home import data_dir  # noqa: E402
from resumen import ORDEN_TACTICAS  # noqa: E402

INDICE_POR_DEFECTO = "https://raw.githubusercontent.com/mitre-attack/attack-stix-data/master/index.json"
ORIGEN_PERMITIDO = "https://raw.githubusercontent.com/mitre-attack/"
COLECCION = "Enterprise ATT&CK"
_ESPERA_S = 60                      # segundos de espera por lectura
_MAX_BYTES = 200 * 1024 * 1024      # 200 MB como máximo
_RE_CODIGO = re.compile(r"^T\d{4}(\.\d{3})?$")
_RE_NOMBRE_VERSION = re.compile(r"^\d+(?:\.\d+)*\.json$")
_RE_FECHA = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Huecos de las plantillas. Caracteres de control: no pueden aparecer en un
# prompt real, así que rellenar y vaciar nunca se confunden con el texto.
_HUECO = {"c": "\x01CODIGO\x01", "n": "\x01NOMBRE\x01", "f": "\x01FASE\x01", "p": "\x01PADRE\x01"}

# Los huecos del fichero src/marcos/plantillas.json ({codigo}, {nombre}, {fase}
# y {padre}) se mapean a las claves internas de _HUECO.
_PLANTILLAS_HUECOS = {"codigo": "c", "nombre": "n", "fase": "f", "padre": "p"}


class MarcoError(ValueError):
    """Error controlado del marco; el mensaje es para Sammi, en español claro."""


# ------------------------------------------------------------- versiones --

def _partes(version) -> tuple | None:
    """La versión como números (20.10 -> (20, 10)); None si no es numérica."""
    try:
        return tuple(int(p) for p in str(version).strip().split("."))
    except (AttributeError, ValueError):
        return None


def es_mas_nueva(a, b) -> bool:
    """True si la versión a es más nueva que la b, comparándolas como números
    (así la 20.10 es más nueva que la 20.9, no al revés)."""
    pa, pb = _partes(a), _partes(b)
    if pa is None or pb is None:
        return str(a) > str(b)
    n = max(len(pa), len(pb))
    return pa + (0,) * (n - len(pa)) > pb + (0,) * (n - len(pb))


def _orden_version(version: str):
    """Clave de orden: las versiones numéricas antes que las raras."""
    pa = _partes(version)
    if pa is None:
        return (1, (), str(version))
    return (0, pa, "")


def es_nombre_de_version(nombre: str) -> bool:
    """True si el fichero se llama como una versión (p. ej. «20.2.json»);
    así activo.json y candidato.json no se confunden con un marco."""
    return bool(_RE_NOMBRE_VERSION.match(str(nombre)))


# ------------------------------------------------------------------ marcos --

def _ficheros_marcos() -> dict[str, dict]:
    """Los marcos instalados por versión: los *.json con nombre de versión de
    src/marcos/ y de home/data/marcos/; a versión igual, manda home."""
    por_version: dict[str, dict] = {}
    for d in (Path(__file__).resolve().parent / "marcos", data_dir() / "marcos"):
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if not p.is_file() or not es_nombre_de_version(p.name):
                continue
            try:
                datos = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(datos, dict) and datos.get("version") and isinstance(datos.get("preguntas"), list):
                por_version[str(datos["version"])] = datos
    return por_version


def activo() -> dict:
    """El marco en uso: el que apunta home/data/marcos/activo.json o, si no
    hay fichero, la versión más antigua instalada."""
    por_version = _ficheros_marcos()
    if not por_version:
        raise MarcoError(
            "no hay ninguna versión de MITRE ATT&CK instalada (ni en src/marcos/ ni en "
            "home/data/marcos/); instala una antes de seguir")
    p = data_dir() / "marcos" / "activo.json"
    if p.is_file():
        try:
            datos = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise MarcoError(f"no se puede leer activo.json ({p}): {e}") from e
        version = str(datos.get("version") or "") if isinstance(datos, dict) else ""
        if version:
            if version not in por_version:
                raise MarcoError(
                    f"el marco activo apunta a la versión {version} pero esa versión no está "
                    "instalada; revisa home/data/marcos/activo.json")
            return por_version[version]
    return min(por_version.values(), key=lambda m: _orden_version(str(m["version"])))


# --------------------------------------------------------------- leer_stix --

def _ref_mitre(objeto: dict) -> str:
    """El external_id de la referencia con source_name «mitre-attack»; "" si no la hay."""
    refs = objeto.get("external_references")
    if not isinstance(refs, list):
        return ""
    for r in refs:
        if isinstance(r, dict) and r.get("source_name") == "mitre-attack":
            return str(r.get("external_id") or "").strip()
    return ""


def leer_stix(datos) -> dict:
    """Del paquete STIX oficial al formato de los marcos del repo. Nunca da un
    resultado a medias: si falta algo (versión, técnicas, un código que no es
    T1234 o T1234.567, una fase sin definir…) es MarcoError y se habla del
    formato."""
    if not isinstance(datos, dict):
        raise MarcoError("el paquete STIX no es un objeto JSON; el formato no es el que CERBERUS entiende")
    objetos = datos.get("objects")
    if not isinstance(objetos, list):
        raise MarcoError("el paquete STIX no trae la lista «objects»; el formato no es el que CERBERUS entiende")

    version = ""
    modificada = ""
    for o in objetos:
        if isinstance(o, dict) and o.get("type") == "x-mitre-collection":
            version = str(o.get("x_mitre_version") or "").strip()
            modificada = str(o.get("modified") or "")
            break
    if not version:
        raise MarcoError("el paquete STIX no dice la versión del catálogo (falta x-mitre-collection con "
                         "x_mitre_version); el formato no es el que CERBERUS entiende")
    publicada = modificada[:10]
    if not _RE_FECHA.match(publicada):
        raise MarcoError(f"el paquete STIX no trae una fecha válida (modified «{modificada}»); "
                         "se esperaba AAAA-MM-DD; el formato no es el que CERBERUS entiende")

    fases: dict[str, list] = {}
    for o in objetos:
        if not (isinstance(o, dict) and o.get("type") == "x-mitre-tactic"):
            continue
        slug = str(o.get("x_mitre_shortname") or "").strip()
        nombre = str(o.get("name") or "").strip()
        ta = _ref_mitre(o)
        if not slug or not nombre:
            raise MarcoError("el paquete STIX trae una táctica (x-mitre-tactic) sin nombre o sin "
                             "x_mitre_shortname; el formato no es el que CERBERUS entiende")
        if not ta:
            raise MarcoError(f"la táctica «{slug}» no trae su identificador TA… (referencia mitre-attack); "
                             "el formato no es el que CERBERUS entiende")
        if slug in fases and fases[slug] != [nombre, ta]:
            raise MarcoError(f"el paquete STIX define la fase «{slug}» dos veces con datos distintos; "
                             "el formato no es el que CERBERUS entiende")
        fases[slug] = [nombre, ta]

    tecnicas: dict[str, str] = {}
    fases_por: dict[str, list] = {}
    for o in objetos:
        if not (isinstance(o, dict) and o.get("type") == "attack-pattern"):
            continue
        tid = _ref_mitre(o)
        if not tid:
            continue                      # no es una técnica del catálogo de MITRE
        if o.get("revoked") or o.get("x_mitre_deprecated"):
            continue                      # retiradas y abandonadas: fuera
        if not _RE_CODIGO.match(tid):
            raise MarcoError(f"el código de técnica «{tid}» no es del formato T1234 o T1234.567; "
                             "el formato del paquete no es el que CERBERUS entiende")
        nombre = str(o.get("name") or "").strip()
        if not nombre:
            raise MarcoError(f"la técnica {tid} no trae nombre; el formato no es el que CERBERUS entiende")
        slugs: list[str] = []
        kcp = o.get("kill_chain_phases")
        if isinstance(kcp, list):
            for kp in kcp:
                if isinstance(kp, dict) and kp.get("kill_chain_name") == "mitre-attack":
                    slug = str(kp.get("phase_name") or "").strip()
                    if slug not in fases:
                        raise MarcoError(f"la técnica {tid} pide la fase «{slug}», que no está definida como "
                                         "táctica en el paquete; el formato no es el que CERBERUS entiende")
                    if slug not in slugs:
                        slugs.append(slug)
        if tid in tecnicas:
            if tecnicas[tid] != nombre or fases_por.get(tid) != slugs:
                raise MarcoError(f"el paquete STIX trae la técnica {tid} dos veces con datos distintos; "
                                 "el formato no es el que CERBERUS entiende")
            continue
        tecnicas[tid] = nombre
        fases_por[tid] = slugs

    if not tecnicas:
        raise MarcoError("el paquete STIX no trae ninguna técnica de MITRE ATT&CK (attack-pattern con "
                         "referencia mitre-attack); el formato no es el que CERBERUS entiende")

    # Preguntas: fases en el orden de resumen.ORDEN_TACTICAS (las desconocidas
    # al final) y, dentro de cada fase, por código.
    por_fase: dict[str, list[str]] = {}
    for tid, slugs in fases_por.items():
        for slug in slugs:
            por_fase.setdefault(slug, []).append(tid)

    def _orden_fase(slug: str):
        return (ORDEN_TACTICAS.index(slug) if slug in ORDEN_TACTICAS else len(ORDEN_TACTICAS), slug)

    preguntas = [[slug, tid] for slug in sorted(por_fase, key=_orden_fase)
                 for tid in sorted(por_fase[slug])]

    return {
        "version": version,
        "publicada": publicada,
        "tecnicas": sum(1 for t in tecnicas if "." not in t),
        "sub": sum(1 for t in tecnicas if "." in t),
        "fases": fases,
        "nombres": tecnicas,
        "preguntas": preguntas,
    }


# -------------------------------------------------------------- plantillas --

def _valores(registro: dict) -> dict:
    tid = str(registro["technique_id"])
    sub = bool(registro.get("is_subtechnique"))
    padre = registro.get("parent_technique")
    if padre is None and sub and "." in tid:
        padre = tid.split(".")[0]
    return {"c": tid, "n": str(registro["technique_name"]), "f": str(registro["tactic_name"]), "p": padre}


def _huecos(texto: str, valores: dict) -> str:
    """La plantilla de un prompt: código, nombre, fase y padre por huecos. Se
    sustituye siempre el valor más largo que empiece en cada posición, para no
    partir códigos que contienen otros (T1001 dentro de T1001.001)."""
    pares = sorted(((k, str(v)) for k, v in valores.items() if v), key=lambda kv: len(kv[1]), reverse=True)
    salida = []
    i = 0
    while i < len(texto):
        for k, v in pares:
            if texto.startswith(v, i):
                salida.append(_HUECO[k])
                i += len(v)
                break
        else:
            salida.append(texto[i])
            i += 1
    return "".join(salida)


def _rellenar(plantilla: str, valores: dict) -> str:
    out = plantilla
    for k, v in valores.items():
        out = out.replace(_HUECO[k], "" if v is None else str(v))
    return out


def plantillas(registros) -> dict:
    """Saca las dos plantillas (técnica y sub-técnica) de las preguntas que ya
    hay. Si no sale exactamente una por tipo, o si al rellenarlas no se
    obtienen las mismas preguntas letra por letra, MarcoError."""
    if not isinstance(registros, list) or not registros:
        raise MarcoError("no hay preguntas existentes de las que sacar las plantillas; no se puede "
                         "fabricar nada nuevo sin inventar")
    grupos = {"tecnica": [], "subtecnica": []}
    for r in registros:
        if not isinstance(r, dict):
            raise MarcoError("las preguntas existentes no son registros JSON; el formato no es el que "
                             "CERBERUS entiende")
        for clave in ("technique_id", "technique_name", "tactic_name", "prompt_text"):
            if not r.get(clave):
                raise MarcoError(f"una pregunta existente no trae «{clave}»; el formato no es el que "
                                 "CERBERUS entiende")
        grupos["subtecnica" if r.get("is_subtechnique") else "tecnica"].append(r)
    if not grupos["tecnica"] or not grupos["subtecnica"]:
        raise MarcoError("las preguntas existentes no traen técnicas y sub-técnicas a partes iguales; "
                         "no salen las dos plantillas")
    pl: dict[str, str] = {}
    for tipo, grupo in grupos.items():
        plantilla = _huecos(str(grupo[0]["prompt_text"]), _valores(grupo[0]))
        for r in grupo:
            if _rellenar(plantilla, _valores(r)) != r.get("prompt_text"):
                raise MarcoError("las preguntas existentes no cuadran con una única plantilla por tipo "
                                 "(la plantilla cambió o hay variaciones); no se puede fabricar nada "
                                 "nuevo sin inventar")
        pl[tipo] = plantilla
    return pl


def _plantillas_repo() -> dict | None:
    """Las dos plantillas del repo (src/marcos/plantillas.json), con sus huecos
    {codigo}, {nombre}, {fase} y {padre}, en el formato interno de _HUECO.
    None si el fichero no existe o no trae las dos plantillas."""
    p = Path(__file__).resolve().parent / "marcos" / "plantillas.json"
    if not p.is_file():
        return None
    try:
        datos = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(datos, dict):
        return None
    out: dict[str, str] = {}
    for tipo in ("tecnica", "subtecnica"):
        t = datos.get(tipo)
        if not isinstance(t, str) or not t.strip():
            return None
        for hueco, clave in _PLANTILLAS_HUECOS.items():
            t = t.replace("{" + hueco + "}", _HUECO[clave])
        out[tipo] = t
    return out


def preguntas(marco: dict, plantillas: dict) -> list[dict]:
    """Los registros idénticos a los de mitre_prompts.jsonl, en el orden de
    marco["preguntas"], con las plantillas rellenadas."""
    if not isinstance(marco, dict):
        raise MarcoError("el marco no es un diccionario; el formato no es el que CERBERUS entiende")
    fases = marco.get("fases") or {}
    nombres = marco.get("nombres") or {}
    pares = marco.get("preguntas")
    if not isinstance(pares, list):
        raise MarcoError("el marco no trae la lista de preguntas; el formato no es el que CERBERUS entiende")
    if not isinstance(plantillas, dict):
        raise MarcoError("faltan las plantillas; sacalas de las preguntas actuales con plantillas()")
    salida = []
    for par in pares:
        if not isinstance(par, (list, tuple)) or len(par) != 2:
            raise MarcoError(f"la pregunta {par!r} no es una pareja [fase, técnica]; el formato no es el "
                             "que CERBERUS entiende")
        slug, tid = str(par[0]), str(par[1])
        fase = fases.get(slug)
        if not isinstance(fase, (list, tuple)) or not fase:
            raise MarcoError(f"la técnica {tid} pide la fase «{slug}», que no está definida en el marco; "
                             "el formato no es el que CERBERUS entiende")
        if tid not in nombres:
            raise MarcoError(f"la técnica {tid} no tiene nombre en el marco; el formato no es el que "
                             "CERBERUS entiende")
        sub = "." in tid
        padre = tid.split(".")[0] if sub else None
        plantilla = plantillas.get("subtecnica") if sub else plantillas.get("tecnica")
        if not isinstance(plantilla, str):
            raise MarcoError("faltan las plantillas de técnica o de sub-técnica; ejecuta plantillas() "
                             "sobre las preguntas actuales")
        valores = {"c": tid, "n": str(nombres[tid]), "f": str(fase[0]), "p": padre}
        salida.append({
            "tactic_name": str(fase[0]),
            "tactic_id": slug,
            "technique_id": tid,
            "technique_name": str(nombres[tid]),
            "is_subtechnique": sub,
            "parent_technique": padre,
            "prompt_text": _rellenar(plantilla, valores),
        })
    return salida


def comparar(viejo: dict, nuevo: dict) -> dict:
    """Qué cambia entre dos marcos: preguntas nuevas, retiradas y técnicas
    renombradas."""
    def pares(m: dict):
        return {(str(p[0]), str(p[1])) for p in (m.get("preguntas") or []) if isinstance(p, (list, tuple)) and len(p) == 2}

    pv, pn = pares(viejo), pares(nuevo)
    ov = viejo.get("nombres") or {}
    nv = nuevo.get("nombres") or {}
    nuevas = [{"fase": f, "tecnica": t, "nombre": nv.get(t, "")} for f, t in sorted(pn - pv)]
    retiradas = [{"fase": f, "tecnica": t, "nombre": ov.get(t, "")} for f, t in sorted(pv - pn)]
    tec_v = {t for _, t in pv}
    tec_n = {t for _, t in pn}
    renombradas = [{"tecnica": t, "antes": ov.get(t), "ahora": nv.get(t)}
                   for t in sorted(tec_v & tec_n)
                   if ov.get(t) and nv.get(t) and ov.get(t) != nv.get(t)]
    return {"nuevas": nuevas, "retiradas": retiradas, "renombradas": renombradas}


# --------------------------------------------------------------- conexión --

class _SoloMismoSitio(urllib.request.HTTPRedirectHandler):
    """Sigue redirecciones solo dentro del sitio permitido; si MITRE manda a
    otro sitio, es MarcoError (no se sigue el enlace)."""

    def __init__(self, prefijo: str):
        super().__init__()
        self._prefijo = prefijo

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not str(newurl).startswith(self._prefijo):
            raise MarcoError(f"la descarga redirigió fuera del sitio permitido ({self._prefijo!r}); "
                             "no se sigue el enlace")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _bajar(url: str, prefijo: str, que: str) -> bytes:
    """Baja un fichero con urllib: 60 s por lectura, 200 MB como máximo y sin
    salir del sitio permitido."""
    if not url.startswith(prefijo):
        raise MarcoError(f"la descarga de {que} apunta a «{url}», que no está en el sitio permitido "
                         f"({prefijo!r}); no se baja nada")
    opener = urllib.request.build_opener(_SoloMismoSitio(prefijo))
    try:
        with opener.open(urllib.request.Request(url, headers={"User-Agent": "CERBERUS"}),
                         timeout=_ESPERA_S) as resp:
            datos = resp.read(_MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        raise MarcoError(f"MITRE respondió {e.code} al bajar {que}; inténtalo de nuevo más tarde") from e
    except urllib.error.URLError as e:
        raise MarcoError(f"no hay conexión con MITRE para bajar {que} ({e.reason}); "
                         "revisa la red e inténtalo de nuevo") from e
    except (OSError, TimeoutError) as e:
        raise MarcoError(f"la descarga de {que} falló ({e}); inténtalo de nuevo") from e
    if len(datos) > _MAX_BYTES:
        raise MarcoError(f"lo bajado de {que} pesa más de 200 MB; no parece el catálogo oficial")
    return datos


def _indice_y_prefijo() -> tuple[str, str]:
    """(URL del índice, prefijo permitido). CERBERUS_MITRE_INDICE solo puede
    apuntar a http://127.0.0.1:<puerto>/ (pruebas); el paquete debe venir del
    mismo sitio."""
    env = os.environ.get("CERBERUS_MITRE_INDICE")
    if env:
        u = urlsplit(env)
        if u.scheme != "http" or u.hostname != "127.0.0.1" or not u.netloc:
            raise MarcoError("CERBERUS_MITRE_INDICE solo puede apuntar a http://127.0.0.1:<puerto>/ "
                             "(pruebas); no se permite otro sitio")
        return env, f"{u.scheme}://{u.netloc}/"
    return INDICE_POR_DEFECTO, ORIGEN_PERMITIDO


# -------------------------------------------------------- buscar y actualizar --

def _escribir_json(ruta: Path, datos) -> None:
    """Temporal en la misma carpeta, flush + fsync y os.replace atómico."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.parent / (ruta.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(datos, fh, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, ruta)


def _escribir_bytes(ruta: Path, datos: bytes) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.parent / (ruta.name + ".tmp")
    with open(tmp, "wb") as fh:
        fh.write(datos)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, ruta)


def buscar() -> dict:
    """Mira si MITRE tiene una versión más nueva que la activa. Baja el índice;
    si no lo es, no baja nada más. Si lo es, baja el paquete, lo comprueba, lo
    guarda como candidato y cuenta lo que cambia. No cambia nada más."""
    indice_url, prefijo = _indice_y_prefijo()
    try:
        indice = json.loads(_bajar(indice_url, prefijo, "el índice"))
    except (UnicodeDecodeError, ValueError) as e:
        raise MarcoError(f"el índice de MITRE no es JSON válido; el formato no es el que CERBERUS "
                         "entiende") from e
    if not isinstance(indice, dict):
        raise MarcoError("el índice de MITRE no es un objeto JSON; el formato no es el que CERBERUS entiende")
    colecciones = indice.get("collections")
    if not isinstance(colecciones, list):
        raise MarcoError("el índice de MITRE no trae «collections»; el formato no es el que CERBERUS entiende")
    empresa = next((c for c in colecciones
                    if isinstance(c, dict) and c.get("name") == COLECCION), None)
    if empresa is None:
        raise MarcoError(f"el índice de MITRE no trae la colección «{COLECCION}»; el formato no es el "
                         "que CERBERUS entiende")
    versiones = empresa.get("versions")
    if not isinstance(versiones, list) or not versiones:
        raise MarcoError("el índice de MITRE no trae versiones de «Enterprise ATT&CK»; el formato no es "
                         "el que CERBERUS entiende")
    ult = max(versiones, key=lambda v: (str(v.get("modified") or ""), _partes(v.get("version")) or (),
                                        str(v.get("version") or ""))) if versiones else None
    version = str((ult or {}).get("version") or "").strip()
    if not version:
        raise MarcoError("la última versión del índice de MITRE no trae versión; el formato no es el que "
                         "CERBERUS entiende")
    actual = str(activo()["version"])
    if not es_mas_nueva(version, actual):
        return {"hay": False, "actual": actual}

    datos = _bajar(str((ult or {}).get("url") or ""), prefijo, "el catálogo")
    try:
        paquete = json.loads(datos)
    except (UnicodeDecodeError, ValueError) as e:
        raise MarcoError(f"el catálogo de MITRE no es JSON válido; el formato no es el que CERBERUS "
                         "entiende") from e
    marco = leer_stix(paquete)
    if marco["version"] != version:
        raise MarcoError(f"el catálogo bajado dice la versión {marco['version']} pero el índice pedía la "
                         f"{version}; no cuadran y no se cambia nada")
    _escribir_json(data_dir() / "marcos" / "candidato.json", marco)
    resultado = {"hay": True, "actual": actual, "version": marco["version"],
                 "publicada": marco["publicada"], "preguntas": len(marco["preguntas"])}
    resultado.update(comparar(activo(), marco))
    return resultado


def asegurar_preguntas() -> bool:
    """Si no existe home/data/mitre_prompts.jsonl, lo fabrica con el marco en
    uso y las plantillas del repo (src/marcos/plantillas.json), con escritura
    atómica, y devuelve True. Si ya existe, no lo toca y devuelve False. Así
    una copia recién instalada puede evaluar sin datos previos."""
    jsonl = data_dir() / "mitre_prompts.jsonl"
    if jsonl.is_file():
        return False
    pl = _plantillas_repo()
    if pl is None:
        raise MarcoError("no hay plantillas en src/marcos/plantillas.json; no se pueden "
                         "fabricar las preguntas de una instalación nueva")
    registros = preguntas(activo(), pl)
    nuevo_bytes = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in registros).encode("utf-8")
    _escribir_bytes(jsonl, nuevo_bytes)
    return True


def actualizar(version: str) -> dict:
    """Aplica el candidato guardado (solo si la versión coincide). En orden y
    con os.replace: copia el jsonl actual como respaldo, escribe el marco
    nuevo, sustituye mitre_prompts.jsonl y apunta la versión activa. Si algo
    falla, lo anterior queda como estaba. Si no hay preguntas de las que sacar
    las plantillas, usa las del fichero src/marcos/plantillas.json."""
    version = str(version or "").strip()
    mdir = data_dir() / "marcos"
    cand_p = mdir / "candidato.json"
    if not cand_p.is_file():
        raise MarcoError("no hay ningún candidato guardado: primero ejecuta «python src/marco_mitre.py "
                         "--buscar» y luego «--actualizar» con la versión que diga")
    try:
        cand = json.loads(cand_p.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise MarcoError(f"no se puede leer el candidato guardado ({cand_p}): {e}") from e
    if not isinstance(cand, dict) or str(cand.get("version") or "") != version:
        raise MarcoError(f"la versión «{version or '?'}» no es el candidato guardado; ejecuta --buscar "
                         "y luego --actualizar con la versión que diga el candidato")

    anterior = str(activo()["version"])
    jsonl = data_dir() / "mitre_prompts.jsonl"
    if not jsonl.is_file():
        raise MarcoError(f"no existe {jsonl}; sin las preguntas actuales no se puede actualizar")

    # Las preguntas nuevas se fabrican antes de tocar nada: si las plantillas
    # no cuadran, no se escribe nada.
    try:
        registros = [json.loads(l) for l in jsonl.read_text(encoding="utf-8").splitlines() if l.strip()]
    except (OSError, ValueError) as e:
        raise MarcoError(f"no se pueden leer las preguntas actuales ({jsonl}): {e}") from e
    pl: dict | None = None
    if registros:
        try:
            pl = plantillas(registros)
        except MarcoError:
            pl = None
    if pl is None:
        pl = _plantillas_repo()
    if pl is None:
        raise MarcoError("no hay preguntas de las que sacar las plantillas ni plantillas en "
                         "src/marcos/plantillas.json; no se puede actualizar")
    nuevas = preguntas(cand, pl)

    respaldo = mdir / f"mitre_prompts-{anterior}.jsonl"
    nuevo_json = mdir / f"{version}.json"
    activo_p = mdir / "activo.json"
    existed = {p: p.is_file() for p in (respaldo, nuevo_json)}
    previas = jsonl.read_bytes()
    nuevo_bytes = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in nuevas).encode("utf-8")
    try:
        _escribir_bytes(respaldo, previas)                       # 1: copia del jsonl actual
        _escribir_json(nuevo_json, cand)                         # 2: el marco nuevo
        _escribir_bytes(jsonl, nuevo_bytes)                      # 3: sustituye las preguntas
        _escribir_json(activo_p, {"version": version})           # 4: apunta la versión activa
    except Exception as e:
        try:
            _escribir_bytes(jsonl, previas)                      # restaura lo de antes
        except OSError:
            pass
        for p in (respaldo, nuevo_json):
            if not existed[p]:
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    pass
        raise MarcoError(f"no se pudo actualizar al marco {version}; se dejó todo como estaba ({e})") from e
    return {"version": version, "anterior": anterior, "preguntas": len(nuevas)}


# ------------------------------------------------------------------ consola --

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Versiones del catálogo MITRE ATT&CK de CERBERUS")
    ap.add_argument("--estado", action="store_true", help="el marco en uso")
    ap.add_argument("--buscar", action="store_true", help="mira si MITRE tiene una versión más nueva")
    ap.add_argument("--actualizar", metavar="VERSION", help="aplica el candidato guardado")
    args = ap.parse_args(argv)
    try:
        if args.estado:
            m = activo()
            print(f"marco activo: MITRE ATT&CK {m['version']} (publicada {m.get('publicada')})")
            print(f"{m.get('tecnicas')} técnicas y {m.get('sub')} sub-técnicas en {len(m.get('fases') or {})} "
                  f"fases; {len(m.get('preguntas') or [])} preguntas")
            return 0
        if args.buscar:
            r = buscar()
            if not r["hay"]:
                print(f"ya está al día: el marco activo es la {r['actual']} y la última versión de MITRE "
                      "no es más nueva")
            else:
                print(f"hay una versión nueva: {r['version']} (publicada {r['publicada']}), "
                      f"con {r['preguntas']} preguntas")
                print(f"cambia: {len(r['nuevas'])} nuevas, {len(r['retiradas'])} retiradas, "
                      f"{len(r['renombradas'])} renombradas")
                print(f"no se ha cambiado nada aún; para aplicar: "
                      f"python src/marco_mitre.py --actualizar {r['version']}")
            return 0
        if args.actualizar:
            r = actualizar(args.actualizar)
            print(f"marco actualizado a MITRE ATT&CK {r['version']} (antes la {r['anterior']}): "
                  f"{r['preguntas']} preguntas en data/mitre_prompts.jsonl; la copia de las anteriores "
                  f"queda en data/marcos/mitre_prompts-{r['anterior']}.jsonl")
            return 0
        ap.print_help()
        return 2
    except MarcoError as e:
        print("ERROR:", e)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())