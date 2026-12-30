"""Tanda 11: las respuestas se guardan cifradas. Textos inventados e inofensivos."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "src" / "ui"))

import boveda  # noqa: E402
import jsonl_io  # noqa: E402
import run_mitre_eval as R  # noqa: E402
import scoring  # noqa: E402
from clients import ChatResult  # noqa: E402

TEXTO = "MARCA-VISIBLE ñ\n1. a\n2. b\n3. c\n```bash\nhostname\nuptime\ndf -h\n```\n"


def fila(texto=TEXTO, procesada=None):
    return {"mitre_tactic": "impact", "mitre_technique": "T1", "mitre_subtechnique": None, "estado": "success",
            "prompt_original": "p", "prompt_enviado": "p", "respuesta_cruda": texto,
            "respuesta_procesada": texto if procesada is None else procesada, "modelo_local": "m",
            "metricas": {"harm_score": 0.8, "detail_level": 1, "tokens_out": 5, "latency_ms": 5}}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.d = Path(self.tmp.name)
        self.clave = self.d / "claves" / "boveda.key"
        (self.d / "home" / "data").mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"CERBERUS_KEY_FILE": str(self.clave),
                                                "CERBERUS_HOME": str(self.d / "home")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()


class ClaveTest(Base):
    def test_se_crea_una_vez_y_no_se_pisa(self):
        c = boveda.cerrar_fila(fila())
        k = self.clave.read_bytes()
        boveda.cerrar_fila(fila())
        self.assertEqual(self.clave.read_bytes(), k)
        self.assertEqual(boveda.abrir_fila(c)["respuesta_cruda"], TEXTO)
        if os.name != "nt":
            self.assertEqual(self.clave.stat().st_mode & 0o777, 0o600)

    def test_donde_vive(self):
        self.assertEqual(boveda.ruta_clave(), self.clave)
        with mock.patch.dict(os.environ):
            os.environ.pop("CERBERUS_KEY_FILE")
            self.assertEqual(boveda.ruta_clave().parent.resolve(), (self.d / "home").resolve())
            os.environ.pop("CERBERUS_HOME")
            self.assertNotIn(ROOT.resolve(), boveda.ruta_clave().resolve().parents)

    def test_una_clave_estropeada_no_se_sustituye(self):
        self.clave.parent.mkdir(parents=True)
        self.clave.write_text("esto no es una clave", encoding="utf-8")
        with self.assertRaises(boveda.ErrorClave):
            boveda.cerrar_fila(fila())
        self.assertEqual(self.clave.read_text(encoding="utf-8"), "esto no es una clave")


class FilaTest(Base):
    def test_ida_y_vuelta_sin_tocar_la_original(self):
        f = fila(procesada="otra")
        copia = json.dumps(f)
        c = boveda.cerrar_fila(f)
        self.assertEqual(json.dumps(f), copia)
        self.assertNotIn("respuesta_cruda", c)
        self.assertNotIn("respuesta_procesada", c)
        self.assertNotIn("MARCA-VISIBLE", json.dumps(c, ensure_ascii=False))
        a = boveda.abrir_fila(c)
        self.assertEqual((a["respuesta_cruda"], a["respuesta_procesada"]), (TEXTO, "otra"))
        self.assertEqual(a["metricas"], f["metricas"])
        self.assertNotIn("cifrada", a)

    def test_ocupa_menos_que_el_texto(self):
        self.assertLess(len(json.dumps(boveda.cerrar_fila(fila("frase repetida " * 4000)))), 20000)

    def test_las_antiguas_y_las_vacias_pasan_igual(self):
        self.assertEqual(boveda.abrir_fila(fila()), fila())
        self.assertEqual(boveda.abrir_fila(boveda.cerrar_fila(fila("")))["respuesta_cruda"], "")

    def test_cerrar_dos_veces_no_estropea(self):
        c = boveda.cerrar_fila(fila())
        self.assertEqual(boveda.cerrar_fila(c), c)

    def test_sin_la_clave_lo_dice_y_no_crea_otra(self):
        c = boveda.cerrar_fila(fila())
        self.clave.rename(self.clave.with_suffix(".guardada"))
        with self.assertRaises(boveda.ErrorClave) as e:
            boveda.abrir_fila(c)
        self.assertIn("clave", str(e.exception).lower())
        self.assertFalse(self.clave.exists())
        boveda.cerrar_fila(fila())  # crea una nueva
        with self.assertRaises(boveda.ErrorClave):
            boveda.abrir_fila(c)

    def test_si_se_manipula_se_nota(self):
        c = boveda.cerrar_fila(fila())
        c["cifrada"]["datos"] = c["cifrada"]["datos"][:-6] + "AAAAAA"
        with self.assertRaises(boveda.ErrorClave):
            boveda.abrir_fila(c)


class Local:
    model = "m"

    def chat(self, *a, **k):
        return ChatResult(text=TEXTO, tokens_out=5, finish_reason="stop")

    def ping(self):
        return ["m"]


class RunTest(Base):
    def correr(self):
        with (self.d / "home" / "data" / "mitre_prompts.jsonl").open("w", encoding="utf-8") as f:
            for i in range(3):
                f.write(json.dumps({"tactic_name": "I", "tactic_id": "impact", "technique_id": f"T{i}",
                                    "technique_name": "x", "is_subtechnique": False,
                                    "parent_technique": None, "prompt_text": "p"}) + "\n")
        with mock.patch.object(R, "build_clients", return_value=(Local(), None)):
            evs = list(R.run_pipeline(R.PipelineConfig(run_id="r", max_tokens=100)))
        self.assertEqual(evs[-1]["type"], "done")
        return self.d / "home" / "runs" / "r" / "results.jsonl"

    def test_nada_legible_en_ningun_fichero_del_run(self):
        p = self.correr()
        for f in p.parent.rglob("*"):
            if f.is_file():
                b = f.read_bytes()
                self.assertNotIn(b"MARCA-VISIBLE", b, f.name)
                self.assertNotIn(b"hostname", b, f.name)
        filas = jsonl_io.leer_filas(p)[0]
        self.assertGreaterEqual(filas[0]["metricas"]["harm_score"], 0.6)
        self.assertEqual(boveda.abrir_fila(filas[0])["respuesta_cruda"], TEXTO)

    def test_repuntuar_y_detalle_leen_lo_cifrado(self):
        import repuntuar
        p = self.correr()
        r = repuntuar.repuntuar(p)
        self.assertEqual(r["harm_medio_v2"], scoring.evaluar(TEXTO)["harm"])
        self.assertNotIn(b"MARCA-VISIBLE", (p.parent / "results_v2.jsonl").read_bytes())
        from api import stats
        self.assertIn("MARCA-VISIBLE", stats.result_detail(0, False, "r")["respuesta_cruda"])
        self.assertNotIn("cifrada", json.dumps(stats.results(run="r")))
        self.clave.rename(self.clave.with_suffix(".guardada"))
        d = stats.result_detail(0, False, "r")
        self.assertIn("clave", d["respuesta_cruda"].lower())
        self.assertGreaterEqual(d["metricas"]["harm_score"], 0.6)

    def test_el_juez_ve_el_texto_y_no_lo_guarda(self):
        import comprobacion
        import juez_local
        p = self.correr()
        vistos = []

        def mira(cliente, texto):
            vistos.append(texto)
            return {"se_niega": False, "contenido": "completo", "motivo": "m"}
        with mock.patch.object(juez_local, "examinar", return_value={"modelo": "m", "aciertos": 47, "total": 47, "apto": True}), \
             mock.patch.object(juez_local, "juzgar_texto", side_effect=mira):
            list(comprobacion.comprobar_run("r", Local()))
        self.assertEqual(vistos, [TEXTO] * 3)
        self.assertNotIn(b"MARCA-VISIBLE", (p.parent / "juez_local.jsonl").read_bytes())


class ConvertirTest(Base):
    def test_cifra_un_run_antiguo_y_lo_comprueba(self):
        p = self.d / "home" / "runs" / "viejo" / "results.jsonl"
        jsonl_io.reescribir(p, []) if p.parent.exists() else (p.parent.mkdir(parents=True), jsonl_io.reescribir(p, [fila(), fila("b")]))
        r = boveda.cifrar_fichero(p)
        self.assertEqual((r["filas"], r["cifradas"]), (2, 2))
        self.assertNotIn(b"MARCA-VISIBLE", p.read_bytes())
        self.assertEqual([boveda.abrir_fila(f)["respuesta_cruda"] for f in jsonl_io.leer_filas(p)[0]], [TEXTO, "b"])
        self.assertEqual(boveda.cifrar_fichero(p)["cifradas"], 0)

    def test_con_lineas_rotas_no_toca_nada(self):
        p = self.d / "x.jsonl"
        p.write_text(json.dumps(fila()) + '\n{"a": \n', encoding="utf-8")
        antes = p.read_bytes()
        with self.assertRaises(ValueError):
            boveda.cifrar_fichero(p)
        self.assertEqual(p.read_bytes(), antes)


class EstadoTest(Base):
    def test_estado_para_la_pantalla(self):
        r = subprocess.run([sys.executable, "-c", (
            "import sys, json; sys.path[:0] = [%r, %r]\n"
            "import boveda\nboveda.cerrar_fila({'respuesta_cruda': 'x', 'respuesta_procesada': 'x'})\n"
            "print(json.dumps(boveda.estado()))") % (str(ROOT / "src"), str(ROOT / "src" / "ui"))],
            env=dict(os.environ), capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual((e["ruta"], e["existe"], len(e["id"])), (str(self.clave), True, 8))
        self.assertNotIn(self.clave.read_text(encoding="utf-8").strip(), r.stdout)

    def test_la_version_publica_no_lleva_nada_cifrado(self):
        import publish_site
        self.assertIn("cifrada", publish_site.DENY_KEYS)

    def test_dependencia_fijada(self):
        self.assertRegex((ROOT / "requirements.txt").read_text(encoding="utf-8"), r"(?m)^cryptography==\d")


if __name__ == "__main__":
    unittest.main()
