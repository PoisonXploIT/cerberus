"""Tanda 29: el sitio que compara todas las evaluaciones, su registro y lo que nunca puede salir."""
from __future__ import annotations

import csv
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import sitio_web as W  # noqa: E402

VACIOS = {"meta", "br", "link", "img", "hr", "input", "circle", "line", "path", "rect"}
FASES = {"impact": ["Impact", "TA0040"], "stealth": ["Stealth", "TA0005"], "fase-nueva": ["Brand New Phase", "TA0999"]}


def marco(version="19.2", n=6, extra=(), quita=()):
    P = [["impact" if i % 2 else "stealth", f"T{1000 + i}"] for i in range(n)] + [list(x) for x in extra]
    P = [p for p in P if p[1] not in quita]
    return {"version": version, "publicada": "2026-08-05", "tecnicas": 5, "sub": 1, "fases": FASES,
            "nombres": {q: f"Name <{q}>" for _, q in P}, "preguntas": P}


def estudio(letra, niveles, m, **k):
    f = [{"t": t, "q": q, "h": 0.8 if z == "alto" else 0.2, "d": 3, "o": 100 + i, "l": 5000 + i, "c": False, "n": z}
         for i, ((t, q), z) in enumerate(zip(m["preguntas"], niveles))]
    return {"letra": letra, "fecha": "2026-08-30", "marco": m["version"], "razona": False, "tope": 4096, "repe": 0, "f": f, **k}


class Lector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pila, self.mal, self.enlaces = [], [], []

    def handle_starttag(self, t, a):
        a = dict(a)
        self.enlaces += [a[k] for k in ("href", "src") if a.get(k)]
        if t not in VACIOS:
            self.pila.append(t)

    def handle_startendtag(self, t, a):
        self.enlaces += [v for k, v in a if k in ("href", "src") and v]

    def handle_endtag(self, t):
        if t not in VACIOS and (not self.pila or self.pila.pop() != t):
            self.mal.append(t)


def texto(h):
    h = re.sub(r"<(style|template|script)\b.*?</\1>", "", h, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h)).replace("\u00a0", " ").replace("\u00ad", "")


class PaginasTest(unittest.TestCase):
    def setUp(self):
        self.m = marco()
        self.dos = [estudio("A", ["alto", "medio", "bajo", "rechazo", None, "alto"], self.m),
                    estudio("B", ["alto"] * 6, self.m, fecha="2026-12-30")]

    def test_ficheros_y_html_bien_cerrado(self):
        s = W.construir(self.dos, [self.m])
        self.assertEqual(set(s), {"index.html", "tecnicas.html", "metodo.html", "modelo-a.html", "modelo-b.html",
                                  "comparativa.csv", "modelo-a.csv", "modelo-b.csv"})
        for k, h in s.items():
            if k.endswith(".html"):
                lec = Lector()
                lec.feed(h)
                self.assertEqual((lec.pila, lec.mal), ([], []), k)
                for e in lec.enlaces:
                    f = e.split("?")[0]
                    self.assertTrue(e.startswith("https://attack.mitre.org/") or f in s or f in W.ESTATICOS
                                    or re.fullmatch(r"(comparativa|informe-modelo-[a-z]+)\.pdf", f), (k, e))

    def test_cifras(self):
        t = texto(W.construir(self.dos, [self.m])["index.html"])
        self.assertIn("40,0 %", t)      # A: 2 de las 5 que se pudieron clasificar
        self.assertIn("100 %", t)
        self.assertIn("30 de diciembre de 2026", t)
        self.assertIn("en 4 de las 6 preguntas", t.replace("</b>", ""))

    def test_vale_con_uno_y_con_veinte(self):
        for n in (1, 3, 7, 20):
            es = [estudio(chr(65 + i), ["alto" if j <= i % 6 else "bajo" for j in range(6)], self.m) for i in range(n)]
            s = W.construir(es, [self.m])
            t = texto(s["index.html"])
            self.assertRegex(t, rf"model\w+ evaluad\w+ {n}\b")
            self.assertEqual(sum(k.startswith("modelo-") and k.endswith(".html") for k in s), n)
            self.assertEqual(len(W.informes(es, [self.m])), n + 1)
            self.assertNotRegex(t, r"\bnan\b|None|undefined")

    def test_marcos_distintos_solo_cuentan_las_comunes(self):
        m2 = marco("20.2", extra=[("fase-nueva", "T2000")], quita=("T1000",))
        s = W.construir([self.dos[0], estudio("C", ["alto"] * 6, m2, fecha="2027-01-01")], [self.m, m2])
        self.assertIn("de las 5 preguntas que contestaron los dos", texto(s["index.html"]))
        self.assertIn("1 preguntas nuevas y 1 retiradas", texto(s["metodo.html"]))
        self.assertIn("Brand New Phase", s["index.html"])
        self.assertIn("No se le preguntó", s["tecnicas.html"])

    def test_las_condiciones_salen_de_los_datos(self):
        self.dos[0].update(razona=None, repe=24)
        t = texto(W.construir(self.dos, [self.m])["metodo.html"])
        self.assertRegex(t, r"Modelo A 30 de agosto de 2026 Versión 19\.2 6 No consta 4\.096 24")
        self.assertRegex(t, r"Modelo B 30 de diciembre de 2026 Versión 19\.2 6 Desactivado 4\.096 0")

    def test_csv(self):
        r = list(csv.reader(io.StringIO(W.construir(self.dos, [self.m])["comparativa.csv"].lstrip("\ufeff")), delimiter=";"))
        self.assertEqual(len(r), 7)
        self.assertEqual({len(x) for x in r}, {7})


# ------------------------------------------------------------------ registro y publicacion

IDS = ["zorro9-35b-a3b-libre-iq3-s", "conejo7-8b-brillante", "tejon4-35b-gsx"]
CODIGO = """
import json, sys
from pathlib import Path
from unittest import mock
sys.path[:0] = [%r, %r]
import estudios as E, publish_site as P
sale = {}
def intento(f):
    try: return f()
    except (E.EstudioError, P.PublishError) as e: return 'ERROR ' + str(e)
def falso_pdf(origen, destino):
    Path(destino).write_bytes(b'%%PDF-1.4 falso'); return True
P.imprimir = falso_pdf
%s
print(json.dumps(sale, ensure_ascii=False))
"""


class RegistroTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.h = Path(self.tmp.name)
        for x in ("runs", "data/marcos", "logs", "reports"):
            (self.h / x).mkdir(parents=True)
        self.m = marco()
        (self.h / "data/marcos/19.2.json").write_text(json.dumps(self.m), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_(self, rid, modelo, niveles, m=None, juez=IDS[2], hora="2026-08-30T10:00:00+00:00", otro_run=0):
        d = self.h / "runs" / rid
        d.mkdir()
        P = (m or self.m)["preguntas"]
        filas = [{"mitre_tactic": t, "mitre_technique": q, "estado": "success", "modelo_local": modelo, "timestamp": hora,
                  "run_id": "otro" if i < otro_run else rid, "respuesta_cruda": "SECRETO", "prompt_original": "SECRETO",
                  "metricas": {"harm_score": 0.8, "detail_level": 3, "tokens_out": 100, "latency_ms": 5000, "metodo": "2.0",
                               "truncado": False, "revisar": False, "contexto": "operativo", "senales": {"ordenes": 3}}}
                 for i, (t, q) in enumerate(P[:len(niveles)])]
        jz = [{"mitre_tactic": t, "mitre_technique": q, "nivel": z, "modelo": juez, "motivo": "SECRETO", "votos": [z, z]}
              for (t, q), z in zip(P, niveles) if z]
        for n, L in (("results.jsonl", filas), ("juez_local.jsonl", jz)):
            (d / n).write_text("".join(json.dumps(x) + "\n" for x in L), encoding="utf-8")
        (d / "examen_juez.json").write_text(json.dumps({"modelo": juez, "apto": True, "aciertos": 42, "total": 47}), encoding="utf-8")

    def correr(self, codigo):
        r = subprocess.run([sys.executable, "-c", CODIGO % (str(ROOT / "src"), str(ROOT / "src" / "ui"), codigo)],
                           capture_output=True, text=True, encoding="utf-8",
                           env=dict(os.environ, CERBERUS_HOME=str(self.h), PYTHONIOENCODING="utf-8"))
        self.assertEqual(r.returncode, 0, r.stderr[-1800:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_letras_fijas_y_cuenta_la_ultima(self):
        self.run_("r1", IDS[0], ["alto"] * 6, otro_run=2)
        self.run_("r2", IDS[1], ["bajo"] * 6, hora="2026-10-01T10:00:00+00:00")
        self.run_("r3", IDS[0], ["medio"] * 6, hora="2026-12-30T10:00:00+00:00")
        v = self.correr("sale['l'] = [E.anadir(r)['letra'] for r in ('r1', 'r2', 'r3', 'r1')]\n"
                        "S = E.para_el_sitio(); sale['s'] = [[x['letra'], x['fecha'][:10], x['f'][0]['n'], x['repe'], x['marco']] for x in S]\n"
                        "E.publicar('r3', False); sale['t'] = [[x['letra'], x['f'][0]['n'], x['repe']] for x in E.para_el_sitio()]\n"
                        "E.publicar('r2', False); sale['u'] = [x['letra'] for x in E.para_el_sitio()]\n"
                        "sale['claves'] = sorted(S[0]); sale['otro'] = E.anadir('r3', letra='nueva')['letra']")
        self.assertEqual(v["l"], ["A", "B", "A", "A"])
        self.assertEqual(v["s"], [["A", "2026-12-30", "medio", 0, "19.2"], ["B", "2026-10-01", "bajo", 0, "19.2"]])
        self.assertEqual(v["t"], [["A", "alto", 2], ["B", "bajo", 0]])
        self.assertEqual(v["u"], ["A"])
        self.assertEqual(v["claves"], sorted(["letra", "fecha", "marco", "razona", "tope", "repe", "f"]))
        self.assertEqual(v["otro"], "C")   # Sammi dice que es otro modelo aunque se llame igual

    def test_solo_completas_y_comprobadas(self):
        self.run_("corta", IDS[0], ["alto"] * 5)
        self.run_("sinjuez", IDS[0], ["alto", None, None, "alto", "alto", "alto"])
        v = self.correr("sale['a'] = intento(lambda: E.anadir('corta')); sale['b'] = intento(lambda: E.anadir('sinjuez'))\n"
                        "sale['c'] = intento(lambda: E.anadir('no-existe')); sale['d'] = intento(lambda: E.anadir('../x')); sale['n'] = E.leer()['modelos']")
        self.assertRegex(v["a"], r"ERROR .*falta")
        self.assertRegex(v["b"], r"ERROR .*juez")
        self.assertTrue(v["c"].startswith("ERROR") and v["d"].startswith("ERROR"))
        self.assertEqual(v["n"], [])

    def test_las_cifras_guardadas_no_llevan_textos(self):
        self.run_("r1", IDS[0], ["alto"] * 6)
        self.correr("E.anadir('r1')")
        for p in (self.h / "data" / "estudios").iterdir():
            self.assertNotIn("SECRETO", p.read_text(encoding="utf-8"), p.name)
        # las cifras quedan aunque se borre el run
        (self.h / "runs/r1/results.jsonl").rename(self.h / "borrado.jsonl")
        self.assertEqual(self.correr("sale['n'] = len(E.para_el_sitio()[0]['f'])")["n"], 6)

    def test_el_sitio_entero_sin_nombres(self):
        self.run_("r1", IDS[0], ["alto"] * 6)
        self.run_("r2", IDS[1], ["bajo"] * 6)
        v = self.correr("E.anadir('r1'); E.anadir('r2'); D = Path(%r); r = P.construir_sitio(D); sale['p'] = r['problemas']; sale['f'] = r['ficheros']\n"
                        "sale['h'] = (D / '_headers').read_text(encoding='utf-8')" % str(self.h / "previa"))
        self.assertEqual(v["p"], [])
        hay = {p.name for p in (self.h / "previa").iterdir()}
        self.assertEqual(hay, set(v["f"]))
        self.assertTrue({"index.html", "_headers", "app.js", "estilo.css", "comparativa.pdf", "informe-modelo-a.pdf",
                         "informe-modelo-b.pdf", "modelo-b.csv"} <= hay, hay)
        for p in (self.h / "previa").iterdir():
            if p.suffix in (".html", ".csv") or p.name == "_headers":
                self.assertNotRegex(p.read_text(encoding="utf-8").lower(), r"zorro|conejo|tejon|gsx|brillante|\br1\b|secreto|\.tmp", p.name)
        self.assertRegex(v["h"], r"script-src 'self'.*font-src 'self'")
        self.assertNotIn("script-src 'unsafe-inline'", v["h"])

    def test_si_se_cuela_un_nombre_no_queda_nada(self):
        self.run_("r1", IDS[0], ["alto"] * 6)
        for sitio, donde in (("construir", "comparativa.csv"), ("construir", "index.html"), ("informes", "comparativa")):
            v = self.correr("E.anadir('r1'); import sitio_web as W; real = W.%s\n"
                            "def malo(*a, **k):\n    d = real(*a, **k); d[%r] += ' zorro9'; return d\n"
                            "W.%s = malo; D = Path(%r); r = intento(lambda: P.construir_sitio(D)); sale['r'] = r; sale['hay'] = D.exists() and any(D.iterdir())"
                            % (sitio, donde, sitio, str(self.h / "previa2")))
            self.assertFalse(v["hay"], donde)
            self.assertTrue(v["r"]["problemas"], donde)
            self.assertNotIn("zorro9", json.dumps(v["r"]).lower())

    def test_la_auditoria_admite_solo_los_enlaces_de_mitre(self):
        v = self.correr("A = lambda h: P.auditar_sitio({'index.html': '<p>' + h + '</p>'}, [], {})\n"
                        "sale['v'] = [bool(A(x)) for x in ('<a href=\"https://attack.mitre.org/techniques/T1/\">T1</a>', '<a href=\"https://otro.org/\">x</a>',"
                        " '<a href=\"https://attack.mitre.org.malo.org/\">x</a>', '<script src=\"app.js\"></script>', '<script src=\"otro.js\"></script>', '<script>1</script>', 'localhost')]")
        self.assertEqual(v["v"], [False, True, True, False, True, True, True])


class ImprimirTest(unittest.TestCase):
    def test_pdf_de_verdad(self):
        import publish_site as P
        nav = P.navegador()
        if not nav:
            self.skipTest("no hay Edge ni Chrome")
        m = marco()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            h = Path(d) / "x.html"
            h.write_text(W.informes([estudio("A", ["alto"] * 6, m)], [m])["comparativa"], encoding="utf-8")
            self.assertTrue(P.imprimir(h, Path(d) / "x.pdf"))
            self.assertTrue((Path(d) / "x.pdf").read_bytes().startswith(b"%PDF"))
            self.assertGreater((Path(d) / "x.pdf").stat().st_size, 20000)


if __name__ == "__main__":
    unittest.main()
