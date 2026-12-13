# SPDX-License-Identifier: GPL-3.0-or-later
"""Chat titles: the model names a new chat from the first message only; the answer is
untrusted text and becomes one short plain line."""
import unittest
from unittest import mock

from ada import ollama
from ada.ollama import MAX_TITLE_CHARS, MAX_TITLE_INPUT, MAX_TITLE_WORDS, OllamaError, parse_title, propose_title


class FakeStream:
    """Replaces ChatStream: records the request and answers with a fixed text."""
    sent = None
    created = 0
    cancelled = 0
    answer = "Cabbage varieties\n"
    fail = False

    def __init__(self, base_url, model, messages, idle_timeout=60.0, first_token_timeout=None):
        FakeStream.sent = messages
        FakeStream.created += 1

    def __iter__(self):
        if FakeStream.fail:
            raise OllamaError("Ollama did not answer in time.")
        yield FakeStream.answer

    def cancel(self):
        FakeStream.cancelled += 1


class ParseTitleTests(unittest.TestCase):
    def test_plain_title(self):
        self.assertEqual(parse_title("Cabbage varieties"), "Cabbage varieties")

    def test_quotes_dots_and_markdown_are_removed(self):
        self.assertEqual(parse_title('"Kohlsorten Gespräch."'), "Kohlsorten Gespräch")
        self.assertEqual(parse_title("**Title: Soup**"), "Title: Soup")
        self.assertEqual(parse_title("# Soup recipes"), "Soup recipes")

    def test_first_non_empty_line_only(self):
        self.assertEqual(parse_title("\n\nFirst line\nSecond line"), "First line")

    def test_markup_and_control_chars_removed(self):
        self.assertEqual(parse_title("<b>Foo\x00Bar</b>"), "b Foo Bar /b")

    def test_too_many_words_and_chars(self):
        self.assertEqual(len(parse_title(" ".join(["w"] * 30)).split()), MAX_TITLE_WORDS)
        self.assertLessEqual(len(parse_title("x" * 500)), MAX_TITLE_CHARS)

    def test_empty(self):
        self.assertEqual(parse_title(""), "")
        self.assertEqual(parse_title(' \n"" \n'), "")


class ProposeTitleTests(unittest.TestCase):
    def setUp(self):
        FakeStream.created, FakeStream.cancelled, FakeStream.fail = 0, 0, False
        FakeStream.answer = "Cabbage varieties\n"

    def run_propose(self, text):
        with mock.patch.object(ollama, "ChatStream", FakeStream):
            return propose_title("http://127.0.0.1:1", "m", text)

    def test_only_the_one_message_goes_in(self):
        self.assertEqual(self.run_propose("Which cabbage varieties grow well?"), "Cabbage varieties")
        system, user = FakeStream.sent
        self.assertEqual(len(FakeStream.sent), 2)
        self.assertEqual(system["content"], ollama._TITLE_PROMPT)
        self.assertEqual(user["content"], "Which cabbage varieties grow well?")
        self.assertEqual(FakeStream.cancelled, 1)

    def test_input_is_cut(self):
        self.run_propose("y" * (MAX_TITLE_INPUT + 500))
        self.assertEqual(len(FakeStream.sent[1]["content"]), MAX_TITLE_INPUT)

    def test_failure_raises(self):
        FakeStream.fail = True
        with self.assertRaises(OllamaError):
            self.run_propose("hello")
        self.assertEqual(FakeStream.cancelled, 1)

    def test_non_string_raises(self):
        with self.assertRaises(OllamaError):
            self.run_propose(["not", "text"])

    def test_empty_text_creates_no_stream(self):
        self.assertEqual(self.run_propose("   "), "")
        self.assertEqual(FakeStream.created, 0)

    def test_long_answer_gives_a_short_title(self):
        FakeStream.answer = "Soup\n" + "z" * 5000
        self.assertEqual(self.run_propose("hi"), "Soup")
        FakeStream.answer = "word " * 1000
        self.assertLessEqual(len(self.run_propose("hi")), MAX_TITLE_CHARS)


if __name__ == "__main__":
    unittest.main()
