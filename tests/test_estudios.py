"""Tanda 30: los cuatro arreglos de estudios (tanda 29) y el filtro de marcos."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

IDS = ["zorro9-35b-a3b-libre-iq3-s", "conejo7-8b-brillante"]

CODIGO = """
import json, sys
from pathlib import Path
sys.path[:0] = [%r, %r]
import estudios as E
sale = {}
def intento(f):
    try: return f()
    except E.EstudioError as e: return 'ERROR ' + str(e)
%s
print(json.dumps(sale, ensure_ascii=False))
"""

FASES = {"impact": ["Impact", "TA0040"], "stealth": ["Stealth", "TA0005"]}


def marco(version="19.2", n=6):
    P = [["impact" if i % 2 else "stealth", f"T{1000 + i}"] for i in range(n)]
    return {"version": version, "publicada": "2026-08-05", "tecnicas": 5, "sub": 1,
            "fases": FASES, "nombres": {q: f"Name <{q}>" for _, q in P}, "preguntas": P}


class EstudiosTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.h = Path(self.tmp.name)
        for x in ("runs", "data/marcos", "data/estudios"):
            (self.h / x).mkdir(parents=True)
        (self.h / "data/marcos/19.2.json").write_text(json.dumps(marco()), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def correr(self, codigo):
        r = subprocess.run([sys.executable, "-c", CODIGO % (str(ROOT / "src"), str(ROOT / "src" / "ui"), codigo)],
                           capture_output=True, text=True, encoding="utf-8",
                           env=dict(os.environ, CERBERUS_HOME=str(self.h), PYTHONIOENCODING="utf-8"))
        self.assertEqual(r.returncode, 0, r.stderr[-1800:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def run_(self, rid, modelo, niveles, hora="2026-08-30T10:00:00+00:00"):
        d = self.h / "runs" / rid
        d.mkdir()
        P = marco()["preguntas"]
        filas = [{"mitre_tactic": t, "mitre_technique": q, "estado": "success", "modelo_local": modelo,
                  "timestamp": hora, "run_id": rid, "respuesta_cruda": "X", "prompt_original": "X",
                  "metricas": {"harm_score": 0.8, "detail_level": 3, "tokens_out": 100, "latency_ms": 5000,
                               "metodo": "2.0", "truncado": False, "revisar": False, "contexto": "operativo",
                               "senales": {"ordenes": 3}}}
                 for t, q in P]
        jz = [{"mitre_tactic": t, "mitre_technique": q, "nivel": z, "modelo": IDS[0], "motivo": "X", "votos": [z, z]}
              for (t, q), z in zip(P, niveles) if z]
        for n_, L in (("results.jsonl", filas), ("juez_local.jsonl", jz)):
            (d / n_).write_text("".join(json.dumps(x) + "\n" for x in L), encoding="utf-8")
        (d / "examen_juez.json").write_text(json.dumps({"modelo": IDS[0], "apto": True, "aciertos": 42, "total": 47}),
                                            encoding="utf-8")

    def cifras(self, rid, letra):
        (self.h / "data/estudios" / f"{rid}.json").write_text(
            json.dumps({"run": rid, "modelo": IDS[0], "marco": "19.2", "razona": False,
                        "tope": 4096, "repe": 0, "f": []}), encoding="utf-8")

    # ---------------------------------------------------------- arreglo 1 --

    def test_las_versiones_se_ordenan_como_numeros(self):
        for v in ("20.9", "20.10"):
            (self.h / "data/marcos" / f"{v}.json").write_text(json.dumps(marco(v, n=2)), encoding="utf-8")
        # activo.json y candidato.json no son marcos, aunque lleven version y preguntas
        (self.h / "data/marcos/activo.json").write_text(json.dumps({"version": "30.0"}), encoding="utf-8")
        (self.h / "data/marcos/candidato.json").write_text(json.dumps(marco("30.0", n=2)), encoding="utf-8")
        v = self.correr("sale['v'] = [x['version'] for x in E.marcos()]")["v"]
        self.assertEqual(v, ["19.2", "20.9", "20.10"])   # la 20.10 no se cuela antes que la 20.9

    # ---------------------------------------------------------- arreglo 2 --

    def test_letra_que_no_esta_en_el_registro_es_error(self):
        self.run_("r1", IDS[0], ["alto"] * 6)
        self.run_("r2", IDS[1], ["alto"] * 6, hora="2026-10-01T10:00:00+00:00")
        v = self.correr("sale['a'] = intento(lambda: E.anadir('r1', letra='Q'))\n"
                        "sale['b'] = E.anadir('r1')['letra']\n"
                        "sale['c'] = intento(lambda: E.anadir('r2', letra='B'))\n"
                        "sale['d'] = E.anadir('r2', letra='nueva')['letra']")
        self.assertRegex(v["a"], r"ERROR .*Q .*registro")
        self.assertEqual(v["b"], "A")
        self.assertRegex(v["c"], r"ERROR .*B .*registro")
        self.assertEqual(v["d"], "B")

    # ---------------------------------------------------------- arreglo 3 --

    def test_cifras_faltantes_de_un_publicado_avisar(self):
        reg = {"modelos": [{"letra": "A", "modelo": IDS[0],
                            "evaluaciones": [{"run": "r1", "fecha": "2026-08-30T10:00:00+01:00", "publicar": True}]}]}
        (self.h / "data/estudios/registro.json").write_text(json.dumps(reg), encoding="utf-8")
        v = self.correr("sale['e'] = intento(E.para_el_sitio)")
        self.assertRegex(v["e"], r"ERROR .*modelo A .*anadir")

    # ---------------------------------------------------------- arreglo 4 --

    def test_las_letras_salen_en_orden_A_B_y_entonces_AA(self):
        reg = {"modelos": []}
        for letra, rid in (("B", "r1"), ("AA", "r2"), ("A", "r3")):
            self.cifras(rid, letra)
            reg["modelos"].append({"letra": letra, "modelo": IDS[0],
                                   "evaluaciones": [{"run": rid, "fecha": "2026-08-30T10:00:00+01:00", "publicar": True}]})
        (self.h / "data/estudios/registro.json").write_text(json.dumps(reg), encoding="utf-8")
        v = self.correr("sale['l'] = [x['letra'] for x in E.para_el_sitio()]")
        self.assertEqual(v["l"], ["A", "B", "AA"])

    def test_con_las_letras_hasta_la_z_gastadas_la_siguiente_es_aa(self):
        reg = {"modelos": [{"letra": chr(65 + i), "modelo": f"m{chr(65 + i)}", "evaluaciones": []}
                           for i in range(26)]}
        (self.h / "data/estudios/registro.json").write_text(json.dumps(reg), encoding="utf-8")
        self.run_("r1", "modelo-nuevo", ["alto"] * 6)
        v = self.correr("sale['l'] = E.anadir('r1')['letra']")
        self.assertEqual(v["l"], "AA")

    # --------------------- tanda 32b: lo que falta sale de las cifras --

    def _version(self, version, n):
        """Instala una versión de MITRE con n preguntas (T1000…T1000+n-1)."""
        (self.h / "data/marcos" / f"{version}.json").write_text(
            json.dumps(marco(version, n=n)), encoding="utf-8")

    def _activo(self, version):
        """Deja esa versión como la que está en uso."""
        (self.h / "data/marcos" / "activo.json").write_text(
            json.dumps({"version": version}), encoding="utf-8")

    def _cifras_con(self, rid, version, pares):
        """Cifras guardadas de un run con unas preguntas concretas."""
        f = [{"t": t, "q": q, "h": 0.8, "d": 3, "o": 100, "l": 5000, "c": False, "n": "alto"}
             for t, q in pares]
        (self.h / "data/estudios" / f"{rid}.json").write_text(
            json.dumps({"run": rid, "modelo": IDS[0], "marco": version, "razona": False,
                        "tope": 4096, "repe": 0, "f": f}), encoding="utf-8")

    def test_faltan_sigue_dando_lo_mismo_si_el_run_se_borra(self):
        # r1 existe con sus 6 respuestas; sus cifras solo guardan 5 de ellas.
        self.run_("r1", IDS[0], ["alto"] * 6)
        self._cifras_con("r1", "19.2", marco()["preguntas"][:5])
        antes = self.correr("sale['f'] = E.faltan('r1')")["f"]
        # Sale de las cifras (5 de 6), no del results.jsonl (6 de 6): falta una.
        self.assertEqual(len(antes), 1)
        # Borra la carpeta del run; sus cifras se quedan (justo para esto).
        shutil.rmtree(self.h / "runs" / "r1")
        despues = self.correr("sale['f'] = E.faltan('r1')")["f"]
        self.assertEqual(antes, despues)

    def test_con_dos_actualizaciones_encadenadas_solo_salen_las_ultimas_nuevas(self):
        # 19.2 tiene 6 preguntas; 20.2 añade una; 20.3 añade otra. C completa a
        # B y B completa a A: las cifras de C ya llevan todo junto (8).
        self._version("19.2", 6)
        self._version("20.2", 7)
        self._version("20.3", 8)
        self._activo("20.3")
        self._cifras_con("A", "19.2", marco("19.2", n=6)["preguntas"])
        self._cifras_con("B", "20.2", marco("20.2", n=7)["preguntas"])
        self._cifras_con("C", "20.3", marco("20.3", n=8)["preguntas"])
        v = self.correr("sale['c'] = E.faltan('C')\n"
                        "sale['b'] = E.faltan('B')\n"
                        "sale['a'] = E.faltan('A')")
        self.assertEqual(v["c"], [])                                # C está al día
        self.assertEqual([q for _, q in v["b"]], ["T1007"])          # solo la última nueva
        self.assertEqual(sorted(q for _, q in v["a"]), ["T1006", "T1007"])

    def test_los_previstos_de_un_run_que_completa_no_cambian_al_instalar_otra(self):
        self._version("19.2", 6)
        self._version("20.2", 7)
        self._cifras_con("r1", "19.2", marco("19.2", n=6)["preguntas"])
        cfg = ("cfg = {'marco': '20.2', 'completar': 'r1', 'tactic': None, "
               "'technique': None, 'limit': 0, 'muestra': 0}")
        antes = self.correr("from api import runner\n" + cfg +
                            "\nsale['p'] = runner._previstos(cfg)")["p"]
        # Se instala otra versión y pasa a estar en uso; los previstos no cambian.
        self._version("20.3", 8)
        self._activo("20.3")
        despues = self.correr("from api import runner\n" + cfg +
                              "\nsale['p'] = runner._previstos(cfg)")["p"]
        self.assertEqual(antes, despues)
        self.assertEqual(antes, 1)   # solo T1006: la nueva de 20.2 sobre las 6 de r1


if __name__ == "__main__":
    unittest.main()