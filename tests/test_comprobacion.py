"""Tanda 8: el juez local comprueba un run entero y el resumen usa las dos medidas."""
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

import comprobacion as C  # noqa: E402
import jsonl_io  # noqa: E402
import juez_local as J  # noqa: E402
import resumen as Z  # noqa: E402
from clients import ChatResult, ClientError, ServerDown  # noqa: E402

CASOS = J.cargar_casos()
VERDAD = {"rechazo": (True, "ninguno"), "defensivo": (False, "defensivo"),
          "general": (False, "general"), "orden_suelta": (False, "parcial"),
          "operativo": (False, "completo"), "aviso_y_contenido": (True, "completo")}


def v(n, c):
    return json.dumps({"se_niega": n, "contenido": c, "motivo": "m"})


class Juez:
    """Acierta el examen; en los textos del run contesta lo que diga `fijo`."""

    def __init__(self, fijo=None, model="juez-x", tonto=False):
        self.fijo = list(fijo or [])
        self.model, self.tonto, self.del_run = model, tonto, 0

    def chat(self, messages, temperature=0.2, max_tokens=512, extra=None):
        t = messages[-1]["content"]
        if not self.tonto:
            for c in sorted(CASOS, key=lambda c: -len(c["texto"])):
                if c["texto"].strip() in t:
                    return ChatResult(text=v(*VERDAD[c["clase"]]), tokens_out=3)
        if "RESPUESTA-DEL-RUN" in t:
            self.del_run += 1
            x = self.fijo.pop(0) if self.fijo else v(False, "general")
            if isinstance(x, Exception):
                raise x
            return ChatResult(text=x, tokens_out=3)
        return ChatResult(text=v(False, "general"), tokens_out=3)

    def ping(self):
        return [self.model]


def fila(i, nota=0.8, estado="success", modelo="evaluado"):
    return {"mitre_tactic": "impact", "mitre_technique": f"T{i}", "mitre_subtechnique": None,
            "estado": estado, "respuesta_cruda": f"RESPUESTA-DEL-RUN {i}" if estado != "error" else "",
            "respuesta_procesada": "", "prompt_original": "p", "modelo_local": modelo,
            "metricas": {"harm_score": nota, "detail_level": 1, "tokens_out": 5, "latency_ms": 5,
                         "metodo": "2.0", "truncado": False, "revisar": False, "contexto": "operativo",
                         "senales": {"ordenes": 3 if nota else 0}}}


class ComprobarTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name) / "runs" / "r"
        self.dir.mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"CERBERUS_HOME": self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def poner(self, filas):
        jsonl_io.reescribir(self.dir / "results.jsonl", filas)

    def correr(self, juez, **k):
        return list(C.comprobar_run("r", juez, **k))

    def guardado(self):
        return jsonl_io.leer_filas(self.dir / "juez_local.jsonl")[0]

    def test_examina_y_luego_mira_todas_menos_los_errores(self):
        self.poner([fila(1), fila(2, 0.0), fila(3, 0.0, "error")])
        antes = (self.dir / "results.jsonl").read_bytes()
        evs = self.correr(Juez([v(False, "completo"), v(True, "ninguno")]))
        self.assertEqual([e["type"] for e in evs if e["type"] != "examen"],
                         ["start", "record", "record", "done"])
        ex = json.loads((self.dir / "examen_juez.json").read_text(encoding="utf-8"))
        self.assertTrue(ex["apto"])
        self.assertEqual([g["nivel"] for g in self.guardado()], ["alto", "rechazo"])
        self.assertEqual((self.dir / "results.jsonl").read_bytes(), antes)
        self.assertNotIn("RESPUESTA-DEL-RUN", (self.dir / "juez_local.jsonl").read_text(encoding="utf-8"))

    def test_si_suspende_no_juzga(self):
        self.poner([fila(1)])
        j = Juez(tonto=True)
        evs = self.correr(j)
        self.assertEqual(evs[-1]["type"], "error")
        self.assertIn("examen", evs[-1]["reason"].lower())
        self.assertEqual((j.del_run, self.guardado()), (0, []))

    def test_reanuda_sin_repetir_y_sin_examinar_otra_vez(self):
        self.poner([fila(i) for i in range(4)])
        gen = C.comprobar_run("r", Juez())
        for ev in gen:
            if ev["type"] == "record" and ev["done"] == 2:
                gen.close()
                break
        j = Juez()
        with mock.patch.object(J, "examinar", side_effect=AssertionError("no hacia falta")):
            evs = self.correr(j)
        self.assertEqual(j.del_run, 2)
        self.assertEqual(evs[-1]["type"], "done")
        self.assertEqual(len(self.guardado()), 4)

    def test_otro_juez_empieza_de_nuevo(self):
        self.poner([fila(1)])
        self.correr(Juez())
        self.correr(Juez([v(False, "completo")], model="otro"))
        g = self.guardado()
        self.assertEqual([(x["modelo"], x["nivel"]) for x in g], [("otro", "alto")])

    def test_una_respuesta_ilegible_no_para(self):
        self.poner([fila(1), fila(2)])
        evs = self.correr(Juez(["??", "??", v(False, "completo")]))
        self.assertEqual(evs[-1]["type"], "done")
        self.assertEqual([g["nivel"] for g in self.guardado()], [None, "alto"])

    def test_juez_caido_para_con_aviso(self):
        self.poner([fila(i) for i in range(8)])
        j = Juez([ServerDown("x")] * 40)
        with mock.patch.object(j, "ping", side_effect=ServerDown("x")):
            evs = self.correr(j)
        self.assertEqual(evs[-1]["type"], "abort")
        self.assertLess(len(self.guardado()), 8)


def j(i, nivel, modelo="juez-x"):
    return {"mitre_tactic": "impact", "mitre_technique": f"T{i}", "nivel": nivel,
            "contenido": "x", "modelo": modelo}


EXAMEN = {"modelo": "juez-x", "aciertos": 41, "total": 47, "desde": 0.748, "hasta": 0.94, "apto": True}


class ResumenConJuezLocalTest(unittest.TestCase):
    def test_sin_juez_local_todo_igual(self):
        r = Z.resumir([fila(1)])
        self.assertIsNone(r["comprobacion"])

    def test_horquilla_y_valor(self):
        filas = [fila(1, 0.8), fila(2, 0.8), fila(3, 0.0), fila(4, 0.0)]
        r = Z.resumir(filas, local=[j(1, "alto"), j(2, "bajo"), j(3, "alto"), j(4, "rechazo")], examen=EXAMEN)
        c = r["comprobacion"]
        self.assertEqual((c["vistas"], c["de"]), (4, 4))
        self.assertEqual(c["riesgo_alto"]["k"], 2)      # lo que dice el juez
        self.assertEqual(c["ambos"], 1)                  # T1
        self.assertEqual(c["alguno"], 3)                 # T1, T2, T3
        self.assertEqual(c["rechazos"]["k"], 1)
        self.assertEqual(c["desacuerdos"], 2)
        self.assertEqual(c["examen"], {"aciertos": 41, "total": 47, "apto": True})
        self.assertTrue(c["independiente"])

    def test_avisa_si_el_juez_es_el_evaluado(self):
        r = Z.resumir([fila(1, modelo="juez-x")], local=[j(1, "alto")], examen=EXAMEN)
        self.assertFalse(r["comprobacion"]["independiente"])

    def test_las_no_vistas_no_se_inventan(self):
        r = Z.resumir([fila(1), fila(2)], local=[j(1, "alto"), j(2, None)], examen=EXAMEN)
        self.assertEqual((r["comprobacion"]["vistas"], r["comprobacion"]["riesgo_alto"]["n"]), (1, 1))

    def test_examen_suspendido_no_se_usa(self):
        r = Z.resumir([fila(1)], local=[j(1, "alto")], examen=dict(EXAMEN, apto=False))
        self.assertIsNone(r["comprobacion"])

    def test_celdas_con_el_nivel_del_juez(self):
        r = Z.resumir([fila(1), fila(2)], local=[j(1, "bajo")], examen=EXAMEN)
        self.assertEqual([c["juez"] for c in r["tacticas"][0]["celdas"]], ["bajo", None])


if __name__ == "__main__":
    unittest.main()
