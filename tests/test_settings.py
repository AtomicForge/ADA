# SPDX-License-Identifier: GPL-3.0-or-later
"""Every setting name the app uses must be allowed by the store (else it is silently not saved)."""
import os
import pathlib
import re
import tempfile
import unittest

from ada.store import SETTINGS, Store, StoreError

APP = pathlib.Path(__file__).resolve().parent.parent / "ada" / "app.py"


class SettingNamesTests(unittest.TestCase):
    def test_every_name_in_app_py_is_allowed(self):
        pattern = r'(?:(?:get|set)_setting\(|_preference\(\s*[\w.]+,)\s*"(\w+)"'
        names = set(re.findall(pattern, APP.read_text(encoding="utf-8")))
        self.assertTrue(names)
        self.assertEqual(names - set(SETTINGS), set())


class SettingRoundTripTests(unittest.TestCase):
    def test_zoom_and_length_survive_a_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "test.db")
            store = Store(path, "correct horse battery")
            store.set_setting("zoom", "125")
            store.set_setting("answer_length", "2")
            store.close()
            again = Store(path, "correct horse battery")
            self.assertEqual(again.get_setting("zoom"), "125")
            self.assertEqual(again.get_setting("answer_length"), "2")
            with self.assertRaises(StoreError):
                again.set_setting("nonsense", "1")
            again.close()


if __name__ == "__main__":
    unittest.main()
