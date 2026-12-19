"""Тесты склейки с Telegram на заглушке aiogram (tests/stubs) — отдельным процессом.

test_tg_glue и TgLayer из test_update_features проверяют tg.py на поддельных сообщениях,
которые настоящий aiogram не примет. Когда aiogram установлен (локально и в CI), сами они
пропускаются — поэтому здесь они запускаются ещё раз, с заглушкой на первом месте в пути.
"""
import os
import subprocess
import sys
import unittest

try:
    import aiogram
    REAL = not hasattr(aiogram, "_Magic")
except ImportError:
    REAL = False

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STUB_MODULES = ["tests.test_tg_glue", "tests.test_update_features"]


@unittest.skipUnless(REAL, "уже на заглушке: эти тесты идут напрямую")
class StubLayerTests(unittest.TestCase):
    def test_glue_on_stub_aiogram(self):
        env = dict(os.environ, PYTHONPATH=os.pathsep.join([os.path.join(ROOT, "tests", "stubs"), ROOT]))
        proc = subprocess.run([sys.executable, "-W", "error", "-m", "unittest", *STUB_MODULES],
                              cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
        report = proc.stderr[-4000:]
        self.assertEqual(proc.returncode, 0, report)
        self.assertNotIn("skipped", report.splitlines()[-1] if report else "", report)   # всё на заглушке реально выполнилось
