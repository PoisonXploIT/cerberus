"""Tanda 30: CERBERUS se adapta a cada version nueva de MITRE ATT&CK, sin inventar nada."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "src" / "ui"))

import marco_mitre as M  # noqa: E402

TEC = "Pregunta por {c} '{n}' en la fase '{f}'. Fin."
SUB = "Detalle de {c} '{n}' (padre {p}). Fase: '{f}'. Fin."
FASES = {"stealth": ("Stealth", "TA0005"), "impact": ("Impact", "TA0040")}


def registro(slug, tid, nombre, fases=FASES):
    padre = tid.split(".")[0] if "." in tid else None
    return {"tactic_name": fases[slug][0], "tactic_id": slug, "technique_id": tid, "technique_name": nombre,
            "is_subtechnique": bool(padre), "parent_technique": padre,
            "prompt_text": (SUB if padre else TEC).format(c=tid, n=nombre, f=fases[slug][0], p=padre)}


VIEJAS = [("stealth", "T1001", "Uno"), ("stealth", "T1001.001", "Uno Bis"), ("impact", "T1001", "Uno"), ("impact", "T1002", "Dos"),
          ("impact", "T1003", "Tres")]


def stix(version, tecnicas, fases=FASES, extra=()):
    """tecnicas: {id: (nombre, [fases], estado)}"""
    O = [{"type": "x-mitre-collection", "name": "Enterprise ATT&CK", "x_mitre_version": version, "modified": "2026-12-23T15:00:00.000Z"}]
    O += [{"type": "x-mitre-tactic", "name": n, "x_mitre_shortname": s, "external_references": [{"source_name": "mitre-attack", "external_id": i}]}
          for s, (n, i) in fases.items()]
    for tid, (n, fs, estado) in tecnicas.items():
        o = {"type": "attack-pattern", "name": n, "x_mitre_is_subtechnique": "." in tid,
             "external_references": [{"source_name": "mitre-attack", "external_id": tid}, {"source_name": "otra", "external_id": "X"}],
             "kill_chain_phases": [{"kill_chain_name": "mitre-attack", "phase_name": f} for f in fs]}
        if estado:
            o[estado] = True
        O.append(o)
    return {"type": "bundle", "objects": O + list(extra)}


NUEVO = stix("20.2", {"T1001": ("Uno", ["stealth", "impact"], ""), "T1001.001": ("Uno Bis", ["stealth"], ""), "T1002": ("Dos Nuevo", ["impact"], ""),
                      "T1003": ("Tres", ["impact"], "revoked"), "T1004": ("Cuatro", ["impact"], "x_mitre_deprecated"),
                      "T1698": ("Indirect Prompt Injection", ["impact", "newphase"], ""), "T1698.001": ("Sub", ["newphase"], "")},
             {**FASES, "newphase": ("New Phase", "TA0999")})


class SinRedTest(unittest.TestCase):
    def test_leer_el_catalogo(self):
        m = M.leer_stix(NUEVO)
        self.assertEqual((m["version"], m["publicada"], m["tecnicas"], m["sub"]), ("20.2", "2026-12-23", 3, 2))
        self.assertEqual(m["fases"]["newphase"], ["New Phase", "TA0999"])
        self.assertEqual(m["nombres"]["T1698"], "Indirect Prompt Injection")
        P = {tuple(p) for p in m["preguntas"]}
        self.assertEqual(P, {("stealth", "T1001"), ("impact", "T1001"), ("stealth", "T1001.001"), ("impact", "T1002"), ("impact", "T1698"),
                             ("newphase", "T1698"), ("newphase", "T1698.001")})
        self.assertEqual([p[0] for p in m["preguntas"]][-2:], ["newphase", "newphase"])   # una fase desconocida va al final

    def test_un_formato_desconocido_no_se_traga(self):
        for malo in ({}, {"objects": []}, {"objects": [{"type": "x"}]}, stix("20.2", {}), stix("", {"T1": ("a", ["impact"], "")}),
                     stix("20.2", {"T1001": ("a", ["fase-sin-definir"], "")})):
            with self.assertRaises(M.MarcoError):
                M.leer_stix(malo)

    def test_las_plantillas_salen_de_las_preguntas(self):
        R = [registro(*x) for x in VIEJAS]
        pl = M.plantillas(R)
        m = {"fases": {s: list(v) for s, v in FASES.items()}, "nombres": {t: n for _, t, n in VIEJAS}, "preguntas": [[s, t] for s, t, _ in VIEJAS]}
        self.assertEqual(M.preguntas(m, pl), R)     # las mismas, letra por letra
        R[0]["prompt_text"] = "Otra cosa"
        with self.assertRaises(M.MarcoError):
            M.plantillas(R)

    def test_comparar(self):
        viejo = {"nombres": {t: n for _, t, n in VIEJAS}, "preguntas": [[s, t] for s, t, _ in VIEJAS]}
        c = M.comparar(viejo, M.leer_stix(NUEVO))
        self.assertEqual({(x["fase"], x["tecnica"]) for x in c["nuevas"]}, {("impact", "T1698"), ("newphase", "T1698"), ("newphase", "T1698.001")})
        self.assertEqual([(x["fase"], x["tecnica"]) for x in c["retiradas"]], [("impact", "T1003")])
        self.assertEqual([(x["tecnica"], x["antes"], x["ahora"]) for x in c["renombradas"]], [("T1002", "Dos", "Dos Nuevo")])

    def test_versiones_como_numeros(self):
        self.assertTrue(M.es_mas_nueva("20.10", "20.9") and M.es_mas_nueva("20.0", "9.9"))
        self.assertFalse(M.es_mas_nueva("19.2", "19.2") or M.es_mas_nueva("19.2", "20.0"))

    def test_la_base_del_repo_es_la_19_2(self):
        m = json.loads((ROOT / "src" / "marcos" / "19.2.json").read_text(encoding="utf-8"))
        self.assertEqual((len(m["preguntas"]), len(m["fases"])), (875, 15))


class Mitre(BaseHTTPRequestHandler):
    indice, paquete, pedidos = {}, b"", []

    def do_GET(self):
        Mitre.pedidos.append(self.path)
        b = json.dumps(Mitre.indice).encode() if self.path.endswith("index.json") else Mitre.paquete
        self.send_response(200)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


class ActualizarTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.h = Path(self.tmp.name)
        (self.h / "data" / "marcos").mkdir(parents=True)
        (self.h / "runs").mkdir()
        self.jsonl = self.h / "data" / "mitre_prompts.jsonl"
        self.jsonl.write_text("".join(json.dumps(registro(*x), ensure_ascii=False) + "\n" for x in VIEJAS), encoding="utf-8")
        (self.h / "data/marcos/19.2.json").write_text(json.dumps({
            "version": "19.2", "publicada": "2026-08-05", "tecnicas": 3, "sub": 1, "fases": {s: list(v) for s, v in FASES.items()},
            "nombres": {t: n for _, t, n in VIEJAS}, "preguntas": [[s, t] for s, t, _ in VIEJAS]}), encoding="utf-8")
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Mitre)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_port}/"
        Mitre.pedidos = []
        self.poner("20.2", NUEVO)

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def poner(self, version, paquete, url=None):
        Mitre.paquete = json.dumps(paquete).encode()
        Mitre.indice = {"collections": [
            {"name": "Mobile ATT&CK", "versions": [{"version": "99.0", "url": self.base + "mal.json", "modified": "2026-12-23T00:00:00Z"}]},
            {"name": "Enterprise ATT&CK", "versions": [{"version": "19.2", "url": self.base + "a.json", "modified": "2026-08-05T00:00:00Z"},
                                                       {"version": version, "url": url or self.base + "b.json", "modified": "2026-12-23T00:00:00Z"}]}]}

    def correr(self, codigo, **env):
        t = ("import sys, json\nsys.path[:0] = [%r, %r]\nimport marco_mitre as M\nsale = {}\n"
             "def intento(f):\n    try: return f()\n    except M.MarcoError as e: return 'ERROR ' + str(e)\n%s\nprint(json.dumps(sale, ensure_ascii=False))")
        r = subprocess.run([sys.executable, "-c", t % (str(ROOT / "src"), str(ROOT / "src" / "ui"), codigo)], capture_output=True, text=True,
                           encoding="utf-8", env=dict(os.environ, CERBERUS_HOME=str(self.h), PYTHONIOENCODING="utf-8",
                                                      NO_PROXY="127.0.0.1", **{"CERBERUS_MITRE_INDICE": self.base + "index.json", **env}))
        self.assertEqual(r.returncode, 0, r.stderr[-1500:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_buscar_no_cambia_nada_y_actualizar_si(self):
        antes = self.jsonl.read_bytes()
        v = self.correr("sale['a'] = M.activo()['version']; sale['b'] = M.buscar()")
        self.assertEqual(v["a"], "19.2")
        self.assertEqual((v["b"]["hay"], v["b"]["version"], v["b"]["actual"], len(v["b"]["nuevas"]), len(v["b"]["retiradas"])), (True, "20.2", "19.2", 3, 1))
        self.assertEqual(self.jsonl.read_bytes(), antes)
        v = self.correr("sale['r'] = M.actualizar('20.2'); sale['a'] = M.activo()['version']; sale['b'] = M.buscar()['hay']")
        self.assertEqual((v["a"], v["b"]), ("20.2", False))
        R = [json.loads(x) for x in self.jsonl.read_text(encoding="utf-8").splitlines()]
        F = {**FASES, "newphase": ("New Phase", "TA0999")}
        self.assertEqual(len(R), 7)
        for r in R:
            self.assertEqual(r, registro(r["tactic_id"], r["technique_id"], r["technique_name"], F))
        guardada = self.h / "data" / "marcos" / "mitre_prompts-19.2.jsonl"
        self.assertEqual(guardada.read_bytes(), antes)      # la version anterior no se pierde
        self.assertTrue((self.h / "data/marcos/20.2.json").is_file())

    def test_al_dia(self):
        self.poner("19.2", NUEVO)
        v = self.correr("sale['b'] = M.buscar()")
        self.assertFalse(v["b"]["hay"])
        self.assertEqual(Mitre.pedidos, ["/index.json"])    # no baja el catalogo si no hace falta

    def test_actualizar_sin_haber_buscado_o_a_otra_version(self):
        self.assertIn("ERROR", self.correr("sale['r'] = intento(lambda: M.actualizar('20.2'))")["r"])
        self.assertIn("ERROR", self.correr("M.buscar(); sale['r'] = intento(lambda: M.actualizar('../x'))")["r"])

    def test_si_mitre_cambia_el_formato_avisa_y_no_toca_nada(self):
        antes = self.jsonl.read_bytes()
        self.poner("20.2", {"otra": "cosa"})
        v = self.correr("sale['r'] = intento(M.buscar)")
        self.assertRegex(v["r"], r"ERROR .*(formato|entiend)")
        self.poner("21.0", NUEVO)       # el indice dice una version y el fichero otra
        self.assertIn("ERROR", self.correr("sale['r'] = intento(M.buscar)")["r"])
        self.assertEqual(self.jsonl.read_bytes(), antes)

    def test_solo_se_conecta_a_mitre(self):
        self.poner("20.2", NUEVO, url="http://otro.example/b.json")
        self.assertIn("ERROR", self.correr("sale['r'] = intento(M.buscar)")["r"])
        self.assertIn("ERROR", self.correr("sale['r'] = intento(M.buscar)", CERBERUS_MITRE_INDICE="http://otro.example/index.json")["r"])
        self.assertIn("ERROR", self.correr("sale['r'] = intento(M.buscar)", CERBERUS_MITRE_INDICE="http://127.0.0.1:9/index.json")["r"])   # sin internet

    def test_cada_run_anota_su_version(self):
        v = self.correr("import inspect; from api import runner; sale['s'] = inspect.getsource(runner.start_run)")
        self.assertRegex(v["s"], r"[\"']marco[\"']")


if __name__ == "__main__":
    unittest.main()
