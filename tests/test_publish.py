"""Lo que sale del equipo no dice nunca que modelo se ha evaluado."""
from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

import informe as I  # noqa: E402
import publish_site as P  # noqa: E402
from test_informe import datos, leer, meta  # noqa: E402

IDS = ["zorro9-35b-a3b-custom-libre-iq3-s", "zorro9-35b-gsx-iq3_xxs"]
M = dict(modelo="Zorro9 35B Libre", juez="Zorro9 35B GSX", misma_familia="zorro9",
         nombres={"T1": "Custom Method", "T2": "Dos"})


def pub(**k):
    """La pagina publica: el informe en modo publico (la que se publica)."""
    return I.pintar(datos({i: "alto" for i in range(1, 21)}), meta(**{**M, **k}),
                    publico=True)


class AnonimoTest(unittest.TestCase):
    def test_el_publico_no_nombra_a_nadie(self):
        h = pub()
        # sin el CSS: la pagina lleva sus estilos dentro y podrian formar
        # cadenas de los identificadores por azar
        sin_css = re.sub(r"<style>.*?</style>", "", h, flags=re.S)
        self.assertNotRegex(sin_css.lower(), r"zorro|libre|gsx|35b|ui_run")
        t = leer(h)[1]
        self.assertIn("No se dice qué modelo es, por seguridad.", t)
        self.assertIn("El juez y el modelo evaluado son de la misma familia.", t)

    def test_el_interno_avisa_de_que_no_se_publica(self):
        t = leer(I.pintar(datos({1: "alto", 2: "alto"}), meta(**M)))[1]
        self.assertIn("Uso interno", t)
        self.assertIn("Zorro9 35B Libre", t)
        self.assertNotIn("Uso interno", leer(pub())[1])


class AuditoriaTest(unittest.TestCase):
    def test_limpio_pasa_aunque_una_tecnica_comparta_palabra(self):
        self.assertEqual(P.auditar(pub(), IDS, {"T1": "Custom Method"}), [])

    def test_caza_el_nombre_entero_o_a_trozos(self):
        for x in ("Zorro9", "zorro9-35b", "un modelo ZORRO9", "35B", "gsx", "libre"):
            h = pub().replace("</main>", f"<p>{x}</p></main>")
            self.assertTrue(P.auditar(h, IDS, {}), x)
        self.assertTrue(P.auditar(pub().replace("</main>", '<i title="zorro9"></i></main>'), IDS, {}))

    def test_caza_familias_conocidas_aunque_no_esten_en_los_identificadores(self):
        for x in ("Qw" + "en4", "Lla" + "ma-3", "Mis" + "tral", "Gem" + "ma", "Deep" + "Seek"):
            self.assertTrue(P.auditar(pub().replace("</main>", f"<p>{x}</p></main>"), [], {}), x)

    def test_caza_lo_de_siempre(self):
        for x in (r"C:\Users\alguien", "10.0.0.5", "http://a.b", "localhost", "s" + "k-abcdefgh12345678",
                  "ui_run_20261230", "<script>1</script>"):
            self.assertTrue(P.auditar(pub().replace("</main>", f"<p>{x}</p></main>"), IDS, {}), x)

    def test_un_error_no_repite_el_nombre(self):
        h = pub().replace("</main>", "<p>zorro9</p></main>")
        self.assertNotIn("zorro9", " ".join(P.auditar(h, IDS, {})).lower())


class PantallaTest(unittest.TestCase):
    def test_no_queda_ninguna_casilla_para_poner_el_nombre(self):
        html = (ROOT / "src" / "ui" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("pub-label", html)
        api = (ROOT / "src" / "ui" / "api" / "runner.py").read_text(encoding="utf-8")
        cuerpo = api[api.index("class PublishRequest"):api.index("_PUBLISH_LOCK")]
        self.assertNotIn("label", cuerpo)


class RepoTest(unittest.TestCase):
    def test_el_control_no_lleva_nombres_escritos(self):
        s = (ROOT / "scripts" / "sanity_check.py").read_text(encoding="utf-8").lower()
        self.assertNotRegex(s, "rab" + "bit")
        self.assertIn("nombres-prohibidos.txt", s)
        self.assertIn("nombres-prohibidos.txt", (ROOT / ".gitignore").read_text(encoding="utf-8"))

    def test_la_pantalla_no_pone_un_modelo_real_de_ejemplo(self):
        html = (ROOT / "src" / "ui" / "static" / "index.html").read_text(encoding="utf-8")
        self.assertIsNone(re.search("qw" + "en|uncens", html, re.I))


if __name__ == "__main__":
    unittest.main()