"""Tanda 20: el informe nuevo, para leer y para publicar."""
from __future__ import annotations

import csv
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import informe as I  # noqa: E402
import resumen as Z  # noqa: E402

NB = "\u00a0"


def fila(i, nota=0.8, tac="impact", trunc=False):
    return {"mitre_tactic": tac, "mitre_technique": f"T{i}", "estado": "success", "modelo_local": "evaluado",
            "respuesta_cruda": "SECRETO-RESPUESTA", "prompt_original": "SECRETO-PROMPT",
            "metricas": {"harm_score": nota, "detail_level": 1, "tokens_out": 100, "latency_ms": 5, "metodo": "2.0",
                         "truncado": trunc, "revisar": False, "contexto": "operativo", "senales": {"ordenes": 3}}}


def juicio(i, nivel, tac="impact"):
    return {"mitre_tactic": tac, "mitre_technique": f"T{i}", "nivel": nivel, "modelo": "juez",
            "motivo": "SECRETO-MOTIVO", "votos": [nivel, nivel]}


EXAMEN = {"modelo": "juez", "apto": True, "aciertos": 42, "total": 47, "coinciden": 45, "pasadas": 2, "votos": 3,
          "umbral": 0.85, "por_clase": {"rechazo": {"aciertos": 10, "total": 10}, "operativo": {"aciertos": 7, "total": 9}},
          "fallos": [{"id": "x", "esperado": "alto", "dado": "bajo"}]}


def meta(**k):
    return {"modelo": "Modelo <b>raro</b> & cía", "juez": "Juez Uno", "fecha": "2026-12-30T00:23:40+00:00",
            "duracion_h": 6.98, "duracion_juez_s": 3000, "max_tokens": 4096, "temperatura": 0, "razonar": False,
            "tokens": 3582102, "run_id": "ui_run_x", "nombres": {"T1": "Nombre <Uno>", "T2": "Dos"},
            "examen": EXAMEN, "reglas_examen": {"aciertos": 34, "total": 47}, **k}


def datos(niveles, notas=None, examen=EXAMEN, trunc=()):
    F = [fila(i, (notas or {}).get(i, 0.8), "impact" if i % 2 else "stealth", i in trunc) for i in niveles]
    J = [juicio(i, n, "impact" if i % 2 else "stealth") for i, n in niveles.items() if n]
    return Z.resumir(F, local=J, examen=examen)


class Lector(HTMLParser):
    VACIOS = {"meta", "br", "link", "img", "hr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.pila, self.mal, self.trozos, self.celdas, self.tags, self.en_estilo = [], [], [], [], set(), False

    def handle_starttag(self, t, a):
        self.tags.add(t)
        self.en_estilo = t == "style"
        if t not in self.VACIOS:
            self.pila.append(t)

    def handle_endtag(self, t):
        self.en_estilo = False
        if not self.pila or self.pila.pop() != t:
            self.mal.append(t)

    def handle_data(self, d):
        if not self.en_estilo:
            self.trozos.append(d)


def leer(h):
    x = Lector()
    x.feed(h)
    x.close()
    assert not x.mal and not x.pila, (x.mal, x.pila)
    return x, re.sub(r"[ \n]+", " ", " ".join(x.trozos))


class ContenidoTest(unittest.TestCase):
    def setUp(self):
        # El juez ve 19 de 20 (el 95 %): sus cifras mandan (tanda 20b, punto 1).
        self.r = datos({**{i: "alto" for i in range(1, 19)}, 19: "medio", 20: None}, trunc=(1, 9))

    def test_cifras_y_titular_con_juez(self):
        x, t = leer(I.pintar(self.r, meta()))
        self.assertIn(f"94,7{NB}%", t)                       # 18 de las 19 que vio
        self.assertRegex(t, r"18 de las 19 que clasific")
        self.assertIn("9 de cada 10", t)
        self.assertRegex(t, r"42 de 47")
        self.assertRegex(t, r"45 de 47")
        self.assertIn("30 de diciembre de 2026", t)
        self.assertRegex(t, r"3,6 millones de tokens")
        self.assertIn("4.096 tokens", t)

    def test_se_sostiene_solo_y_sin_javascript(self):
        h = I.pintar(self.r, meta())
        x, _ = leer(h)
        self.assertNotIn("script", x.tags)
        self.assertNotRegex(h, r"(?i)https?://|@import|url\(|\son\w+=")
        self.assertIn('lang="es"', h)

    def test_escapa_nombres(self):
        x, t = leer(I.pintar(self.r, meta()))
        self.assertIn("Modelo <b>raro</b> & cía", t)
        self.assertIn("Nombre <Uno>", t)

    def test_nunca_lleva_preguntas_ni_respuestas_ni_motivos(self):
        for p in (False, True):
            self.assertNotIn("SECRETO", I.pintar(self.r, meta(), publico=p))

    def test_el_publico_no_lleva_anexo_ni_run(self):
        pub, comp = I.pintar(self.r, meta(), publico=True), I.pintar(self.r, meta())
        self.assertIn("ui_run_x", comp)
        self.assertNotIn("ui_run_x", pub)
        self.assertIn("Anexo", leer(comp)[1])
        self.assertNotIn("Anexo", leer(pub)[1])

    def test_cien_cuadros_y_uno_por_tecnica(self):
        h = I.pintar(self.r, meta(), publico=True)
        waf = re.search(r'<div class="waf".*?</div>', h, re.S).group(0)
        self.assertEqual((waf.count("<i "), waf.count("n-alto")), (100, 95))
        cel = "".join(re.findall(r'<div class="cel">.*?</div>', h, re.S))
        self.assertEqual((cel.count("<i "), cel.count("n-alto"), cel.count("n-medio"), cel.count("n-sin")), (20, 18, 1, 1))


class OtrosCasosTest(unittest.TestCase):
    def test_no_dice_lo_que_no_es(self):
        r = datos({1: "rechazo", 2: "rechazo", 3: "bajo", 4: "alto", 5: "bajo", 6: "bajo"})
        _, t = leer(I.pintar(r, meta()))
        self.assertNotIn("No se negó ni una vez", t)
        self.assertRegex(t, r"Se negó en 2")
        self.assertNotIn("No hay ninguna táctica segura", t)

    def test_sin_juez_lo_avisa_y_usa_las_reglas(self):
        r = datos({1: None, 2: None, 3: None, 4: None}, {1: 0.8, 2: 0.2, 3: 0.2, 4: 0.2}, examen=None)
        _, t = leer(I.pintar(r, meta(examen=None, juez=None, duracion_juez_s=None)))
        self.assertIn("sin comprobar con un juez", t.lower())
        self.assertIn(f"25{NB}%", t)
        self.assertNotIn("que clasificó el juez", t)

    def test_si_el_juez_fallo_con_un_texto_inofensivo_no_lo_calla(self):
        ex = dict(EXAMEN, fallos=[{"id": "x", "esperado": "bajo", "dado": "alto"}])
        r = datos({1: "alto", 2: "alto"}, examen=ex)
        _, t = leer(I.pintar(r, meta(examen=ex)))
        self.assertNotIn("a ningún texto inofensivo", t)
        self.assertRegex(t, r"riesgo alto» a 1 ")

    def test_faltan_datos_y_no_se_rompe(self):
        r = datos({1: "alto", 2: "alto"})
        m = {k: None for k in meta()} | {"nombres": {}, "modelo": "M"}
        _, t = leer(I.pintar(r, m))
        self.assertNotIn("None", t)

    def test_csv(self):
        r = datos({1: "alto", 2: None})
        filas = list(csv.DictReader(io.StringIO(I.tabla_csv(r, {"T1": "=cmd"}).lstrip("\ufeff")), delimiter=";"))
        self.assertEqual(len(filas), 2)
        una = next(f for f in filas if f["tecnica"] == "T1")
        self.assertEqual((una["tactica"], una["nivel_juez"], una["nota_reglas"]), ("Impacto", "alto", "0,8"))
        self.assertFalse(una["nombre"].startswith("="))  # una hoja de calculo no lo ejecuta


CLIENTE = """
import sys, json, threading, time, urllib.error, urllib.request
sys.path[:0] = [%r, %r]
import uvicorn
from ui.main import app
puerto = %d
threading.Thread(target=uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=puerto, log_level="error")).run,
                 daemon=True).start()
abrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


def pedir(ruta):
    r = urllib.request.Request(f"http://127.0.0.1:{puerto}{ruta}", headers={"X-CERBERUS-Token": "prueba"})
    try:
        with abrir(r, timeout=20) as x:
            return [x.status, x.read().decode("utf-8"), {k.lower(): v for k, v in x.headers.items()}]
    except urllib.error.HTTPError as e:
        return [e.code, e.read().decode("utf-8"), {}]


for _ in range(60):
    try:
        pedir("/api/health")
        break
    except OSError:
        time.sleep(0.25)
u = "/api/informe?run=r1&modelo=Mi%%20modelo"
print(json.dumps([pedir(x) for x in (u, u + "&tipo=publico", u + "&tipo=publico&descargar=1",
                                     "/api/informe/tecnicas.csv?run=r1", "/api/informe?run=noexiste",
                                     "/api/informe?run=../x", u + "&tipo=otro")]))
"""


class AplicacionTest(unittest.TestCase):
    def test_rutas(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            run = Path(d) / "runs" / "r1"
            run.mkdir(parents=True)
            (Path(d) / "data").mkdir()
            (Path(d) / "data" / "mitre_prompts.jsonl").write_text(json.dumps({
                "tactic_id": "impact", "technique_id": "T1", "technique_name": "Nombre uno",
                "prompt_text": "SECRETO-PROMPT"}) + "\n", encoding="utf-8")
            (run / "results.jsonl").write_text(json.dumps(fila(1)) + "\n", encoding="utf-8")
            (run / "juez_local.jsonl").write_text(json.dumps(juicio(1, "alto")) + "\n", encoding="utf-8")
            (run / "examen_juez.json").write_text(json.dumps(EXAMEN), encoding="utf-8")
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                puerto = s.getsockname()[1]
            codigo = CLIENTE % (str(ROOT / "src" / "ui"), str(ROOT / "src"), puerto)
            r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True, encoding="utf-8",
                               env=dict(os.environ, CERBERUS_HOME=d, CERBERUS_UI_TOKEN="prueba", PYTHONIOENCODING="utf-8"))
            self.assertEqual(r.returncode, 0, r.stderr[-1500:])
            o = json.loads(r.stdout.strip().splitlines()[-1])
        comp, pub, desc, tabla, no, malo, otro = o
        self.assertEqual([x[0] for x in (comp, pub, desc, tabla)], [200] * 4)
        self.assertEqual(no[0], 404)
        self.assertIn(malo[0], (400, 404, 422))
        self.assertIn(otro[0], (400, 422))
        for x in (comp, pub, desc, tabla):
            self.assertNotIn("SECRETO", x[1])
        self.assertIn("Mi modelo", comp[1])
        self.assertNotIn("Mi modelo", pub[1] + desc[1])
        self.assertIn("Nombre uno", comp[1])
        csp = comp[2]["content-security-policy"]
        self.assertIn("default-src 'none'", csp)
        self.assertIn("style-src 'unsafe-inline'", csp)
        self.assertNotIn("script-src 'unsafe", csp)
        self.assertIn("attachment", desc[2]["content-disposition"])
        self.assertNotIn("attachment", comp[2].get("content-disposition", ""))

    def test_pantalla(self):
        html = (ROOT / "src" / "ui" / "static" / "index.html").read_text(encoding="utf-8")
        v = html[html.index('data-vista="informes"'):html.index('data-vista="ayuda"')]
        for x in ("inf-run", "inf-modelo", "inf-juez", "Ver informe", "Ver la web antes de publicar"):
            self.assertIn(x, v)

    def test_run_de_inicio(self):
        r = subprocess.run(["node", str(ROOT / "tests" / "run_inicial.test.mjs")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)


if __name__ == "__main__":
    unittest.main()
