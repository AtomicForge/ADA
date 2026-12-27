# SPDX-License-Identifier: GPL-3.0-or-later
"""Several profiles: one encrypted database each, chosen by the passphrase alone."""
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from ada import store
from ada.store import Store, StoreError, create_profile, profile_files, unlock
from tests.test_store import PASS, REAL, Base

SECOND = "zweite-lange-passphrase"
NAME = "Geheimprojekt-77"


@unittest.skipUnless(REAL, "real SQLCipher needed")
class ProfileTests(Base):
    def setUp(self):
        super().setUp()
        self.folder = self.dir.name

    def make(self, passphrase=PASS, name=""):
        s = create_profile(self.folder, passphrase, name)
        self.addCleanup(s.close)
        return s

    def files(self):
        return {p.name: p.read_bytes() for p in Path(self.folder).iterdir()}

    def test_the_first_profile_keeps_the_old_file_name_and_needs_no_name(self):
        s = self.make()
        self.assertEqual(os.listdir(self.folder), ["ada.db"])
        self.assertEqual(s.profile_name(), "")

    def test_the_passphrase_alone_selects_the_profile_and_data_stays_separate(self):
        first, second = self.make(), self.make(SECOND, f"  {NAME} ")
        first.set_memory("- first only")
        second.set_memory("- second only")
        second.create_chat("only second", "m")
        first.close()
        second.close()
        for passphrase, name, memory, chats in ((PASS, "", "- first only", 0),
                                                (SECOND, NAME, "- second only", 1)):
            s = unlock(self.folder, passphrase)
            self.addCleanup(s.close)
            self.assertEqual((s.profile_name(), s.get_memory(), len(s.list_chats())), (name, memory, chats))

    def test_names_are_not_readable_in_file_names_or_contents(self):
        self.make().close()
        self.make(SECOND, NAME).close()
        for name, data in self.files().items():
            self.assertTrue(re.fullmatch(r"ada\.db|profile-[0-9a-f]{16}\.db", name), name)
            self.assertNotIn(NAME.encode(), data)
            self.assertNotIn(b"profile:name", data)

    def test_wrong_passphrase_opens_nothing_and_changes_nothing(self):
        self.make().close()
        self.make(SECOND, NAME).close()
        before = self.files()
        with self.assertRaises(StoreError) as cm:
            unlock(self.folder, "eine-falsche-passphrase")
        self.assertEqual(str(cm.exception), store._MSG_WRONG)
        self.assertNotIn(NAME, str(cm.exception))
        self.assertEqual(self.files(), before)

    def test_a_passphrase_in_use_or_a_bad_name_creates_nothing(self):
        self.make().close()
        self.make(SECOND, NAME).close()
        before = self.files()
        for passphrase, name in ((PASS, "other"), (SECOND, "other"), ("eine-neue-passphrase", ""),
                                 ("eine-neue-passphrase", "  "), ("eine-neue-passphrase", "x" * 41),
                                 ("eine-neue-passphrase", "a\nb"), ("kurz", "other")):
            with self.subTest(passphrase=passphrase, name=name), self.assertRaises(StoreError):
                create_profile(self.folder, passphrase, name)
        self.assertEqual(self.files(), before)

    def test_no_new_profile_while_one_cannot_be_checked(self):
        self.make().close()
        with mock.patch.object(store.os, "chmod", side_effect=PermissionError):
            with self.assertRaises(StoreError) as cm:
                create_profile(self.folder, PASS, "Work")
        self.assertEqual(str(cm.exception), store._MSG_FILE)
        self.assertEqual(os.listdir(self.folder), ["ada.db"])

    def test_an_empty_file_is_never_claimed_by_an_unlock(self):
        self.make().close()
        empty = Path(self.folder, "profile-0123456789abcdef.db")
        empty.write_bytes(b"")
        with self.assertRaises(StoreError):
            unlock(self.folder, "eine-falsche-passphrase")
        self.assertEqual(empty.read_bytes(), b"")
        self.assertEqual(profile_files(self.folder), [self.path])

    def test_a_damaged_file_does_not_block_other_profiles_and_other_files_are_ignored(self):
        self.make().close()
        self.make(SECOND, NAME).close()
        Path(self.path).write_bytes(os.urandom(8192))
        Path(self.folder, "ada.db.bak").write_bytes(b"x")
        self.assertEqual(len(profile_files(self.folder)), 2)
        s = unlock(self.folder, SECOND)
        self.addCleanup(s.close)
        self.assertEqual(s.profile_name(), NAME)

    def test_rename(self):
        first = self.make()
        first.set_profile_name("  Privat ")
        self.assertEqual(first.profile_name(), "Privat")
        for bad in ("", "  ", "x" * 41, "a\nb", None):
            with self.subTest(bad=bad), self.assertRaises(StoreError):
                first.set_profile_name(bad)
        self.assertEqual(first.profile_name(), "Privat")

    def test_delete_needs_the_passphrase_of_this_profile_and_removes_only_it(self):
        first, second = self.make(), self.make(SECOND, NAME)
        before = self.files()
        for wrong in ("eine-falsche-passphrase", SECOND, ""):  # SECOND belongs to the other profile
            with self.subTest(wrong=wrong), self.assertRaises(StoreError):
                first.delete(wrong)
        self.assertEqual(self.files(), before)
        first.set_memory("still open and usable")
        other = Path(second.path).read_bytes()
        first.delete(PASS)
        self.assertEqual(profile_files(self.folder), [second.path])
        self.assertEqual(Path(second.path).read_bytes(), other)
        with self.assertRaises(StoreError):
            first.list_chats()
        with self.assertRaises(StoreError):
            unlock(self.folder, PASS)

    def test_a_database_from_an_older_version_is_the_first_profile(self):
        Store(self.path, PASS).close()  # exactly what 0.4.0 creates
        s = unlock(self.folder, PASS)
        self.addCleanup(s.close)
        self.assertEqual(s.profile_name(), "")
        self.assertEqual(profile_files(self.folder), [self.path])


if __name__ == "__main__":
    unittest.main()
