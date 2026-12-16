# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for ada/detect.py (throw-away servers on 127.0.0.1)."""
import inspect
import json
import time
import unittest

from ada import detect
from local_http import dead_url, reply, serve


def ollama(h):
    reply(h, 200, json.dumps({"models": [{"name": "llama3"}]}).encode())


def searx(h):
    reply(h, 200, json.dumps({"results": []}).encode())


class FindOllamaTests(unittest.TestCase):
    def test_finds_ollama(self):
        with serve(ollama) as (url, requests):
            self.assertEqual(detect.find_ollama([url]), url)
        self.assertEqual(requests, ["/api/tags"])

    def test_skips_dead_and_wrong_servers(self):
        with serve(lambda h: reply(h, 200, b"<html>")) as (html, _), \
                serve(lambda h: reply(h, 404)) as (nf, _), \
                serve(ollama) as (good, _):
            self.assertEqual(detect.find_ollama([dead_url(), html, nf, good]), good)

    def test_first_match_wins_and_stops(self):
        with serve(ollama) as (a, ra), serve(ollama) as (b, rb):
            self.assertEqual(detect.find_ollama([a, b]), a)
        self.assertEqual(rb, [])

    def test_nothing_found(self):
        self.assertIsNone(detect.find_ollama([dead_url()]))
        self.assertIsNone(detect.find_ollama([]))

    def test_silent_server_is_given_up_quickly(self):
        with serve(lambda h: time.sleep(1.5)) as (url, _):
            started = time.monotonic()
            self.assertIsNone(detect.find_ollama([url], timeout=0.3))
            self.assertLess(time.monotonic() - started, 1.2)

    def test_default_timeout_is_short(self):
        for func, value in ((detect.find_ollama, 1.0), (detect.find_searxng, 8.0)):
            self.assertEqual(inspect.signature(func).parameters["timeout"].default, value)

    def test_searxng_may_be_slow(self):
        # a real search takes a moment: it must not be given up after 1 second
        def slow(h):
            time.sleep(1.5)
            searx(h)

        with serve(slow) as (url, _):
            self.assertEqual(detect.find_searxng([url]), url)

    def test_default_lists_are_localhost_only(self):
        for url in detect.OLLAMA_CANDIDATES + detect.SEARXNG_CANDIDATES:
            self.assertTrue(url.startswith("http://localhost:"), url)
        self.assertEqual(detect.OLLAMA_CANDIDATES, ("http://localhost:11434",))
        self.assertEqual(detect.SEARXNG_CANDIDATES,
                         ("http://localhost:8080", "http://localhost:8888"))


class FindSearxngTests(unittest.TestCase):
    def test_finds_searxng(self):
        with serve(searx) as (url, requests):
            self.assertEqual(detect.find_searxng([url]), url)
        self.assertTrue(requests[0].startswith("/search?"))

    def test_403_means_not_usable(self):
        with serve(lambda h: reply(h, 403)) as (url, _):
            self.assertIsNone(detect.find_searxng([url]))

    def test_ollama_is_not_taken_for_searxng(self):
        with serve(ollama) as (url, _):
            self.assertIsNone(detect.find_searxng([url]))

    def test_skips_to_the_working_one(self):
        with serve(searx) as (good, _):
            self.assertEqual(detect.find_searxng([dead_url(), good]), good)

    def test_nothing_found(self):
        self.assertIsNone(detect.find_searxng([dead_url()]))

    def test_silent_server_is_given_up_quickly(self):
        with serve(lambda h: time.sleep(1.5)) as (url, _):
            started = time.monotonic()
            self.assertIsNone(detect.find_searxng([url], timeout=0.3))
            self.assertLess(time.monotonic() - started, 1.2)


if __name__ == "__main__":
    unittest.main()
