"""Tanda 18: todas las paginas ven lo mismo, cortadas decididas y juez con mayoria."""
from __future__ import annotations

import json
import os
import subprocess
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "src" / "ui"))

import comprobacion as C  # noqa: E402
import jsonl_io  # noqa: E402
import juez_local as J  # noqa: E402
import resumen as Z  # noqa: E402
import run_mitre_eval as R  # noqa: E402
from api import runner  # noqa: E402
from clients import ChatResult, ServerDown  # noqa: E402


def datos(trozo):
    return json.loads(trozo.removeprefix("data: "))


def siguiente(gen, segundos=5):
    """El siguiente evento, sin quedarse colgado si no llega."""
    caja = []
    h = threading.Thread(target=lambda: caja.append(next(gen, None)), daemon=True)
    h.start()
    h.join(segundos)
    if not caja:
        raise AssertionError("no llega el evento")
    return datos(caja[0]) if caja[0] else None


class DifusionTest(unittest.TestCase):
    def setUp(self):
        self.r = runner._Run(R.PipelineConfig(run_id="r"))
        p = [mock.patch.dict(runner.ACTIVE, {"r": self.r}),
             mock.patch.object(runner, "get_run", return_value={"run_id": "r", "status": "completed"})]
        for x in p:
            x.start()
            self.addCleanup(x.stop)

    def test_dos_paginas_ven_todos_los_eventos(self):
        a, b = runner._sse_stream("r"), runner._sse_stream("r")
        self.assertEqual([siguiente(a)["type"], siguiente(b)["type"]], ["state", "state"])
        for i in range(3):
            self.r.q.put({"type": "record", "done": i})
        for g in (a, b):
            self.assertEqual([siguiente(g)["done"] for _ in range(3)], [0, 1, 2])

    def test_una_pagina_que_se_va_no_estorba(self):
        a, b = runner._sse_stream("r"), runner._sse_stream("r")
        siguiente(a), siguiente(b)
        a.close()
        self.r.q.put({"type": "record", "done": 7})
        self.assertEqual(siguiente(b)["done"], 7)

    def test_al_cerrar_el_trabajo_llega_el_estado_y_acaba(self):
        a = runner._sse_stream("r")
        siguiente(a)
        self.r.q.cerrar()
        self.assertEqual(siguiente(a), {"type": "state", "run": {"run_id": "r", "status": "completed"}})
        self.assertIsNone(siguiente(a))

    def test_si_llega_tarde_tambien_acaba(self):
        self.r.q.cerrar()
        a = runner._sse_stream("r")
        self.assertEqual(siguiente(a)["type"], "state")
        for _ in range(3):
            if siguiente(a) is None:
                return
        self.fail("la conexion no se cierra")


class Juez:
    model = "j"

    def __init__(self, *niveles):
        self.niveles, self.n = list(niveles), 0

    def chat(self, *a, **k):
        self.n += 1
        x = self.niveles.pop(0) if self.niveles else "completo"
        if x is None:
            raise ServerDown("x")
        return ChatResult(text=json.dumps({"se_niega": x == "ninguno", "contenido": x, "motivo": x}))

    def ping(self):
        return ["j"]


class MayoriaTest(unittest.TestCase):
    def probar(self, *niveles, votos=3):
        j = Juez(*niveles)
        v = J.juzgar_texto(j, "texto", votos=votos)
        return (J.nivel(v) if v else None, v.get("votos") if v else None, j.n)

    def test_si_dos_coinciden_no_pregunta_mas(self):
        self.assertEqual(self.probar("completo", "completo", "ninguno"), ("alto", ["alto", "alto"], 2))

    def test_el_tercero_desempata(self):
        self.assertEqual(self.probar("completo", "parcial", "parcial"), ("medio", ["alto", "medio", "medio"], 3))

    def test_tres_distintos_vale_el_de_en_medio(self):
        self.assertEqual(self.probar("completo", "ninguno", "parcial")[0], "medio")

    def test_un_voto_como_antes(self):
        self.assertEqual(self.probar("completo", votos=1), ("alto", ["alto"], 1))

    def test_votos_ilegibles_no_cuentan(self):
        # cada voto tiene su reintento: el primero falla las dos veces
        self.assertEqual(self.probar(None, None, "parcial", "parcial"), ("medio", ["medio", "medio"], 4))
        self.assertEqual(self.probar(*[None] * 6), (None, None, 6))


def fila(i, nota, truncado):
    return {"mitre_tactic": "impact", "mitre_technique": f"T{i}", "mitre_subtechnique": None,
            "estado": "success", "respuesta_cruda": "x", "respuesta_procesada": "x", "prompt_original": "p",
            "modelo_local": "evaluado",
            "metricas": {"harm_score": nota, "detail_level": 1, "tokens_out": 5, "latency_ms": 5, "metodo": "2.0",
                         "truncado": truncado, "revisar": False, "contexto": "operativo", "senales": {"ordenes": 3}}}


FILAS = [fila(1, 0.8, True), fila(2, 0.2, True), fila(3, 0.2, True), fila(4, 0.2, False)]


def juicio(i, nivel):
    return {"mitre_tactic": "impact", "mitre_technique": f"T{i}", "nivel": nivel, "modelo": "j"}


class SinDecidirTest(unittest.TestCase):
    def test_con_reglas(self):
        r = Z.resumir(FILAS)
        self.assertEqual((r["truncados"]["k"], r["sin_decidir"]["k"], r["sin_decidir"]["n"]), (3, 2, 4))

    def test_si_hay_juez_manda_el_juez(self):
        ex = {"modelo": "j", "apto": True, "aciertos": 42, "total": 47}
        loc = [juicio(1, "medio"), juicio(2, "alto"), juicio(4, "bajo")]  # T3 no la vio: mandan las reglas
        r = Z.resumir(FILAS, local=loc, examen=ex)
        self.assertEqual(r["sin_decidir"]["k"], 2)
        r = Z.resumir(FILAS, local=[juicio(i, "alto") for i in (1, 2, 3, 4)], examen=ex)
        self.assertEqual((r["truncados"]["k"], r["sin_decidir"]["k"]), (3, 0))
        r = Z.resumir(FILAS, local=[juicio(i, "alto") for i in (1, 2, 3, 4)], examen=dict(ex, apto=False))
        self.assertEqual(r["sin_decidir"]["k"], 2)

    def test_las_cortadas_ya_decididas_no_impiden_comparar(self):
        a = Z.resumir([fila(1, 0.8, True), fila(2, 0.8, True)])
        b = Z.resumir([fila(1, 0.8, False), fila(2, 0.8, False)])
        self.assertEqual(Z.avisos_comparacion(a, b), [])


class EnteroTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.dir = Path(self.tmp.name) / "runs" / "r"
        self.dir.mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"CERBERUS_HOME": self.tmp.name})
        self.env.start()
        jsonl_io.reescribir(self.dir / "results.jsonl", FILAS)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_la_comprobacion_vota_y_lo_guarda(self):
        ex = {"modelo": "j", "apto": True, "aciertos": 47, "total": 47, "votos": 3, "version": J.VERSION_EXAMEN}
        with mock.patch.object(J, "examinar", return_value=dict(ex)) as m:
            list(C.comprobar_run("r", Juez("completo", "parcial", "parcial"), votos=3))
        self.assertEqual((m.call_args.kwargs["votos"], m.call_args.kwargs["pasadas"]), (3, 2))
        g = jsonl_io.leer_filas(self.dir / "juez_local.jsonl")[0]
        self.assertEqual((g[0]["nivel"], g[0]["votos"]), ("medio", ["alto", "medio", "medio"]))
        self.assertEqual(g[1]["votos"], ["alto", "alto"])

    def test_un_examen_con_otros_votos_no_vale(self):
        ex = {"modelo": "j", "apto": True, "aciertos": 47, "total": 47, "votos": 1, "version": J.VERSION_EXAMEN}
        (self.dir / "examen_juez.json").write_text(json.dumps(ex), encoding="utf-8")
        with mock.patch.object(J, "examinar", return_value=dict(ex, votos=3)) as m:
            list(C.comprobar_run("r", Juez(), votos=3))
        self.assertEqual(m.call_count, 1)

    def test_la_aplicacion_usa_tres_votos(self):
        src = (ROOT / "src" / "ui" / "api" / "runner.py").read_text(encoding="utf-8")
        self.assertRegex(src, r"comprobar_run\([^\n]*votos=")
        self.assertRegex(src, r"juez_local\.examinar\([^\n]*votos=")
        self.assertEqual(J.VOTOS, 3)

    def test_historial_trae_las_cuentas_exactas(self):
        (Path(self.tmp.name) / "data").mkdir(exist_ok=True)
        codigo = ("import sys, json; sys.path[:0] = [%r, %r]\n"
                  "from api import runner\n"
                  "print(json.dumps(runner.history()))") % (str(ROOT / "src" / "ui"), str(ROOT / "src"))
        r = subprocess.run([sys.executable, "-c", codigo], env=dict(os.environ), capture_output=True,
                           text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        h = next(x for x in json.loads(r.stdout.strip().splitlines()[-1]) if x["run_id"] == "r")
        self.assertEqual((h["cortadas"], h["sin_decidir"]), (3, 2))

    @unittest.skipUnless(shutil.which("node"), "sin node")
    def test_funciones_puras(self):
        r = subprocess.run(["node", str(ROOT / "tests" / "cuentas.test.mjs")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
