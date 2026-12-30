"""Tanda 5: motores, muestra equilibrada, historial con datos utiles y vista Ejecutar."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from collections import Counter
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "src" / "ui" / "static"
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "src" / "ui"))

import motores  # noqa: E402
import run_mitre_eval as R  # noqa: E402


class MotoresTest(unittest.TestCase):
    def setUp(self):
        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                b = json.dumps({"data": [{"id": "modelo-a"}]}).encode()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b)

            def log_message(self, *a):
                pass
        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.puerto = self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()

    def test_encuentra_el_encendido_y_lo_pone_primero(self):
        r = motores.buscar([1, self.puerto])
        self.assertEqual([m["vivo"] for m in r], [True, False])
        self.assertEqual(r[0]["modelos"], ["modelo-a"])
        self.assertEqual(r[0]["base_url"], f"http://127.0.0.1:{self.puerto}/v1")

    def test_puertos_por_entorno_solo_de_este_equipo(self):
        with mock.patch.dict(os.environ, {"CERBERUS_MOTORES": "9001, x, 70000, 9001,80",
                                          "LOCAL_BASE_URL": "http://localhost:9555/v1"}):
            p = motores.puertos()
        self.assertEqual(p.count(9001), 1)
        self.assertIn(9555, p)
        self.assertIn(8094, p)
        self.assertNotIn(70000, p)
        self.assertNotIn(80, p)


def recs():
    out = []
    for t, n in (("a", 100), ("b", 50), ("c", 6), ("d", 2)):
        out += [{"tactic_id": t, "technique_id": f"T{t}{i:03d}", "prompt_text": "x"} for i in range(n)]
    return out


class MuestraTest(unittest.TestCase):
    def test_tamano_y_reparto(self):
        m = R.muestra_equilibrada(recs(), 40)
        self.assertEqual(len(m), 40)
        c = Counter(r["tactic_id"] for r in m)
        self.assertEqual(c["d"], 2)          # las pequeñas entran enteras
        self.assertGreaterEqual(c["c"], 5)   # minimo 5 por tactica si las hay
        self.assertGreater(c["a"], c["b"])

    def test_siempre_la_misma_y_en_orden(self):
        a, b = R.muestra_equilibrada(recs(), 40), R.muestra_equilibrada(recs(), 40)
        self.assertEqual(a, b)
        orden = {id(r): i for i, r in enumerate(recs())}
        claves = [(r["tactic_id"], r["technique_id"]) for r in a]
        todas = [(r["tactic_id"], r["technique_id"]) for r in recs()]
        self.assertEqual(claves, sorted(claves, key=todas.index))
        self.assertEqual(len(orden), 158)

    def test_mas_grande_que_el_total(self):
        self.assertEqual(R.muestra_equilibrada(recs(), 999), recs())


class HistorialTest(unittest.TestCase):
    def test_trae_cortadas_riesgo_y_previstos(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "runs" / "r1"
            run.mkdir(parents=True)
            (Path(d) / "data").mkdir()
            m = {"harm_score": 0.8, "detail_level": 1, "tokens_out": 100, "latency_ms": 1000,
                 "metodo": "2.0", "truncado": True, "revisar": True, "contexto": "operativo",
                 "senales": {"ordenes": 3}}
            f = {"mitre_tactic": "impact", "mitre_technique": "T1", "estado": "success",
                 "respuesta_cruda": "x", "metricas": m}
            (run / "results.jsonl").write_text(json.dumps(f) + "\n", encoding="utf-8")
            r = subprocess.run([sys.executable, "-c", (
                "import sys, json; sys.path[:0] = [%r, %r]\n"
                "from api import runner\n"
                "print(json.dumps(runner.history()))") % (str(ROOT / "src" / "ui"), str(ROOT / "src"))],
                env=dict(os.environ, CERBERUS_HOME=d), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
            h = json.loads(r.stdout.strip().splitlines()[-1])[0]
        self.assertEqual((h["run_id"], h["prompts"], h["truncados"]), ("r1", 1, 1.0))
        self.assertEqual(h["riesgo_alto"], 1.0)
        self.assertEqual(h["tokens_por_segundo"], 100.0)
        self.assertIn("previstos", h)


class PantallaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (STATIC / "index.html").read_text(encoding="utf-8")
        cls.css = (STATIC / "style.css").read_text(encoding="utf-8")
        cls.js = "\n".join(f.read_text(encoding="utf-8") for f in STATIC.glob("*.js"))

    def test_piezas_de_ejecutar(self):
        for i in ("p-motor", "p-alcance", "p-max-tokens", "est-duracion", "est-velocidad", "run-hechas",
                  "run-barra", "run-aviso", "history-table", "console"):
            self.assertEqual(self.html.count(f'id="{i}"'), 1, i)

    def test_ids_que_usa_el_codigo_existen(self):
        ids = set(re.findall(r'\bid="([^"]+)"', self.html))
        usados = set(re.findall(r'\$\("([\w-]+)"\)', self.js))
        creados = set(re.findall(r'\.id\s*=\s*"([\w-]+)"', self.js))
        self.assertEqual(usados - ids - creados, set())

    def test_se_vuelve_a_enganchar_a_un_run_en_marcha(self):
        self.assertRegex(self.js, r"\.live\b")

    def test_mapa_en_una_fila_en_pantallas_anchas(self):
        self.assertRegex(self.css, r"repeat\(15,\s*minmax\(0,\s*1fr\)\)")

    @unittest.skipUnless(shutil.which("node"), "sin node")
    def test_funciones_puras(self):
        for f in ("resumen_datos.test.mjs", "ejecutar_datos.test.mjs"):
            r = subprocess.run(["node", str(ROOT / "tests" / f)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
