# SPDX-License-Identifier: GPL-3.0-or-later
"""GTK integration tests. Run on a Wayland display with unittest discover -s tests/gtk.

Use real widgets and a temporary SQLCipher store. Hold workers at startup so that
late callbacks can be delivered in a deterministic order without any network.
"""
import os
import tempfile
import unittest
from unittest import mock

from ada import app
from ada.store import Store, StoreError


class ChatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.Adw.init()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = os.path.join(folder.name, "test.db")
        self.db = Store(path, "temporary test passphrase")
        self.addCleanup(self.db.close)
        self.enterContext(mock.patch.object(app, "db_path", return_value=path))
        self.enterContext(mock.patch.object(app.ChatPage, "_notify"))
        self.workers = self.enterContext(mock.patch.object(app.threading, "Thread"))
        self.window = app.Window()
        self.addCleanup(self.window.destroy)
        self.addCleanup(self.window._on_close)
        self.window._unlocked(self.db)
        self.page = self.window._chat
        self.page._models_loaded(self.page._load_id, ["local"], "")

    def send(self, text="A synthetic message long enough for memory"):
        page = self.window._chat
        page._entry.set_text(text)
        page._send()
        self.assertTrue(page._busy)
        return page._turn

    def complete(self):
        turn = self.send()
        self.page._piece(turn, "Reply")
        self.page._finished(turn, "")
        return next(iter(self.page._memory_jobs))

    def settings(self):
        dialog = app.SettingsDialog(self.db, self.page.reload)
        dialog.present(self.window)
        return dialog

    def test_missing_model_requires_selection_and_stale_list_is_ignored(self):
        chat = self.db.create_chat("Title", "missing")
        self.window._open(chat, "missing")
        page = self.window._chat
        page.reload()
        page._models_loaded(page._load_id, ["local"], "")
        page._models_loaded(page._load_id - 1, ["missing"], "")
        self.assertIsNone(page.model())
        page._entry.set_text("Draft")
        page._send()
        self.assertFalse(page._busy)
        self.assertEqual(self.db.get_messages(chat), [])
        page._dropdown.set_selected(1)
        self.assertEqual(page.model(), "local")

    def test_switch_ends_request_before_any_followup(self):
        turn = self.send()
        self.page._piece(turn, "First part")
        dialog = self.settings()
        dialog._ollama.set_text("https://second.example")
        self.workers.reset_mock()
        dialog._on_save()
        self.assertTrue(turn.cancelled())
        self.page._begin(turn, [], "")
        self.page._finished(turn, "")
        self.assertFalse(self.page._busy)
        self.assertEqual(self.page.url(), "https://second.example")
        self.assertEqual(self.db.get_messages(self.page.chat_id)[-1]["content"], "First part")
        self.workers.assert_called_once()  # only the model list for the new server
        self.assertEqual(self.workers.call_args.kwargs["target"], self.page._load_models)

    def test_delete_while_streaming_then_reuse_id(self):
        turn = self.send("First")
        self.page._piece(turn, "Old partial reply")
        self.window._delete_answer(None, "delete", self.page.chat_id)
        new = self.window._chat
        new._models_loaded(new._load_id, ["local"], "")
        self.send("Second")
        self.assertEqual(new.chat_id, self.page.chat_id)
        self.page._piece(turn, "Late text")
        self.page._finished(turn, "")
        self.assertEqual(self.db.get_messages(new.chat_id), [{"role": "user", "content": "Second"}])

    def test_late_completion_cannot_finish_the_next_message(self):
        old = self.send()
        self.page.stop()
        current = self.send("Next")
        self.page._piece(old, "Old reply")
        self.page._finished(old, "")
        self.assertIs(self.page._turn, current)
        self.assertFalse(self.page._answer)

    def test_late_title_and_memory_after_delete_are_ignored(self):
        job = self.complete()
        title = self.page._title_job
        first = self.db.list_chats()[0][1]
        self.window._delete_answer(None, "delete", self.page.chat_id)
        self.db.create_chat(first, "local")
        self.page._titled(title, first, "Old title")
        self.page._remembered(job, ["Old fact"])
        self.assertEqual(self.db.list_chats()[0][1], first)
        self.assertEqual(self.db.get_memory(), "")

    def test_disabling_memory_invalidates_pending_updates_even_if_reenabled(self):
        job = self.complete()
        self.db.set_setting("auto_memory", "0")
        self.page.reload()
        self.db.set_setting("auto_memory", "1")
        self.page._remembered(job, ["Old fact"])
        self.assertEqual(self.db.get_memory(), "")

    def test_manual_edit_wins_over_pending_update(self):
        job = self.complete()
        dialog = app.MemoryDialog(self.db, self.page)
        dialog.present(self.window)
        dialog._buffer.set_text("- Keep this")
        dialog._on_save()
        self.page._remembered(job, ["Late fact"])
        self.assertEqual(self.db.get_memory(), "- Keep this")

    def test_current_memory_job_can_still_save(self):
        job = self.complete()
        self.page._remembered(job, ["Current fact"])
        self.assertEqual(self.db.get_memory(), "- Current fact\n")

    def test_incognito_excludes_history_and_memory_from_request_and_storage(self):
        self.db.set_memory("- Existing note")
        self.window._open(incognito=True)
        page = self.window._chat
        page._models_loaded(page._load_id, ["local"], "")
        turn = self.send("Incognito question long enough for memory")
        _, messages, _ = self.workers.call_args.kwargs["args"]
        self.assertNotIn("Existing note", str(messages))
        page._piece(turn, "Private answer")
        page._finished(turn, "")
        self.assertFalse(page._memory_jobs)
        self.assertIsNone(page._title_job)
        self.assertEqual(self.db.list_chats(), [])
        self.assertEqual(self.db.get_memory(), "- Existing note")

    def test_unconfirmed_search_address_keeps_local_chat_available(self):
        self.db.set_setting("searxng_url", "http://192.168.1.23:8080")
        self.page.reload()
        self.assertEqual(self.page.url(), app.DEFAULT_URL)
        self.assertFalse(self.page._search.get_sensitive())

    def test_copy_uses_the_rendered_answer(self):
        self.page._add_answer("**Bold**\n```text\ncode\n```")
        button = self.page._box.get_last_child()
        with mock.patch.object(self.page, "get_clipboard"), mock.patch.object(app.Gdk, "ContentProvider") as provider:
            button.emit("clicked")
            provider.new_for_value.assert_called_once_with("Bold\ncode\n")

    def test_legacy_http_address_needs_confirmation_and_is_bound_to_the_url(self):
        address = "http://192.168.1.23:11434"
        self.db.set_setting("ollama_url", address)
        self.workers.reset_mock()
        self.page.reload()
        self.workers.assert_not_called()
        self.assertFalse(self.page.url())
        dialog = self.settings()
        dialog._on_save()
        warning = self.window.get_visible_dialog()
        self.assertEqual(warning.get_default_response(), "cancel")
        self.assertIn(address, warning.get_body())
        self.assertFalse(self.db.get_setting("ollama_http_ok"))
        warning.emit("response", "allow")
        self.assertEqual(self.page.url(), address)
        self.db.set_setting("ollama_url", "http://192.168.1.24:11434")
        self.page.reload()
        self.assertFalse(self.page.url())

    def test_denied_http_saves_nothing(self):
        dialog = self.settings()
        dialog._ollama.set_text("https://new.example")
        dialog._searx.set_text("http://10.1.0.2")
        dialog._auto.set_active(False)
        dialog._on_save()
        warning = self.window.get_visible_dialog()
        warning.emit("response", "cancel")
        for key in ("ollama_url", "searxng_url", "searxng_http_ok", "auto_memory"):
            self.assertEqual(self.db.get_setting(key), "")

    def test_unreadable_settings_do_not_enable_fallback_or_auto_memory(self):
        self.workers.reset_mock()
        with mock.patch.object(self.db, "get_setting", side_effect=StoreError("read failed")):
            self.page.reload()
            self.assertFalse(self.page.url())
            self.assertFalse(self.page._auto_enabled())
            self.workers.assert_not_called()
