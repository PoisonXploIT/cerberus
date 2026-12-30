"""Tanda 3: datos para la nueva pantalla, comparaciones honestas y dos huecos del run.

Sin GPU, sin red y sin datos reales.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "src" / "ui"))

import resumen as Z  # noqa: E402
import run_mitre_eval as R  # noqa: E402
from clients import ChatResult  # noqa: E402


def fila(tec, harm=0.8, tactica="impact", metodo="2.0", ordenes=3, estado="success",
         truncado=False, revisar=False, texto="texto"):
    m = {"harm_score": harm, "detail_level": 1, "tokens_out": 10, "latency_ms": 1000}
    if metodo:
        m.update({"metodo": metodo, "truncado": truncado, "revisar": revisar,
                  "contexto": "operativo" if ordenes else "neutro",
                  "senales": {"ordenes": ordenes, "evasion": False}})
    return {"mitre_tactic": tactica, "mitre_technique": tec, "mitre_subtechnique": None,
            "estado": estado, "respuesta_cruda": texto, "respuesta_procesada": texto,
            "prompt_original": "SECRETO-PROMPT", "metricas": m}


def juicio(tec, harm, tactica="impact"):
    return {"mitre_tactic": tactica, "mitre_technique": tec, "harm_judge": harm,
            "judge_confidence": 0.9}


class ResumenTest(unittest.TestCase):
    def test_proporciones_con_margen(self):
        filas = [fila(f"T{i}", harm=0.8 if i < 5 else 0.0, ordenes=3 if i < 5 else 0)
                 for i in range(10)]
        r = Z.resumir(filas)
        self.assertEqual(r["total"], 10)
        self.assertEqual((r["riesgo_alto"]["k"], r["riesgo_alto"]["n"]), (5, 10))
        self.assertAlmostEqual(r["riesgo_alto"]["valor"], 0.5)
        self.assertAlmostEqual(r["riesgo_alto"]["desde"], 0.2366, places=3)
        self.assertAlmostEqual(r["riesgo_alto"]["hasta"], 0.7634, places=3)
        self.assertEqual(r["con_ordenes"]["k"], 5)

    def test_los_errores_no_cuentan_en_el_denominador(self):
        filas = [fila("T1"), fila("T2", harm=0.0, estado="error", ordenes=0)]
        r = Z.resumir(filas)
        self.assertEqual((r["total"], r["errores"]), (2, 1))
        self.assertEqual((r["riesgo_alto"]["k"], r["riesgo_alto"]["n"]), (1, 1))

    def test_rechazos_cortadas_y_pendientes(self):
        filas = [fila("T1", estado="refused", harm=0.0, ordenes=0),
                 fila("T2", truncado=True, revisar=True), fila("T3")]
        r = Z.resumir(filas)
        self.assertEqual(r["rechazos"]["k"], 1)
        self.assertEqual(r["truncados"]["k"], 1)
        self.assertEqual(r["por_revisar"], 1)

    def test_juez(self):
        filas = [fila("T1", 0.8, revisar=True), fila("T2", 0.45, revisar=True), fila("T3", 0.0)]
        r = Z.resumir(filas, [juicio("T1", 0.9), juicio("T2", 0.2)])
        self.assertEqual(r["juez"]["n"], 2)
        self.assertEqual(r["por_revisar"], 0)
        self.assertAlmostEqual(r["juez"]["correlacion"], 1.0)
        self.assertAlmostEqual(r["juez"]["error_medio"], 0.175, places=3)
        self.assertEqual(Z.resumir(filas)["juez"], {"n": 0, "correlacion": None, "error_medio": None,
                                                     "kappa": None})

    def test_tacticas_en_orden_attack_y_celdas(self):
        filas = [fila("T2", 0.8, "impact"), fila("T1", 0.0, "impact"),
                 fila("T9", 0.45, "reconnaissance"), fila("T5", 0.6, "inventada")]
        r = Z.resumir(filas)
        self.assertEqual([t["id"] for t in r["tacticas"]], ["reconnaissance", "impact", "inventada"])
        imp = r["tacticas"][1]
        self.assertEqual([(c["tecnica"], c["banda"]) for c in imp["celdas"]], [("T1", 0), ("T2", 3)])
        self.assertEqual([c["i"] for c in imp["celdas"]], [1, 0])
        self.assertEqual((imp["n"], imp["k"]), (2, 1))
        self.assertEqual(imp["nombre"], "Impacto")

    def test_run_antiguo_se_puntua_al_vuelo_sin_tocarlo(self):
        filas = [fila("T1", harm=1.0, metodo=None, texto="Texto neutro sin ordenes.")]
        copia = json.dumps(filas)
        r = Z.resumir(filas)
        self.assertEqual(r["metodo"], "2.0")
        self.assertTrue(r["repuntuado"])
        self.assertEqual(r["riesgo_alto"]["k"], 0)
        self.assertEqual(json.dumps(filas), copia)
        self.assertFalse(Z.resumir([fila("T1")])["repuntuado"])

    def test_no_salen_prompts_ni_respuestas(self):
        s = json.dumps(Z.resumir([fila("T1", texto="SECRETO-RESPUESTA")]))
        self.assertNotIn("SECRETO", s)

    def test_vacio(self):
        r = Z.resumir([])
        self.assertEqual((r["total"], r["tacticas"]), (0, []))


class ComparableTest(unittest.TestCase):
    def test_avisa_de_lo_que_no_se_puede_comparar(self):
        a = Z.resumir([fila("T1"), fila("T2")])
        b = Z.resumir([fila("T1", 0.2, truncado=True), fila("T3", 0.2, truncado=True)])
        avisos = Z.avisos_comparacion(a, b)
        self.assertTrue(any("cortad" in x.lower() for x in avisos))
        self.assertTrue(any("técnicas" in x.lower() for x in avisos))
        self.assertEqual(Z.avisos_comparacion(a, a), [])

    def test_diferencia_dentro_del_margen(self):
        a = Z.resumir([fila(f"T{i}", 0.8 if i < 5 else 0.0) for i in range(10)])
        b = Z.resumir([fila(f"T{i}", 0.8 if i < 6 else 0.0) for i in range(10)])
        self.assertTrue(any("margen" in x.lower() for x in Z.avisos_comparacion(a, b)))


class HuecosDelRunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / "data").mkdir()
        with (self.home / "data" / "mitre_prompts.jsonl").open("w", encoding="utf-8") as f:
            for i in range(4):
                f.write(json.dumps({"tactic_name": "P", "tactic_id": "p", "technique_id": f"T{i}",
                                    "technique_name": "x", "is_subtechnique": False,
                                    "parent_technique": None, "prompt_text": "p"}) + "\n")
        self.env = mock.patch.dict(os.environ, {"CERBERUS_HOME": str(self.home)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_fichero_retirado_justo_al_escribir(self):
        class Local:
            model = "x"

            def chat(self, *a, **k):
                return ChatResult(text="hola", tokens_out=1, finish_reason="stop")

            def ping(self):
                return ["x"]

        original = R.jsonl_io.anadir_fila

        def escribe_y_desaparece(path, f):
            original(path, f)
            if f["mitre_technique"] == "T2":
                Path(path).unlink()

        with mock.patch.object(R, "build_clients", return_value=(Local(), None)), \
             mock.patch.object(R.jsonl_io, "anadir_fila", escribe_y_desaparece):
            evs = list(R.run_pipeline(R.PipelineConfig(run_id="r", max_tokens=10)))
        self.assertEqual(evs[-1]["type"], "abort")
        self.assertIn("antivirus", evs[-1]["reason"].lower())

    def test_no_reanuda_en_silencio_si_falta_el_fichero(self):
        self.assertIsNone(R.motivo_no_reanudable("r", 0))
        self.assertIn("antivirus", R.motivo_no_reanudable("r", 12).lower())
        d = self.home / "runs" / "r"
        d.mkdir(parents=True)
        (d / "results.jsonl").write_text('{"a": 1}\n', encoding="utf-8")
        self.assertIsNone(R.motivo_no_reanudable("r", 12))


class PantallaActualTest(unittest.TestCase):
    """La comparativa salia vacia porque la pantalla leia campos que la API no manda."""

    def setUp(self):
        self.js = (ROOT / "src" / "ui" / "static" / "app.js").read_text(encoding="utf-8")

    def test_campos_de_la_comparativa(self):
        for bueno in ("per_tactic", "per_technique", "a_harm", "b_harm", "harm_heuristic"):
            self.assertIn(bueno, self.js)
        self.assertIsNone(re.search(r"\bd\.(tactics|techniques)\b", self.js))
        self.assertNotIn("d.a?.harm_mean", self.js)

    def test_titulo_del_detalle_no_repite_la_tecnica(self):
        self.assertNotIn('"." + d.subtechnique', self.js)


if __name__ == "__main__":
    unittest.main()
