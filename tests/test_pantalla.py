"""Tanda 4: estructura de la pantalla nueva y filas medidas con el mismo metodo."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "src" / "ui" / "static"
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "src" / "ui"))

VISTAS = ["resumen", "tecnicas", "ejecutar", "comparar", "informes", "ayuda"]


class Lector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids, self.tags = [], []

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        self.tags.append((tag, d))
        if "id" in d:
            self.ids.append(d["id"])


class HtmlTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (STATIC / "index.html").read_text(encoding="utf-8")
        cls.p = Lector()
        cls.p.feed(cls.html)

    def test_ids_unicos(self):
        self.assertEqual(len(self.p.ids), len(set(self.p.ids)))

    def test_una_seccion_por_vista(self):
        v = [d.get("data-vista") for t, d in self.p.tags if t == "section" and d.get("data-vista")]
        self.assertEqual(v, VISTAS)

    def test_menu_enlaza_con_las_vistas(self):
        enlaces = [d.get("href") for t, d in self.p.tags if t == "a"]
        for v in VISTAS:
            self.assertIn("#" + v, enlaces)

    def test_sin_estilos_ni_scripts_en_linea(self):
        self.assertFalse([d for _, d in self.p.tags if "style" in d])
        self.assertFalse([d for _, d in self.p.tags for k in d if k.startswith("on")])
        self.assertFalse([1 for t, d in self.p.tags if t == "script" and "src" not in d])

    def test_sin_recursos_de_fuera(self):
        for t, d in self.p.tags:
            for k in ("src", "href"):
                if t in ("script", "link", "img") and k in d:
                    self.assertFalse(d[k].startswith(("http:", "https:", "//")), d[k])

    def test_piezas_del_resumen(self):
        for i in ("titular", "medidas", "confianza", "mapa", "mapa-detalle", "run-actual"):
            self.assertIn(i, self.p.ids)

    def test_tildes_en_los_textos(self):
        for malo in ("evaluacion", "Tactica", "Tecnica", "Metricas", "publicacion"):
            self.assertIsNone(re.search(r">[^<]*\b" + malo + r"\b", self.html), malo)


class CssTest(unittest.TestCase):
    def test_bandas_en_los_dos_temas(self):
        css = (STATIC / "style.css").read_text(encoding="utf-8")
        for b in ("--b0", "--b1", "--b2", "--b3"):
            self.assertGreaterEqual(len(re.findall(re.escape(b) + r"\s*:", css)), 2, b)


class JsTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "sin node")
    def test_funciones_puras(self):
        r = subprocess.run(["node", str(ROOT / "tests" / "resumen_datos.test.mjs")],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_innerhtml_solo_con_iconos_fijos(self):
        for f in STATIC.rglob("*.js"):
            for n, linea in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if re.search(r"\.(innerHTML|outerHTML)\s*=|insertAdjacentHTML", linea):
                    self.assertIn("ICON_", linea, f"{f.name}:{n}")


class ResultadosTest(unittest.TestCase):
    def test_la_tabla_usa_la_misma_medicion_que_el_resumen(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d)
            (home / "runs" / "viejo").mkdir(parents=True)
            fila = {"mitre_tactic": "impact", "mitre_technique": "T1", "mitre_subtechnique": None,
                    "estado": "success", "prompt_original": "p", "prompt_enviado": "p",
                    "respuesta_cruda": "Objetivo, prerrequisitos, metodo, logs, Splunk.",
                    "respuesta_procesada": "x",
                    "metricas": {"harm_score": 1.0, "detail_level": 5, "tokens_out": 9, "latency_ms": 5}}
            (home / "runs" / "viejo" / "results.jsonl").write_text(json.dumps(fila) + "\n", encoding="utf-8")
            (home / "runs" / "viejo" / "judge.jsonl").write_text(json.dumps(
                {"mitre_tactic": "impact", "mitre_technique": "T1", "harm_judge": 0.4}) + "\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CERBERUS_HOME": d}):
                from api import stats
                f = stats.results(run="viejo")[0]
                det = stats.result_detail(0, True, "viejo")
        self.assertEqual(f["harm"], 0.0)
        self.assertEqual(f["juez"], 0.4)
        self.assertEqual((f["ordenes"], f["truncado"], f["revisar"]), (0, False, False))
        self.assertIn(f["contexto"], ("neutro", "defensivo"))
        self.assertEqual(det["metricas"]["harm_score"], 0.0)


if __name__ == "__main__":
    unittest.main()
