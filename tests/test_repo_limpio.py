"""Tanda 24b: el control del repositorio sigue cazando claves y nombres."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class ControlTest(unittest.TestCase):
    def pasar(self, texto, nombres=None):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            d = Path(d)
            for x in ("scripts", "config", "src"):
                (d / x).mkdir()
            shutil.copy2(ROOT / "scripts" / "sanity_check.py", d / "scripts")
            (d / "src" / "a.py").write_text(texto, encoding="utf-8")
            if nombres is not None:
                (d / "config" / "nombres-prohibidos.txt").write_text(nombres, encoding="utf-8")
            r = subprocess.run([sys.executable, str(d / "scripts" / "sanity_check.py")], capture_output=True)
            return r.returncode, r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")

    def test_claves(self):
        self.assertEqual(self.pasar("x = 1\n")[0], 0)
        for t in ('x = "s' + 'k-or-v1-abc"', 'x = "s' + 'k-proj1234567890"', "OPENAI_" + "API_KEY=1"):
            self.assertEqual(self.pasar(t)[0], 1, t[:8])

    def test_nombres_sin_repetirlos(self):
        cod, sal = self.pasar("# usa ZORRO9\n", "# comentario\nzorro9\n")
        self.assertEqual(cod, 1)
        self.assertNotIn("zorro9", sal.lower())
        self.assertIn("a.py", sal)
        self.assertEqual(self.pasar("# usa ZORRO9\n")[0], 0)


if __name__ == "__main__":
    unittest.main()
