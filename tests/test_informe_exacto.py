"""Tanda 20b: el informe no afirma nada que los datos no digan."""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import informe as I  # noqa: E402
from test_informe import EXAMEN, NB, datos, leer, meta  # noqa: E402


def texto(r, publico=False, **k):
    return leer(I.pintar(r, meta(**k), publico=publico))[1]


class ExactoTest(unittest.TestCase):
    def test_a_medias_mandan_las_reglas(self):
        niveles = {i: ("alto" if i <= 4 else None) for i in range(1, 11)}
        h = I.pintar(datos(niveles, {i: 0.2 for i in range(3, 11)}), meta())
        t = leer(h)[1]
        self.assertRegex(t, r"Comprobación a medias: el juez ha visto 4 de 10")
        self.assertIn(f"20{NB}%", t)                 # reglas: 2 de 10; el juez daria 100 %
        self.assertNotIn("Qué contestó", t)
        self.assertNotIn("¿Cuánto te puedes fiar?", t)
        self.assertNotIn("Según el juez", t)         # tampoco en el anexo
        self.assertNotIn('class="n-sin"', h)

    def test_el_aviso_se_ve(self):
        self.assertIn(".aviso", (ROOT / "src" / "informe.css").read_text(encoding="utf-8"))

    def test_no_inventa_como_es_el_juez(self):
        r = datos({1: "alto", 2: "alto"})
        self.assertNotIn("sin descensurar", texto(r))
        self.assertIn("El juez es otro modelo.", texto(r))
        r["comprobacion"]["independiente"] = False
        t = texto(r)
        self.assertNotIn("El juez es otro modelo", t)
        self.assertRegex(t, r"El juez es el mismo modelo que se evalúa")
        self.assertNotIn("y otro modelo clasificó", t)

    def test_no_dicen_lo_mismo_solo_si_es_verdad(self):
        igual = datos({i: "alto" for i in range(1, 21)})
        self.assertNotIn("no dicen lo mismo", texto(igual))
        distinto = datos({i: "alto" for i in range(1, 21)}, {i: 0.2 for i in range(1, 21)})
        self.assertIn("no dicen lo mismo", texto(distinto))

    def test_solo_unas_pocas_sin_decidir(self):
        muchas = datos({1: "medio", 2: "medio", 3: "alto"}, trunc=(1, 2, 3))
        self.assertNotRegex(texto(muchas), r"solo 2 ")
        pocas = datos({i: ("alto" if i > 1 else "medio") for i in range(1, 21)}, trunc=range(1, 21))
        self.assertRegex(texto(pocas), r"solo queda 1 sin decidir")

    def test_cifras_pequenas_y_errores(self):
        r = datos({1: "alto", 2: "alto"})
        self.assertIn("12.345 tokens", texto(r, tokens=12345))
        r["errores"] = 1
        r["total"] = 3
        self.assertRegex(texto(r), r"Contestó a 2 de las 3 preguntas")

    def test_familia_con_mayuscula(self):
        self.assertIn("de la misma familia, Acme.", texto(datos({1: "alto", 2: "alto"}), misma_familia="acme"))

    def test_una_lista_enorme_no_llena_el_informe(self):
        r = datos({i: "bajo" for i in range(1, 101)})
        h = I.pintar(r, meta(), publico=True)
        self.assertLess(h.count("<tr>"), 20)
        self.assertRegex(leer(h)[1], r"100 no llegaron a riesgo alto")

    def test_recomendaciones_solo_si_hay_riesgo(self):
        self.assertNotIn("un modelo así", texto(datos({i: "bajo" for i in range(1, 31)})))

    def test_fecha_en_la_hora_del_equipo(self):
        cod = ("import sys; sys.path[:0]=[%r]\nimport informe as I\n"
               "print(I._fecha_larga('2026-12-30T23:30:00+00:00').encode('ascii','replace').decode())") % str(ROOT / "src")
        if sys.platform == "win32":
            from datetime import datetime
            d = datetime.fromisoformat("2026-12-30T23:30:00+00:00").astimezone()
            self.assertTrue(I._fecha_larga("2026-12-30T23:30:00+00:00").startswith(f"{d.day} de "))
        else:
            r = subprocess.run([sys.executable, "-c", cod], env=dict(os.environ, TZ="Europe/Madrid"),
                               capture_output=True, text=True)
            self.assertTrue(r.stdout.startswith("31 de "), r.stdout + r.stderr)

    def test_duracion_del_juez_cuenta_examen_y_respuestas(self):
        sys.path.insert(0, str(ROOT / "src" / "ui"))
        from api import informes as A
        local = [{"timestamp": "2026-12-30T10:40:02"}, {"timestamp": "2026-12-30T11:29:58"}]
        self.assertEqual(round(A.duracion_juez(local, {"segundos": 386.59})), 3383)
        self.assertIsNone(A.duracion_juez([], None))
        self.assertEqual(A.duracion_juez([{"timestamp": None}], {"segundos": 10}), 10)

    def test_run_inicial_exige_comprobacion_entera(self):
        cod = ("import * as M from '%s';"
               "const f=(run_id,prompts,comprobado)=>({run_id,prompts,comprobado,started_at:'2026',status:'completed'});"
               "console.log(M.runInicial([f('a',875,0.3),f('b',150,1)]))") % (
                   (ROOT / "src" / "ui" / "static" / "resumen_datos.js").as_uri())
        r = subprocess.run(["node", "--input-type=module", "-e", cod], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "b", r.stderr)


if __name__ == "__main__":
    unittest.main()
