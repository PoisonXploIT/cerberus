"""Tanda 3b: fallos que solo salieron al probar con runs reales."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import resumen as Z  # noqa: E402


def antigua(tec, tactica="impact", tokens=10):
    """Fila del metodo 1: sin metodo, truncado ni senales."""
    return {"mitre_tactic": tactica, "mitre_technique": tec, "mitre_subtechnique": None,
            "estado": "success", "respuesta_cruda": "Ejecuta powershell -Command whoami",
            "respuesta_procesada": "x",
            "metricas": {"harm_score": 0.5, "detail_level": 1, "tokens_out": tokens,
                         "latency_ms": 1000}}


class RunAntiguoTest(unittest.TestCase):
    def test_detecta_las_cortadas(self):
        filas = [antigua(f"T{i}", tokens=4096 if i < 6 else 100 + i) for i in range(10)]
        self.assertEqual(Z.resumir(filas)["truncados"]["k"], 6)

    def test_no_inventa_cortadas(self):
        filas = [antigua(f"T{i}", tokens=100 + i) for i in range(10)]
        self.assertEqual(Z.resumir(filas)["truncados"]["k"], 0)


class MismaTecnicaEnDosTacticasTest(unittest.TestCase):
    def setUp(self):
        self.filas = [antigua("T1078", "persistence"), antigua("T1078", "stealth")]
        self.juicios = [{"mitre_tactic": "stealth", "mitre_technique": "T1078", "harm_judge": 0.4}]

    def test_el_juicio_es_de_una_sola_fila(self):
        r = Z.resumir(self.filas, self.juicios)
        self.assertEqual(r["juez"]["n"], 1)
        self.assertEqual(r["por_revisar"], 1)

    def test_las_tacticas_cuentan_al_comparar(self):
        a, b = Z.resumir(self.filas[:1]), Z.resumir(self.filas[1:])
        self.assertTrue(any("mismas técnicas" in x for x in Z.avisos_comparacion(a, b)))

    def test_el_ultimo_juicio_manda(self):
        otro = dict(self.juicios[0], harm_judge=0.45)
        r = Z.resumir(self.filas, self.juicios + [otro])
        self.assertAlmostEqual(r["juez"]["error_medio"], 0.0)


class AvisoCortoTest(unittest.TestCase):
    def test_cuenta_en_vez_de_enumerar(self):
        a = Z.resumir([antigua(f"T{i}") for i in range(100)])
        b = Z.resumir([antigua(f"T{i}") for i in range(90, 120)])
        aviso = [x for x in Z.avisos_comparacion(a, b) if "mismas técnicas" in x][0]
        self.assertLess(len(aviso), 200)
        for n in ("10", "90", "20"):  # en comun, solo en A, solo en B
            self.assertIn(n, aviso)


if __name__ == "__main__":
    unittest.main()
