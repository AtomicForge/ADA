# SPDX-License-Identifier: GPL-3.0-or-later
"""Web search: the model proposes at most 2 short terms from one message, the owner
confirms them. A failed proposal never falls back to sending the message."""
import unittest
from unittest import mock

from ada import ollama
from ada.ollama import (MAX_PROPOSAL_INPUT, MAX_TERM_CHARS, MAX_TERM_WORDS, OllamaError, parse_terms,
                        propose_search_terms, split_terms)


class FakeStream:
    """Replaces ChatStream: records the request and answers with a fixed text."""
    sent = None
    created = 0
    answer = "- Kuenstler Beispiel\n"
    fail = False

    def __init__(self, base_url, model, messages, idle_timeout=60.0, first_token_timeout=None):
        FakeStream.sent = messages
        FakeStream.created += 1

    def __iter__(self):
        if FakeStream.fail:
            raise OllamaError("Ollama did not answer in time.")
        yield FakeStream.answer

    def cancel(self):
        pass


class ParseTermsTests(unittest.TestCase):
    def test_only_dash_lines(self):
        self.assertEqual(parse_terms("Sure!\n- Foo Bar\nnoise\n- Baz\n"), ["Foo Bar", "Baz"])

    def test_at_most_two(self):
        self.assertEqual(parse_terms("- a1\n- b2\n- c3\n"), ["a1", "b2"])

    def test_long_line_is_dropped(self):
        sentence = "x" * (MAX_TERM_CHARS + 1)
        self.assertEqual(parse_terms(f"- {sentence}\n- ok\n"), ["ok"])

    def test_markup_and_control_chars_removed(self):
        self.assertEqual(parse_terms("- <b>Foo\x00Bar</b>\n"), ["b Foo Bar /b"])

    def test_dedupe_ignores_case(self):
        self.assertEqual(parse_terms("- Foo\n- foo\n- Bar\n"), ["Foo", "Bar"])

    def test_too_many_words_dropped(self):
        long_term = " ".join(["w"] * (MAX_TERM_WORDS + 1))
        self.assertEqual(parse_terms(f"- {long_term}\n- ok\n"), ["ok"])

    def test_semicolon_inside_a_term_is_removed(self):
        self.assertEqual(parse_terms("- alpha; beta\n"), ["alpha beta"])

    def test_none_gives_empty(self):
        self.assertEqual(parse_terms("NONE"), [])
        self.assertEqual(parse_terms(""), [])


class SplitTermsTests(unittest.TestCase):
    def test_semicolon_and_newline(self):
        self.assertEqual(split_terms("Foo; Bar"), ["Foo", "Bar"])
        self.assertEqual(split_terms("Foo\nBar"), ["Foo", "Bar"])

    def test_at_most_two_and_cut(self):
        self.assertEqual(split_terms("a;b;c"), ["a", "b"])
        self.assertEqual(len(split_terms("x" * 500)[0]), MAX_TERM_CHARS)

    def test_empty_and_dupes(self):
        self.assertEqual(split_terms(" ; ;"), [])
        self.assertEqual(split_terms("Foo; foo"), ["Foo"])


class ProposeTests(unittest.TestCase):
    def setUp(self):
        FakeStream.created, FakeStream.fail = 0, False
        FakeStream.answer = "- Kuenstler Beispiel\n"

    def run_propose(self, text):
        with mock.patch.object(ollama, "ChatStream", FakeStream):
            return propose_search_terms("http://127.0.0.1:1", "m", text)

    def test_only_the_one_message_goes_in(self):
        self.assertEqual(self.run_propose("Wer ist Kuenstler Beispiel?"), ["Kuenstler Beispiel"])
        system, user = FakeStream.sent
        self.assertEqual(len(FakeStream.sent), 2)
        self.assertEqual(system["content"], ollama._TERMS_PROMPT)
        self.assertEqual(user["content"], "Wer ist Kuenstler Beispiel?")
        self.assertNotIn("SEARCH_RESULTS", user["content"])
        self.assertNotIn("KNOWN_FACTS", user["content"])

    def test_input_is_cut(self):
        self.run_propose("y" * (MAX_PROPOSAL_INPUT + 500))
        self.assertEqual(len(FakeStream.sent[1]["content"]), MAX_PROPOSAL_INPUT)

    def test_failure_raises_no_fallback(self):
        FakeStream.fail = True
        with self.assertRaises(OllamaError):
            self.run_propose("hello")

    def test_non_string_raises(self):
        with self.assertRaises(OllamaError):
            self.run_propose(["not", "text"])

    def test_empty_text_creates_no_stream(self):
        self.assertEqual(self.run_propose("   "), [])
        self.assertEqual(FakeStream.created, 0)

    def test_term_equal_to_the_message_is_dropped(self):
        FakeStream.answer = "- Hello there\n- Kuenstler Beispiel\n"
        self.assertEqual(self.run_propose("hello there"), ["Kuenstler Beispiel"])

    def test_stream_is_handed_to_the_caller(self):
        seen = []
        with mock.patch.object(ollama, "ChatStream", FakeStream):
            propose_search_terms("http://127.0.0.1:1", "m", "hi", on_stream=seen.append)
        self.assertEqual(len(seen), 1)
        self.assertIsInstance(seen[0], FakeStream)

    def test_long_answer_is_limited(self):
        FakeStream.answer = "- a1\n- b2\n- c3\n" + "z" * 5000
        self.assertEqual(self.run_propose("hi"), ["a1", "b2"])


if __name__ == "__main__":
    unittest.main()
