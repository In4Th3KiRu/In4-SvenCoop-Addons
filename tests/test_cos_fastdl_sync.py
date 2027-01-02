"""Offline unit tests for server/cos_fastdl_sync.py (allowlist, COS V5 signing, incremental sync)."""
import base64
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sys
import tempfile
import threading
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

import cos_fastdl_sync  # noqa: E402


class CosFastDLSyncTest(unittest.TestCase):
    def test_security_allowlist_rules(self):
        for ok in (
            "maps/aomdc_1intro.bsp",
            "maps/aomdc_1intro.res",
            "maps/briefing.txt",
            "events/cso/muzzle_crow31.txt",
            "sound/rtdfx1/bf2.wav",
            "models/aomdc/boss.mdl",
            "sprites/div_hpbar2.spr",
            "gfx/env/skyup.tga",
            "overviews/demo.bmp",
            "aomreal.wad",
        ):
            self.assertTrue(cos_fastdl_sync.is_allowed_relpath(ok), f"Expected allowed: {ok}")

        for blocked in (
            "server.cfg",
            "admins.txt",
            "default_plugins.txt",
            "maps/admins.txt",
            "scripts/maps/aomdc/main.as",
            "scripts/plugins/PlayerXP.as",
            "store/pxp5_test.txt",
            "cos_fastdl_config.json",
            "maps/../server.cfg",
            "../server.cfg",
            "/maps/demo.bsp",
            "maps/demo.cfg",
            "maps/demo.as",
            "events/demo.as",
            "sound/readme.md",
            "maps/foo\\bar.bsp",
        ):
            self.assertFalse(cos_fastdl_sync.is_allowed_relpath(blocked), f"Expected blocked: {blocked}")

    def test_cos_v5_signature_is_deterministic_and_sorted(self):
        auth = cos_fastdl_sync.build_authorization(
            method="GET",
            uri_pathname="/maps/my map.bsp",
            params={"max-keys": "1000", "list-type": "2"},
            headers={"Content-Type": "application/octet-stream", "Host": "demo-1250000000.cos.ap-beijing.myqcloud.com"},
            secret_id="AKID_TEST_DEMO",
            secret_key="SECRET_KEY_DEMO",
            sign_time="1700000000;1700003600",
        )
        self.assertIn("q-sign-algorithm=sha1", auth)
        self.assertIn("q-ak=AKID_TEST_DEMO", auth)
        self.assertIn("q-header-list=content-type;host", auth)
        self.assertIn("q-url-param-list=list-type;max-keys", auth)
        self.assertIn("q-signature=", auth)
        # Re-ordered dict inputs must produce the exact same signature
        auth2 = cos_fastdl_sync.build_authorization(
            method="get",
            uri_pathname="maps/my map.bsp",
            params={"list-type": "2", "max-keys": "1000"},
            headers={"host": "demo-1250000000.cos.ap-beijing.myqcloud.com", "content-type": "application/octet-stream"},
            secret_id="AKID_TEST_DEMO",
            secret_key="SECRET_KEY_DEMO",
            sign_time="1700000000;1700003600",
        )
        self.assertEqual(auth, auth2)

    def test_scan_and_incremental_sync_against_mock_cos(self):
        with tempfile.TemporaryDirectory() as tmp:
            addon = Path(tmp) / "svencoop_addon"
            (addon / "maps").mkdir(parents=True)
            (addon / "sound" / "killsfx3").mkdir(parents=True)
            (addon / "scripts" / "maps").mkdir(parents=True)

            (addon / "maps" / "demo map.bsp").write_bytes(b"NEW_BSP_PAYLOAD")
            (addon / "sound" / "killsfx3" / "hit.wav").write_bytes(b"SAME_WAV_BYTES")
            (addon / "custom.wad").write_bytes(b"WAD3_BYTES")
            (addon / "scripts" / "maps" / "hidden.as").write_bytes(b"void MapInit(){}")
            (addon / "server.cfg").write_bytes(b'hostname "demo"\n')

            local_files = cos_fastdl_sync.scan_local_files([str(addon)])
            self.assertEqual(
                sorted(local_files.keys()),
                ["custom.wad", "maps/demo map.bsp", "sound/killsfx3/hit.wav"],
            )

            # Seed mock COS store: hit.wav matches, custom.wad is outdated, stale.bsp is extra
            same_md5 = hashlib.md5(b"SAME_WAV_BYTES").hexdigest()
            store = {
                "sound/killsfx3/hit.wav": b"SAME_WAV_BYTES",
                "custom.wad": b"OLD_WAD",
                "maps/stale.bsp": b"STALE",
            }
            seen_puts = []
            seen_deletes = []

            class MockCosHandler(BaseHTTPRequestHandler):
                def do_GET(self):
                    self.assertIn("q-signature=", self.headers.get("Authorization", ""))
                    parts = ['<?xml version="1.0" encoding="UTF-8"?>',
                             '<ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">',
                             '<IsTruncated>false</IsTruncated>']
                    for k, raw in sorted(store.items()):
                        etag = hashlib.md5(raw).hexdigest()
                        parts.append(
                            f"<Contents><Key>{k}</Key><Size>{len(raw)}</Size><ETag>&quot;{etag}&quot;</ETag></Contents>"
                        )
                    parts.append("</ListBucketResult>")
                    body = "".join(parts).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/xml")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

                def do_PUT(self):
                    key = urllib.parse.unquote(self.path).lstrip("/")
                    length = int(self.headers.get("Content-Length", "0"))
                    body = self.rfile.read(length)
                    expected_b64 = base64.b64encode(hashlib.md5(body).digest()).decode("ascii")
                    if self.headers.get("Content-MD5") != expected_b64:
                        self.send_response(400)
                        self.end_headers()
                        return
                    store[key] = body
                    seen_puts.append(key)
                    self.send_response(200)
                    self.send_header("Content-Length", "0")
                    self.end_headers()

                def do_DELETE(self):
                    key = urllib.parse.unquote(self.path).lstrip("/")
                    store.pop(key, None)
                    seen_deletes.append(key)
                    self.send_response(204)
                    self.end_headers()

                def log_message(self, fmt, *args):
                    pass

            # Attach assertIn helper to handler instance cleanly
            MockCosHandler.assertIn = lambda _self, a, b: self.assertIn(a, b)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), MockCosHandler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                client = cos_fastdl_sync.CosClient(
                    bucket="demo-1250000000",
                    region="ap-beijing",
                    secret_id="AKID_DEMO",
                    secret_key="KEY_DEMO",
                    scheme="http",
                    endpoint=f"127.0.0.1:{port}",
                )
                remote = client.list_objects()
                self.assertEqual(remote["sound/killsfx3/hit.wav"]["etag"], same_md5)

                to_up, skipped, to_del = cos_fastdl_sync.compute_sync_plan(local_files, remote, delete_stale=True)
                self.assertEqual(skipped, ["sound/killsfx3/hit.wav"])
                self.assertEqual(to_up, ["custom.wad", "maps/demo map.bsp"])
                self.assertEqual(to_del, ["maps/stale.bsp"])

                for k in to_up:
                    client.put_file(k, local_files[k])
                for k in to_del:
                    client.delete_object(k)

                self.assertEqual(sorted(seen_puts), ["custom.wad", "maps/demo map.bsp"])
                self.assertEqual(seen_deletes, ["maps/stale.bsp"])
                self.assertEqual(store["maps/demo map.bsp"], b"NEW_BSP_PAYLOAD")
                self.assertEqual(store["custom.wad"], b"WAD3_BYTES")
                self.assertNotIn("maps/stale.bsp", store)
            finally:
                srv.shutdown()
                srv.server_close()


if __name__ == "__main__":
    unittest.main()
