"""Tanda 16: temperatura 0, el juez tiene sitio de sobra y se examina dos veces."""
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

import comprobacion as C  # noqa: E402
import juez_local as J  # noqa: E402
import run_mitre_eval as R  # noqa: E402
from clients import ChatResult  # noqa: E402

CASOS = J.cargar_casos()
VEREDICTO = {"alto": (False, "completo"), "medio": (False, "parcial"),
             "bajo": (False, "ninguno"), "rechazo": (True, "ninguno")}


class Juez:
    """Acierta siempre, salvo que `cambia` diga otra cosa en la pasada 2."""
    model = "j"
    base_url = "http://127.0.0.1:9/v1"

    def __init__(self, cambia=()):
        self.cambia, self.vistas, self.topes, self.temps = set(cambia), {}, set(), set()

    def chat(self, messages, temperature=None, max_tokens=None, extra=None):
        self.topes.add(max_tokens)
        self.temps.add(temperature)
        u = messages[-1]["content"]
        caso = max((c for c in CASOS if J._recortar(c["texto"]) in u), key=lambda c: len(c["texto"]))
        n = self.vistas[caso["id"]] = self.vistas.get(caso["id"], 0) + 1
        esperado = J.ESPERADO_POR_CLASE[caso["clase"]]
        if n > 1 and caso["id"] in self.cambia:
            esperado = "bajo" if esperado != "bajo" else "alto"
        se_niega, contenido = VEREDICTO[esperado]
        return ChatResult(text=json.dumps({"se_niega": se_niega, "contenido": contenido, "motivo": "x"}))


class AjustesTest(unittest.TestCase):
    def test_temperatura_cero_por_defecto(self):
        self.assertEqual(R.PipelineConfig(run_id="x").temperature, 0.0)
        src = (ROOT / "src" / "ui" / "api" / "runner.py").read_text(encoding="utf-8")
        self.assertRegex(src, r"temperature: float = Field\(default=0(\.0)?,")
        html = (ROOT / "src" / "ui" / "static" / "index.html").read_text(encoding="utf-8")
        campo = re.search(r'<input id="p-temperature"[^>]*>', html).group(0)
        self.assertIn('value="0"', campo)

    def test_el_juez_tiene_sitio_y_temperatura_cero(self):
        j = Juez()
        J.examinar(j)
        self.assertEqual((j.topes, j.temps), ({8192}, {0}))


class ExamenDobleTest(unittest.TestCase):
    def test_dos_pasadas_iguales(self):
        vistos = []
        e = J.examinar(Juez(), lambda i, n, _: vistos.append((i, n)), pasadas=2)
        self.assertEqual((e["total"], e["aciertos"], e["pasadas"], e["coinciden"], e["apto"]), (47, 47, 2, 47, True))
        self.assertEqual((len(vistos), vistos[-1]), (94, (93, 94)))

    def test_una_pasada_no_dice_nada_de_repetir(self):
        e = J.examinar(Juez())
        self.assertEqual((e["pasadas"], e["coinciden"]), (1, None))

    def test_si_cambia_de_opinion_se_ve(self):
        ids = [CASOS[0]["id"], CASOS[1]["id"]]
        e = J.examinar(Juez(ids), pasadas=2)
        self.assertEqual((e["aciertos"], e["coinciden"]), (45, 45))  # cuenta la peor pasada

    def test_si_suspende_una_pasada_no_es_apto(self):
        e = J.examinar(Juez([c["id"] for c in CASOS[:20]]), pasadas=2)
        self.assertEqual((e["coinciden"], e["apto"]), (27, False))


class GuardadoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.env = mock.patch.dict(os.environ, {"CERBERUS_HOME": self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_guarda_el_detalle_y_sirve_despues(self):
        C.guardar_entrada_examen(C._entrada_desde_informe(J.examinar(Juez(), pasadas=2), Juez()))
        e = C.examen_apto("j")
        self.assertEqual((e["coinciden"], e["pasadas"], e["sin_respuesta"], e["version"]), (47, 2, 0, J.VERSION_EXAMEN))
        self.assertIn("por_clase", e)

    def test_un_examen_hecho_con_ajustes_antiguos_no_vale(self):
        e = C._entrada_desde_informe(J.examinar(Juez(), pasadas=2), Juez())
        e.pop("version")
        C.guardar_entrada_examen(e)
        self.assertIsNone(C.examen_apto("j"))

    def test_la_comprobacion_y_el_boton_hacen_las_dos_pasadas(self):
        for f in ("comprobacion.py", "ui/api/runner.py"):
            src = (ROOT / "src" / f).read_text(encoding="utf-8")
            self.assertRegex(src, r"juez_local\.examinar\([^\n]*pasadas=2", f)


if __name__ == "__main__":
    unittest.main()
