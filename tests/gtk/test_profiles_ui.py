# SPDX-License-Identifier: GPL-3.0-or-later
"""Unlock screen and Lock with several profiles. Needs a display and the real SQLCipher."""
import os
import tempfile
import unittest
from unittest import mock

from ada import app, store
from tests.test_store import REAL

FIRST, SECOND = "temporary test passphrase", "second test passphrase"


def widgets(widget, kind):
    found = [widget] if isinstance(widget, kind) else []
    child = widget.get_first_child()
    while child:
        found += widgets(child, kind)
        child = child.get_next_sibling()
    return found


@unittest.skipUnless(REAL, "real SQLCipher needed")
class ProfileUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.Adw.init()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.enterContext(mock.patch.object(app, "db_path", return_value=os.path.join(self.folder, "ada.db")))
        self.enterContext(mock.patch.object(app.threading, "Thread"))
        self.opened = []

    def page(self, add=False):
        switch = mock.Mock()
        page = app.UnlockPage(self.opened.append, switch, add)
        self.addCleanup(lambda: [s.close() for s in self.opened])
        return page, switch

    def buttons(self, page):
        return [b.get_label() for b in widgets(page, app.Gtk.Button) if b.get_label()]

    def test_first_start_then_a_second_profile_then_unlock_by_passphrase(self):
        page, _ = self.page()
        self.assertEqual(self.buttons(page), ["Create"])
        page._entry.set_text(FIRST)
        page._again.set_text(FIRST)
        page._go()

        page, switch = self.page()
        self.assertEqual(self.buttons(page), ["Unlock", "New profile"])
        self.assertFalse(widgets(page, app.Gtk.Entry))  # no profile name or list to see
        next(b for b in widgets(page, app.Gtk.Button) if b.get_label() == "New profile").emit("clicked")
        switch.assert_called_once_with(True)

        page, _ = self.page(add=True)
        self.assertEqual(self.buttons(page), ["Create", "Back"])
        page._name.set_text("Work")
        page._entry.set_text(FIRST)
        page._again.set_text(FIRST)
        page._go()
        self.assertEqual(page._error.get_text(), store._MSG_TAKEN)
        page._entry.set_text(SECOND)
        page._again.set_text("something else 123")
        page._go()
        self.assertEqual(len(self.opened), 1)
        page._again.set_text(SECOND)
        page._go()
        self.assertEqual((page._entry.get_text(), page._again.get_text()), ("", ""))

        page, _ = self.page()
        page._entry.set_text(SECOND)
        page._go()
        self.assertEqual([s.profile_name() for s in self.opened], ["", "Work", "Work"])

    def test_the_name_is_shown_in_the_window_only_and_lock_closes_the_database(self):
        first = store.create_profile(self.folder, FIRST)
        first.close()
        work = store.create_profile(self.folder, SECOND, "<b>Work</b>")
        application = mock.Mock(restart=False)
        window = app.Window()
        self.addCleanup(window.destroy)
        window._unlocked(work)
        window.present()
        title = window._header.get_title_widget()
        self.assertEqual(title.get_subtitle(), "<b>Work</b>")
        self.assertNotIn(True, [label.get_use_markup() for label in widgets(title, app.Gtk.Label)])
        self.assertEqual(window.get_title(), "ADA")
        with mock.patch.object(window, "get_application", return_value=application):
            window._lock()
        self.assertTrue(application.restart)
        with self.assertRaises(store.StoreError):
            work.list_chats()

    def test_settings_rename_and_delete_the_open_profile(self):
        first = store.create_profile(self.folder, FIRST)
        first.close()
        work = store.create_profile(self.folder, SECOND, "Work")
        application = mock.Mock(restart=False)
        window = app.Window()
        self.addCleanup(window.destroy)
        window._unlocked(work)
        window.present()
        dialog = app.SettingsDialog(work, mock.Mock(), window)
        dialog.present(window)
        dialog._name.set_text("School")
        dialog._on_save()
        self.assertEqual(window._header.get_title_widget().get_subtitle(), "School")

        dialog = app.SettingsDialog(work, mock.Mock(), window)
        dialog.present(window)
        entry = app.Gtk.PasswordEntry()
        entry.set_text(FIRST)  # not this profile's passphrase
        dialog._delete_answer(None, "delete", entry)
        dialog._delete_answer(None, "cancel", entry)
        self.assertEqual(len(store.profile_files(self.folder)), 2)
        entry.set_text(SECOND)
        with mock.patch.object(window, "get_application", return_value=application), \
                mock.patch.object(app.GLib, "idle_add", side_effect=lambda call: call()):
            dialog._delete_answer(None, "delete", entry)
        self.assertTrue(application.restart)
        self.assertEqual(store.profile_files(self.folder), [os.path.join(self.folder, "ada.db")])


if __name__ == "__main__":
    unittest.main()
