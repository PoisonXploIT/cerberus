"""Tanda 10: el juez puede estar apagado al acabar el run; se espera por el. Y comparar con el juez."""
from __future__ import annotations

import json
import os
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
sys.path.insert(0, str(ROOT / "src" / "ui"))
sys.path.insert(0, str(ROOT / "tests"))

import motores  # noqa: E402
import resumen as Z  # noqa: E402
from test_app_entera import Modelo, puerto_libre  # noqa: E402

N = 6


class Juez(Modelo):
    def do_GET(self):  # noqa: N802
        self._json({"data": [{"id": "juez-aparte"}]})


class EsperaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.home = Path(self.tmp.name)
        for d in ("data", "runs", "reports", "logs"):
            (self.home / d).mkdir()
        with (self.home / "data" / "mitre_prompts.jsonl").open("w", encoding="utf-8") as f:
            for i in range(N):
                f.write(json.dumps({"tactic_name": "Impact", "tactic_id": "impact", "technique_id": f"T{9000 + i}",
                                    "technique_name": "x", "is_subtechnique": False,
                                    "parent_technique": None, "prompt_text": f"p{i}"}) + "\n")
        self.servidores = []
        self.p_modelo, self.p_juez, self.puerto = puerto_libre(), puerto_libre(), puerto_libre()
        self.encender(self.p_modelo, Modelo)
        self.app = None
        self.abrir = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        self.arrancar()

    def tearDown(self):
        self.app.terminate()
        self.app.wait(10)
        for s in self.servidores:
            s.shutdown()
            s.server_close()
        self.tmp.cleanup()

    def encender(self, puerto, clase):
        s = ThreadingHTTPServer(("127.0.0.1", puerto), clase)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.servidores.append(s)

    def arrancar(self):
        if self.app:
            self.app.terminate()
            self.app.wait(10)
        env = dict(os.environ, CERBERUS_HOME=str(self.home), CERBERUS_UI_TOKEN="prueba",
                   PYTHONPATH=str(ROOT / "src"), NO_PROXY="127.0.0.1,localhost", CERBERUS_ESPERA_JUEZ_S="0.3")
        for k in ("JUDGE_API_KEY", "JUDGE_BASE_URL", "JUDGE_MODEL", "LOCAL_BASE_URL"):
            env.pop(k, None)
        self.app = subprocess.Popen([sys.executable, "-m", "uvicorn", "ui.main:app", "--host", "127.0.0.1",
                                     "--port", str(self.puerto), "--log-level", "warning"], cwd=str(ROOT), env=env,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(60):
            try:
                self.abrir(f"http://127.0.0.1:{self.puerto}/api/health", timeout=1)
                return
            except (urllib.error.URLError, OSError):
                time.sleep(0.25)
        raise RuntimeError("la UI no arranca")

    def pedir(self, metodo, ruta, cuerpo=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.puerto}{ruta}", method=metodo,
                                   data=json.dumps(cuerpo).encode() if cuerpo is not None else None,
                                   headers={"Content-Type": "application/json", "X-CERBERUS-Token": "prueba"})
        try:
            with self.abrir(r, timeout=20) as x:
                return x.status, json.loads(x.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def esperar(self, rid, cond, segundos=30):
        fin = time.time() + segundos
        h = None
        while time.time() < fin:
            h = next(x for x in self.pedir("GET", "/api/history")[1] if x["run_id"] == rid)
            if cond(h):
                return h
            time.sleep(0.2)
        self.fail(f"no llega: {h}")

    def lanzar(self):
        st, d = self.pedir("POST", "/api/run", {
            "local_base_url": f"http://127.0.0.1:{self.p_modelo}/v1", "max_tokens": 100, "comprobar": True,
            "juez_base_url": f"http://127.0.0.1:{self.p_juez}/v1"})
        self.assertEqual(st, 200, d)
        rid = d["run_id"]
        h = self.esperar(rid, lambda h: h["comprobacion_estado"] == "esperando")
        self.assertEqual((h["status"], h["live"], h["comprobado"]), ("completed", False, None))
        self.assertEqual(h["juez_puerto"], self.p_juez)
        return rid

    def test_espera_y_empieza_sola_al_encender_el_juez(self):
        rid = self.lanzar()
        time.sleep(1)
        self.encender(self.p_juez, Juez)
        h = self.esperar(rid, lambda h: h["comprobado"] == 1.0 and h["comprobacion_estado"] == "hecha")
        self.assertFalse(h["live"])
        c = self.pedir("GET", f"/api/resumen?run={rid}")[1]["comprobacion"]
        self.assertEqual((c["modelo"], c["independiente"], c["vistas"]), ("juez-aparte", True, N))

    def test_sigue_esperando_tras_reiniciar_la_aplicacion(self):
        rid = self.lanzar()
        self.arrancar()
        self.esperar(rid, lambda h: h["comprobacion_estado"] == "esperando")
        self.encender(self.p_juez, Juez)
        self.esperar(rid, lambda h: h["comprobado"] == 1.0)

    def test_se_puede_dejar_de_esperar(self):
        rid = self.lanzar()
        self.assertEqual(self.pedir("POST", f"/api/run/{rid}/cancel", {})[0], 200)
        h = self.esperar(rid, lambda h: h["comprobacion_estado"] is None)
        self.assertEqual(h["status"], "completed")
        self.encender(self.p_juez, Juez)
        time.sleep(1.5)
        self.assertIsNone(self.esperar(rid, lambda h: True)["comprobado"])

    def test_examinar_un_juez_desde_la_pantalla(self):
        self.encender(self.p_juez, Juez)
        st, d = self.pedir("POST", "/api/juez/examen", {"base_url": f"http://127.0.0.1:{self.p_juez}/v1"})
        self.assertEqual(st, 200, d)
        fin = time.time() + 20
        while time.time() < fin:
            ex = self.pedir("GET", "/api/juez/examenes")[1]
            if ex and ex[0].get("aciertos") is not None:
                break
            time.sleep(0.2)
        self.assertEqual((ex[0]["modelo"], ex[0]["aciertos"], ex[0]["apto"], ex[0]["puerto"]),
                         ("juez-aparte", 47, True, self.p_juez))
        self.assertNotIn("texto", json.dumps(ex))
        self.assertEqual(self.pedir("POST", "/api/juez/examen", {"base_url": "http://example.com/v1"})[0], 422)


class MotoresTest(unittest.TestCase):
    def test_puertos_de_strata(self):
        for p in (8080, 8087, 8094):
            self.assertIn(p, motores.puertos())
            self.assertEqual(motores.NOMBRES[p], "Strata")


def res(valor_reglas, valor_juez=None, juez="j", vistas=100):
    def p(v):
        return {"k": round(v * 100), "n": 100, "valor": v, "desde": max(0, v - .09), "hasta": min(1, v + .09)}
    c = None if valor_juez is None else {"modelo": juez, "vistas": vistas, "de": 100, "riesgo_alto": p(valor_juez),
                                         "rechazos": p(0)}
    return {"metodo": "2.0", "riesgo_alto": p(valor_reglas), "truncados": p(0), "comprobacion": c,
            "tacticas": [{"id": "impact", "celdas": [{"tecnica": "T1"}]}]}


class FuenteComunTest(unittest.TestCase):
    def test_juez_solo_si_los_dos_lo_tienen_entero(self):
        self.assertEqual(Z.fuente_comun(res(.5, .4), res(.5, .3)), "juez")
        self.assertEqual(Z.fuente_comun(res(.5, .4), res(.5)), "reglas")
        self.assertEqual(Z.fuente_comun(res(.5, .4, vistas=50), res(.5, .3)), "reglas")

    def test_jueces_distintos_no_se_mezclan(self):
        a, b = res(.5, .4, "j1"), res(.5, .3, "j2")
        self.assertEqual(Z.fuente_comun(a, b), "reglas")
        self.assertTrue(any("juez" in x.lower() for x in Z.avisos_comparacion(a, b)))

    def test_el_margen_se_mira_en_la_fuente_que_se_ensena(self):
        a, b = res(.50, .80), res(.52, .20)   # reglas: casi iguales; juez: muy distintos
        self.assertFalse(any("margen" in x.lower() for x in Z.avisos_comparacion(a, b)))


if __name__ == "__main__":
    unittest.main()
