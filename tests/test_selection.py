# SPDX-License-Identifier: GPL-3.0-or-later
"""Chat selection regressions. Run with a GTK display, including a virtual one."""
import os
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"), "needs a display")
class SelectionTests(unittest.TestCase):
    def setUp(self):
        from ada.app import Adw, ChatPage, Gdk, Gtk

        if Gdk.Display.get_default() is None:
            self.skipTest("cannot open the GTK display")
        Adw.init()
        store = Mock()
        store.get_setting.return_value = ""
        with patch.object(ChatPage, "_load_models", lambda *_: None):
            self.page = ChatPage(store, lambda: None)
        self.view = self.page._add_answer()
        self.buffer = self.view.get_buffer()
        self.page._show("**Heading**\n" + "Some selectable text\n" * 100)
        window = Gtk.Window(child=self.page, default_width=800, default_height=500)
        self.addCleanup(window.destroy)
        window.present()
        self.page.focus_input()
        # GtkTextView measures long content over several frames.
        for _ in range(10):
            Gtk.test_widget_wait_for_draw(window)
            if self.view.get_height() > 1000:
                break
        self.assertGreater(self.view.get_height(), 1000)
        self.viewport = self.page._scroll.get_child()
        self.adjustment = self.page._scroll.get_vadjustment()
        self.drag = Mock()
        self.drag.get_device.return_value.get_source.return_value = Gdk.InputSource.MOUSE
        self.start = self.viewport.get_height() // 2
        self.drag.get_start_point.return_value = True, 50, self.start

    def test_press_precedes_focus_and_cancels_pending_scroll(self):
        from ada.app import Gtk

        question = self.page._add_question("Next question")
        Gtk.test_widget_wait_for_draw(self.viewport)
        self.page._pending_question = question
        self.page._pin = self.adjustment.connect("changed", self.page._to_bottom)
        self.page._selection_begin(self.drag, 50, self.start)
        self.assertFalse(self.viewport.get_scroll_to_focus())
        self.view.grab_focus()
        self.page._scroll_to(question)
        self.adjustment.emit("changed")
        self.assertEqual(self.adjustment.get_value(), 0)
        self.page._selection_end()
        self.assertTrue(self.viewport.get_scroll_to_focus())

    def test_only_vertical_drags_at_an_edge_scroll(self):
        from ada.app import Gtk

        self.adjustment.set_value(500)
        Gtk.test_widget_wait_for_draw(self.viewport)
        self.page._selection_begin(self.drag, 50, self.start)
        self.buffer.select_range(self.buffer.get_start_iter(), self.buffer.get_end_iter())
        # A mostly horizontal drag near the bottom should stay still, too.
        self.drag.get_start_point.return_value = True, 50, self.viewport.get_height() - 6
        self.page._selection_update(self.drag, 60, 3)
        self.assertIsNone(self.page._selection_tick)
        self.drag.get_start_point.return_value = True, 50, self.start
        for dy in (50, -50):
            self.page._selection_update(self.drag, 20, dy)
            self.assertIsNone(self.page._selection_tick)
        for direction in (1, -1):
            self.page._selection_update(self.drag, 0, direction * self.start)
            clock = Mock()
            clock.get_frame_time.return_value = self.page._last_frame + 16000
            before = self.adjustment.get_value()
            self.assertTrue(self.page._scroll_selection(self.viewport, clock))
            delta = direction * (self.adjustment.get_value() - before)
            self.assertGreater(delta, 0)
            self.assertLess(delta, 10)
            self.page._selection_update(self.drag, 0, 0)
            self.assertIsNone(self.page._selection_tick)
        self.page._selection_update(self.drag, 0, self.start)
        self.page._selection_end()
        self.assertIsNone(self.page._selection_tick)

    def test_stream_preserves_selection_until_cleared(self):
        from ada.app import GLib

        buffer = self.buffer
        self.page._selection_begin(self.drag, 50, self.start)
        for reverse in (False, True):
            bounds = buffer.get_bounds()
            buffer.select_range(*(reversed(bounds) if reverse else bounds))
            selected = buffer.props.text
            self.page._show("more")
            self.assertEqual(buffer.get_text(*buffer.get_selection_bounds(), False), selected)
        self.page._format_answer(buffer.props.text)
        self.page._selection_end()
        while GLib.MainContext.default().iteration(False):
            pass
        self.assertTrue(buffer.get_has_selection())
        other = self.page._add_answer("Other")
        buffer.place_cursor(buffer.get_start_iter())
        while GLib.MainContext.default().iteration(False):
            pass
        self.assertTrue(buffer.props.text.startswith("Heading\n"))
        self.assertEqual(other.get_buffer().props.text, "Other")
