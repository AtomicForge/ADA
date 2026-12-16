# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for the memory proposals in ada/ollama.py (throw-away server on 127.0.0.1)."""
import json
import time
import unittest
from unittest import mock

from local_http import line, reply, say, send, serve, start
from ada import ollama
from ada.ollama import OllamaError, merge_facts, parse_facts, propose_memory


class ParseFactsTests(unittest.TestCase):
    def test_lines_with_dash_are_taken(self):
        self.assertEqual(parse_facts("- Mag Podman\n- Nutzt Bazzite\n"),
                         ["Mag Podman", "Nutzt Bazzite"])

    def test_everything_else_is_ignored(self):
        text = ("NONE\nHere are facts:\n* Stern\n• Punkt\n  - indented\n-no space\n"
                "1. Nummer\n- \n-  \n- gut\nSchluss")
        self.assertEqual(parse_facts(text), ["gut"])

    def test_at_most_five(self):
        self.assertEqual(parse_facts("\n".join(f"- f{i}" for i in range(20))),
                         [f"f{i}" for i in range(5)])

    def test_too_long_lines_are_skipped_and_do_not_count(self):
        text = "- " + "x" * 201 + "\n- " + "y" * 200 + "\n- ok"
        self.assertEqual(parse_facts(text), ["y" * 200, "ok"])

    def test_unprintable_lines_are_skipped(self):
        self.assertEqual(parse_facts("- a\x1b[31mb\n- tab\there\n- ok"), ["ok"])

    def test_duplicates_and_spaces(self):
        self.assertEqual(parse_facts("-   a  \n- a\n- b"), ["a", "b"])

    def test_empty_and_odd_answers(self):
        for text in ("", "\n\n", "NONE", "-", "- "):
            with self.subTest(text=text):
                self.assertEqual(parse_facts(text), [])


class MergeFactsTests(unittest.TestCase):
    def test_new_facts_are_appended_and_old_text_is_kept(self):
        text, added = merge_facts("# Meine Notizen\n- a\n", ["b", "c"], 1000)
        self.assertEqual(text, "# Meine Notizen\n- a\n- b\n- c\n")
        self.assertEqual(added, ["b", "c"])

    def test_known_facts_are_skipped_even_with_other_spacing(self):
        text, added = merge_facts("- a\n-   b  \nfrei: c", ["a", "b", "c", "d"], 1000)
        self.assertEqual(added, ["c", "d"])  # "c" is only free text, not a fact line
        self.assertEqual(text, "- a\n-   b  \nfrei: c\n- c\n- d\n")

    def test_line_break_is_added_when_the_text_does_not_end_with_one(self):
        self.assertEqual(merge_facts("- a", ["b"], 1000)[0], "- a\n- b\n")
        self.assertEqual(merge_facts("", ["b"], 1000)[0], "- b\n")

    def test_the_limit_is_never_exceeded_and_nothing_is_cut(self):
        text, added = merge_facts("- a\n", ["b" * 10, "c", "d" * 10], 12)
        self.assertEqual((text, added), ("- a\n- c\n", ["c"]))
        self.assertLessEqual(len(text), 12)
        self.assertEqual(merge_facts("x" * 20, ["a"], 10), ("x" * 20, []))

    def test_only_lines_with_dash_and_space_count_as_known_facts(self):
        self.assertEqual(merge_facts("-ab\n", ["b"], 1000)[1], ["b"])

    def test_nothing_to_add(self):
        self.assertEqual(merge_facts("- a\n", [], 1000), ("- a\n", []))
        self.assertEqual(merge_facts("- a\n", ["a"], 1000), ("- a\n", []))

    def test_repeated_facts_in_one_call_are_added_once(self):
        self.assertEqual(merge_facts("", ["a", "a"], 1000), ("- a\n", ["a"]))


class ProposeMemoryTests(unittest.TestCase):
    def test_request_contains_only_the_owners_text(self):
        with serve(say("- Mag Podman")) as (url, requests):
            facts = propose_memory(url, "m", ["Ich nutze USERMARK-A", "Und USERMARK-B"])
        self.assertEqual(facts, ["Mag Podman"])
        path, body = requests[0]
        self.assertEqual(path, "/api/chat")
        data = json.loads(body)
        self.assertTrue(data["stream"])
        self.assertEqual([m["role"] for m in data["messages"]], ["system", "user"])
        self.assertEqual(data["messages"][0]["content"], ollama._PROPOSAL_PROMPT)
        self.assertEqual(data["messages"][1]["content"],
                         "Ich nutze USERMARK-A\n\nUnd USERMARK-B")

    def test_answer_is_parsed_from_several_pieces(self):
        with serve(say("- Mag ", "Podman\n- Zwe", "ites\nPlauderei")) as (url, _):
            self.assertEqual(propose_memory(url, "m", ["x"]), ["Mag Podman", "Zweites"])

    def test_only_ordinary_notes_accept_complete_lines_from_an_oversized_reply(self):
        with serve(say("- Age: 22\n- Likes coffee\n")) as (url, _), mock.patch.object(
                ollama, "MAX_PROPOSAL_ANSWER", 12):
            self.assertEqual(propose_memory(url, "m", ["x"]), ["Age: 22"])
            self.assertEqual(propose_memory(url, "m", ["x"], profile=True), [])

    def test_nothing_to_remember(self):
        with serve(say("NONE")) as (url, _):
            self.assertEqual(propose_memory(url, "m", ["Hallo"]), [])

    def test_at_most_five_facts(self):
        with serve(say("\n".join(f"- f{i}" for i in range(9)))) as (url, _):
            self.assertEqual(len(propose_memory(url, "m", ["x"])), 5)

    def test_empty_input_sends_no_request(self):
        with serve(say("- x")) as (url, requests):
            for texts in ([], [""], ["  \n "], ["", " "]):
                with self.subTest(texts=texts):
                    self.assertEqual(propose_memory(url, "m", texts), [])
        self.assertEqual(requests, [])

    def test_bad_input_is_rejected(self):
        for texts in (None, "text", 5, [5], ["a", None], [["a"]], ("a",)):
            with self.subTest(texts=texts):
                with self.assertRaises(OllamaError):
                    propose_memory("http://127.0.0.1:1", "m", texts)

    def test_long_input_is_cut(self):
        with serve(say("- x")) as (url, requests):
            propose_memory(url, "m", ["a" * 10000])
        sent = json.loads(requests[0][1])["messages"][1]["content"]
        self.assertEqual(len(sent), ollama.MAX_PROPOSAL_INPUT)

    def test_endless_answer_is_cut_and_stops_quickly(self):
        def behavior(h):
            start(h)
            for i in range(1000):
                text = f"- fact {i}\n" if i < 3 else "- cut-" + "x" * 50 + "\n"
                if not send(h, line(text)):
                    return
                time.sleep(0.01)

        with serve(behavior) as (url, _):
            with mock.patch.object(ollama, "MAX_PROPOSAL_ANSWER", 100):
                started = time.monotonic()
                facts = propose_memory(url, "m", ["x"])
                elapsed = time.monotonic() - started
        self.assertLess(elapsed, 3.0)
        self.assertEqual(facts[:3], ["fact 0", "fact 1", "fact 2"])
        self.assertLessEqual(len(facts), 5)

    def test_server_errors_raise(self):
        with serve(lambda h: reply(h, 404, b'{"error": "model not found"}')) as (url, _):
            with self.assertRaises(OllamaError) as cm:
                propose_memory(url, "m", ["x"])
        self.assertIn("not found", str(cm.exception))

    def test_cut_off_answer_raises(self):
        def behavior(h):
            start(h, chunked=False)
            send(h, line("- Teil"), chunked=False)

        with serve(behavior) as (url, _):
            with self.assertRaises(OllamaError):
                propose_memory(url, "m", ["x"])


if __name__ == "__main__":
    unittest.main()
