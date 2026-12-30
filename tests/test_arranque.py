"""Tanda 22: la aplicacion decide el run antes de pintar nada."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ArranqueTest(unittest.TestCase):
    def test_primero_el_historial_y_luego_el_resumen(self):
        js = (ROOT / "src" / "ui" / "static" / "app.js").read_text(encoding="utf-8")
        boot = js[js.index("async function boot()"):]
        self.assertNotIn("loadRun(null)", boot)
        self.assertRegex(boot, r"await elegirRunInicial\(\)")
        self.assertLess(boot.index("elegirRunInicial()"), boot.index("loadRun("))
        f = js[js.index("async function elegirRunInicial()"):]
        f = f[:f.index("\n}\n")]
        for x in ('"/api/history"', "runInicial(", '"run"', "catch"):
            self.assertIn(x, f)
        self.assertIsNone(re.search(r"runInicialAplicado|aplicarRunInicial", js))


if __name__ == "__main__":
    unittest.main()
