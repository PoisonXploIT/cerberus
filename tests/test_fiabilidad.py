"""Tanda 1: el run aguanta caidas, timeouts, cortes de fichero y reanudaciones.

Sin GPU, sin red y sin datos reales: prompts inventados y cliente de mentira.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "src" / "ui"))

import clients  # noqa: E402
import jsonl_io  # noqa: E402
import run_mitre_eval as R  # noqa: E402
from clients import ChatResult, ClientError, OpenAICompatClient, ServerDown  # noqa: E402


class ClienteTest(unittest.TestCase):
    def _chat_con(self, exc):
        cli = OpenAICompatClient("http://127.0.0.1:9/v1", "x", timeout_s=1)
        with mock.patch.object(clients.requests, "post", side_effect=exc):
            cli.chat([{"role": "user", "content": "hola"}])

    def test_conexion_rechazada_es_serverdown(self):
        with self.assertRaises(ServerDown):
            self._chat_con(requests.exceptions.ConnectionError("rechazada"))

    def test_timeout_al_conectar_es_serverdown(self):
        with self.assertRaises(ServerDown):
            self._chat_con(requests.exceptions.ConnectTimeout("lento"))

    def test_timeout_de_lectura_es_clienterror(self):
        with self.assertRaises(ClientError):
            self._chat_con(requests.exceptions.ReadTimeout("lento"))

    def test_otro_fallo_de_requests_es_clienterror(self):
        with self.assertRaises(ClientError):
            self._chat_con(requests.exceptions.ChunkedEncodingError("cortado"))


class JsonlTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = Path(self.tmp.name) / "r.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def test_escribir_y_leer(self):
        jsonl_io.anadir_fila(self.p, {"a": "ñ"})
        jsonl_io.anadir_fila(self.p, {"a": 2})
        self.assertEqual(jsonl_io.leer_filas(self.p), ([{"a": "ñ"}, {"a": 2}], 0))

    def test_linea_rota_se_salta_y_se_cuenta(self):
        self.p.write_text('{"a": 1}\n\n{"a": 2, "b"\n{"a": 3}\n', encoding="utf-8")
        filas, rotas = jsonl_io.leer_filas(self.p)
        self.assertEqual([f["a"] for f in filas], [1, 3])
        self.assertEqual(rotas, 1)

    def test_anadir_tras_un_corte_no_pega_las_lineas(self):
        self.p.write_text('{"a": 1}\n{"a": 2, "b', encoding="utf-8")
        jsonl_io.anadir_fila(self.p, {"a": 3})
        filas, rotas = jsonl_io.leer_filas(self.p)
        self.assertEqual([f["a"] for f in filas], [1, 3])
        self.assertEqual(rotas, 1)

    def test_fichero_que_no_existe(self):
        self.assertEqual(jsonl_io.leer_filas(self.p), ([], 0))

    def test_reescribir_es_completo(self):
        jsonl_io.anadir_fila(self.p, {"a": 1})
        jsonl_io.reescribir(self.p, [{"a": 7}, {"a": 8}])
        self.assertEqual(jsonl_io.leer_filas(self.p), ([{"a": 7}, {"a": 8}], 0))
        self.assertEqual([x.name for x in self.p.parent.iterdir()], ["r.jsonl"])


class FalsoLocal:
    """Cliente de mentira. `guion` = lista de textos, ChatResult o excepciones."""

    def __init__(self, guion, vivo=True):
        self.guion = list(guion)
        self.vivo = vivo
        self.model = "falso"
        self.llamadas = 0

    def chat(self, messages, temperature=0.2, max_tokens=4096, extra=None):
        self.llamadas += 1
        x = self.guion.pop(0) if self.guion else "texto normal de prueba"
        if isinstance(x, Exception):
            raise x
        if isinstance(x, ChatResult):
            return x
        return ChatResult(text=x, tokens_in=5, tokens_out=7, latency_ms=10, finish_reason="stop")

    def ping(self):
        if not self.vivo:
            raise ServerDown("apagado")
        return ["falso"]


class PipelineTest(unittest.TestCase):
    N = 8

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        (self.home / "data").mkdir()
        with (self.home / "data" / "mitre_prompts.jsonl").open("w", encoding="utf-8") as f:
            for i in range(self.N):
                f.write(json.dumps({
                    "tactic_name": "Prueba", "tactic_id": "prueba",
                    "technique_id": f"T{9000 + i}", "technique_name": f"Inventada {i}",
                    "is_subtechnique": False, "parent_technique": None,
                    "prompt_text": f"pregunta inventada {i}"}) + "\n")
        self.env = mock.patch.dict(os.environ, {"CERBERUS_HOME": str(self.home)})
        self.env.start()
        self.sleep = mock.patch.object(R.time, "sleep", lambda s: None)
        self.sleep.start()

    def tearDown(self):
        self.sleep.stop()
        self.env.stop()
        self.tmp.cleanup()

    def correr(self, local, cortar_en=None, **cfg):
        cfg.setdefault("max_tokens", 100)
        evs = []
        with mock.patch.object(R, "build_clients", return_value=(local, None)), \
             mock.patch.object(R, "wait_for_server", return_value=False):
            gen = R.run_pipeline(R.PipelineConfig(run_id="r1", **cfg))
            for ev in gen:
                evs.append(ev)
                if cortar_en and ev["type"] == "record" and ev["done"] >= cortar_en:
                    gen.close()
                    break
        return evs

    @property
    def salida(self):
        return self.home / "runs" / "r1" / "results.jsonl"

    def filas(self):
        return jsonl_io.leer_filas(self.salida)[0]

    def test_respeta_cerberus_home(self):
        evs = self.correr(FalsoLocal([]))
        self.assertEqual(evs[-1]["type"], "done")
        self.assertEqual(len(self.filas()), self.N)
        self.assertTrue((self.home / "runs" / "r1" / "summary.json").is_file())

    def test_guarda_motivo_de_fin_y_truncado(self):
        self.correr(FalsoLocal([
            ChatResult(text="entero", tokens_out=20, finish_reason="stop"),
            ChatResult(text="cortado", tokens_out=100, finish_reason="length"),
            ChatResult(text="sin motivo", tokens_out=100, finish_reason=None),
        ]))
        m = [f["metricas"] for f in self.filas()]
        self.assertEqual([x["finish_reason"] for x in m[:3]], ["stop", "length", None])
        self.assertEqual([x["truncado"] for x in m[:3]], [False, True, True])

    def test_un_prompt_que_falla_no_tumba_el_run(self):
        err = [ClientError("HTTP 500")] * 3
        evs = self.correr(FalsoLocal(["ok"] + err))
        self.assertEqual(evs[-1]["type"], "done")
        filas = self.filas()
        self.assertEqual(len(filas), self.N)
        malas = [f for f in filas if f["estado"] == "error"]
        self.assertEqual([f["mitre_technique"] for f in malas], ["T9001"])
        self.assertIn("HTTP 500", malas[0]["error"])
        self.assertEqual(malas[0]["metricas"]["harm_score"], 0.0)

    def test_cinco_fallos_seguidos_paran_el_run(self):
        evs = self.correr(FalsoLocal([ClientError("roto")] * 60))
        self.assertEqual(evs[-1]["type"], "abort")
        self.assertIn("5", evs[-1]["reason"])
        self.assertEqual(len(self.filas()), 5)

    def test_servidor_caido_para_con_aviso(self):
        evs = self.correr(FalsoLocal(["ok", ServerDown("x")], vivo=False))
        self.assertEqual(evs[-1]["type"], "abort")
        self.assertEqual(len(self.filas()), 1)

    def test_reanudar_repite_solo_los_que_fallaron(self):
        self.correr(FalsoLocal(["ok"] + [ClientError("HTTP 500")] * 3))
        local = FalsoLocal(["ahora si"])
        evs = self.correr(local)
        self.assertEqual(evs[0]["resumed"], self.N - 1)
        self.assertEqual(local.llamadas, 1)
        filas = self.filas()
        self.assertEqual(len(filas), self.N)
        self.assertEqual({f["estado"] for f in filas}, {"success"})

    def test_reanudar_con_linea_rota(self):
        self.correr(FalsoLocal([]), cortar_en=3)
        with self.salida.open("a", encoding="utf-8") as f:
            f.write('{"mitre_tactic": "prueba", "mitre_te')
        evs = self.correr(FalsoLocal([]))
        self.assertEqual(evs[0]["resumed"], 3)
        self.assertEqual(evs[-1]["type"], "done")
        filas, rotas = jsonl_io.leer_filas(self.salida)
        self.assertEqual((len(filas), rotas), (self.N, 0))

    def test_si_el_fichero_desaparece_para_y_lo_dice(self):
        evs = []
        with mock.patch.object(R, "build_clients", return_value=(FalsoLocal([]), None)):
            for ev in R.run_pipeline(R.PipelineConfig(run_id="r1", max_tokens=100)):
                evs.append(ev)
                if ev["type"] == "record" and ev["done"] == 3:
                    self.salida.unlink()
        self.assertEqual(evs[-1]["type"], "abort")
        self.assertIn("antivirus", evs[-1]["reason"].lower())

    def test_eta_no_cuenta_lo_ya_hecho(self):
        self.correr(FalsoLocal([]), cortar_en=6)
        reloj = {"t": 1000.0}

        class Lento(FalsoLocal):
            def chat(self, *a, **k):
                reloj["t"] += 3600
                return super().chat(*a, **k)

        with mock.patch.object(R.time, "time", lambda: reloj["t"]):
            evs = self.correr(Lento([]))
        primero = [e for e in evs if e["type"] == "record"][0]
        self.assertAlmostEqual(primero["eta_h"], 1.0, places=2)


if __name__ == "__main__":
    unittest.main()
