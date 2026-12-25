# SPDX-License-Identifier: GPL-3.0-or-later
"""GTK tests for image attachments: the paperclip, the previews, sending, old chats."""
import base64
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from test_images import jpeg, png  # noqa: E402

from ada import app  # noqa: E402
from ada.images import MAX_IMAGE_BYTES, MSG_TYPE  # noqa: E402
from ada.store import Store  # noqa: E402


def item(name="a.png", data=None):
    return {"kind": "image", "name": name, "data": data or png(), "texture": None}


class AttachmentUiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app.Adw.init()

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        path = os.path.join(self.folder, "test.db")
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

    def vision(self, page=None, value=True):
        page = page or self.page
        page._probed((page.url(), page.model()), value)

    def test_a_tall_picture_keeps_the_preview_size(self):
        pixbuf = app.GdkPixbuf.Pixbuf.new(app.GdkPixbuf.Colorspace.RGB, False, 8, 20, 600)
        pixbuf.fill(0x808080ff)
        for size in (48, 120):
            box = app._thumb(size, app.Gdk.Texture.new_for_pixbuf(pixbuf))
            for orientation in (app.Gtk.Orientation.HORIZONTAL, app.Gtk.Orientation.VERTICAL):
                _, natural, _, _ = box.measure(orientation, -1)
                self.assertEqual(natural, size)

    def test_a_click_on_a_preview_calls_the_viewer(self):
        opened = mock.Mock()
        box = app._thumb(48, None, opened)
        clicks = [c for c in box.observe_controllers() if isinstance(c, app.Gtk.GestureClick)]
        self.assertEqual(len(clicks), 1)
        clicks[0].emit("released", 1, 1.0, 1.0)
        opened.assert_called_once_with()
        self.assertEqual([c for c in app._thumb(48).observe_controllers() if isinstance(c, app.Gtk.GestureClick)], [])

    def test_the_viewer_starts_once_and_loads_saved_and_new_pictures(self):
        self.workers.reset_mock()
        self.page._view_image({"name": "a.png", "data": png()})
        self.page._view_image({"name": "a.png", "data": png()})
        self.assertEqual(self.workers.call_count, 1)
        chat = self.db.create_chat("T", "local")
        self.db.add_message(chat, "user", "Look", [{"kind": "image", "name": "s.png", "data": png()}])
        saved = self.db.list_messages(chat)[0]["attachments"][0]
        for source in ({"name": "a.png", "data": png()}, {"name": "s.png", "id": saved["id"]}):
            with mock.patch.object(app.GLib, "idle_add") as idle:
                self.page._load_viewer(source)
            _, texture, name = idle.call_args.args
            self.assertIsNotNone(texture)
            self.assertEqual(name, source["name"])
        with mock.patch.object(app.GLib, "idle_add") as idle:
            self.page._load_viewer({"name": "x", "id": 99999})
        self.assertIsNone(idle.call_args.args[1])

    def test_the_viewer_blurs_the_window_until_it_is_closed(self):
        pixbuf = app.GdkPixbuf.Pixbuf.new(app.GdkPixbuf.Colorspace.RGB, False, 8, 40, 30)
        behind = self.window.get_content()
        self.page._viewing = True
        self.page._open_viewer(app.Gdk.Texture.new_for_pixbuf(pixbuf), "a.png")
        dialog = self.window.get_visible_dialog()
        self.assertIsNotNone(dialog)
        self.assertTrue(behind.has_css_class("blurred"))
        self.assertEqual(dialog.get_title(), "a.png")
        dialog.emit("closed")
        self.assertFalse(behind.has_css_class("blurred"))
        self.assertFalse(self.page._viewing)
        self.page._viewing = True
        self.page._open_viewer(None, "broken.png")  # a picture that cannot be shown: nothing opens
        self.assertFalse(self.page._viewing)

    def test_answers_are_as_high_as_their_text(self):
        self.window.set_default_size(700, 600)
        self.window.present()
        view = self.page._add_answer("A long answer that needs several lines. " * 12)
        context = app.GLib.MainContext.default()
        for size in (app.ZOOM_STEPS.index(100), len(app.ZOOM_STEPS) - 1):
            self.window._set_zoom(size)
            end = time.monotonic() + 0.6
            while time.monotonic() < end:
                context.iteration(False)
            last = view.get_iter_location(view.get_buffer().get_end_iter())
            self.assertGreaterEqual(view.get_height(), last.y + last.height)

    def test_paperclip_needs_a_model_that_can_see(self):
        self.assertFalse(self.page._attach.get_sensitive())
        self.vision(value=False)
        self.assertFalse(self.page._attach.get_sensitive())
        self.assertIn("cannot", self.page._attach.get_tooltip_text())
        self.vision(value=True)
        self.assertTrue(self.page._attach.get_sensitive())

    def test_files_are_listed_limited_and_removable(self):
        files = [item(f"{i}.png") for i in range(6)]
        self.page._files_read(files, "")
        self.assertEqual(len(self.page._files), 4)
        self.assertTrue(self.page._file_bar.get_visible())
        self.assertIn("At most 4", self.page._status.get_text())
        self.page._remove_file(self.page._files[0])
        self.assertEqual(len(self.page._files), 3)
        for f in list(self.page._files):
            self.page._remove_file(f)
        self.assertFalse(self.page._file_bar.get_visible())

    def test_images_need_text_and_a_model_that_can_see(self):
        self.page._files_read([item()], "")
        self.page._entry.set_text("")
        self.page._send()
        self.assertFalse(self.page._busy)
        self.assertIn("message", self.page._status.get_text())
        self.page._entry.set_text("What is this?")
        self.page._send()  # vision unknown
        self.assertFalse(self.page._busy)
        self.assertIn("cannot read images", self.page._status.get_text())
        self.vision(value=False)
        self.page._send()
        self.assertFalse(self.page._busy)
        self.assertEqual(len(self.page._files), 1)
        self.assertEqual(self.db.list_chats(), [])

    def test_send_saves_and_sends_the_image_and_clears_the_bar(self):
        self.vision()
        data = png()
        self.page._files_read([item(data=data)], "")
        self.page._entry.set_text("What is this?")
        self.page._send()
        self.assertTrue(self.page._busy)
        self.assertEqual(self.page._files, [])
        self.assertFalse(self.page._file_bar.get_visible())
        _, messages, _ = self.workers.call_args.kwargs["args"]
        self.assertEqual(messages[-1]["images"], [base64.b64encode(data).decode()])
        chat = self.page.chat_id
        saved = self.db.list_messages(chat)[0]["attachments"]
        self.assertEqual([a["kind"] for a in saved], ["image"])
        self.assertEqual(self.db.get_attachment(saved[0]["id"])["data"], data)
        self.assertEqual(self.db.get_messages(chat)[0]["content"], "What is this?")  # no image data in text

    def test_text_only_message_has_no_images_field(self):
        self.vision()
        self.page._entry.set_text("Hello there")
        self.page._send()
        _, messages, _ = self.workers.call_args.kwargs["args"]
        self.assertNotIn("images", messages[-1])

    def test_images_go_only_with_the_newest_image_message(self):
        self.vision()
        self.page._files_read([item(data=png(10, 10))], "")
        self.page._entry.set_text("First")
        self.page._send()
        self.page._piece(self.page._turn, "Answer")
        self.page._finished(self.page._turn, "")
        self.page._files_read([item(data=jpeg())], "")
        self.page._entry.set_text("Second")
        self.page._send()
        _, messages, _ = self.workers.call_args.kwargs["args"]
        with_images = [m for m in messages if "images" in m]
        self.assertEqual(len(with_images), 1)
        self.assertEqual(with_images[0]["content"], "Second")

    def test_old_images_are_not_sent_to_a_model_that_cannot_see(self):
        chat = self.db.create_chat("T", "local")
        self.db.add_message(chat, "user", "Look", [{"kind": "image", "name": "a.png", "data": png()}])
        self.db.add_message(chat, "assistant", "Nice")
        self.window._open(chat, "local")
        page = self.window._chat
        page._models_loaded(page._load_id, ["local"], "")
        self.vision(page, False)
        page._entry.set_text("And now?")
        page._send()
        _, messages, _ = self.workers.call_args.kwargs["args"]
        self.assertFalse(any("images" in m for m in messages))

    def test_incognito_keeps_images_only_in_memory(self):
        self.window._open(incognito=True)
        page = self.window._chat
        page._models_loaded(page._load_id, ["local"], "")
        self.vision(page)
        page._files_read([item()], "")
        page._entry.set_text("Private picture")
        page._send()
        _, messages, _ = self.workers.call_args.kwargs["args"]
        self.assertEqual(len(messages[-1]["images"]), 1)
        self.assertEqual(self.db.list_chats(), [])

    def test_old_chat_shows_previews_and_loads_them_in_the_background(self):
        chat = self.db.create_chat("T", "local")
        self.db.add_message(chat, "user", "Look", [{"kind": "image", "name": "a.png", "data": png()}])
        self.db.add_message(chat, "assistant", "Nice")
        self.workers.reset_mock()
        self.window._open(chat, "local")
        self.assertTrue(any(c.kwargs["target"].__name__ == "_load_previews" for c in self.workers.call_args_list))

    def test_read_files_checks_what_it_reads(self):
        good = os.path.join(self.folder, "good.png")
        fake = os.path.join(self.folder, "fake.png")
        big = os.path.join(self.folder, "big.png")
        with open(good, "wb") as f:
            f.write(png())
        with open(fake, "wb") as f:
            f.write(b"not an image at all")
        with open(big, "wb") as f:
            f.write(png() + bytes(MAX_IMAGE_BYTES))
        files = [app.Gio.File.new_for_path(p) for p in (good, fake, big)]
        with mock.patch.object(app.GLib, "idle_add") as idle:
            self.page._read_files(files, False)
        found, error = idle.call_args.args[1:]
        self.assertEqual([f["name"] for f in found], ["good.png"])
        self.assertIsNotNone(found[0]["texture"])
        self.assertIn(error, (MSG_TYPE, "An image can be at most 5 MB."))


if __name__ == "__main__":
    unittest.main()
