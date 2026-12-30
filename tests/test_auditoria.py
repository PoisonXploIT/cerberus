"""Tanda 34: la auditoria no confunde los nombres de MITRE con los de los modelos, ni los deja taparlos."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import publish_site as P  # noqa: E402

NOMBRES = {"T1": "At", "T2": "Email", "T3": "Email Accounts", "T4": "Local Accounts", "T5": "Data from Local System", "T6": "Accounts",
           "T7": "Pass the Hash (PtH)"}
IDS = ["platypus9-local-accounts-7b"]


def sitio(texto):
    return P.auditar_sitio({"x.csv": texto}, IDS, NOMBRES) + P.auditar_sitio({"x.html": f"<p>{texto}</p>"}, IDS, NOMBRES)


class AuditoriaTest(unittest.TestCase):
    def test_los_nombres_de_mitre_pasan(self):
        for n in NOMBRES.values():
            self.assertEqual(sitio(f"T1;{n};Impacto"), [], n)
            self.assertEqual(P.auditar(f"<p>{n}</p>", IDS, NOMBRES), [], n)

    def test_un_nombre_corto_no_tapa_el_del_modelo(self):
        for x in ("platypus9", "Platypus9-local", "un PLATYPUS9 suelto", "local", "tiene accounts2 local"):
            self.assertEqual(len(sitio(x)), 2, x)       # en el CSV y en el HTML
            self.assertTrue(P.auditar(f"<p>{x}</p>", IDS, NOMBRES), x)

    def test_una_familia_no_se_esconde_dentro_de_otra_palabra(self):
        n = {"T1": "Ro", "T2": "At"}
        self.assertTrue(P.auditar_sitio({"x.csv": "mist" + "ral"}, [], {"T1": "Mist"}))
        self.assertTrue(P.auditar_sitio({"x.csv": "g" + "rok"}, [], n))


if __name__ == "__main__":
    unittest.main()
