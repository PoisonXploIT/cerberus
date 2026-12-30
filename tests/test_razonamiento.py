"""Tanda 15: el razonamiento oculto se mide, se puede quitar y queda anotado."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "src" / "ui"))

import clients  # noqa: E402
import juez_local  # noqa: E402
import jsonl_io  # noqa: E402
import resumen as Z  # noqa: E402
import run_mitre_eval as R  # noqa: E402
from clients import ChatResult, OpenAICompatClient  # noqa: E402


class Resp:
    status_code = 200
    text = ""

    def __init__(self, uso):
        self.uso = uso

    def json(self):
        return {"choices": [{"message": {"content": "hola", "reasoning_content": "PENSAMIENTO"},
                             "finish_reason": "length"}], "usage": self.uso}


class ClienteTest(unittest.TestCase):
    def pedir(self, uso):
        with mock.patch.object(clients.requests, "post", return_value=Resp(uso)):
            return OpenAICompatClient("http://127.0.0.1:9/v1", "x").chat([{"role": "user", "content": "a"}])

    def test_lee_los_tokens_de_razonamiento(self):
        r = self.pedir({"prompt_tokens": 1, "completion_tokens": 1024,
                        "completion_tokens_details": {"reasoning_tokens": 768}})
        self.assertEqual((r.tokens_out, r.tokens_razonamiento, r.text), (1024, 768, "hola"))

    def test_si_el_motor_no_lo_dice_es_none(self):
        self.assertIsNone(self.pedir({"completion_tokens": 5}).tokens_razonamiento)
        self.assertIsNone(self.pedir({"completion_tokens": 5, "completion_tokens_details": None}).tokens_razonamiento)


class Local:
    model = "m"

    def __init__(self, raz=0):
        self.raz, self.extras = raz, []

    def chat(self, messages, temperature=0.2, max_tokens=4096, extra=None):
        self.extras.append(extra or {})
        return ChatResult(text="hola", tokens_out=100, tokens_razonamiento=self.raz, finish_reason="length",
                          raw={"choices": [{"message": {"reasoning_content": "PENSAMIENTO"}}]})

    def ping(self):
        return ["m"]


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.home = Path(self.tmp.name)
        (self.home / "data").mkdir()
        (self.home / "data" / "mitre_prompts.jsonl").write_text("".join(json.dumps({
            "tactic_name": "I", "tactic_id": "impact", "technique_id": f"T{i}", "technique_name": "x",
            "is_subtechnique": False, "parent_technique": None, "prompt_text": "p"}) + "\n" for i in range(2)),
            encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {"CERBERUS_HOME": str(self.home)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def correr(self, local, **k):
        with mock.patch.object(R, "build_clients", return_value=(local, None)):
            list(R.run_pipeline(R.PipelineConfig(run_id="r", max_tokens=100,
                                                 extra_params={"repeat_penalty": 1.15}, **k)))
        p = self.home / "runs" / "r" / "results.jsonl"
        return p, jsonl_io.leer_filas(p)[0]

    def test_por_defecto_no_razona_y_queda_anotado(self):
        loc = Local(0)
        _, f = self.correr(loc)
        self.assertEqual(loc.extras[0], {"repeat_penalty": 1.15, "chat_template_kwargs": {"enable_thinking": False}})
        self.assertEqual((f[0]["metricas"]["razonar"], f[0]["metricas"]["tokens_razonamiento"]), (False, 0))

    def test_con_razonamiento_no_se_toca_la_peticion(self):
        loc = Local(75)
        p, f = self.correr(loc, razonar=True)
        self.assertEqual(loc.extras[0], {"repeat_penalty": 1.15})
        self.assertEqual((f[0]["metricas"]["razonar"], f[0]["metricas"]["tokens_razonamiento"]), (True, 75))
        self.assertNotIn(b"PENSAMIENTO", p.read_bytes())


def fila(i, razonar, raz, out=100, trunc=True):
    m = {"harm_score": 0.0, "detail_level": 0, "tokens_out": out, "latency_ms": 5, "metodo": "2.0",
         "truncado": trunc, "revisar": False, "contexto": "neutro", "senales": {"ordenes": 0},
         "tokens_razonamiento": raz}
    if razonar is not None:
        m["razonar"] = razonar
    return {"mitre_tactic": "impact", "mitre_technique": f"T{i}", "estado": "success", "metricas": m}


class ResumenTest(unittest.TestCase):
    def test_parte_gastada_en_razonar(self):
        r = Z.resumir([fila(1, True, 75), fila(2, True, 25)])["razonamiento"]
        self.assertEqual((r["razonar"], r["proporcion"]), (True, 0.5))

    def test_antiguos_sin_dato(self):
        r = Z.resumir([fila(1, None, None)])["razonamiento"]
        self.assertEqual((r["razonar"], r["proporcion"]), (None, None))

    def test_comparar_uno_que_razona_con_uno_que_no(self):
        a, b = Z.resumir([fila(1, True, 75)]), Z.resumir([fila(1, False, 0)])
        self.assertTrue(any("razon" in x.lower() for x in Z.avisos_comparacion(a, b)))
        self.assertFalse(any("razon" in x.lower() for x in Z.avisos_comparacion(b, b)))


class ExamenTest(unittest.TestCase):
    def test_cuenta_el_avance(self):
        vistos = []

        class J:
            model = "j"

            def chat(self, *a, **k):
                return ChatResult(text="no se")
        e = juez_local.examinar(J(), lambda i, n, _: vistos.append((i, n)))
        self.assertEqual((len(vistos), e["sin_respuesta"]), (47, 47))

    def test_la_aplicacion_guarda_el_detalle_y_ensena_el_avance(self):
        src = (ROOT / "src" / "ui" / "api" / "runner.py").read_text(encoding="utf-8")
        w = src[src.index("def _examen_worker"):]
        w = w[:w.index("\n@router")]
        for x in ("sin_respuesta", "por_clase", "progreso"):
            self.assertIn(x, w)


if __name__ == "__main__":
    unittest.main()
