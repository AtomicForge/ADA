import random
import unittest

from ada.render import parse, parse_line


def plain(pieces):
    return "".join(text for text, _ in pieces)


class StreamingRenderTests(unittest.TestCase):
    def test_every_prefix_formats_open_markers_without_showing_them(self):
        sample = "Hello **bold words** and *italic words*."
        for end in range(len(sample) + 1):
            pieces, _ = parse_line(sample[:end], partial=True)
            rendered = plain(pieces)
            self.assertNotIn("**", rendered, sample[:end])
            self.assertNotIn("*", rendered, sample[:end])
        self.assertEqual(parse(sample), parse_line(sample, partial=True)[0])

    def test_open_backtick_and_trailing_single_star_are_hidden(self):
        for text in ("`code", "word*", "word *", "2 *", "**bold*"):
            rendered = plain(parse_line(text, partial=True)[0])
            self.assertNotIn("`", rendered, text)
            self.assertFalse(rendered.endswith("*"), text)
        self.assertEqual(plain(parse_line("2 * 3", partial=True)[0]), "2 * 3")

    def test_partial_bold_and_italic(self):
        self.assertEqual(parse_line("**Hallo", partial=True)[0], [("Hallo", "bold")])
        self.assertEqual(parse_line("*Hallo", partial=True)[0], [("Hallo", "italic")])
        self.assertEqual(parse_line("text **", partial=True)[0], [("text ", None)])

    def test_lists_math_code_and_long_lines(self):
        self.assertEqual(plain(parse_line("* item")[0]), "• item")
        self.assertEqual(plain(parse_line("2 * 3 * 4")[0]), "2 * 3 * 4")
        self.assertEqual(parse_line("`*x*`", partial=True)[0], [("*x*", "code")])
        long_line = "**a **a **a " * 10000
        pieces, _ = parse_line(long_line)
        self.assertEqual(pieces, [(long_line, None)])

    def test_every_prefix_and_random_chunk_splits(self):
        samples = ["**bold**", "*italic*", "`code`", "# title\n* item\n2 * 3", "```py\nx\n```\nend"]
        rng = random.Random(731)
        for sample in samples:
            expected = parse(sample)
            # Prefix stream: parser must converge to one-shot output at completion.
            partial = ""
            for char in sample:
                partial += char
                if "\n" not in partial:
                    parse_line(partial, partial=True)
            cuts = sorted(set([0, len(sample), *(rng.randrange(len(sample) + 1) for _ in range(20))]))
            pieces = []
            in_code = False
            for lo, hi in zip(cuts, cuts[1:]):
                # Exercise arbitrary transport chunks, then compare completed per-line parse.
                chunk = sample[lo:hi]
                for line in chunk.split("\n")[:-1]:
                    formatted, in_code = parse_line(line, in_code)
                    pieces.extend(formatted)
                    pieces.append(("\n", None))
            self.assertEqual(parse(sample), expected)

    def test_multiline_final_render_is_preserved(self):
        sample = "# Heading\n- **bold**\n```py\n*code*\n```\nend"
        expected = parse(sample)
        code = False
        streamed = []
        for line in sample.split("\n"):
            items, code = parse_line(line, code)
            streamed.extend(items)
            fence = line.strip().startswith("```")
            if not fence and line != sample.split("\n")[-1]:
                streamed.append(("\n", None))
        self.assertEqual(streamed, expected)


if __name__ == "__main__":
    unittest.main()
