from __future__ import annotations

import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from .api import CODES, build_meta, build_rankings
from .db import DB

STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
# 公開してよいファイルだけを名前で許可する
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}


def make_handler(db_path: str):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, body: bytes, ctype: str, status=200):
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, status=200):
            self._send(json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8", status)

        def do_GET(self):
            u = urlparse(self.path)
            if u.path in FILES:
                name, ctype = FILES[u.path]
                with open(os.path.join(STATIC, name), "rb") as f:
                    self._send(f.read(), ctype)
                return
            db = DB(db_path)
            try:
                if u.path == "/api/meta":
                    self._json(build_meta(db))
                elif u.path == "/api/rankings":
                    q = parse_qs(u.query)
                    week = (q.get("week") or [""])[0]
                    country = (q.get("country") or ["WW"])[0]
                    if not DATE_RE.match(week) or country not in CODES:
                        self._json({"error": "week(YYYY-MM-DD)とcountryを確認してください"}, 400)
                        return
                    self._json(build_rankings(db, week, country))
                else:
                    self._json({"error": "not found"}, 404)
            finally:
                db.close()

        def log_message(self, fmt, *args):
            pass

    return Handler


def serve(db_path: str, port: int = 8000) -> None:
    srv = ThreadingHTTPServer(("0.0.0.0", port), make_handler(db_path))
    print(f"http://localhost:{port} で公開中 (Ctrl+Cで停止)")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
