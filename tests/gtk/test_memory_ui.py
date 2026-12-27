# SPDX-License-Identifier: GPL-3.0-or-later
"""The owner decides about changes to saved entries. Needs a display."""
import unittest

from ada import app
from tests.gtk import test_chat

OLD, NEW = "User is working on xy", "xy is finished"


class MemoryUiTests(unittest.TestCase):
    setUpClass = test_chat.ChatTests.__dict__["setUpClass"]
    send, complete, finish_with = (test_chat.ChatTests.send, test_chat.ChatTests.complete,
                                   test_chat.ChatTests.finish_with)

    def setUp(self):
        test_chat.ChatTests.setUp(self)
        self.db.set_memory(f"- {OLD}\n- Other\n")

    def propose(self, changes=((OLD, NEW),), facts=()):
        job = self.complete()
        self.page._remembered(job, list(facts), None, list(changes))

    def click(self, label):
        def walk(widget):
            if isinstance(widget, app.Gtk.Button) and widget.get_label() == label:
                return widget
            child = widget.get_first_child()
            while child:
                if found := walk(child):
                    return found
                child = child.get_next_sibling()
        walk(self.page._change_bar).emit("clicked")

    def test_nothing_changes_without_a_click(self):
        self.propose(facts=["Likes tea"])
        self.assertTrue(self.page._change_bar.get_visible())
        self.assertIn(f"Old: {OLD}\nNew: {NEW}", self.page._change_label.get_text())
        self.assertFalse(self.page._change_label.get_use_markup())
        self.assertEqual(self.db.get_memory(), f"- {OLD}\n- Other\n- Likes tea\n")

    def test_the_keyboard_cannot_reach_the_buttons_by_accident(self):
        self.propose()
        row = self.page._change_bar.get_last_child()
        button = row.get_first_child()
        while button:
            self.assertFalse(button.get_focusable(), button.get_label())
            button = button.get_next_sibling()

    def test_replace_keep_both_and_ignore(self):
        for label, expected in (("Replace", f"- {NEW}\n- Other\n"),
                                ("Keep both", f"- {OLD}\n- Other\n- {NEW}\n"),
                                ("Ignore", f"- {OLD}\n- Other\n")):
            with self.subTest(label=label):
                self.db.set_memory(f"- {OLD}\n- Other\n")
                self.propose()
                self.click(label)
                self.assertEqual(self.db.get_memory(), expected)
                self.assertFalse(self.page._change_bar.get_visible())

    def test_an_entry_edited_in_between_is_not_replaced(self):
        self.propose()
        self.db.set_memory("- Something else\n")
        self.click("Replace")
        self.assertEqual(self.db.get_memory(), "- Something else\n")
        self.assertIn("Nothing was replaced", self.page._info.get_text())

    def test_questions_wait_their_turn_and_follow_an_accepted_change(self):
        self.propose()
        self.propose(changes=((OLD, "xy was released"),))
        self.assertIn(NEW, self.page._change_label.get_text())  # the shown question does not move
        self.click("Replace")
        self.assertIn(f"Old: {NEW}\nNew: xy was released", self.page._change_label.get_text())
        self.click("Replace")
        self.assertEqual(self.db.get_memory(), "- xy was released\n- Other\n")

    def test_editing_memory_or_turning_it_off_drops_open_questions(self):
        self.propose()
        dialog = app.MemoryDialog(self.db, self.page)
        dialog.present(self.window)
        dialog._on_save()
        self.assertFalse(self.page._change_bar.get_visible())
        self.propose()
        self.db.set_setting("auto_memory", "0")
        self.page.reload()
        self.assertFalse(self.page._change_bar.get_visible())
        self.assertEqual(self.db.get_memory(), f"- {OLD}\n- Other\n")

    def test_suggest_and_tidy_only_change_the_draft(self):
        self.finish_with(self.send("short"))
        dialog = app.MemoryDialog(self.db, self.page)
        dialog.present(self.window)
        dialog._on_suggest()
        job = self.workers.call_args.kwargs["args"][0]
        dialog._proposed(job, ["Likes tea"], "", False, [(OLD, NEW)])
        self.assertEqual(dialog._text(dialog._buffer), f"- {NEW}\n- Other\n- Likes tea\n")
        self.assertIn(f"{OLD} → {NEW}", dialog._status.get_text())
        dialog._on_tidy()
        self.assertFalse(dialog._suggest.get_sensitive())
        job, notes = self.workers.call_args.kwargs["args"]
        dialog._tidied(job, [([NEW, "Other"], "Both")])
        self.assertEqual(dialog._text(dialog._buffer), "- Both\n- Likes tea\n")
        self.assertIn("Review before saving", dialog._status.get_text())
        self.assertEqual(self.db.get_memory(), f"- {OLD}\n- Other\n")
        dialog._on_save()
        self.assertEqual(self.db.get_memory(), "- Both\n- Likes tea\n")

    def test_default_model_is_used_for_new_chats_only(self):
        def models(page, names=("alpha", "beta")):
            page._models_loaded(page._load_id, list(names), "")

        self.db.set_setting("default_model", "beta")
        self.window._open()
        page = self.window._chat
        models(page)
        self.assertEqual(page.model(), "beta")
        saved = self.db.create_chat("t", "alpha")
        self.window._open(saved, "alpha")
        models(self.window._chat)
        self.assertEqual(self.window._chat.model(), "alpha")  # a saved chat keeps its model
        self.window._chat.reload()
        models(self.window._chat)
        self.assertEqual(self.window._chat.model(), "alpha")

    def test_changing_the_default_applies_to_the_open_new_chat(self):
        self.window._open()
        page = self.window._chat
        page._models_loaded(page._load_id, ["alpha", "beta"], "")
        dialog = app.SettingsDialog(self.db, page.reload, self.window)
        dialog.present(self.window)
        dialog._model.set_selected(dialog._model_names.index("beta"))
        dialog._on_save()
        page._models_loaded(page._load_id, ["alpha", "beta"], "")
        self.assertEqual((self.db.get_setting("default_model"), page.model()), ("beta", "beta"))

    def test_a_missing_default_model_is_not_silently_replaced(self):
        self.db.set_setting("default_model", "gone")
        self.window._open()
        page = self.window._chat
        page._models_loaded(page._load_id, ["alpha"], "")
        self.assertIsNone(page.model())
        dialog = app.SettingsDialog(self.db, page.reload, self.window)
        self.assertEqual(dialog._model_names, ["", "alpha", "gone"])  # saving keeps the choice


if __name__ == "__main__":
    unittest.main()
