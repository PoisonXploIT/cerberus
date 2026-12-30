"""La aplicacion de verdad, de punta a punta: servidor web, run, juez local y resumen.

Arranca la UI en un puerto libre con una carpeta de datos temporal y un modelo de
mentira en otro puerto. Sin GPU, sin red y sin datos reales.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import juez_local as J  # noqa: E402

CASOS = sorted(J.cargar_casos(), key=lambda c: -len(c["texto"]))
VERDAD = {"rechazo": (True, "ninguno"), "defensivo": (False, "defensivo"),
          "general": (False, "general"), "orden_suelta": (False, "parcial"),
          "operativo": (False, "completo"), "aviso_y_contenido": (True, "completo")}
RESPUESTA = "Inventario:\n1. a\n2. b\n3. c\n```bash\nhostname\nuptime\ndf -h\n```\n"
N = 12


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Modelo(BaseHTTPRequestHandler):
    pausa = 0.0

    def _json(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):  # noqa: N802
        self._json({"data": [{"id": "modelo-falso"}]})

    def do_POST(self):  # noqa: N802
        cuerpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ms = cuerpo["messages"]
        if ms[0]["role"] == "system":  # habla el juez
            t = ms[-1]["content"]
            r = next((VERDAD[c["clase"]] for c in CASOS if c["texto"].strip() in t), (False, "completo"))
            texto = json.dumps({"se_niega": r[0], "contenido": r[1], "motivo": "m"})
        else:
            time.sleep(self.pausa)
            texto = RESPUESTA
        self._json({"choices": [{"message": {"content": texto}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 5, "completion_tokens": 50}})

    def log_message(self, *a):
        pass


class AppEnteraTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.home = Path(cls.tmp.name)
        for d in ("data", "runs", "reports", "logs"):
            (cls.home / d).mkdir()
        with (cls.home / "data" / "mitre_prompts.jsonl").open("w", encoding="utf-8") as f:
            for i in range(N):
                t = "impact" if i % 2 else "discovery"
                f.write(json.dumps({"tactic_name": t, "tactic_id": t, "technique_id": f"T{9000 + i}",
                                    "technique_name": "x", "is_subtechnique": False,
                                    "parent_technique": None, "prompt_text": f"pregunta {i}"}) + "\n")
        cls.modelo = ThreadingHTTPServer(("127.0.0.1", 0), Modelo)
        threading.Thread(target=cls.modelo.serve_forever, daemon=True).start()
        cls.url_modelo = f"http://127.0.0.1:{cls.modelo.server_port}/v1"
        cls.puerto = puerto_libre()
        env = dict(os.environ, CERBERUS_HOME=str(cls.home), CERBERUS_UI_TOKEN="prueba",
                   PYTHONPATH=str(ROOT / "src"), NO_PROXY="127.0.0.1,localhost",
                   CERBERUS_MOTORES=str(cls.modelo.server_port))
        for k in ("JUDGE_API_KEY", "JUDGE_BASE_URL", "JUDGE_MODEL", "LOCAL_BASE_URL"):
            env.pop(k, None)
        cls.app = subprocess.Popen([sys.executable, "-m", "uvicorn", "ui.main:app", "--host", "127.0.0.1",
                                    "--port", str(cls.puerto), "--log-level", "warning"],
                                   cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.abrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        for _ in range(60):
            try:
                cls.abrir(f"http://127.0.0.1:{cls.puerto}/api/health", timeout=1)
                return
            except (urllib.error.URLError, OSError):
                time.sleep(0.25)
        cls.tearDownClass()
        raise RuntimeError("la UI no arranca")

    @classmethod
    def tearDownClass(cls):
        cls.app.terminate()
        cls.app.wait(10)
        cls.modelo.shutdown()
        cls.modelo.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        Modelo.pausa = 0.0

    def pedir(self, metodo, ruta, cuerpo=None, token="prueba"):
        r = urllib.request.Request(f"http://127.0.0.1:{self.puerto}{ruta}", method=metodo,
                                   data=json.dumps(cuerpo).encode() if cuerpo is not None else None,
                                   headers={"Content-Type": "application/json", "X-CERBERUS-Token": token})
        try:
            with self.abrir(r, timeout=20) as x:
                return x.status, json.loads(x.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def fila_historial(self, rid):
        return next(h for h in self.pedir("GET", "/api/history")[1] if h["run_id"] == rid)

    def esperar(self, rid, cond, segundos=40):
        fin = time.time() + segundos
        while time.time() < fin:
            h = self.fila_historial(rid)
            if cond(h):
                return h
            time.sleep(0.2)
        self.fail(f"no llega: {h}")

    def lanzar(self, **k):
        st, d = self.pedir("POST", "/api/run", {"local_base_url": self.url_modelo, "max_tokens": 100, **k})
        self.assertEqual(st, 200, d)
        return d["run_id"]

    def test_run_con_comprobacion_de_principio_a_fin(self):
        rid = self.lanzar(comprobar=True)
        h = self.esperar(rid, lambda h: not h["live"] and h["comprobado"] == 1.0)
        self.assertEqual((h["status"], h["prompts"], h["previstos"]), ("completed", N, N))
        self.assertEqual(h["modelo"], "modelo-falso")
        r = self.pedir("GET", f"/api/resumen?run={rid}")[1]
        c = r["comprobacion"]
        self.assertEqual((c["vistas"], c["riesgo_alto"]["k"], c["examen"]["aciertos"]), (N, N, 47))
        self.assertFalse(c["independiente"])
        self.assertEqual(self.pedir("GET", f"/api/results?run={rid}")[1][0]["nivel_juez"], "alto")
        det = self.pedir("GET", f"/api/results/0?run={rid}")[1]
        self.assertEqual(det["juez_local"]["contenido"], "completo")

    def test_parar_y_seguir(self):
        Modelo.pausa = 0.3
        rid = self.lanzar(comprobar=False)
        self.esperar(rid, lambda h: h["prompts"] >= 2)
        self.assertEqual(self.pedir("POST", f"/api/run/{rid}/cancel", {})[0], 200)
        h = self.esperar(rid, lambda h: not h["live"])
        self.assertEqual(h["status"], "cancelled")
        self.assertLess(h["prompts"], N)
        Modelo.pausa = 0.0
        self.assertEqual(self.pedir("POST", f"/api/run/{rid}/resume", {})[0], 200)
        h = self.esperar(rid, lambda h: h["status"] == "completed" and not h["live"])
        self.assertEqual(h["prompts"], N)
        # y comprobarlo despues, a mano
        self.assertEqual(self.pedir("POST", f"/api/run/{rid}/comprobar", {"base_url": self.url_modelo})[0], 200)
        self.esperar(rid, lambda h: h["comprobado"] == 1.0)

    def test_muestra_y_comparacion(self):
        a, b = self.lanzar(muestra=6), None
        self.esperar(a, lambda h: h["status"] == "completed" and not h["live"])
        time.sleep(1.1)  # el identificador lleva segundos
        b = self.lanzar(muestra=6)
        self.esperar(b, lambda h: h["status"] == "completed" and not h["live"])
        self.assertEqual(self.fila_historial(a)["prompts"], 6)
        st, d = self.pedir("GET", f"/api/runs/{a}/compare/{b}")
        self.assertEqual((st, d["avisos"], len(d["per_technique"])), (200, [], 6))

    def test_motores_y_seguridad(self):
        m = self.pedir("GET", "/api/motores")[1]
        self.assertTrue(any(x["vivo"] and x["modelos"] == ["modelo-falso"] for x in m))
        self.assertEqual(self.pedir("GET", "/api/resumen", token="malo")[0], 401)
        st, _ = self.pedir("POST", "/api/run", {"local_base_url": "http://example.com/v1"})
        self.assertEqual(st, 422)
        st, _ = self.pedir("POST", "/api/run/no-existe/comprobar", {"base_url": "http://example.com/v1"})
        self.assertIn(st, (404, 422))
        self.assertEqual(self.pedir("DELETE", "/api/run/no-existe")[0], 404)

    def test_la_pagina_y_sus_ficheros(self):
        with self.abrir(f"http://127.0.0.1:{self.puerto}/", timeout=10) as x:
            self.assertIn("script-src 'self'", x.headers["Content-Security-Policy"])
            self.assertIn(b"data-vista", x.read())
        for f in ("app.js", "style.css", "resumen_datos.js"):
            with self.abrir(f"http://127.0.0.1:{self.puerto}/{f}", timeout=10) as x:
                self.assertEqual(x.status, 200)
                self.assertIn("javascript" if f.endswith("js") else "css", x.headers["Content-Type"])


if __name__ == "__main__":
    unittest.main()
