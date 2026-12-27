# SPDX-License-Identifier: GPL-3.0-or-later
"""No duplicate memory entries: a new fact that is already saved is skipped."""
import unittest

from ada.ollama import merge_facts


class MergeSimilarTests(unittest.TestCase):
    def test_same_words_other_case_and_punctuation(self):
        text, added = merge_facts("- Likes Podman.\n", ["likes podman"], 1000)
        self.assertEqual((text, added), ("- Likes Podman.\n", []))

    def test_fact_with_extra_detail_is_known(self):
        memory = "- Wants to live in a chalet in the Pyrenees\n"
        self.assertEqual(merge_facts(memory, ["Wants to live in a chalet in the Pyrenees (Spain)"], 1000)[1], [])

    def test_different_facts_are_kept(self):
        text, added = merge_facts("- Likes Podman\n", ["Likes Docker", "Likes fishing"], 1000)
        self.assertEqual(added, ["Likes Docker", "Likes fishing"])
        self.assertTrue(text.endswith("- Likes fishing\n"))

    def test_similar_within_one_batch(self):
        self.assertEqual(merge_facts("", ["Likes rootless Podman", "likes podman"], 1000)[1],
                         ["Likes rootless Podman"])

    def test_short_words_alone_do_not_count_as_known(self):
        self.assertEqual(merge_facts("- a\n", ["b"], 1000)[1], ["b"])

    def test_existing_text_is_never_changed(self):
        memory = "# Notes\n- Likes Podman\nfree text"
        self.assertTrue(merge_facts(memory, ["Likes fishing"], 1000)[0].startswith(memory))


if __name__ == "__main__":
    unittest.main()
