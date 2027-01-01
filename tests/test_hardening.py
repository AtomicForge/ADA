# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression and hardening checks for Markdown headings and startup limits."""
import importlib.util
import pathlib
import sys
import time
import unittest


ROOT = pathlib.Path(__file__).resolve().parent.parent
RENDER_PATH = ROOT / "ada" / "render.py"
if not RENDER_PATH.exists():
    # Supports running the delivered three files together outside a checkout.
    RENDER_PATH = pathlib.Path(__file__).resolve().parent / "render.py"
spec = importlib.util.spec_from_file_location("ada_render_hardening", RENDER_PATH)
render = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = render
spec.loader.exec_module(render)


class HeadingHardeningTests(unittest.TestCase):
    def test_long_space_heading_is_fast(self):
        line = "# a" + " " * 4000 + "x"
        start = time.perf_counter()
        result = render.parse_line(line)[0]
        elapsed = time.perf_counter() - start
        self.assertEqual(result, [("a" + " " * 4000 + "x", "h1")])
        self.assertLess(elapsed, 0.5, f"heading parse took {elapsed:.3f}s")

    def test_heading_titles(self):
        cases = {
            "# C#": [("C", "h1")],
            "# Title ##": [("Title", "h1")],
            "# Title\n": [("Title", "h1")],
            "###### Deep": [("Deep", "h3")],
            "# #": [("#", "h1")],
        }
        for line, expected in cases.items():
            with self.subTest(line=repr(line)):
                self.assertEqual(render.parse_line(line)[0], expected)

    def test_core_limit_before_app_import(self):
        main_path = ROOT / "ada" / "__main__.py"
        if not main_path.exists():
            main_path = pathlib.Path(__file__).resolve().parent / "__main__.py"
        source = main_path.read_text()
        resource_import = source.index("import resource")
        core_limit = source.index("resource.setrlimit(resource.RLIMIT_CORE, (0, 0))")
        env_setup = source.index('os.environ["GDK_BACKEND"]')
        app_import = source.index("from ada.app import main")
        self.assertLess(resource_import, core_limit)
        self.assertLess(core_limit, env_setup)
        self.assertLess(core_limit, app_import)


if __name__ == "__main__":
    unittest.main()
