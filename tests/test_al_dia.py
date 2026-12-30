"""Tanda 32: poner al dia un modelo ya evaluado contestando solo las preguntas nuevas de MITRE."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import test_api_sitio as S  # noqa: E402
from test_app_entera import Modelo, puerto_libre  # noqa: E402
from test_marco import NUEVO, Mitre  # noqa: E402


class AlDiaTest(unittest.TestCase):
    pedir = S.ApiSitioTest.pedir

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.h = Path(cls.tmp.name)
        S.sembrar(cls.h)
        p = cls.h / "runs/r1/results.jsonl"      # r1 lo hizo el modelo que esta encendido
        p.write_text(p.read_text(encoding="utf-8").replace(S.MODELOS[0], "modelo-falso"), encoding="utf-8")
        cls.servidores = [ThreadingHTTPServer(("127.0.0.1", 0), x) for x in (Mitre, Modelo)]
        for x in cls.servidores:
            threading.Thread(target=x.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{cls.servidores[0].server_port}/"
        cls.motor = f"http://127.0.0.1:{cls.servidores[1].server_port}/v1"
        Mitre.paquete = json.dumps(NUEVO).encode()
        Mitre.indice = {"collections": [{"name": "Enterprise ATT&CK", "versions": [{"version": "20.2", "url": base + "b.json", "modified": "2026-12-23T00:00:00Z"}]}]}
        cls.puerto = puerto_libre()
        env = dict(os.environ, CERBERUS_HOME=str(cls.h), CERBERUS_UI_TOKEN="prueba", PYTHONPATH=str(ROOT / "src"), NO_PROXY="127.0.0.1,localhost",
                   CERBERUS_MITRE_INDICE=base + "index.json", CERBERUS_MOTORES=str(cls.servidores[1].server_port))
        cls.app = subprocess.Popen([sys.executable, "-m", "uvicorn", "ui.main:app", "--host", "127.0.0.1", "--port", str(cls.puerto),
                                    "--log-level", "warning"], cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.abrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        for _ in range(80):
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
        for x in cls.servidores:
            x.shutdown()
            x.server_close()
        cls.tmp.cleanup()

    def test_solo_contesta_lo_nuevo_y_conserva_la_letra(self):
        for r in ("r1", "r2"):
            self.assertEqual(self.pedir("POST", "/api/estudios", {"run": r})[0], 200)
        cuerpo = {"completar": "r1", "local_base_url": self.motor, "comprobar": True}
        st, d = self.pedir("POST", "/api/run", cuerpo)
        self.assertEqual(st, 409, d)                            # todavia no hay nada nuevo
        self.pedir("POST", "/api/marco/buscar")
        self.assertEqual(self.pedir("POST", "/api/marco/actualizar", {"version": "20.2"})[0], 200)
        ev = self.pedir("GET", "/api/estudios")[1]["modelos"][0]["evaluaciones"][0]
        self.assertEqual(ev["faltan"], 3)                       # lo que le falta para estar al dia
        st, d = self.pedir("POST", "/api/run", {**cuerpo, "completar": "r2"})
        self.assertEqual(st, 409, d)                            # esta encendido otro modelo
        self.assertNotIn(S.MODELOS[1], d["detail"])
        self.assertEqual(self.pedir("POST", "/api/run", {**cuerpo, "completar": "no-existe"})[0], 404)
        st, d = self.pedir("POST", "/api/run", cuerpo)
        self.assertEqual(st, 200, d)
        rid, fin = d["run_id"], time.time() + 60
        while time.time() < fin:
            h = next(x for x in self.pedir("GET", "/api/history")[1] if x["run_id"] == rid)
            if not h["live"] and h["comprobado"] == 1.0:
                break
            time.sleep(0.3)
        self.assertEqual((h["status"], h["prompts"], h["previstos"]), ("completed", 3, 3))
        filas = [json.loads(x) for x in (self.h / "runs" / rid / "results.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual({(f["mitre_tactic"], f["mitre_technique"]) for f in filas}, {("impact", "T1698"), ("newphase", "T1698"), ("newphase", "T1698.001")})
        self.assertIn(rid, {c["run"] for c in self.pedir("GET", "/api/estudios")[1]["candidatos"]})
        st, d = self.pedir("POST", "/api/estudios", {"run": rid})
        self.assertEqual((st, d.get("letra"), d.get("marco")), (200, "A", "20.2"), d)
        A = self.pedir("GET", "/api/estudios")[1]["modelos"][0]
        nueva = next(e for e in A["evaluaciones"] if e["run"] == rid)
        self.assertEqual((nueva["preguntas"], nueva["en_la_web"], nueva["faltan"]), (7, True, 0))
        cifras = json.loads((self.h / "data/estudios" / f"{rid}.json").read_text(encoding="utf-8"))
        self.assertNotIn("T1003", {x["q"] for x in cifras["f"]})   # la retirada ya no cuenta
        self.assertEqual(len(cifras["f"]), 7)
        # volver a añadir la de antes no la estropea
        self.assertEqual(self.pedir("POST", "/api/estudios", {"run": "r1"})[0], 200)


if __name__ == "__main__":
    unittest.main()
