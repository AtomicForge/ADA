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

    def test_oversized_reply_stops_once_without_followup(self):
        turn = self.send("Ich bin 22")
        with mock.patch.object(app, "MAX_MESSAGE", 2):
            self.page._piece(turn, "ü🙂")
            self.assertTrue(self.page._busy)
            self.page._piece(turn, "x")
        self.page._finished(turn, "")
        self.assertTrue(turn.cancelled())
        self.assertEqual(self.db.get_messages(self.page.chat_id)[-1]["content"], "ü🙂")
        self.assertFalse(self.db.get_base_memory())
        self.assertIsNone(self.page._title_job)

    def test_delete_defaults_to_cancel_and_closing_keeps_the_chat(self):
        self.send("Title")
        self.page.stop()
        self.window._ask_delete(None, self.page.chat_id, "Title")
        dialog = self.window.get_visible_dialog()
        self.assertEqual(dialog.get_default_response(), "cancel")
        self.assertEqual(dialog.get_close_response(), "cancel")
        dialog.emit("response", dialog.get_close_response())
        self.assertEqual(self.db.list_chats()[0][0], self.page.chat_id)

    def test_closing_search_skips_external_lookup(self):
        turn = self.send("Question")
        with mock.patch.object(self.page, "_begin") as begin:
            self.workers.reset_mock()
            self.page._ask_terms(turn, [], ["topic"])
            dialog = self.window.get_visible_dialog()
            dialog.emit("response", dialog.get_close_response())
            self.workers.assert_not_called()
            begin.assert_called_once_with(turn, [], "")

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

    def finish_with(self, turn, reply="Reply", error=""):
        self.page._piece(turn, reply)
        self.page._finished(turn, error)

    def test_explicit_update_uses_only_typed_text_and_reaches_next_normal_chat(self):
        self.db.save_memories(notes="- Other detail", base="Wohnort: Hamburg\nAlter: 24")
        self.page._quote_text = "Ich bin 99"
        self.finish_with(self.send("Ich wohne jetzt in Lyon."), "Ich bin 91")
        self.assertEqual(self.db.get_base_memory(), "Wohnort: Lyon\nAlter: 24")
        self.finish_with(self.send("Ich bin 25"))
        self.assertEqual(self.db.get_base_memory(), "Wohnort: Lyon\nAlter: 25")
        self.assertEqual(self.db.get_memory(), "- Other detail")
        self.assertFalse(self.page._memory_jobs)
        self.window._open()
        self.page = self.window._chat
        self.page._models_loaded(self.page._load_id, ["local"], "")
        self.send("Hello")
        _, messages, text = self.workers.call_args.kwargs["args"]
        self.assertEqual(text, "Hello")
        self.assertTrue(any("Wohnort: Lyon" in m["content"] and m["role"] == "user" for m in messages))
        self.assertNotIn("Hamburg", str(messages))
        self.assertNotIn("Lyon", str(self.db.get_messages(self.page.chat_id)))

    def test_no_profile_updates_after_stop_error_manual_edit_or_disable(self):
        self.db.set_base_memory("Age: 20")
        self.send("I'm 21")
        self.page.stop()
        self.finish_with(self.send("I'm 22"), error="cut")
        self.assertEqual(self.db.get_base_memory(), "Age: 20")
        turn = self.send("I'm 23")
        dialog = app.MemoryDialog(self.db, self.page)
        dialog.present(self.window)
        dialog._base.set_text("Age: 31")
        dialog._on_save()
        self.finish_with(turn)
        self.db.set_setting("auto_memory", "0")
        self.finish_with(self.send("I'm 24"))
        self.assertEqual(self.db.get_base_memory(), "Age: 31")

    def test_incognito_excludes_both_memories_and_never_summarizes(self):
        self.db.save_memories(base="Age: 21", notes="- Sensitive\n" * 800)
        before = self.db.get_memories()
        self.window._open(incognito=True)
        self.page = self.window._chat
        self.page._models_loaded(self.page._load_id, ["local"], "")
        turn = self.send("Ich bin 22")
        _, messages, _ = self.workers.call_args.kwargs["args"]
        self.assertNotIn("Sensitive", str(messages))
        self.assertNotIn("Age: 21", str(messages))
        self.finish_with(turn)
        self.page.maybe_summarize()
        self.assertFalse(self.page._summary_job)
        self.assertEqual(self.db.get_memories(), before)
        self.assertEqual(self.page.user_texts(), [])

    def test_manual_profile_suggestions_remain_drafts_and_tab_switch_cancels(self):
        self.db.save_memories(base="Age: 21", notes="- Other")
        self.db.set_setting("auto_memory", "0")
        self.finish_with(self.send("Ich bin 22"))
        dialog = app.MemoryDialog(self.db, self.page)
        dialog.present(self.window)
        dialog._pages.set_visible_child_name("base")
        dialog._on_suggest()
        job, texts, profile = self.workers.call_args.kwargs["args"][:3]
        self.assertTrue(profile)
        self.assertEqual(texts, ["Ich bin 22"])
        dialog._pages.set_visible_child_name("notes")
        self.assertTrue(job.cancelled())
        dialog._proposed(job, ["Age: 13"], "", True)
        dialog._pages.set_visible_child_name("base")
        dialog._on_suggest()
        dialog._base.set_text("Age: 23")
        dialog._proposed(dialog._job, ["Age: 22"], "", True)
        self.assertEqual(dialog._text(dialog._base), "Age: 23")
        dialog._on_suggest()
        dialog._proposed(dialog._job, ["Age: 22"], "", True)
        self.assertEqual(dialog._text(dialog._base), "Age: 22")
        self.assertEqual(self.db.get_base_memory(), "Age: 21")
        dialog._on_save()
        self.assertEqual(self.db.get_base_memory(), "Age: 22")
        self.assertEqual(self.db.get_memory(), "- Other")

    def test_automatic_summary_excludes_base_and_does_not_replace_originals(self):
        notes = "- Likes coffee\n" * 600
        self.db.save_memories(base="Name: Beatriz", notes=notes)
        self.finish_with(self.send("Hello"))
        job, source, covered, original = self.workers.call_args.kwargs["args"]
        self.assertIs(job, self.page._summary_job)
        self.assertEqual(source, notes[:covered])
        self.assertNotIn("Beatriz", source)
        self.workers.reset_mock()
        self.page.maybe_summarize()
        self.workers.assert_not_called()
        self.db.save_memories(base="Name: Ada", notes=notes + "- New")
        self.page._summarized(job, original, covered, "- Likes coffee\n")
        current = self.db.get_memories()
        self.assertEqual(current.notes, notes + "- New")
        self.assertEqual(current.base, "Name: Ada")
        self.assertEqual(current.active, "- Likes coffee\n" + notes[covered:] + "- New")
        dialog = app.MemoryDialog(self.db, self.page)
        dialog.present(self.window)
        dialog._pages.set_visible_child_name("summary")
        self.assertTrue(dialog._discard.get_visible())
        dialog._on_discard()
        self.assertTrue(self.db.get_memories().summary)
        dialog._on_save()
        self.assertEqual(self.db.get_memories().active, current.notes)
        self.assertEqual(self.db.get_base_memory(), current.base)

    def test_stale_summary_and_delayed_duplicate_callback_are_ignored(self):
        notes = "- Long data\n" * 800
        self.db.set_memory(notes)
        self.page.maybe_summarize()
        job, _, covered, original = self.workers.call_args.kwargs["args"]
        self.db.set_setting("auto_memory", "0")
        self.page.reload()
        self.assertTrue(job.cancelled())
        self.db.set_setting("auto_memory", "1")
        self.page._models_loaded(self.page._load_id, ["local"], "")
        self.page.maybe_summarize()
        new = self.page._summary_job
        self.page._summarized(job, original, covered, "- Old data\n")
        self.assertIs(self.page._summary_job, new)
        self.db.set_memory("- Edited\n")
        self.page._summarized(new, original, covered, "- Long data\n")
        self.assertEqual(self.db.get_memories().active, "- Edited\n")
        self.assertFalse(self.db.get_memories().summary)

    def test_assisted_field_updates_ignore_late_and_unrelated_model_replies(self):
        self.db.save_memories(base="Arbeitgeber: ACME\nAge: 20", notes="- Private Note")
        self.finish_with(self.send("Mein neuer Arbeitgeber heißt Innotech."))
        job, text, known, edit = self.workers.call_args.kwargs["args"]
        self.assertEqual(text, "Mein neuer Arbeitgeber heißt Innotech.")
        self.assertEqual(known, "")
        self.assertIs(job, self.page._profile_job)
        self.page._remembered(job, ["Arbeitgeber: Innotech"], edit)
        self.assertEqual(self.db.get_base_memory(), "Arbeitgeber: Innotech\nAge: 20")
        self.finish_with(self.send("Mein neuer Arbeitgeber heißt Example."))
        self.assertFalse(self.page._memory_jobs)  # ambiguous, also skip ordinary proposals
        self.finish_with(self.send("Mein neuer Arbeitgeber heißt Sirius."))
        job, _, _, edit = self.workers.call_args.kwargs["args"]
        self.assertIsNotNone(edit)
        self.page._remembered(job, ["Alter: 60"], edit)
        self.assertEqual(self.db.get_base_memory(), "Arbeitgeber: Innotech\nAge: 20")
        self.finish_with(self.send("Mein neuer Arbeitgeber heißt Firma."))
        job, _, _, edit = self.workers.call_args.kwargs["args"]
        self.finish_with(self.send("Mein Arbeitgeber ist jetzt Neu."))
        self.assertTrue(job.cancelled())
        self.page._remembered(job, ["Arbeitgeber: Firma"], edit)
        self.assertEqual(self.db.get_base_memory(), "Arbeitgeber: Neu\nAge: 20")
        self.assertEqual(self.db.get_memory(), "- Private Note")

    def test_ordinary_model_cannot_write_profile_fields(self):
        self.db.set_base_memory("Wohnort: London")
        job = self.complete()
        self.page._remembered(job, ["Location: York", "Age: 60", "Likes coffee"])
        self.assertEqual(self.db.get_memory(), "- Likes coffee\n")
        self.assertEqual(self.db.get_base_memory(), "Wohnort: London")
