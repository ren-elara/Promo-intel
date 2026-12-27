"""Stdlib HTTP server: static card site + JSON API. Localhost by default."""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .report import daily_report
from .scanner import scan
from .store import Store

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
MIME = {".html": "text/html; charset=utf-8", ".css": "text/css",
        ".js": "text/javascript", ".svg": "image/svg+xml"}


def make_handler(store: Store):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # quiet
            pass

        def _json(self, obj, code=200):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            with store._lock:
                self._get()

        def _get(self):
            url = urlparse(self.path)
            q = parse_qs(url.query)
            if url.path == "/api/sections":
                return self._json(store.sections())
            if url.path == "/api/offers":
                return self._json(store.offers(
                    category=(q.get("category") or [None])[0],
                    query=(q.get("q") or [None])[0]))
            if url.path == "/api/stats":
                return self._json(store.stats())
            if url.path == "/api/reminders":
                return self._json(store.reminders())
            if url.path == "/api/report":
                return self._json({"markdown": daily_report(store)})
            name = "index.html" if url.path in ("/", "") else url.path.lstrip("/")
            path = (WEB_DIR / name).resolve()
            if WEB_DIR.resolve() not in path.parents or not path.is_file():
                return self._json({"error": "not found"}, 404)
            body = path.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", MIME.get(path.suffix, "text/plain"))
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            with store._lock:
                self._post()

        def _post(self):
            url = urlparse(self.path)
            length = int(self.headers.get("Content-Length") or 0)
            try:
                payload = json.loads(self.rfile.read(length) or b"{}")
            except json.JSONDecodeError:
                return self._json({"error": "invalid json"}, 400)
            if url.path == "/api/state":
                if not payload.get("offer_id"):
                    return self._json({"error": "offer_id required"}, 400)
                return self._json(store.set_state(
                    payload["offer_id"], claimed=payload.get("claimed"),
                    collected=payload.get("collected"),
                    renew_at=payload.get("renew_at")))
            if url.path == "/api/scan":
                return self._json(scan(store, payload.get("sources")))
            return self._json({"error": "not found"}, 404)

    return Handler


def serve(store: Store, host: str = "127.0.0.1", port: int = 8765):
    server = ThreadingHTTPServer((host, port), make_handler(store))
    print(f"promo-intel: http://{host}:{port}  (Ctrl+C berhenti)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
