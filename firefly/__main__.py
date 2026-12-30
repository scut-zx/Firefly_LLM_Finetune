"""Run locally with python -m firefly. Python 3.9+, standard library only."""
import argparse
import hashlib
import json
import os
import re
import secrets
import sqlite3
from http.cookies import CookieError, SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

from .store import Store, Conflict

UI = Path(__file__).with_name("ui")
ASSETS = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/studio": ("studio.html", "text/html"), "/studio.js": ("studio.js", "application/javascript"),
          "/studio.css": ("studio.css", "text/css"), "/portrait.js": ("portrait.js", "application/javascript"),
          "/plans": ("plans.html", "text/html"), "/plans.js": ("plans.js", "application/javascript"),
          "/plans.css": ("plans.css", "text/css"),
          "/transport.js": ("transport.js", "application/javascript"),
          "/app.js": ("app.js", "application/javascript")}


class LocalServer(ThreadingHTTPServer):
    request_queue_size = 64


class Handler(BaseHTTPRequestHandler):
    def handle(self):
        try:
            super().handle()
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            # The browser may disconnect after commit. Same-ID retries read the receipt.
            self.close_connection = True

    def log_message(self, *args):
        pass  # Never log the request target, cookie or body.

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def reply(self, code, data, mime="application/json", token=None, lab=False):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        policy = ("sandbox allow-scripts; default-src 'none'; style-src 'unsafe-inline'; "
                  "script-src 'unsafe-inline'" if lab else "default-src 'self'; img-src 'self' data:")
        self.send_header("Content-Security-Policy", policy +
                         "; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Content-Length", str(len(data)))
        if token:
            self.send_header("Set-Cookie", f"{self.cookie_name}={token}; Max-Age=31536000; "
                             "Path=/api/; HttpOnly; SameSite=Strict")
        self.end_headers()
        self.wfile.write(data)

    @property
    def cookie_name(self):
        return f"ff_journal_{self.server.server_port}"

    def session_token(self):
        cookies = SimpleCookie()
        try:
            cookies.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        cookie = cookies.get(self.cookie_name)
        if cookie and re.fullmatch("[0-9a-f]{64}", cookie.value):
            return cookie.value

    def valid_host(self):
        host = self.headers.get("Host")
        port = self.server.server_port
        return (host in (f"127.0.0.1:{port}", f"localhost:{port}")
                and self.headers.get("Origin", "http://" + host) == "http://" + host
                and self.headers.get("Sec-Fetch-Site", "none") in ("same-origin", "none"))

    def do_GET(self):
        if not self.valid_host():
            return self.reply(403, {"error": "只允许本机同源访问"})
        path = self.path.partition("?")[0]
        if path in ASSETS:
            name, mime = ASSETS[path]
            return self.reply(200, (UI / name).read_bytes(), mime)
        if path in ("/lab", "/research", "/field"):
            # This self-contained report has no access to the journal or its origin.
            page = {"/lab": "explorer", "/research": "research", "/field": "field"}[path]
            report = UI.parents[1] / "reports" / (page + ".html")
            if report.is_file():
                return self.reply(200, report.read_bytes(), "text/html", lab=True)
            return self.reply(404, {"error": "请先按项目说明生成离线实验报告。"})
        if path == "/api/state":
            token = self.session_token() or secrets.token_hex(32)
            owner = hashlib.sha256(token.encode()).hexdigest()
            return self.reply(200, self.server.store.read(owner), token=token)
        if path == "/api/card":
            from . import studio
            token = self.session_token()
            if not token:
                return self.reply(403, {"error": "请先打开自己的手账"})
            owner = hashlib.sha256(token.encode()).hexdigest()
            ids = parse_qs(self.path.partition("?")[2]).get("id", [])
            if len(ids) != 1:
                return self.reply(400, {"error": "请选择一张已保存的卡片"})
            try:
                card = studio.export(self.server.store.snapshot(owner), ids[0])
            except ValueError:
                return self.reply(404, {"error": "角色不存在"})
            return self.reply(200, card)
        self.reply(404, {"error": "此路径不存在"})

    def do_POST(self):
        if self.path != "/api/event":
            return self.reply(404, {"error": "此路径不存在"})
        token = self.session_token()
        if not self.valid_host() or not token:
            return self.reply(403, {"error": "请在本机重新打开手账"})
        if self.headers.get_content_type() != "application/json":
            return self.reply(415, {"error": "只接受 JSON"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size <= 0 or size > 16384 or self.headers.get("Transfer-Encoding"):
                return self.reply(413, {"error": "请求长度无效"})
            event = json.loads(self.rfile.read(size).decode("utf-8"))
        except (ValueError, RecursionError):
            return self.reply(400, {"error": "JSON 格式无效"})
        try:
            owner = hashlib.sha256(token.encode()).hexdigest()
            self.reply(200, self.server.store.write(owner, event))
        except Conflict as e:
            self.reply(409, {"error": str(e)})
        except ValueError as e:
            self.reply(422, {"error": str(e)})
        except sqlite3.Error:
            self.reply(503, {"error": "本地存储暂时不可用，请稍后重试"})


def server(port, db):
    store = Store(db)
    httpd = LocalServer(("127.0.0.1", port), Handler)
    httpd.store = store
    return httpd


def main():
    parser = argparse.ArgumentParser(description="Firefly Journal")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--db", default="local/journal.sqlite3")
    parser.add_argument("--offline", action="store_true", help="Ignore FIREFLY_BASE_URL")
    args = parser.parse_args()
    if args.offline:
        os.environ.pop("FIREFLY_BASE_URL", None)
    with server(args.port, args.db) as httpd:
        print(f"http://127.0.0.1:{httpd.server_port}/", flush=True)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
