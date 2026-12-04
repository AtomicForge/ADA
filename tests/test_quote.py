# SPDX-License-Identifier: GPL-3.0-or-later
"""Quoting part of an answer: the message starts with the quote as "> " lines."""
import unittest

from ada.ollama import MAX_QUOTE, quote_message, split_quote


class QuoteMessageTests(unittest.TestCase):
    def test_no_quote_changes_nothing(self):
        self.assertEqual(quote_message("", "Hello"), "Hello")
        self.assertEqual(quote_message("  \n ", "Hello"), "Hello")

    def test_one_line(self):
        self.assertEqual(quote_message("Foo bar", "Why?"), "> Foo bar\n\nWhy?")

    def test_many_lines_and_blank_line(self):
        self.assertEqual(quote_message("a\n\nb\r\nc", "x"), "> a\n>\n> b\n> c\n\nx")

    def test_cut_at_max(self):
        message = quote_message("y" * (MAX_QUOTE + 500), "x")
        self.assertEqual(message, "> " + "y" * MAX_QUOTE + "\n\nx")


class SplitQuoteTests(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(split_quote(quote_message("a\n\nb", "My question")), ("a\n\nb", "My question"))

    def test_message_without_quote_is_unchanged(self):
        self.assertEqual(split_quote("Just a question"), ("", "Just a question"))


if __name__ == "__main__":
    unittest.main()
