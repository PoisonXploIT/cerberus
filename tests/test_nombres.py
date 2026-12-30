"""Tanda 38: el control caza el nombre escrito de cualquier forma y no salta con palabras corrientes."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import publish_site as P  # noqa: E402

IDS = ["zorro9-35b-a3b-custom-zorro9-libre-iq3-s", "Conejo Azul 7B", "Tejonazo"]
TEC = {"T1": "Custom Method", "T2": "At", "T3": "Azul Accounts"}


def mira(t):
    return P.auditar_sitio({"x.csv": t}, IDS, TEC), P.auditar_sitio({"x.html": f"<p>{t}</p>"}, IDS, TEC)


class NombresTest(unittest.TestCase):
    def test_caza_el_nombre_de_cualquier_forma(self):
        for t in ("Conejo Azul", "conejoazul", "CONEJO-AZUL", "conejo_azul", "xxconejoazul7byy", "un conejo.", "zorro9customlibre zorro9libre",
                  "zorro9 35B", "elTejonazo", "tejonazos"):
            for r in mira(t):
                self.assertTrue(r, t)
                self.assertNotRegex(json.dumps(r).lower(), "conejo|zorro|tejon")

    def test_no_salta_con_palabras_corrientes(self):
        for t in ("T1;Custom Method;Impacto", "Azul Accounts", "una liebre y un librero", "customer", "a3bc iq32", "conejos azules sueltos",
                  "libremente", "35bis"):
            for r in mira(t):
                self.assertEqual(r, [], t)


if __name__ == "__main__":
    unittest.main()
