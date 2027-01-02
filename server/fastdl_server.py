#!/usr/bin/env python3
import os
import posixpath
import socket
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

BIND_HOST = "127.0.0.1"
BIND_PORT = 8080
ROOTS = [
    "/path/to/svends/svencoop_addon",
    "/path/to/svends/svencoop",
]
ALLOWED_PREFIXES = ("sound/", "sprites/", "models/", "maps/", "gfx/", "overviews/", "events/")
ALLOWED_EXTS = (".wav", ".mp3", ".ogg", ".bsp", ".wad", ".spr", ".mdl", ".tga", ".bmp", ".res", ".txt", ".bz2")
BLOCKED_BASENAMES = ("server.cfg", "admins.txt", "default_plugins.txt", "listenserver.cfg")
KEEPALIVE_TIMEOUT = 15
KEEPALIVE_MAX_REQUESTS = 500


class FastDLServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    request_queue_size = 64

    def handle_error(self, request, client_address):
        import sys
        _, exc, _ = sys.exc_info()
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, socket.timeout)):
            return
        super().handle_error(request, client_address)


class FastDLHandler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = KEEPALIVE_TIMEOUT

    def setup(self):
        super().setup()
        self._req_count = 0
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

    def handle_one_request(self):
        try:
            self._req_count += 1
            super().handle_one_request()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, socket.timeout):
            self.close_connection = True

    def _should_keep_alive(self):
        if self.close_connection:
            return False
        if self.request_version < "HTTP/1.1":
            return False
        conn_hdr = (self.headers.get("Connection") or "").lower() if self.headers else ""
        if "close" in conn_hdr:
            return False
        if self._req_count >= KEEPALIVE_MAX_REQUESTS:
            return False
        return True

    def end_headers(self):
        if self._should_keep_alive():
            rem = max(0, KEEPALIVE_MAX_REQUESTS - self._req_count)
            self.send_header("Connection", "keep-alive")
            self.send_header("Keep-Alive", f"timeout={KEEPALIVE_TIMEOUT}, max={rem}")
        else:
            self.close_connection = True
            self.send_header("Connection", "close")
        super().end_headers()

    def send_error(self, code, message=None, explain=None):
        """Return lightweight empty-body error with explicit Content-Length so HTTP/1.1 Keep-Alive never stalls."""
        if message is None:
            message = self.responses.get(code, ("Error",))[0]
        if code >= 500 or code == 400:
            self.close_connection = True
        self.send_response(code, message)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def translate_path(self, path):
        parsed = urllib.parse.urlsplit(path).path
        clean = urllib.parse.unquote(parsed)
        clean = posixpath.normpath(clean).lstrip("/")
        if ".." in clean.split("/"):
            return "/nonexistent_blocked"

        low = clean.lower()
        is_root_wad = ("/" not in low and low.endswith(".wad"))
        is_allowed_dir = any(low.startswith(p) for p in ALLOWED_PREFIXES)
        if not (is_root_wad or is_allowed_dir):
            return "/nonexistent_blocked"
        if not any(low.endswith(ext) for ext in ALLOWED_EXTS):
            return "/nonexistent_blocked"
        # 绝不暴露敏感配置
        if os.path.basename(low) in BLOCKED_BASENAMES:
            return "/nonexistent_blocked"

        for root in ROOTS:
            cand = os.path.join(root, clean)
            if os.path.isfile(cand):
                return cand
        return "/nonexistent_missing"

    def list_directory(self, path):
        self.send_error(403, "Forbidden")
        return None

    def log_message(self, fmt, *args):
        pass


if __name__ == "__main__":
    srv = FastDLServer((BIND_HOST, BIND_PORT), FastDLHandler)
    print(f"[FastDL] Listening on http://{BIND_HOST}:{BIND_PORT}/ (HTTP/1.1 Keep-Alive, Tailscale only)", flush=True)
    srv.serve_forever()
