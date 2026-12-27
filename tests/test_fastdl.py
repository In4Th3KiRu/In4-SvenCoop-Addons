"""Offline unit tests for server/fastdl_server.py (HTTP/1.1 Keep-Alive + security allowlist)."""
import http.client
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

import fastdl_server  # noqa: E402


class FastDLServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addon = Path(self.tmp.name) / "svencoop_addon"
        self.base = Path(self.tmp.name) / "svencoop"
        (self.addon / "maps").mkdir(parents=True)
        (self.addon / "sound" / "aomdc").mkdir(parents=True)
        (self.addon / "scripts" / "maps").mkdir(parents=True)
        self.base.mkdir(parents=True)

        (self.addon / "maps" / "demo.bsp").write_bytes(b"BSPDATA12345")
        (self.addon / "maps" / "demo.res").write_bytes(b"sound/aomdc/hit.wav\n")
        (self.addon / "sound" / "aomdc" / "hit.wav").write_bytes(b"RIFFWAVE")
        (self.addon / "aomreal.wad").write_bytes(b"WAD3TEST")
        (self.addon / "scripts" / "maps" / "secret.as").write_bytes(b"void MapInit(){}")
        (self.base / "server.cfg").write_bytes(b'hostname "demo"\n')

        self._orig_roots = fastdl_server.ROOTS
        fastdl_server.ROOTS = [str(self.addon), str(self.base)]
        self.srv = fastdl_server.FastDLServer(("127.0.0.1", 0), fastdl_server.FastDLHandler)
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        fastdl_server.ROOTS = self._orig_roots
        self.tmp.cleanup()

    def test_bind_host_is_not_wildcard(self):
        self.assertNotEqual(fastdl_server.BIND_HOST, "0.0.0.0")
        self.assertNotEqual(fastdl_server.BIND_HOST, "")

    def test_http11_keepalive_reuses_single_tcp_socket_across_404_and_200(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            # 1. Simulate GoldSrc .bz2 probe -> 404 with Content-Length: 0 and keep-alive
            conn.request("GET", "/maps/demo.bsp.bz2")
            r1 = conn.getresponse()
            b1 = r1.read()
            self.assertEqual(r1.status, 404)
            self.assertEqual(b1, b"")
            self.assertEqual(r1.getheader("Content-Length"), "0")
            self.assertEqual((r1.getheader("Connection") or "").lower(), "keep-alive")
            sock_id = id(conn.sock)
            self.assertIsNotNone(conn.sock)

            # 2. Same socket fetches actual .bsp -> 200
            conn.request("GET", "/maps/demo.bsp")
            r2 = conn.getresponse()
            b2 = r2.read()
            self.assertEqual(r2.status, 200)
            self.assertEqual(b2, b"BSPDATA12345")
            self.assertEqual(id(conn.sock), sock_id)

            # 3. Same socket fetches root .wad -> 200
            conn.request("GET", "/aomreal.wad")
            r3 = conn.getresponse()
            b3 = r3.read()
            self.assertEqual(r3.status, 200)
            self.assertEqual(b3, b"WAD3TEST")
            self.assertEqual(id(conn.sock), sock_id)

            # 4. Same socket sends HEAD -> 200
            conn.request("HEAD", "/sound/aomdc/hit.wav")
            r4 = conn.getresponse()
            b4 = r4.read()
            self.assertEqual(r4.status, 200)
            self.assertEqual(b4, b"")
            self.assertEqual(r4.getheader("Content-Length"), str(len(b"RIFFWAVE")))
            self.assertEqual(id(conn.sock), sock_id)

            # 5. Connection: close closes cleanly
            conn.request("GET", "/maps/demo.res", headers={"Connection": "close"})
            r5 = conn.getresponse()
            b5 = r5.read()
            self.assertEqual(r5.status, 200)
            self.assertEqual(b5, b"sound/aomdc/hit.wav\n")
            self.assertEqual((r5.getheader("Connection") or "").lower(), "close")
        finally:
            conn.close()

    def test_security_allowlist_blocks_scripts_configs_and_traversal(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            for blocked_path in (
                "/server.cfg",
                "/admins.txt",
                "/default_plugins.txt",
                "/scripts/maps/secret.as",
                "/maps/../../server.cfg",
                "/%2e%2e/server.cfg",
                "/maps/",
            ):
                conn.request("GET", blocked_path)
                r = conn.getresponse()
                body = r.read()
                self.assertIn(r.status, (403, 404), f"Unexpected status for {blocked_path}: {r.status}")
                self.assertEqual(body, b"")
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
