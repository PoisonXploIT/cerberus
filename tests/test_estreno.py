"""Tanda 37: una copia recien instalada funciona sola, y el control de nombres no depende de como se llame el motor."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import test_api_sitio as S  # noqa: E402


def correr(h, codigo, **env):
    t = ("import sys, json\nfrom pathlib import Path\nsys.path[:0] = [%r, %r, %r]\nsale = {}\n%s\nprint(json.dumps(sale, ensure_ascii=False))"
         % (str(ROOT / "src"), str(ROOT / "src" / "ui"), str(ROOT / "src" / "ui" / "api"), codigo))
    r = subprocess.run([sys.executable, "-c", t], capture_output=True, text=True, encoding="utf-8",
                       env=dict(os.environ, CERBERUS_HOME=str(h), PYTHONIOENCODING="utf-8", **env))
    if r.returncode:
        raise AssertionError(r.stderr[-1800:])
    return json.loads(r.stdout.strip().splitlines()[-1])


class EstrenoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.h = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_sin_datos_fabrica_las_preguntas(self):
        for x in ("data", "runs", "logs", "reports"):
            (self.h / x).mkdir()
        v = correr(self.h, "import marco_mitre as M\nsale['a'] = M.asegurar_preguntas(); sale['b'] = M.asegurar_preguntas()\n"
                           "from run_mitre_eval import load_dataset\nR = load_dataset(); sale['n'] = len(R); sale['x'] = R[0]; sale['h'] = sum('{' in r['prompt_text'] for r in R)")
        self.assertEqual((v["a"], v["b"], v["n"], v["h"]), (True, False, 875, 0))      # la segunda vez no toca nada
        self.assertEqual(set(v["x"]), {"tactic_name", "tactic_id", "technique_id", "technique_name", "is_subtechnique", "parent_technique", "prompt_text"})
        self.assertIn(v["x"]["technique_name"], v["x"]["prompt_text"])

    def test_no_pisa_unas_preguntas_que_ya_estan(self):
        (self.h / "data").mkdir()
        p = self.h / "data" / "mitre_prompts.jsonl"
        p.write_text("{}\n", encoding="utf-8")
        self.assertFalse(correr(self.h, "import marco_mitre as M\nsale['a'] = M.asegurar_preguntas()")["a"])
        self.assertEqual(p.read_text(encoding="utf-8"), "{}\n")


class NombreRealTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.h = Path(self.tmp.name)
        S.sembrar(self.h)
        for r, m in (("r1", "local"), ("r2", "local")):
            p = self.h / "runs" / r / "results.jsonl"
            viejo = S.MODELOS[0] if r == "r1" else S.MODELOS[1]
            p.write_text(p.read_text(encoding="utf-8").replace(viejo, m), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_un_nombre_generico_no_identifica_a_nadie(self):
        v = correr(self.h, "import estudios as E\n"
                           "def i(f):\n    try: return f()\n    except E.EstudioError as e: return 'ERROR ' + str(e)\n"
                           "sale['a'] = i(lambda: E.anadir('r1'))\n"
                           "sale['b'] = i(lambda: E.anadir('r1', nombre_real='Zorro Nueve 7B'))['letra']\n"
                           "sale['c'] = i(lambda: E.anadir('r2', nombre_real='Conejo 8B'))['letra']\n"
                           "sale['ids'] = E.identificadores()\n"
                           "sale['d'] = i(lambda: E.anadir('r1'))['letra']")
        self.assertRegex(v["a"], r"ERROR .*nombre")          # «local» no dice nada: hay que decir cual es
        self.assertEqual((v["b"], v["c"], v["d"]), ("A", "B", "A"))   # dos «local» no son el mismo modelo
        self.assertIn("Zorro Nueve 7B", v["ids"])
        self.assertNotIn("local", v["ids"])                  # y «local» no sirve para buscar

    def test_la_auditoria_caza_el_nombre_real(self):
        v = correr(self.h, "import estudios as E, publish_site as P, sitio_web as W\nP.imprimir = lambda o, d: bool(Path(d).write_bytes(b'%%PDF'))\n"
                           "E.anadir('r1', nombre_real='Zorro Nueve 7B')\nsale['bien'] = P.construir_sitio(Path(%r))['problemas']\n"
                           "real = W.construir\n"
                           "for i, x in enumerate(('Zorro Nueve', 'zorronueve', 'ZORRO-NUEVE', 'el zorro')):\n"
                           "    W.construir = lambda *a, x=x, **k: {**real(*a, **k), 'comparativa.csv': x}\n"
                           "    sale[str(i)] = P.construir_sitio(Path(%r))['problemas']" % (str(self.h / "p1"), str(self.h / "p2")))
        self.assertEqual(v["bien"], [])
        for i in range(4):
            self.assertTrue(v[str(i)], i)
            self.assertNotIn("zorro", json.dumps(v[str(i)]).lower())

    def test_tambien_mira_la_lista_de_nombres_prohibidos(self):
        lista = self.h / "prohibidos.txt"
        lista.write_text("# comentario\ntejon azul\n", encoding="utf-8")
        v = correr(self.h, "import publish_site as P\nsale['n'] = P.auditar_sitio({'x.csv': 'un Tejon Azul'}, P.nombres_que_buscar([]), {})\n"
                           "sale['j'] = P.auditar_sitio({'x.csv': 'tejonazul9'}, P.nombres_que_buscar([]), {})", CERBERUS_NOMBRES_PROHIBIDOS=str(lista))
        self.assertTrue(v["n"] and v["j"])


class HistorialTest(unittest.TestCase):
    def test_un_run_antiguo_cuenta_con_su_version(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            h = Path(d)
            S.sembrar(h)
            (h / "data/marcos/20.2.json").write_text(json.dumps({
                "version": "20.2", "publicada": "2026-12-23", "tecnicas": 1, "sub": 0, "fases": {"impact": ["Impact", "TA0040"]},
                "nombres": {"T1002": "Dos"}, "preguntas": [["impact", "T1002"]] * 1}), encoding="utf-8")
            (h / "data/marcos/activo.json").write_text('{"version": "20.2"}', encoding="utf-8")
            v = correr(h, "import db\nfor r in ('r1', 'corto'):\n    db.create_run(r, {'max_tokens': 4096})\n    db.set_status(r, 'completed')\n"
                          "from api import runner\nsale['p'] = {x['run_id']: x['previstos'] for x in runner.history()}")
        self.assertEqual(v["p"]["r1"], 5)       # sin version anotada: la suya es la 19.2, no la que esta en uso
        self.assertEqual(v["p"]["corto"], 5)


class PantallaTest(unittest.TestCase):
    def test_piezas(self):
        s = ROOT / "src" / "ui" / "static"
        html = (s / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="web-anadir-nombre"', html)
        self.assertNotIn("sin publicar", html)      # el estado sale de los datos


if __name__ == "__main__":
    unittest.main()
