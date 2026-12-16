# SPDX-License-Identifier: GPL-3.0-or-later
"""Loopback HTTP fixtures. Only record path for GET and (path, body) for POST."""
import http.server
import json
import socket
import threading
from contextlib import contextmanager


@contextmanager
def serve(behavior):
    requests = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            behavior(self)

        def do_POST(self):
            self.protocol_version = "HTTP/1.1"  # support chunked replies
            length = int(self.headers.get("Content-Length", 0))
            requests.append((self.path, self.rfile.read(length)))
            behavior(self)

        def log_message(self, *args):
            pass

    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()


def dead_url():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{sock.getsockname()[1]}"


def start(handler, chunked=True):
    handler.send_response(200)
    handler.send_header("Content-Type", "application/x-ndjson")
    if chunked:
        handler.send_header("Transfer-Encoding", "chunked")
    else:
        handler.send_header("Connection", "close")  # body ends when we close
    handler.end_headers()
    handler.close_connection = True
    handler.wfile.flush()


def send(handler, data, chunked=True):
    """Send bytes; False if the client has gone away."""
    if chunked:
        data = b"%x\r\n%s\r\n" % (len(data), data)
    try:
        handler.wfile.write(data)
        handler.wfile.flush()
    except OSError:
        return False
    return True


def finish(handler, chunked=True):
    if chunked:
        send(handler, b"0\r\n\r\n", chunked=False)


def reply(handler, status=200, body=b"{}", headers=()):
    handler.send_response(status)
    handler.send_header("Content-Length", str(len(body)))
    for key, value in headers:
        handler.send_header(key, value)
    handler.end_headers()
    handler.wfile.write(body)


def line(text="", done=False):
    obj = {"model": "m", "message": {"role": "assistant", "content": text}, "done": done}
    return json.dumps(obj, ensure_ascii=False).encode("utf-8") + b"\n"


def say(*pieces):
    """Stream a complete Ollama reply, one chunk per piece."""
    def behavior(handler):
        start(handler)
        for piece in pieces:
            send(handler, line(piece))
        send(handler, line(done=True))
        finish(handler)
    return behavior
