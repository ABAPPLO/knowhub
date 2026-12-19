#!/usr/bin/env python3
"""knowhub 前端同源伺服：静态页面 + REST 反代到后端（规避 CORS）。

- 静态：/、/index.html、/app.js、/style.css（本目录文件）
- 转发：/api/*、/healthz、/readyz、/metrics、/openapi.json、/docs*、/mcp* → BACKEND
"""

from __future__ import annotations

import os
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BACKEND = os.environ.get("KH_BACKEND", "http://127.0.0.1:8000")
PORT = int(os.environ.get("KH_FRONTEND_PORT", "5173"))
STATIC_DIR = os.path.dirname(os.path.abspath(__file__))
FORWARD_PREFIXES = ("/api/", "/healthz", "/readyz", "/metrics", "/openapi.json", "/docs", "/redoc", "/mcp")
HOP_HEADERS = {"host", "connection", "accept-encoding", "content-length", "keep-alive", "transfer-encoding"}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # 安静些
        pass

    # ---- 静态 ----
    def _serve_static(self) -> None:
        path = self.path.split("?", 1)[0]
        name = "index.html" if path in ("/", "") else path.lstrip("/")
        if "/" in name:  # 不做子目录
            self.send_error(404)
            return
        full = os.path.join(STATIC_DIR, name)
        if not os.path.isfile(full):
            self.send_error(404)
            return
        ctype = (
            "text/html; charset=utf-8"
            if name.endswith(".html")
            else "text/css; charset=utf-8"
            if name.endswith(".css")
            else "application/javascript; charset=utf-8"
            if name.endswith(".js")
            else "application/octet-stream"
        )
        body = open(full, "rb").read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---- 反代 ----
    def _forward(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        req = urllib.request.Request(BACKEND + self.path, data=body, method=self.command)
        for key, value in self.headers.items():
            if key.lower() not in HOP_HEADERS:
                req.add_header(key, value)
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                rbody = resp.read()
                self.send_response(resp.status)
                for key, value in resp.headers.items():
                    if key.lower() not in HOP_HEADERS:
                        self.send_header(key, value)
                self.send_header("Content-Length", str(len(rbody)))
                self.end_headers()
                self.wfile.write(rbody)
        except urllib.error.HTTPError as exc:
            rbody = exc.read()
            self.send_response(exc.code)
            for key, value in exc.headers.items():
                if key.lower() not in HOP_HEADERS:
                    self.send_header(key, value)
            self.send_header("Content-Length", str(len(rbody)))
            self.end_headers()
            self.wfile.write(rbody)
        except urllib.error.URLError as exc:
            msg = f'{{"code":"UPSTREAM_UNREACHABLE","message":"{exc.reason}"}}'.encode()
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(msg)))
            self.end_headers()
            self.wfile.write(msg)

    def _route(self) -> None:
        if self.path.split("?", 1)[0].startswith(FORWARD_PREFIXES):
            self._forward()
        elif self.command == "GET":
            self._serve_static()
        else:
            self.send_error(404)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = lambda self: self._route()


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print(f"knowhub frontend on http://0.0.0.0:{PORT} -> {BACKEND}", flush=True)
    server.serve_forever()
