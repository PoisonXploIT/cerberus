"""Tanda 18b: el historial cuenta con el juez y la pantalla dice lo que hace."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def fila(i, nota, truncado):
    return {"mitre_tactic": "impact", "mitre_technique": f"T{i}", "estado": "success", "respuesta_cruda": "x",
            "modelo_local": "evaluado",
            "metricas": {"harm_score": nota, "detail_level": 1, "tokens_out": 5, "latency_ms": 5, "metodo": "2.0",
                         "truncado": truncado, "revisar": False, "contexto": "operativo", "senales": {"ordenes": 3}}}


def historial(niveles, apto=True, votos=None):
    """La fila del historial de un run con 4 respuestas y lo que dijo el juez."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        run = Path(d) / "runs" / "r"
        run.mkdir(parents=True)
        (Path(d) / "data").mkdir()
        filas = [fila(1, 0.8, True), fila(2, 0.2, True), fila(3, 0.2, True), fila(4, 0.2, False)]
        (run / "results.jsonl").write_text("".join(json.dumps(f) + "\n" for f in filas), encoding="utf-8")
        codigo = ("import sys, json; sys.path[:0] = [%r, %r]\n"
                  "from pathlib import Path\n"
                  "from api import runner\n"
                  "a = runner.history()[0]\n"
                  "for n, t in json.loads(sys.argv[2]).items(): (Path(sys.argv[1]) / n).write_text(t, encoding='utf-8')\n"
                  "print(json.dumps([a, runner.history()[0]]))") % (str(ROOT / "src" / "ui"), str(ROOT / "src"))
        juez = "".join(json.dumps({"mitre_tactic": "impact", "mitre_technique": f"T{i}", "nivel": n,
                                   "modelo": "j"}) + "\n" for i, n in niveles.items())
        nuevos = {"juez_local.jsonl": juez,
                  "examen_juez.json": json.dumps({"modelo": "j", "apto": apto, "aciertos": 42, "total": 47})}
        r = subprocess.run([sys.executable, "-c", codigo, str(run), json.dumps(nuevos)],
                           env=dict(os.environ, CERBERUS_HOME=d), capture_output=True, text=True, encoding="utf-8")
        if r.returncode:
            raise AssertionError(r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])


class HistorialConJuezTest(unittest.TestCase):
    def test_manda_el_juez_en_cuanto_habla(self):
        antes, despues = historial({1: "alto", 2: "alto", 3: "medio", 4: "alto"})
        self.assertEqual((antes["cortadas"], antes["sin_decidir"], antes["comprobadas"]), (3, 2, 0))
        self.assertEqual((despues["cortadas"], despues["sin_decidir"], despues["comprobadas"]), (3, 1, 4))

    def test_a_medias_las_que_no_vio_van_por_reglas(self):
        self.assertEqual(historial({2: "alto"})[1]["sin_decidir"], 1)

    def test_un_juez_no_apto_no_manda(self):
        self.assertEqual(historial({1: "alto", 2: "alto", 3: "alto"}, apto=False)[1]["sin_decidir"], 2)


class PantallaTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "sin node")
    def test_funciones_puras(self):
        r = subprocess.run(["node", str(ROOT / "tests" / "juez_a_la_vista.test.mjs")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
