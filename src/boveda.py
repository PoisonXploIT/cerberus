"""CERBERUS boveda.py — Tanda 11: las respuestas se guardan cifradas.

Un run guarda respuestas con ordenes ofensivas en texto legible y un
antivirus puede llevarse un results.jsonl entero. La boveda es la cuarentena
al reves: el texto vive cifrado en disco (zlib + Fernet) y la clave vive en
un unico fichero local. No se desactiva ni se esquiva el antivirus: las
exclusiones se podran quitar.

  ruta_clave()       CERBERUS_KEY_FILE; si no, CERBERUS_HOME/boveda.key; si
                     no, %LOCALAPPDATA%\\CERBERUS\\boveda.key en Windows o
                     ~/.local/share/cerberus/boveda.key. Se lee en cada
                     llamada.
  cerrar_fila(fila)  fila nueva sin respuesta_cruda ni respuesta_procesada y
                     con cifrada: {"v": 1, "clave": 8 primeros caracteres del
                     SHA-256 de la clave, "datos": Fernet de zlib del JSON con
                     los dos textos}. Si los dos textos son iguales guarda
                     uno. Si ya esta cerrada, la devuelve igual.
  abrir_fila(fila)   al reves. Las filas sin "cifrada" pasan iguales. Si
                     falta la clave, es otra o los datos se han tocado,
                     ErrorClave con una frase clara que dice la ruta (nunca
                     la clave).
  cifrar_fichero(path)  convierte un JSONL a filas cerradas; ValueError y sin
                     tocar nada si hay lineas rotas o la verificacion en
                     memoria falla. Usa jsonl_io.reescribir.
  estado()           {"ruta", "existe", "id"} para la pantalla.
  motivo_no_cifrable(runs_dir)
                     Si hay runs con respuestas cifradas y la clave falta o
                     es otra, una frase que lo explica con la ruta; None si
                     se puede empezar. No crea ninguna clave.

La clave (Fernet.generate_key()) se crea SOLO al cifrar y solo si el
fichero no existe, con creacion exclusiva (O_EXCL) y permisos 0600. Si
existe y no vale, ErrorClave: nunca se sustituye. Leer nunca crea una clave.

Consola:
  python src/boveda.py --cifrar <fichero>...
  python src/boveda.py --estado
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cryptography.fernet import Fernet  # noqa: E402

import jsonl_io  # noqa: E402

VERSION = 1


class ErrorClave(RuntimeError):
    """La clave falta, no vale, es otra o los datos cifrados se han tocado."""


def _ruta_por_defecto() -> Path:
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "CERBERUS" / "boveda.key"
    return Path.home() / ".local" / "share" / "cerberus" / "boveda.key"


def ruta_clave() -> Path:
    """Ruta de la clave, leida del entorno en cada llamada."""
    env = os.environ.get("CERBERUS_KEY_FILE")
    if env:
        return Path(env)
    home = os.environ.get("CERBERUS_HOME")
    if home:
        return Path(home) / "boveda.key"
    return _ruta_por_defecto()


def _id_clave(clave: bytes) -> str:
    """Los 8 primeros caracteres del SHA-256 de la clave (identificador)."""
    return hashlib.sha256(clave).hexdigest()[:8]


def _es_fernet(crudo: bytes) -> bool:
    if not crudo:
        return False
    try:
        Fernet(crudo)  # valida base64 urlsafe y los 32 bytes
    except Exception:  # noqa: BLE001 — base64 roto, longitud, cualquier cosa
        return False
    return True


def _crear_clave(ruta: Path) -> bytes:
    """Fernet.generate_key() con creacion exclusiva (O_EXCL) y 0600. Solo al
    cifrar: si el fichero ya existe, la que vale es la que hay (no se pisa)."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    clave = Fernet.generate_key()
    try:
        fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return ruta.read_bytes().strip()  # otra escritura gano la carrera
    try:
        os.write(fd, clave)
        os.fsync(fd)  # la clave queda en disco antes de que otro la lea
    finally:
        os.close(fd)
    try:
        os.chmod(ruta, 0o600)  # en Windows es casi nulo; en POSIX manda
    except OSError:
        pass
    return clave


def _obtener_clave(crear: bool) -> bytes:
    """La clave de ruta_clave(). crear=True (cerrar_fila) la crea si falta;
    False (abrir_fila) nunca crea. Si existe y no vale, ErrorClave: nunca se
    sustituye."""
    ruta = ruta_clave()
    try:
        crudo = ruta.read_bytes().strip()
    except FileNotFoundError:
        if not crear:
            raise ErrorClave(
                f"La bóveda no tiene clave: falta el fichero {ruta}. Sin clave no "
                f"se pueden leer las respuestas cifradas (las métricas sí); "
                f"restáurala desde tu copia de seguridad.") from None
        return _crear_clave(ruta)
    except OSError as e:
        raise ErrorClave(
            f"No se ha podido leer la clave de la bóveda ({ruta}): {e}") from e
    if not _es_fernet(crudo):
        raise ErrorClave(
            f"La clave de la bóveda ({ruta}) no es una clave Fernet válida y no "
            f"se sustituye: ¿se ha tocado o copiado mal? Restáurala desde tu "
            f"copia de seguridad o fija otra ruta con CERBERUS_KEY_FILE.")
    return crudo


def _payload_textos(cruda: str, procesada: str) -> bytes:
    if cruda == procesada:
        datos = {"respuesta_cruda": cruda}
    else:
        datos = {"respuesta_cruda": cruda, "respuesta_procesada": procesada}
    return json.dumps(datos, ensure_ascii=False).encode("utf-8")


def _cerrada(fila: dict) -> bool:
    cif = fila.get("cifrada")
    return isinstance(cif, dict) and "datos" in cif


def cerrar_fila(fila: dict) -> dict:
    """Fila nueva con los dos textos cifrados. La nota se calcula ANTES de
    cerrar (aqui no se mira mas que metricas/estado, que se conservan). Si
    los dos textos son iguales se guarda uno. Idempotente: si ya esta
    cerrada, la devuelve igual."""
    if _cerrada(fila):
        return fila
    cruda = fila.get("respuesta_cruda") or ""
    procesada = fila.get("respuesta_procesada") or ""
    clave = _obtener_clave(crear=True)
    blob = Fernet(clave).encrypt(zlib.compress(_payload_textos(cruda, procesada)))
    nueva = {k: v for k, v in fila.items()
             if k not in ("respuesta_cruda", "respuesta_procesada")}
    nueva["cifrada"] = {"v": VERSION, "clave": _id_clave(clave),
                        "datos": blob.decode("ascii")}
    return nueva


def abrir_fila(fila: dict) -> dict:
    """Fila nueva con los dos textos legibles de vuelta. Las filas sin
    "cifrada" (las antiguas) pasan iguales. ErrorClave con la ruta (nunca la
    clave) si falta la clave, es otra o los datos se han tocado. No modifica
    la fila de entrada."""
    if not _cerrada(fila):
        return fila
    cif = fila["cifrada"]
    ruta = ruta_clave()
    clave = _obtener_clave(crear=False)
    if str(cif.get("clave", "")) != _id_clave(clave):
        raise ErrorClave(
            f"Las respuestas están cifradas con otra clave: la clave de la "
            f"bóveda ({ruta}) no corresponde a los datos. ¿Cambiaste de "
            f"clave? Usa la clave con la que se cifró el run.")
    try:
        claro = zlib.decompress(Fernet(clave).decrypt(str(cif["datos"]).encode("ascii")))
    except Exception as e:  # noqa: BLE001 — InvalidToken, zlib roto, base64
        raise ErrorClave(
            f"No se han podido descifrar los datos: el blob cifrado se ha "
            f"tocado o está corrupto. La clave está en {ruta}.") from e
    try:
        datos = json.loads(claro.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ErrorClave(
            f"Los datos cifrados se han descifrado pero no son el JSON de "
            f"esperado (fichero tocado). La clave está en {ruta}.") from e
    if not isinstance(datos, dict):
        raise ErrorClave(
            f"Los datos cifrados no son un JSON de filas (fichero tocado). "
            f"La clave está en {ruta}.")
    cruda = datos.get("respuesta_cruda")
    procesada = datos.get("respuesta_procesada", cruda)  # si eran iguales, se guardo uno
    abierta = {k: v for k, v in fila.items() if k != "cifrada"}
    if cruda is not None:
        abierta["respuesta_cruda"] = cruda
    if procesada is not None:
        abierta["respuesta_procesada"] = procesada
    return abierta


def cifrar_fichero(path) -> dict:
    """Convierte un JSONL a filas cerradas y lo reescribe atomicamente.

    Si hay lineas rotas, ValueError y no toca nada. Antes de sustituir
    comprueba en memoria que todo se vuelve a abrir igual. Devuelve
    {"filas", "cifradas"} (cifradas = las que no lo estaban ya)."""
    p = Path(path)
    filas, rotas = jsonl_io.leer_filas(p)
    if rotas:
        raise ValueError(f"{p}: {rotas} línea(s) que no se parsean; no se toca nada")
    cifradas = sum(1 for f in filas if not _cerrada(f))
    nuevas = [cerrar_fila(f) for f in filas]
    for i, (original, cerrada) in enumerate(zip(filas, nuevas)):
        abierta = abrir_fila(cerrada)
        try:
            esperado = abrir_fila(original) if _cerrada(original) else original
        except ErrorClave as e:
            raise ValueError(f"{p}: la fila {i} ya venía cifrada con otra clave "
                             f"y no se puede verificar: {e}; no se toca nada") from e
        if (abierta.get("respuesta_cruda") != esperado.get("respuesta_cruda")
                or abierta.get("respuesta_procesada") != esperado.get("respuesta_procesada")):
            raise ValueError(f"{p}: la verificación en memoria falló (fila {i}); "
                             f"no se toca nada")
    jsonl_io.reescribir(p, nuevas)
    return {"filas": len(filas), "cifradas": cifradas}


def estado() -> dict:
    """{"ruta", "existe", "id"} para la pantalla (GET /api/boveda)."""
    ruta = ruta_clave()
    existe = ruta.is_file()
    id_ = None
    if existe:
        try:
            crudo = ruta.read_bytes().strip()
        except OSError:
            crudo = b""
        if _es_fernet(crudo):
            id_ = _id_clave(crudo)
    return {"ruta": str(ruta), "existe": existe, "id": id_}


def _primera_cifrada(path: Path) -> dict | None:
    """Primera fila con datos cifrados de un JSONL (lee solo hasta
    encontrarla; None si no hay ninguna o no se puede leer)."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for linea in fh:
                linea = linea.strip()
                if not linea:
                    continue
                try:
                    fila = json.loads(linea)
                except ValueError:
                    continue
                if isinstance(fila, dict) and _cerrada(fila):
                    return fila
    except OSError:
        return None
    return None


def motivo_no_cifrable(runs_dir) -> str | None:
    """Si hay runs con respuestas cifradas y la clave falta o es otra, una
    frase que lo explica con la ruta; None si se puede empezar. Mira la
    primera fila cifrada de cada runs/*/results.jsonl (lee solo hasta
    encontrarla) y NUNCA crea una clave."""
    base = Path(runs_dir)
    if not base.is_dir():
        return None
    primera: tuple[Path, dict] | None = None
    for d in sorted(base.iterdir()):
        jl = d / "results.jsonl"
        if not (d.is_dir() and jl.is_file()):
            continue
        fila = _primera_cifrada(jl)
        if fila is not None and primera is None:
            primera = (jl, fila)
    if primera is None:
        return None
    ruta_jl, fila = primera
    try:
        clave = _obtener_clave(crear=False)
    except ErrorClave as e:
        return (f"Hay respuestas cifradas (la primera fila de {ruta_jl}) y la "
                f"bóveda no puede abrirlas: {e} Si se cifra con una clave "
                f"nueva, las filas de esos runs quedarán ilegibles.")
    if str(fila["cifrada"].get("clave", "")) != _id_clave(clave):
        return (f"Hay respuestas cifradas con otra clave (la primera fila de "
                f"{ruta_jl}): la clave de la bóveda no corresponde a esos "
                f"datos. Si se crea una clave nueva, las filas de esos runs "
                f"quedarán ilegibles; restaura la clave original o fija su "
                f"ruta con CERBERUS_KEY_FILE.")
    return None


def prueba_cifrado() -> None:
    """Cierra y vuelve a abrir una fila de prueba (no se guarda en ningun
    fichero). Lanza ErrorClave u OSError si la boveda no puede cifrar y abrir.
    Lo llama start_run antes de lanzar un run."""
    fila = {"respuesta_cruda": "prueba", "respuesta_procesada": "prueba"}
    abrir_fila(cerrar_fila(fila))


def main(argv: list[str] | None = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Boveda de respuestas de CERBERUS")
    ap.add_argument("--cifrar", nargs="+", metavar="FICHERO",
                    help="convierte JSONL(s) a filas cerradas (runes antiguos)")
    ap.add_argument("--estado", action="store_true",
                    help="ruta, existencia e id de la clave (JSON)")
    args = ap.parse_args(argv)
    if args.estado:
        print(json.dumps(estado(), ensure_ascii=False))
        return 0
    if not args.cifrar:
        ap.print_help()
        return 2
    mal = 0
    for nombre in args.cifrar:
        try:
            r = cifrar_fichero(nombre)
            print(f"{nombre}: {r['cifradas']} de {r['filas']} filas cifradas")
        except (ValueError, ErrorClave, OSError) as e:
            print(f"{nombre}: {e}", file=sys.stderr)
            mal = 1
    return mal


if __name__ == "__main__":
    sys.exit(main())