# SPDX-License-Identifier: GPL-3.0-or-later
"""The first answer piece may take longer than the idle limit; later pieces may not."""
import http.server
import json
import threading
import time
import unittest

from ada.ollama import ChatStream, OllamaError


def serve(delays):
    """A tiny Ollama: waits delays[0] s, sends one piece, waits delays[1] s, sends the end."""
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            time.sleep(delays[0])
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.end_headers()
            self.wfile.write(json.dumps({"message": {"content": "hi"}, "done": False}).encode() + b"\n")
            self.wfile.flush()
            time.sleep(delays[1])
            self.wfile.write(json.dumps({"message": {"content": ""}, "done": True}).encode() + b"\n")

        def log_message(self, *_):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def collect(url, **kwargs):
    return "".join(ChatStream(url, "m", [{"role": "user", "content": "x"}], **kwargs))


class FirstTokenTests(unittest.TestCase):
    def run_case(self, delays, **kwargs):
        server, url = serve(delays)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return collect(url, **kwargs)

    def test_slow_first_piece_is_fine_with_the_longer_limit(self):
        self.assertEqual(self.run_case((0.6, 0), idle_timeout=0.3, first_token_timeout=5), "hi")

    def test_slow_first_piece_times_out_without_it(self):
        with self.assertRaises(OllamaError):
            self.run_case((0.6, 0), idle_timeout=0.3)

    def test_later_pieces_still_use_the_idle_limit(self):
        with self.assertRaises(OllamaError):
            self.run_case((0.0, 0.8), idle_timeout=0.3, first_token_timeout=5)


if __name__ == "__main__":
    unittest.main()
