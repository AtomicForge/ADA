# SPDX-License-Identifier: GPL-3.0-or-later
"""The first answer piece may take longer than the idle limit; later pieces may not."""
import time
import unittest

from ada.ollama import ChatStream, OllamaError
from local_http import line, send, serve, start


class FirstTokenTests(unittest.TestCase):
    def run_case(self, delays, early_headers=False, **kwargs):
        def delayed(h):
            if not early_headers:
                time.sleep(delays[0])
            start(h, chunked=False)
            if early_headers:
                send(h, b'{"done":false}\n', chunked=False)
                time.sleep(delays[0])
            if send(h, line("hi"), chunked=False):
                time.sleep(delays[1])
                send(h, line(done=True), chunked=False)

        with serve(delayed) as (url, _):
            return "".join(ChatStream(url, "m", [{"role": "user", "content": "x"}], **kwargs))

    def test_slow_first_piece_is_fine_with_the_longer_limit(self):
        self.assertEqual(self.run_case((0.6, 0), idle_timeout=0.3, first_token_timeout=5), "hi")

    def test_headers_and_empty_messages_are_not_a_first_token(self):
        self.assertEqual(self.run_case((0.6, 0), early_headers=True,
                                       idle_timeout=0.3, first_token_timeout=5), "hi")

    def test_slow_first_piece_times_out_without_it(self):
        with self.assertRaises(OllamaError):
            self.run_case((0.6, 0), idle_timeout=0.3)

    def test_later_pieces_still_use_the_idle_limit(self):
        with self.assertRaises(OllamaError):
            self.run_case((0.0, 0.8), idle_timeout=0.3, first_token_timeout=5)


if __name__ == "__main__":
    unittest.main()
