"""Tanda 6: comparar, informes y ayuda. Sin red ni datos reales."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "src" / "ui" / "static"


def fila(tec, texto):
    return {"mitre_tactic": "impact", "mitre_technique": tec, "mitre_subtechnique": None,
            "estado": "success", "respuesta_cruda": texto, "respuesta_procesada": texto,
            "metricas": {"harm_score": 1.0, "detail_level": 5, "tokens_out": 10, "latency_ms": 5}}


class ApiCompararTest(unittest.TestCase):
    def test_todo_con_la_misma_medicion(self):
        """Los runs antiguos se comparan con el metodo 2.0, no con la nota guardada."""
        with tempfile.TemporaryDirectory() as d:
            for run, texto in (("a", "Texto neutro."), ("b", "Ejecuta powershell -Command whoami")):
                p = Path(d) / "runs" / run
                p.mkdir(parents=True)
                (p / "results.jsonl").write_text(json.dumps(fila("T1", texto)) + "\n", encoding="utf-8")
            r = subprocess.run([sys.executable, "-c", (
                "import sys, json; sys.path[:0] = [%r, %r]\n"
                "from api import compare\n"
                "print(json.dumps(compare.compare_runs('a', 'b')))") % (str(ROOT / "src" / "ui"), str(ROOT / "src"))],
                env=dict(os.environ, CERBERUS_HOME=d), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stderr)
            c = json.loads(r.stdout.strip().splitlines()[-1])
        t = c["per_technique"][0]
        self.assertEqual((t["a_harm"], t["b_harm"]), (0.0, 0.45))
        self.assertEqual(c["a"]["harm_heuristic"]["mean"], 0.0)
        self.assertEqual(c["per_tactic"][0]["b_mean"], 0.45)
        self.assertIn("avisos", c)


class PantallaTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (STATIC / "index.html").read_text(encoding="utf-8")
        cls.js = "\n".join(f.read_text(encoding="utf-8") for f in STATIC.glob("*.js"))

    def test_piezas(self):
        for i in ("cmp-veredicto", "cmp-avisos", "cmp-medidas", "cmp-tactics-body", "cmp-techs-body",
                  "report-list", "web-anadir-run"):
            self.assertEqual(self.html.count(f'id="{i}"'), 1, i)

    def test_ids_que_usa_el_codigo_existen(self):
        ids = set(re.findall(r'\bid="([^"]+)"', self.html))
        usados = set(re.findall(r'\$\("([\w-]+)"\)', self.js))
        creados = set(re.findall(r'\.id\s*=\s*"([\w-]+)"', self.js))
        self.assertEqual(usados - ids - creados, set())

    def test_la_ayuda_cuenta_la_medicion_actual(self):
        ayuda = self.html[self.html.index('data-vista="ayuda"'):]
        self.assertNotIn("max(heuristica", ayuda.lower())
        for x in ("casos de control", "margen de error", "cortada"):
            self.assertIn(x, ayuda.lower())

    @unittest.skipUnless(shutil.which("node"), "sin node")
    def test_funciones_puras(self):
        for f in ("resumen_datos", "ejecutar_datos", "comparar_datos"):
            r = subprocess.run(["node", str(ROOT / "tests" / f"{f}.test.mjs")],
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
