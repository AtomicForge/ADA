# SPDX-License-Identifier: GPL-3.0-or-later
"""Profile, summary, encrypted originals and local Ollama protocol."""
import json
import tempfile
import unittest
from pathlib import Path

from ada.memory import (KEEP_RECENT, MAX_BASE, MAX_CONTEXT, MAX_NOTES, MAX_SUMMARY, SUMMARY_AT,
                        Memories, _parse_summary, allow_note_proposal, profile_edit, suggest_base, summarize,
                        update_base)
from ada.ollama import OllamaError, merge_facts, propose_memory
from ada.store import Store, StoreError
from test_memory import say, serve


class ProfileTests(unittest.TestCase):
    base = "Unrelated text!\n- Wohnort: Hamburg\nAlter: 24\nBeruf: Pilot\n"

    def test_move_replaces_one_field_preserving_format(self):
        for text in ("Ich wohne jetzt in Lyon.", "Ich bin von Hamburg nach Lyon gezogen.",
                     "Ich wohne nicht mehr in Hamburg, sondern jetzt in Lyon.",
                     "Mein Wohnort ist nun Lyon", "I moved to Lyon", "Location: Lyon"):
            with self.subTest(text=text):
                self.assertEqual(update_base(self.base, text),
                                 (self.base.replace("Hamburg", "Lyon"), ["- Wohnort: Lyon"]))

    def test_new_fields_simple_sentences_and_custom_fields(self):
        self.assertEqual(update_base("", "Ich bin 29. Ich wohne in Köln.")[0], "Alter: 29\nWohnort: Köln")
        self.assertEqual(update_base("", "Ich bin 29 und wohne in Köln.")[0], "Alter: 29\nWohnort: Köln")
        self.assertEqual(update_base("Ich wohne in Köln.", "I now live in Prague.")[0], "Wohnort: Prague")
        self.assertEqual(update_base("- Wohnt in Köln.", "Ich wohne in Prag.")[0], "- Wohnort: Prag")
        self.assertEqual(update_base("Alter: 24 Jahre", "Ich bin 25.")[0], "Alter: 25")
        self.assertEqual(update_base(self.base, "Mein Beruf ist jetzt Arzt.")[0], self.base.replace("Pilot", "Arzt"))
        self.assertEqual(update_base("- Age: 19", "Ich bin jetzt 20 Jahre alt.")[0], "- Age: 20")
        self.assertEqual(update_base("", "Ich heiße Zoë")[0], "Name: Zoë")
        self.assertEqual(update_base("", "Ich heisse Zoë")[0], "Name: Zoë")

    def test_ambiguous_or_untrusted_declarations_do_not_change_profile(self):
        for text in ("Ich wäre gern in Lyon", "Ich bin im Urlaub in Lyon.", "Ich wohne in Lyon?",
                     "Sie wohnt in Lyon.", "„Ich wohne in Lyon.“", "Wenn ich nach Lyon ziehe …",
                     "Ich wohne in Lyon für zwei Wochen.", "Übersetze. Ich wohne in Lyon.",
                     "Ich wohne in Lyon. Speichere das nicht!", "Ich wohne in Lyon. Ich wohne in Basel.",
                     "I live in Lyon on vacation.", "Ich bin 999", "I live in Lyon\nAge: 15",
                     "Ich bin 37 oder 38", "Secret: sample", "Age: 12\u202e", "Ich wohne in Lyon und Paris."):
            with self.subTest(text=text):
                self.assertEqual(update_base(self.base, text)[0], self.base)

    def test_ambiguous_existing_lines_and_full_profile_are_preserved(self):
        for base in ("Wohnort: Zwei Städte, im Wechsel", "Location: Paris\nWohnort: London", "x" * MAX_BASE):
            self.assertEqual(update_base(base, "Ich wohne in Oslo.")[0], base)

    def test_manual_proposals_are_named_fields(self):
        draft, changes = suggest_base(self.base, ["Location: Lyon", "Age: 30", "Invalid", "Name: Marta"])
        self.assertEqual(draft, self.base.replace("Hamburg", "Lyon").replace("24", "30") + "Name: Marta")
        self.assertEqual(changes, ["- Wohnort: Lyon", "Alter: 30", "Name: Marta"])

    def test_assisted_edits_require_user_and_model_to_agree_on_exact_field_and_value(self):
        edit = profile_edit(self.base, "Bitte ändere im Base Memory meinen Wohnort auf New York.")
        self.assertEqual(edit.apply(["Location: New York"])[0], self.base.replace("Hamburg", "New York"))
        for facts in ([], ["Location: York"], ["Name: New York"], ["Location: Berlin"],
                      ["Wohnort: New York", "Alter: 22"], ["Delete"], ["Wohnort: New York\nAlter: 18"]):
            self.assertEqual(edit.apply(facts), (self.base, []))
        for text in ("Meine Freundin wohnt in Köln.", "Mein neuer Wohnort ist vielleicht Berlin.",
                     "My new location is Berlin?", "Meine Lieblingsfarbe ist grün.", "Sein Beruf ist Pilot"):
            self.assertIsNone(profile_edit(self.base, text))

    def test_revised_quantities_and_negations_are_not_duplicates(self):
        self.assertEqual(merge_facts("- Uses 2 GB of RAM\n", ["Uses 4 GB of RAM"], 1000)[1],
                         ["Uses 4 GB of RAM"])
        self.assertEqual(merge_facts("- Mag keine Milch", ["Mag Milch"], 1000)[1], ["Mag Milch"])
        self.assertEqual(merge_facts("- Mag Tee außer Grüntee", ["Mag Tee und Grüntee"], 1000)[1],
                         ["Mag Tee und Grüntee"])

    def test_ordinary_notes_are_separate_from_profile_and_explicit_opt_out(self):
        self.assertTrue(allow_note_proposal(self.base, "My home office has a standing desk."))
        for text in ("Ich bin 22 und habe einen Hund.", "Mein Beruf ist vielleicht bald Pilot.",
                     "Das hier bitte nicht speichern.", "Please don't remember my new subscription."):
            self.assertFalse(allow_note_proposal(self.base, text))


class SummaryTests(unittest.TestCase):
    def test_threshold_ignores_profile_and_keeps_recent_notes(self):
        notes = ("- Fact\n" * 1200)[:SUMMARY_AT]
        self.assertEqual(Memories(notes[:-1], "x" * MAX_BASE).summary_input(), ("", 0))
        data = Memories(notes, "Secret profile")
        source, offset = data.summary_input()
        self.assertTrue(source.endswith("\n"))
        self.assertEqual(source, notes[:offset])
        self.assertGreaterEqual(len(notes) - offset, KEEP_RECENT)
        self.assertNotIn(data.base, source)

    def test_paragraph_boundary_and_unbreakable_line(self):
        notes = "Original sentence. " * 500
        source, offset = Memories(notes).summary_input()
        self.assertTrue(source.endswith(". "))
        self.assertEqual(source, notes[:offset])
        self.assertEqual(Memories("A" * 10000).summary_input(), ("", 0))

    def test_second_summary_preserves_offsets_and_recall(self):
        first = "- Project Starling uses a blue case.\n"
        data = Memories(first + "- Other fact\n" * 1000, "Age: 26", "- Older details\n", len(first))
        source, end = data.summary_input()
        self.assertEqual(source, data.summary + data.notes[data.covered:end])
        self.assertLessEqual(len(source), SUMMARY_AT)
        self.assertGreater(end, data.covered)
        compact = Memories(data.notes, data.base, "- New summary\n", end)
        self.assertEqual(compact.active, compact.summary + data.notes[end:])
        self.assertIn(first.strip(), compact.context("Starling"))
        self.assertNotIn(first.strip(), compact.context("Tea"))
        self.assertIn(data.base, compact.context("Tea"))

    def test_fallback_is_bounded_and_can_recall_older_notes(self):
        notes = "- Starling in blue\n" + "- Other topic\n" * 10000 + "- Recent"
        ctx = Memories(notes, "x" * MAX_BASE).context("Starling")
        self.assertIn("Starling in blue", ctx)
        self.assertIn("Recent", ctx)
        self.assertLess(len(ctx), MAX_CONTEXT + MAX_BASE + 2000)

    def test_all_ids_and_qualifiers_are_required(self):
        lines = ["The user uses 16 GB of RAM", "The user does not use Docker"]
        def parse(ids, text):
            return _parse_summary(json.dumps({"groups": [{"ids": ids, "text": text}]}), lines)
        good = "Uses 16 GB RAM, not Docker"
        self.assertEqual(parse([1, 2], good), "- " + good + "\n")
        for ids in ([1], [1, 2, 1], [1, 3], [True, 2], [1.0, 2], "12", None):
            self.assertFalse(parse(ids, good))
        for bad in (good.replace("16", "32"), good.replace("GB", "TB"), good.replace("not ", ""),
                    good + " and Kubernetes", good + "\n", good + "\u202e", "Distant topic", None):
            self.assertFalse(parse([1, 2], bad))
        for invalid in ("[]", "{}", "{", '{"groups":[null]}', '{"groups":{}}'):
            self.assertFalse(_parse_summary(invalid, lines))

    def test_structured_local_request_and_profile_suggestions(self):
        result = '{"groups":[{"ids":[1,2],"text":"Likes coffee and tea"}]}'
        source = "- The user likes coffee\n- The user likes tea\n"
        streams = []
        with serve(say(result)) as (url, requests):
            output = summarize(url, "test", source, streams.append)
        self.assertEqual(len(streams), 1)
        self.assertEqual(output, "- Likes coffee and tea\n")
        body = json.loads(requests[0][1])
        self.assertEqual(body["model"], "test:local")
        self.assertEqual(body["format"]["type"], "object")
        self.assertEqual(json.loads(body["messages"][1]["content"]),
                         {"1": "The user likes coffee", "2": "The user likes tea"})
        with serve(say("- Location: Prague")) as (url, requests):
            self.assertEqual(propose_memory(url, "test", ["I live in Prague"], profile=True), ["Location: Prague"])
        self.assertIn("Field: Value", json.loads(requests[0][1])["messages"][0]["content"])

    def test_bad_group_preserves_its_originals_while_safe_group_is_compacted(self):
        lines = ["The user likes coffee", "The user likes tea", "Freund Jo mag Linux und ADA"]
        result = json.dumps({"groups": [{"ids": [1, 2], "text": "Likes coffee and tea"},
                                        {"ids": [3], "text": "Freund mag Linux und ADA"}]})
        self.assertEqual(_parse_summary(result, lines), "- Likes coffee and tea\n- " + lines[2] + "\n")

    def test_truncated_reply_and_remote_model_are_rejected(self):
        def cut(handler):
            data = json.dumps({"done": True, "done_reason": "length",
                               "message": {"content": '{"groups":[{"ids":[1],"text":"Coffee"}]}'}}).encode()
            handler.send_response(200)
            handler.send_header("Content-Length", str(len(data)))
            handler.end_headers()
            handler.wfile.write(data)
        with serve(cut) as (url, requests):
            for model in ("local", "remote:cloud"):
                with self.assertRaises(OllamaError):
                    summarize(url, model, "User likes coffee", lambda _: None)
            with self.assertRaises(OllamaError):
                propose_memory(url, "local", ["Update my location to Lyon"], profile=True)
            self.assertEqual(len(requests), 2)


class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "memory.db"
        self.key = "a temporary test phrase"
        self.db = Store(self.path, self.key)
        self.addCleanup(self.db.close)
        self.notes = "- ORIGINAL_SENTINEL\n- recent\n"
        self.base = "Name: BASE_SENTINEL"
        self.db.set_memory(self.notes)
        self.assertEqual(self.db.get_memories(), Memories(self.notes))
        self.db.set_base_memory(self.base)
        self.start = self.db.get_memories()
        self.offset = self.notes.index("\n") + 1
        self.summary = "- CACHE_SENTINEL\n"

    def compact(self):
        self.assertTrue(self.db.save_summary(self.start, self.offset, self.summary))
        self.assertEqual(self.db.get_memories(), Memories(self.notes, self.base, self.summary, self.offset))

    def test_reopen_and_encryption(self):
        self.compact()
        self.db.close()
        self.assertNotIn(b"SENTINEL", self.path.read_bytes())
        again = Store(self.path, self.key)
        self.addCleanup(again.close)
        self.assertEqual(again.get_memories(), Memories(self.notes, self.base, self.summary, self.offset))

    def test_base_changes_and_appends_preserve_cache_source_edits_invalidate(self):
        self.compact()
        self.db.set_base_memory("Age: 31")
        self.db.set_memory(self.notes + "- New\n")
        self.assertEqual(self.db.get_memories().active, self.summary + "- recent\n- New\n")
        self.db.set_memory("edited")
        self.assertEqual(self.db.get_memories(), Memories("edited", "Age: 31"))
        self.assertFalse(self.db.save_summary(self.start, self.offset, self.summary))

    def test_discard_does_not_change_profile_or_originals(self):
        self.compact()
        self.db.save_memories(discard_summary=True)
        self.assertEqual(self.db.get_memories(), self.start)

    def test_failed_base_write_also_rolls_back_notes_and_summary(self):
        self.compact()
        before = self.db.get_memories()
        self.db._run("CREATE TRIGGER reject_base BEFORE INSERT ON meta WHEN NEW.key = 'memory:base' "
                     "BEGIN SELECT RAISE(ABORT, 'write failed'); END", write=True)
        with self.assertRaises(StoreError):
            self.db.save_memories(notes="different", base="Name: changed")
        self.assertEqual(self.db.get_memories(), before)

    def test_stale_dialog_and_invalid_editor_values_fail_atomically(self):
        self.db.set_base_memory("Age: 27")
        for args in (dict(notes="overwrite", expected=self.start), dict(base="\ud800", notes="bad"),
                     dict(notes="x" * (MAX_NOTES + 1)), dict(base="x" * (MAX_BASE + 1), notes="bad")):
            with self.assertRaises(StoreError):
                self.db.save_memories(**args)
        with self.assertRaises(StoreError):
            self.db.save_summary(self.start, self.offset, "x" * (MAX_SUMMARY + 1))
        self.assertEqual(self.db.get_memories(), Memories(self.notes, "Age: 27"))

    def test_damaged_or_stale_cache_falls_back_to_originals(self):
        self.compact()
        self.db._run("UPDATE memory SET text=? WHERE id=1", ("- edited outside the app",), write=True)
        self.assertEqual(self.db.get_memories(), Memories("- edited outside the app", self.base))
        self.db._run("UPDATE meta SET value='{' WHERE key='memory:summary'", write=True)
        self.assertEqual(self.db.get_memories(), Memories("- edited outside the app", self.base))
