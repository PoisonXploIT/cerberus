"""Tanda 42: CERBERUS arranca sin consola (acceso directo de Windows) y abre el navegador solo cuando toca."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVE = ROOT / "scripts" / "ui_serve.py"

# Lanza ui_serve como lo deja pythonw (sin salida) y apunta que direcciones abriria.
ENVOLTORIO = """
import runpy, sys, webbrowser
abiertas = open(sys.argv[1], "a", buffering=1)
webbrowser.open = lambda u, *a, **k: abiertas.write(u + "\\n")
sin = sys.argv[2] == "1"
sys.argv = [sys.argv[3]] + sys.argv[4:]
if sin:
    sys.stdout = sys.stderr = None
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def puerto():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ArranqueTest(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.casa = Path(self.t.name)
        self.env = dict(os.environ, CERBERUS_HOME=str(self.casa), CERBERUS_KEY_FILE=str(self.casa / "k.key"))
        self.abiertas = self.casa / "abiertas.txt"
        self.puerto = puerto()
        self.procesos = []

    def tearDown(self):
        for p in self.procesos:
            if p.poll() is None:
                p.kill()
            p.wait(20)
        self.t.cleanup()

    def lanzar(self, *args, sin=True):
        p = subprocess.Popen([sys.executable, "-c", ENVOLTORIO, str(self.abiertas), "1" if sin else "0", str(SERVE),
                              "--port", str(self.puerto), *args], env=self.env, cwd=ROOT,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.procesos.append(p)
        return p

    def salud(self):
        directo = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _ in range(80):
            try:
                with directo.open(f"http://127.0.0.1:{self.puerto}/", timeout=2) as r:
                    return r.status
            except OSError:
                time.sleep(0.25)
        return None

    def vistas(self, n, espera=10):
        fin = time.time() + espera
        while time.time() < fin:
            v = self.abiertas.read_text().split() if self.abiertas.exists() else []
            if len(v) >= n:
                break
            time.sleep(0.2)
        return self.abiertas.read_text().split() if self.abiertas.exists() else []

    def test_sin_consola_arranca_y_abre_el_navegador(self):
        self.lanzar("--abrir")
        self.assertEqual(self.salud(), 200)
        self.assertEqual(self.vistas(1), [f"http://127.0.0.1:{self.puerto}/"])
        log = (self.casa / "logs" / "arranque.log").read_text(encoding="utf-8")
        self.assertIn("CERBERUS UI", log)
        # segundo clic en el acceso directo: solo abre la pagina
        self.assertEqual(self.lanzar("--abrir").wait(30), 0)
        self.assertEqual(len(self.vistas(2)), 2)

    def test_al_iniciar_sesion_no_abre_nada(self):
        self.lanzar("--abrir", "--sin-navegador")
        self.assertEqual(self.salud(), 200)
        time.sleep(1.5)
        self.assertEqual(self.vistas(1, 0.5), [])
        self.assertEqual(self.lanzar("--abrir", "--sin-navegador").wait(30), 0)
        self.assertEqual(self.vistas(1, 0.5), [])

    def test_con_consola_todo_sigue_igual(self):
        self.lanzar(sin=False)
        self.assertEqual(self.salud(), 200)
        self.assertEqual(self.vistas(1, 1), [])
        self.assertFalse((self.casa / "logs" / "arranque.log").exists())

    def test_el_instalador_lo_pide(self):
        l = json.loads((ROOT / "proyecto.json").read_text(encoding="utf-8"))["lanzar"]
        self.assertEqual(l["args"], ["--port", "8599", "--abrir"])
        self.assertEqual(l["callado"], ["--sin-navegador"])


if __name__ == "__main__":
    unittest.main()
