"""A tiny stand-in for whisper-server, for tests. Standard library only.

Takes the same options the real server gets from voice.whisper_server (unknown ones are
ignored), plus --crash (exit at once) and --delay SECONDS (wait before listening).
Answers GET /, GET /health and POST /inference with JSON. The text it returns comes
from the FAKE_WHISPER_TEXT environment variable.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Handler(BaseHTTPRequestHandler):
    def _json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path in ("/", "/health"):
            self._json(200, {"status": "ok"})
        else:
            self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(length)
        if self.path == "/inference":
            self._json(200, {"text": os.environ.get("FAKE_WHISPER_TEXT", " Teste.")})
        else:
            self._json(404, {"error": "not found"})

    def log_message(self, format: str, *args) -> None:
        sys.stderr.write("fake_whisper: " + format % args + "\n")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("-m", "--model", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--crash", action="store_true")
    parser.add_argument("--delay", type=float, default=0.0)
    args, _unknown = parser.parse_known_args()

    if args.crash:
        print("fake_whisper: crashing on purpose", file=sys.stderr)
        sys.exit(3)
    if not os.path.exists(args.model):
        print(f"fake_whisper: model not found: {args.model}", file=sys.stderr)
        sys.exit(4)
    time.sleep(args.delay)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"fake_whisper: listening on {args.host}:{args.port}", file=sys.stderr, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
