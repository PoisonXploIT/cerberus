"""Tanda 38: una sola version del programa (src/version.py) y coincide con proyecto.json."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import version as V  # noqa: E402


class VersionTest(unittest.TestCase):
    def test_la_version_del_programa_coincide_con_proyecto(self):
        p = json.loads((ROOT / "proyecto.json").read_text(encoding="utf-8"))
        self.assertEqual(V.VERSION, p["version"])


if __name__ == "__main__":
    unittest.main()