"""CERBERUS UI — motores locales encendidos en la maquina.

  puertos(): candidatos (los fijos + el de LOCAL_BASE_URL si es de este equipo
             + los de CERBERUS_MOTORES, separados por comas). Solo 1024-65535.
  buscar(puertos=None): pregunta a la vez por /v1/models en 127.0.0.1 con 0,8 s
             de tope, sin seguir redirecciones. Nunca carga nada: el servidor se
             arranca a mano con su .bat.

Un motor sin nombre propio devuelve nombre None; los conocidos (Ollama, LM
Studio, Strata) llevan su nombre para que la UI los etiqueta bien.
"""
from __future__ import annotations

import http.client
import json
import os
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlsplit

import urls

BASE = (8080, 8081, 8085, 8087, 8094, 1234, 11434, 8000)
NOMBRES = {11434: "Ollama", 1234: "LM Studio",
           8080: "Strata", 8087: "Strata", 8094: "Strata"}
TOPE_S = 0.8
MIN_PUERTO, MAX_PUERTO = 1024, 65535


def _valido(p) -> int | None:
    try:
        n = int(str(p).strip())
    except (TypeError, ValueError):
        return None
    return n if MIN_PUERTO <= n <= MAX_PUERTO else None


def _candidatos() -> list[int]:
    candidatos: list = list(BASE)
    url = os.environ.get("LOCAL_BASE_URL", "")
    if url.strip():
        try:
            p = urlsplit(url.strip())
            if p.hostname and urls._is_local(p.hostname):
                puerto = p.port or (443 if p.scheme == "https" else 80)
                candidatos.append(puerto)
        except ValueError:
            pass
    for trozo in os.environ.get("CERBERUS_MOTORES", "").split(","):
        candidatos.append(trozo)
    salida: list[int] = []
    for c in candidatos:
        n = _valido(c)
        if n is not None and n not in salida:
            salida.append(n)
    return salida


def puertos() -> list[int]:
    """Los puertos candidatos, sin repetir y solo 1024-65535."""
    return _candidatos()


def consultar(puerto: int) -> dict:
    """GET /v1/models a un puerto con 0,8 s de tope. Sin seguir redirecciones:
    http.client no las sigue; un 302 simplemente cuenta como no vivo."""
    base = f"http://127.0.0.1:{puerto}/v1"
    nombre = NOMBRES.get(puerto)
    try:
        conn = http.client.HTTPConnection("127.0.0.1", puerto, timeout=TOPE_S)
        conn.request("GET", "/v1/models", headers={"Accept": "application/json"})
        resp = conn.getresponse()
        cuerpo = resp.read()
        if resp.status == 200:
            modelos = [m.get("id") for m in (json.loads(cuerpo).get("data") or [])
                       if isinstance(m, dict) and m.get("id")]
            return {"puerto": puerto, "base_url": base, "nombre": nombre,
                    "vivo": True, "modelos": modelos}
    except (OSError, ValueError, http.client.HTTPException):
        pass
    return {"puerto": puerto, "base_url": base, "nombre": nombre,
            "vivo": False, "modelos": []}


def buscar(puertos=None) -> list[dict]:
    """Consulta todos los puertos a la vez. Cada uno: {puerto, base_url, nombre,
    vivo, modelos}. Los encendidos salen primero, en su mismo orden."""
    lista = _candidatos() if puertos is None else list(puertos)
    if not lista:
        return []
    with ThreadPoolExecutor(max_workers=len(lista)) as ex:
        out = list(ex.map(consultar, lista))
    return sorted(out, key=lambda m: 0 if m["vivo"] else 1)