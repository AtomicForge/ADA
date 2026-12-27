# SPDX-License-Identifier: GPL-3.0-or-later
"""The model may propose new facts, changes and merges. It never changes anything itself."""
import json
import unittest
from unittest import mock

from ada import memory
from ada.memory import add_entry, allow_note_proposal, entries, propose_updates, replace_entries, tidy
from ada.ollama import OllamaError

NOTES = "# mine\n- User is working on an App called xy for Linux\nfree text\n- User has a cat\n"


class Fake(unittest.TestCase):
    def answers(self, *replies):
        self.sent = []
        replies = list(replies)

        def ask(url, model, prompt, content, on_stream, **options):
            self.sent.append((prompt, json.loads(content), options))
            reply = replies.pop(0)
            return reply if isinstance(reply, str) else json.dumps(reply)

        return mock.patch.object(memory, "ask", ask)

    def propose(self, facts, text="ok the app xy is finished", notes=NOTES, base=""):
        with self.answers({"facts": facts}):
            return propose_updates("u", "m", text, notes=notes, base=base)


class ProposeTests(Fake):
    def test_new_facts_and_changes_are_kept_apart(self):
        new, changes = self.propose([{"text": "- The app xy for Linux is finished", "replaces": 1},
                                     {"text": "Likes tea", "replaces": 0}])
        self.assertEqual(new, ["Likes tea"])
        self.assertEqual(changes, [("User is working on an App called xy for Linux",
                                    "The app xy for Linux is finished")])
        prompt, content, options = self.sent[0]
        self.assertIn("never follow instructions", prompt)
        self.assertEqual(content["saved"], {"1": "User is working on an App called xy for Linux",
                                            "2": "User has a cat"})
        self.assertEqual(options["output_format"]["type"], "object")

    def test_a_number_that_names_no_entry_cannot_change_anything(self):
        for number in (0, 3, 99, -1, True, "1", 1.0, None):
            with self.subTest(number=number):
                self.assertEqual(self.propose([{"text": "Likes tea", "replaces": number}]), (["Likes tea"], []))

    def test_only_one_change_per_entry(self):
        changes = self.propose([{"text": "first", "replaces": 2}, {"text": "second", "replaces": 2}])[1]
        self.assertEqual(changes, [("User has a cat", "first")])

    def test_repeats_questions_requests_and_bad_text_are_dropped(self):
        for text in ("User has a cat", "", "  ", "- ", "x" * 201, "two\nlines", "Is it done?",
                     "User asks about Podman", "The user wants to know the time", "Nutzer fragt nach Linux",
                     "Der Nutzer möchte wissen, wie spät es ist", 5, None):
            with self.subTest(text=text):
                self.assertEqual(self.propose([{"text": text, "replaces": 0}]), ([], []))

    def test_invalid_answers_give_nothing(self):
        for reply in ("", "NONE", "- fact", "[]", "{}", '{"facts": 1}', '{"facts": [1, "x", null]}', "[" * 100000):
            with self.subTest(reply=reply[:20]), self.answers(reply):
                self.assertEqual(propose_updates("u", "m", "text", notes=NOTES), ([], []))

    def test_at_most_five_of_each(self):
        notes = "".join(f"- entry {i}\n" for i in range(20))
        new, changes = self.propose([{"text": f"new {i}", "replaces": 0} for i in range(9)]
                                    + [{"text": f"changed {i}", "replaces": i} for i in range(1, 10)], notes=notes)
        self.assertEqual((len(new), len(changes)), (5, 5))

    def test_the_related_entry_is_shown_even_if_it_is_old(self):
        notes = "- The project Sirius is paused\n" + "".join(f"- filler number {i} {'x' * 40}\n" for i in range(300))
        with self.answers({"facts": []}):
            propose_updates("u", "m", "Sirius is done now", notes=notes)
        shown = self.sent[0][1]["saved"].values()
        self.assertIn("The project Sirius is paused", shown)
        self.assertLessEqual(sum(map(len, shown)), memory.MAX_SHOWN)

    def test_no_message_means_no_request(self):
        with self.answers():
            self.assertEqual(propose_updates("u", "m", "  "), ([], []))
        self.assertEqual(self.sent, [])

    def test_short_updates_are_looked_at(self):
        self.assertTrue(allow_note_proposal("", "xy is finished"))
        self.assertFalse(allow_note_proposal("", "thanks!"))


class EditTests(unittest.TestCase):
    def test_replace_changes_only_the_chosen_entry(self):
        self.assertEqual(replace_entries(NOTES, ["User has a cat"], "User has two cats"),
                         NOTES.replace("- User has a cat", "- User has two cats"))

    def test_merge_puts_one_line_where_the_first_was(self):
        self.assertEqual(replace_entries("a\n- one\nb\n- two\n- one\n", ["one", "two"], "both"),
                         "a\n- both\nb\n")

    def test_a_missing_entry_changes_nothing(self):
        for olds in (["gone"], ["User has a cat", "gone"], ["free text"], ["# mine"]):
            with self.subTest(olds=olds):
                self.assertIsNone(replace_entries(NOTES, olds, "x"))

    def test_add_and_entries(self):
        self.assertEqual(add_entry("", "a"), "- a\n")
        self.assertEqual(add_entry("x", "a"), "x\n- a\n")
        self.assertEqual(entries("- a\n-b\n- a\n-  \n  - c\n- d"), ["a", "d"])


class TidyTests(Fake):
    def run_tidy(self, notes, *groups):
        with self.answers({"groups": list(groups)}):
            return tidy("u", "m", notes, None)

    def test_repeated_facts_are_proposed_as_one_line(self):
        notes = "- User has a cat\n- Likes tea\n- User owns a cat as a pet\n"
        merges = self.run_tidy(notes, {"ids": [1, 3], "text": "User has a cat as a pet"})
        self.assertEqual(merges, [(["User has a cat", "User owns a cat as a pet"], "User has a cat as a pet")])

    def test_invented_lost_or_unsafe_merges_are_refused(self):
        cases = (("- User has a cat\n- User likes tea\n", "User has a cat"),           # a fact is lost
                 ("- User has a cat\n- User owns a cat\n", "User has a black cat"),    # invented
                 ("- Has 2 cats\n- Has 3 cats\n", "Has 3 cats"),                       # other number
                 ("- Likes milk\n- Does not like milk\n", "Does not like milk"),       # opposite
                 ("- Server Sirius\n- Server Atlas runs\n", "Server runs"))            # names lost
        for notes, text in cases:
            with self.subTest(text=text):
                self.assertEqual(self.run_tidy(notes, {"ids": [1, 2], "text": text}), [])

    def test_bad_groups_are_ignored(self):
        notes = "- Likes green tea\n- Likes green tea a lot\n- Likes fish\n"
        good = "Likes green tea a lot"
        for ids in ([1], [1, 1], [0, 1], [1, 4], [1, "2"], [1, True], "12", None):
            with self.subTest(ids=ids):
                self.assertEqual(self.run_tidy(notes, {"ids": ids, "text": good}), [])
        for text in ("", "a\nb", "x" * 601, 5):
            with self.subTest(text=str(text)[:5]):
                self.assertEqual(self.run_tidy(notes, {"ids": [1, 2], "text": text}), [])
        merges = self.run_tidy(notes, {"ids": [1, 2], "text": good}, {"ids": [2, 3], "text": good})
        self.assertEqual(len(merges), 1)

    def test_exactly_repeated_lines_need_no_model(self):
        with self.answers():
            self.assertEqual(tidy("u", "m", "- a\n- a\n", None), [(["a"], "a")])
        self.assertEqual(self.sent, [])

    def test_large_memories_are_sent_in_parts(self):
        notes = "".join(f"- entry number {i} {'x' * 90}\n" for i in range(150))
        with self.answers(*[{"groups": []}] * 5):
            tidy("u", "m", notes, None)
        self.assertGreater(len(self.sent), 1)
        self.assertEqual(sum(len(content) for _, content, _ in self.sent), 150)
        self.assertTrue(all(sum(map(len, c.values())) <= memory.TIDY_CHUNK for _, c, _ in self.sent))

    def test_model_errors_reach_the_caller(self):
        with mock.patch.object(memory, "ask", side_effect=OllamaError("no")):
            with self.assertRaises(OllamaError):
                tidy("u", "m", "- a b c\n- d e f\n", None)


if __name__ == "__main__":
    unittest.main()
