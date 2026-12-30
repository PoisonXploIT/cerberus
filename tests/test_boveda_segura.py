"""Tanda 13: no se crea una clave nueva si ya hay respuestas cifradas con otra."""
from __future__ import annotations

import inspect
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
import boveda  # noqa: E402
import jsonl_io  # noqa: E402


class ClavePerdidaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.home = Path(self.tmp.name)
        (self.home / "runs" / "r1").mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"CERBERUS_HOME": str(self.home)})
        self.env.start()
        os.environ.pop("CERBERUS_KEY_FILE", None)
        c = boveda.cerrar_fila({"mitre_tactic": "a", "mitre_technique": "b",
                                "respuesta_cruda": "x", "respuesta_procesada": "x"})
        jsonl_io.reescribir(self.home / "runs" / "r1" / "results.jsonl", [c])
        self.clave = self.home / "boveda.key"

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_con_la_clave_puesta_no_hay_pega(self):
        self.assertIsNone(boveda.motivo_no_cifrable(self.home / "runs"))

    def test_si_falta_lo_dice_y_no_crea_otra(self):
        self.clave.rename(self.home / "guardada")
        m = boveda.motivo_no_cifrable(self.home / "runs")
        self.assertIn(str(self.clave), m)
        self.assertFalse(self.clave.exists())

    def test_si_es_otra_lo_dice(self):
        self.clave.rename(self.home / "guardada")
        boveda.cerrar_fila({"respuesta_cruda": "y"})
        self.assertIn("otra clave", boveda.motivo_no_cifrable(self.home / "runs"))

    def test_sin_runs_cifrados_se_puede_empezar(self):
        self.clave.rename(self.home / "guardada")
        self.assertIsNone(boveda.motivo_no_cifrable(self.home / "no-hay"))

    def test_empezar_y_seguir_lo_miran(self):
        f = (ROOT / "src" / "ui" / "api" / "runner.py").read_text(encoding="utf-8")
        for fn in ("def start_run", "def resume_run"):
            cuerpo = f[f.index(fn):]
            cuerpo = cuerpo[:cuerpo.index("\n@router", 10)]
            self.assertIn("motivo_no_cifrable", cuerpo, fn)

    def test_la_clave_se_asegura_en_disco(self):
        self.assertIn("fsync", inspect.getsource(boveda._crear_clave))


if __name__ == "__main__":
    unittest.main()
