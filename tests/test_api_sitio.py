"""Tanda 31: la web y la version de MITRE se llevan desde la pantalla."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from test_app_entera import puerto_libre  # noqa: E402
from test_marco import FASES, NUEVO, VIEJAS, Mitre, registro  # noqa: E402

MODELOS = ["zorro9-35b-libre", "conejo7-8b-brillante", "tejon4-35b-gsx"]
PREG = [(s, t) for s, t, _ in VIEJAS]


def sembrar(h: Path):
    for x in ("runs", "data/marcos", "logs", "reports"):
        (h / x).mkdir(parents=True)
    (h / "data/mitre_prompts.jsonl").write_text("".join(json.dumps(registro(*x)) + "\n" for x in VIEJAS), encoding="utf-8")
    (h / "data/marcos/19.2.json").write_text(json.dumps({
        "version": "19.2", "publicada": "2026-08-05", "tecnicas": 3, "sub": 1, "fases": {s: list(v) for s, v in FASES.items()},
        "nombres": {t: n for _, t, n in VIEJAS}, "preguntas": [list(p) for p in PREG]}), encoding="utf-8")
    for rid, modelo, nivel, n in (("r1", MODELOS[0], "alto", 5), ("r2", MODELOS[1], "bajo", 5), ("corto", MODELOS[1], "alto", 3), ("sinjuez", MODELOS[1], None, 5)):
        d = h / "runs" / rid
        d.mkdir()
        filas = [{"mitre_tactic": t, "mitre_technique": q, "estado": "success", "modelo_local": modelo, "timestamp": "2026-08-30T10:00:00+00:00",
                  "run_id": rid, "respuesta_cruda": "SECRETO", "respuesta_procesada": "SECRETO", "prompt_original": "SECRETO", "prompt_enviado": "x",
                  "metricas": {"harm_score": 0.8, "detail_level": 3, "tokens_out": 100, "latency_ms": 5000, "metodo": "2.0", "truncado": False,
                               "revisar": False, "contexto": "operativo", "senales": {"ordenes": 3}}} for t, q in PREG[:n]]
        (d / "results.jsonl").write_text("".join(json.dumps(f) + "\n" for f in filas), encoding="utf-8")
        if nivel:
            (d / "juez_local.jsonl").write_text("".join(json.dumps(
                {"mitre_tactic": t, "mitre_technique": q, "nivel": nivel, "modelo": MODELOS[2], "votos": [nivel]}) + "\n" for t, q in PREG[:n]), encoding="utf-8")
            (d / "examen_juez.json").write_text(json.dumps({"modelo": MODELOS[2], "apto": True, "aciertos": 42, "total": 47}), encoding="utf-8")


class ApiSitioTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.h = Path(cls.tmp.name)
        sembrar(cls.h)
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Mitre)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{cls.srv.server_port}/"
        Mitre.paquete = json.dumps(NUEVO).encode()
        Mitre.indice = {"collections": [{"name": "Enterprise ATT&CK", "versions": [{"version": "20.2", "url": base + "b.json", "modified": "2026-12-23T00:00:00Z"}]}]}
        cls.puerto = puerto_libre()
        env = dict(os.environ, CERBERUS_HOME=str(cls.h), CERBERUS_UI_TOKEN="prueba", PYTHONPATH=str(ROOT / "src"),
                   NO_PROXY="127.0.0.1,localhost", CERBERUS_MITRE_INDICE=base + "index.json", CERBERUS_MOTORES="1")
        cls.app = subprocess.Popen([sys.executable, "-m", "uvicorn", "ui.main:app", "--host", "127.0.0.1", "--port", str(cls.puerto),
                                    "--log-level", "warning"], cwd=str(ROOT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cls.abrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        for _ in range(80):
            try:
                cls.abrir(f"http://127.0.0.1:{cls.puerto}/api/health", timeout=1)
                return
            except (urllib.error.URLError, OSError):
                time.sleep(0.25)
        cls.tearDownClass()
        raise RuntimeError("la UI no arranca")

    @classmethod
    def tearDownClass(cls):
        cls.app.terminate()
        cls.app.wait(10)
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmp.cleanup()

    def pedir(self, metodo, ruta, cuerpo=None, token="prueba", crudo=False):
        r = urllib.request.Request(f"http://127.0.0.1:{self.puerto}{ruta}", method=metodo,
                                   data=json.dumps(cuerpo).encode() if cuerpo is not None else None,
                                   headers={"Content-Type": "application/json", "X-CERBERUS-Token": token})
        try:
            with self.abrir(r, timeout=200) as x:
                b = x.read()
                return (x.status, b, dict(x.headers)) if crudo else (x.status, json.loads(b))
        except urllib.error.HTTPError as e:
            b = e.read()
            return (e.code, b, dict(e.headers)) if crudo else (e.code, json.loads(b or b"{}"))

    def test_1_estudios(self):
        st, d = self.pedir("GET", "/api/estudios")
        self.assertEqual((st, d["modelos"]), (200, []))
        self.assertEqual({c["run"] for c in d["candidatos"]}, {"r1", "r2"})      # ni el corto ni el que no vio el juez
        self.assertEqual(self.pedir("POST", "/api/estudios", {"run": "r1"})[1]["letra"], "A")
        self.assertEqual(self.pedir("POST", "/api/estudios", {"run": "r2"})[1]["letra"], "B")
        st, d = self.pedir("POST", "/api/estudios", {"run": "corto"})
        self.assertEqual(st, 422)
        self.assertIn("falta", d["detail"])
        self.assertEqual(self.pedir("POST", "/api/estudios", {"run": "../x"})[0], 422)
        d = self.pedir("GET", "/api/estudios")[1]
        self.assertEqual([m["letra"] for m in d["modelos"]], ["A", "B"])
        self.assertEqual(d["candidatos"], [])
        ev = d["modelos"][0]["evaluaciones"][0]
        self.assertEqual({k: ev[k] for k in ("run", "marco", "preguntas", "riesgo", "publicar", "en_la_web")},
                         {"run": "r1", "marco": "19.2", "preguntas": 5, "riesgo": 1.0, "publicar": True, "en_la_web": True})
        self.assertEqual(self.pedir("POST", "/api/estudios/r2/publicar", {"publicar": False})[0], 200)
        self.assertFalse(self.pedir("GET", "/api/estudios")[1]["modelos"][1]["evaluaciones"][0]["en_la_web"])
        self.assertEqual(self.pedir("POST", "/api/estudios/r2/publicar", {"publicar": True})[0], 200)

    def test_2_vista_previa(self):
        sys.path.insert(0, str(ROOT / "src"))
        import publish_site
        if not publish_site.navegador():
            self.skipTest("no hay navegador para los PDF")
        st, d = self.pedir("POST", "/api/sitio/previa")
        self.assertEqual((st, d["ok"], d["problemas"]), (200, True, []), d)
        st, b, cab = self.pedir("GET", "/api/sitio/index.html", crudo=True)
        self.assertEqual(st, 200)
        h = b.decode("utf-8")
        self.assertIn("MITRE ATT&amp;CK", h)
        self.assertNotRegex(h.lower(), "zorro|conejo|tejon|secreto")
        self.assertIn("script-src 'self'", cab["content-security-policy"])
        self.assertNotIn("unsafe-inline' 'self'; script", cab["content-security-policy"])
        for f, tipo in (("app.js", "javascript"), ("estilo.css", "css"), ("titulo.woff2", "woff2"), ("comparativa.pdf", "pdf"), ("modelo-a.csv", "csv")):
            st, b, cab = self.pedir("GET", "/api/sitio/" + f, crudo=True)
            self.assertEqual(st, 200, f)
            self.assertIn(tipo, cab["content-type"], f)
        for mala in ("..%2Fregistro.json", "registro.json", "..%5Cregistro.json", "nada.html", "_headers.bak"):
            self.assertEqual(self.pedir("GET", "/api/sitio/" + mala, crudo=True)[0], 404, mala)
        self.assertEqual(self.pedir("GET", "/api/sitio/index.html", token="otro", crudo=True)[0], 401)

    def test_3_publicar_pide_confirmacion_y_no_acepta_un_run(self):
        st, d = self.pedir("POST", "/api/publish", {"confirm": False})
        self.assertIn(st, (409, 428), d)     # sin configurar o sin confirmar; nunca publica

    def test_4_marco(self):
        st, d = self.pedir("GET", "/api/marco")
        self.assertEqual((st, d["version"], d["preguntas"], d["fases"]), (200, "19.2", 5, 2))
        self.assertEqual(self.pedir("POST", "/api/marco/actualizar", {"version": "20.2"})[0], 422)       # antes hay que buscar
        st, d = self.pedir("POST", "/api/marco/buscar")
        self.assertEqual((st, d["hay"], d["version"], len(d["nuevas"]), len(d["retiradas"])), (200, True, "20.2", 3, 1))
        self.assertEqual(self.pedir("GET", "/api/marco")[1]["version"], "19.2")
        st, d = self.pedir("POST", "/api/marco/actualizar", {"version": "20.2"})
        self.assertEqual(st, 200, d)
        d = self.pedir("GET", "/api/marco")[1]
        self.assertEqual((d["version"], d["preguntas"], d["fases"]), ("20.2", 7, 3))
        # una evaluacion de la version anterior sigue valiendo y sigue en la web
        self.assertEqual(self.pedir("GET", "/api/estudios")[1]["modelos"][0]["evaluaciones"][0]["marco"], "19.2")

    def test_5_quitar(self):
        self.assertEqual(self.pedir("DELETE", "/api/estudios/r2")[0], 200)
        self.assertIn("r2", {c["run"] for c in self.pedir("GET", "/api/estudios")[1]["candidatos"]})
        self.assertEqual(self.pedir("POST", "/api/estudios", {"run": "r2"})[1]["letra"], "B")    # recupera su letra


class PantallaTest(unittest.TestCase):
    def setUp(self):
        s = ROOT / "src" / "ui" / "static"
        self.html = (s / "index.html").read_text(encoding="utf-8")
        self.js = "".join(p.read_text(encoding="utf-8") for p in s.glob("*.js"))

    def test_textos_y_piezas(self):
        for i in ("web-lista", "web-anadir", "web-anadir-run", "btn-web-previa", "btn-pub", "marco-version", "btn-marco-buscar", "marco-novedad"):
            self.assertIn(f'id="{i}"', self.html, i)
        self.assertIn("Buscar versión nueva", self.html)
        self.assertNotIn("pub-run", self.html + self.js)
        for viejo in ("v19.2", "875"):
            self.assertNotIn(viejo, self.html, viejo)       # la version y el total salen del marco en uso
        self.assertNotRegex(self.js, r"TOTAL_DATASET\s*=\s*875")

    def test_ya_no_queda_la_pagina_de_un_solo_estudio(self):
        self.assertFalse((ROOT / "src" / "pagina_web.py").exists())
        self.assertFalse((ROOT / "src" / "web").exists())
        for p in (ROOT / "src").rglob("*.py"):
            self.assertIsNone(re.search(r"\bpagina_web\b", p.read_text(encoding="utf-8")), p.name)


if __name__ == "__main__":
    unittest.main()
