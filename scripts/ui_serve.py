"""Arranca la UI de CERBERUS en loopback (sin depender de scripts locales).

Uso:
    python scripts/ui_serve.py                # 127.0.0.1:8599
    python scripts/ui_serve.py --port 8600
    python scripts/ui_serve.py --abrir        # y abre el navegador (lo usa el acceso directo)

El bind es siempre 127.0.0.1: la UI maneja contenido ofensivo y no debe exponerse.
El token de sesion se genera/lee en `runs/.ui_token`; los scripts lo usan para las
peticiones a /api/*. La primera vez, abre la raiz en el navegador para recibir la
cookie de sesion.
"""
from __future__ import annotations

import argparse
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT / "src", ROOT / "src" / "ui"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

HOST = "127.0.0.1"


def salida_sin_consola() -> None:
    """Desde el acceso directo de Windows (pythonw) no hay consola: sys.stdout es None
    y uvicorn no arranca. Lo que diria la consola va a logs/arranque.log."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    from home import home_dir  # noqa: E402

    carpeta = home_dir() / "logs"
    carpeta.mkdir(parents=True, exist_ok=True)
    log = carpeta / "arranque.log"
    # Anade al log del proceso vivo; si ya pasa de 1 MB, empieza de cero.
    modo = "w" if log.exists() and log.stat().st_size > 1_000_000 else "a"
    f = open(log, modo, encoding="utf-8", buffering=1)  # noqa: SIM115 (vive lo que el proceso)
    sys.stdout = sys.stdout or f
    sys.stderr = sys.stderr or f


def ya_abierto(port: int) -> bool:
    """¿Contesta ya un CERBERUS en ese puerto?"""
    try:
        directo = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with directo.open(f"http://{HOST}:{port}/", timeout=2) as r:
            return b"cerberus-ui-version" in r.read(20000)
    except (OSError, ValueError):
        return False


def abrir_cuando_conteste(port: int) -> None:
    for _ in range(120):
        if ya_abierto(port):
            webbrowser.open(f"http://{HOST}:{port}/")
            return
        time.sleep(0.5)


def main() -> int:
    ap = argparse.ArgumentParser(description="UI de CERBERUS (solo loopback)")
    ap.add_argument("--port", type=int, default=8599,
                    help="puerto local (1024-65535, por defecto 8599)")
    ap.add_argument("--abrir", action="store_true", help="abre el navegador; si CERBERUS ya esta en marcha, solo eso")
    ap.add_argument("--sin-navegador", action="store_true", help="no abre el navegador aunque se pida --abrir")
    salida_sin_consola()
    args = ap.parse_args()
    if not (1024 <= args.port <= 65535):
        print("puerto fuera de rango: usa 1024-65535", file=sys.stderr)
        return 2
    abrir = args.abrir and not args.sin_navegador

    if args.abrir and ya_abierto(args.port):
        print("CERBERUS ya esta en marcha")
        if abrir:
            webbrowser.open(f"http://{HOST}:{args.port}/")
        return 0

    try:
        import uvicorn
    except ImportError:
        print("falta uvicorn: pip install -r requirements.txt", file=sys.stderr)
        return 1

    from security import ui_token  # noqa: E402  (necesita src/ui en sys.path)

    token_path = ROOT / "runs" / ".ui_token"
    ui_token()  # asegura que existe antes de aceptar peticiones
    print(f"CERBERUS UI -> http://{HOST}:{args.port}")
    print(f"token de sesion: {token_path}")
    print("abre la raiz en el navegador para recibir la cookie; Ctrl+C para parar")
    if abrir:
        threading.Thread(target=abrir_cuando_conteste, args=(args.port,), daemon=True).start()
    uvicorn.run("ui.main:app", host=HOST, port=args.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
