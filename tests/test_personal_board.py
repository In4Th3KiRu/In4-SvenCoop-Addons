#!/usr/bin/env python3
"""Unit tests for ICP-compliant personal developer dashboard (server/personal_board.py)."""
import json
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "server"))

import personal_board as pb


class PersonalBoardTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        with pb._gh_lock:
            pb._gh_cache.update({"ts": 0.0, "fail_until": 0.0, "by_name": {}, "fetching": False})

    def tearDown(self):
        self._tmp.cleanup()

    def test_loopback_bind_and_icp_compliance_html(self):
        self.assertEqual(pb.PERSONAL_BOARD_HOST, "127.0.0.1")
        self.assertEqual(pb.PERSONAL_BOARD_PORT, 8085)

        html = pb.BOARD_HTML
        # All 4 required host KPI cards present
        for label in ("CPU 使用率", "内存使用率", "硬盘剩余空间", "开机时长", "个人公开开源项目"):
            self.assertIn(label, html)

        # Zero game/proxy/admin/interactive/manual keywords on personal board HTML
        for forbidden in (
            "游戏进程",
            "Sven Co-op",
            "Tailscale",
            "WireGuard",
            "github.io",
            "玩家手册",
            "管理台",
            "投票 RTD",
            "实时聊天",
            "地图提名",
            "127.0.0.1",
            "127.0.0.2",
        ):
            self.assertNotIn(forbidden, html)

        # Curated repos only link to github.com repositories (no github.io / manual links)
        self.assertGreaterEqual(len(pb.CURATED_PROJECTS), 2)
        for proj in pb.CURATED_PROJECTS:
            self.assertTrue(proj["url"].startswith("https://github.com/In4Th3KiRu/"))
            self.assertNotIn("github.io", proj["url"])
            self.assertNotIn("玩家手册", proj["desc"])
            self.assertNotIn("游戏", proj["desc"])

    def test_uptime_persistence_and_icp_number_loading(self):
        up_file = self.root / "board_uptime_days.json"
        icp_file = self.root / "board_icp.txt"
        icp_file.write_text("京ICP备2026000000号-1\n", encoding="utf-8")
        with patch.object(pb, "UPTIME_DAYS_FILE", str(up_file)), \
             patch.object(pb, "ICP_NUMBER_FILE", str(icp_file)):
            up = pb.record_and_get_uptime_days(now_fn=lambda: 1798588800.0, days=30)
            self.assertEqual(len(up["days"]), 30)
            self.assertEqual(up["days"][-1]["status"], "up")
            self.assertEqual(up["online_days"], 1)
            self.assertEqual(up["uptime_pct"], 100.0)
            self.assertTrue(up_file.is_file())
            self.assertEqual(pb.load_icp_number(), "京ICP备2026000000号-1")

    def test_http_endpoints_readonly_and_block_admin(self):
        up_file = self.root / "board_uptime_days.json"
        fake_sys = {
            "cpu_percent": 18.5,
            "cpu_cores": 2,
            "load_avg": [0.45, 0.50, 0.42],
            "cpu_history": [15.0, 18.5],
            "mem_percent": 36.2,
            "mem_used_bytes": 750 * 1024 * 1024,
            "mem_total_bytes": 2048 * 1024 * 1024,
            "mem_history": [35.0, 36.2],
            "disk_free_bytes": 22 * 1024 ** 3,
            "disk_used_bytes": 16 * 1024 ** 3,
            "disk_total_bytes": 38 * 1024 ** 3,
            "disk_percent": 42.1,
            "uptime_text": "7天 12小时 30分",
        }
        with patch.object(pb, "UPTIME_DAYS_FILE", str(up_file)), \
             patch.object(pb, "ICP_NUMBER_FILE", str(self.root / "missing_icp.txt")), \
             patch.object(pb, "_fetch_github_repos_sync", return_value={
                 "in4-svencoop-addons": {"stars": 3, "forks": 1, "language": "Python", "pushed_date": "2026-12-29"},
             }):
            with pb._gh_lock:
                pb._gh_cache["by_name"] = {
                    "in4-svencoop-addons": {"stars": 3, "forks": 1, "language": "Python", "pushed_date": "2026-12-29"},
                }
                pb._gh_cache["ts"] = 9999999999.0

            handler_cls = pb.make_personal_board_handler(lambda: fake_sys)
            srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as r:
                self.assertEqual(r.status, 200)
                self.assertEqual(r.headers.get("X-Frame-Options"), "DENY")
                body = r.read().decode("utf-8")
                self.assertIn("<title>In4Th3KiRu</title>", body)
                self.assertIn("moon-backdrop", body)
                self.assertIn("/bg-moon.jpg", body)

            bg_file = self.root / "board_bg.jpg"
            bg_file.write_bytes(b"\xff\xd8\xff\xe0FAKEJPEG")
            with patch.object(pb, "BOARD_BG_FILE", str(bg_file)):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/bg-moon.jpg", timeout=2) as r:
                    self.assertEqual(r.status, 200)
                    self.assertEqual(r.headers.get("Content-Type"), "image/jpeg")
                    self.assertEqual(r.read(), b"\xff\xd8\xff\xe0FAKEJPEG")

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/board", timeout=2) as r:
                data = json.loads(r.read().decode("utf-8"))
                self.assertEqual(data["system"]["cpu_percent"], 18.5)
                self.assertEqual(data["projects"]["total_stars"], 3)
                self.assertEqual(data["projects"]["items"][0]["url"], "https://github.com/In4Th3KiRu/In4-SvenCoop-Addons")
                self.assertNotIn("game", data)

            for blocked in ("/admin", "/adamin", "/api/admin/logs", "/api/overview", "/api/rtd"):
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}{blocked}", timeout=2)
                self.assertEqual(ctx.exception.code, 404)
                ctx.exception.close()

            req_post = urllib.request.Request(f"http://127.0.0.1:{port}/api/board", data=b"{}", method="POST")
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req_post, timeout=2)
            self.assertEqual(ctx.exception.code, 405)
            ctx.exception.close()


if __name__ == "__main__":
    unittest.main()
