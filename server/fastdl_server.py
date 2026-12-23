#!/usr/bin/env python3
import os
import posixpath
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

BIND_HOST = "127.0.0.1"
BIND_PORT = 8080
ROOTS = [
    "/path/to/svends/svencoop_addon",
    "/path/to/svends/svencoop",
]
ALLOWED_PREFIXES = ("sound/", "sprites/", "models/", "maps/", "gfx/", "overviews/")
ALLOWED_EXTS = (".wav", ".mp3", ".ogg", ".bsp", ".wad", ".spr", ".mdl", ".tga", ".bmp", ".res", ".txt", ".bz2")

class FastDLHandler(SimpleHTTPRequestHandler):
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
        if os.path.basename(low) in ("server.cfg", "admins.txt", "default_plugins.txt", "listenserver.cfg"):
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
    srv = ThreadingHTTPServer((BIND_HOST, BIND_PORT), FastDLHandler)
    print(f"[FastDL] Listening on http://{BIND_HOST}:{BIND_PORT}/ (Tailscale only)", flush=True)
    srv.serve_forever()

