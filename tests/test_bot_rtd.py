"""Offline tests for bot_api_server.py /api/rtd/trigger queue bridge."""
import json
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from server import bot_api_server as api


class BotRtdTriggerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        store = patch.object(api, "STORE_DIR", str(self.root))
        store.start()
        self.addCleanup(store.stop)

    def _spawn_plugin_responder(self, status="ok", ev=13, effect="人体定时炸弹", player="modenp88", detail=""):
        req_path = self.root / api.BOT_RTD_REQ_FILE
        res_path = self.root / api.BOT_RTD_RES_FILE

        def worker():
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if req_path.is_file():
                    line = req_path.read_text(encoding="utf-8").strip()
                    parts = line.split("|")
                    if len(parts) == 3 and parts[0] == "REQ":
                        req_path.write_text("", encoding="utf-8")
                        res_path.write_text(
                            f"RES|{parts[1]}|{status}|{ev}|{effect}|{player}|{detail}\n",
                            encoding="utf-8",
                        )
                        return
                time.sleep(0.02)

        t = threading.Thread(target=worker, daemon=True)
        t.start()
        return t

    def test_invalid_steamid(self):
        code, body = api.trigger_bot_rtd("bad;id")
        self.assertEqual(code, 400)
        self.assertFalse(body["ok"])
        self.assertEqual(body["status"], "invalid_steamid")

    def test_server_offline(self):
        with patch.object(api, "is_svends_alive", return_value=False):
            code, body = api.trigger_bot_rtd("STEAM_0:1:00000000")
        self.assertEqual(code, 200)
        self.assertFalse(body["ok"])
        self.assertEqual(body["status"], "server_offline")

    def test_trigger_ok_and_statuses(self):
        with patch.object(api, "is_svends_alive", return_value=True):
            t = self._spawn_plugin_responder("ok", 8, "天降横财", "In4", "+$3200 金币")
            code, body = api.trigger_bot_rtd("STEAM_0:1:00000000", timeout_sec=1.5, poll_sec=0.02)
            t.join(timeout=1.0)
            self.assertEqual(code, 200)
            self.assertTrue(body["ok"])
            self.assertEqual(body["effect_id"], 8)
            self.assertEqual(body["effect_name"], "天降横财")
            self.assertEqual(body["player_name"], "In4")
            self.assertEqual(body["detail"], "+$3200 金币")

            t = self._spawn_plugin_responder("dead", 0, "", "In4", "")
            code, body = api.trigger_bot_rtd("STEAM_0:1:00000000", timeout_sec=1.5, poll_sec=0.02)
            t.join(timeout=1.0)
            self.assertEqual(code, 200)
            self.assertFalse(body["ok"])
            self.assertEqual(body["status"], "dead")

    def test_timeout_cleans_req_file(self):
        with patch.object(api, "is_svends_alive", return_value=True):
            code, body = api.trigger_bot_rtd("STEAM_0:1:00000000", timeout_sec=0.25, poll_sec=0.03)
        self.assertEqual(code, 200)
        self.assertFalse(body["ok"])
        self.assertEqual(body["status"], "timeout")
        self.assertFalse((self.root / api.BOT_RTD_REQ_FILE).exists())

    def test_http_auth_and_post(self):
        with patch.object(api, "API_TOKEN", "secret-tok"), \
             patch.object(api, "is_svends_alive", return_value=True):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), api.BotAPIHandler)
            port = srv.server_address[1]
            thread = threading.Thread(target=srv.serve_forever, daemon=True)
            thread.start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)

            url = f"http://127.0.0.1:{port}/api/rtd/trigger"
            data = json.dumps({"steamid": "STEAM_0:1:00000000"}).encode("utf-8")

            # Missing token -> 401
            req = urllib.request.Request(url, data=data, method="POST", headers={"Content-Type": "application/json"})
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=2)
            self.assertEqual(ctx.exception.code, 401)
            ctx.exception.close()

            # Valid token -> 200 with plugin response
            t = self._spawn_plugin_responder("ok", 13, "人体定时炸弹", "modenp88", "")
            req2 = urllib.request.Request(
                url,
                data=data,
                method="POST",
                headers={"Content-Type": "application/json", "Authorization": "Bearer secret-tok"},
            )
            with urllib.request.urlopen(req2, timeout=4) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
            t.join(timeout=1.0)
            self.assertTrue(body["ok"])
            self.assertEqual(body["effect_name"], "人体定时炸弹")
            self.assertEqual(body["player_name"], "modenp88")
