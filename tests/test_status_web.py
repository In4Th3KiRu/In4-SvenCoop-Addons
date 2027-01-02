"""Offline tests for server/status_web_server.py."""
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

from server import status_web_server as web


class StatusWebTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cd_file = self.root / "web_rtd_cooldowns.json"
        self.tok_file = self.root / "bot_api_token.txt"
        self.tok_file.write_text("super-secret-token-xyz\n", encoding="utf-8")

        p1 = patch.object(web, "COOLDOWN_FILE", str(self.cd_file))
        p2 = patch.object(web, "TOKEN_FILE", str(self.tok_file))
        p1.start()
        p2.start()
        self.addCleanup(p1.stop)
        self.addCleanup(p2.stop)

        with web._rtd_lock:
            web._rtd_cooldowns.clear()
            web._rtd_inflight.clear()
            web._recent_rtd.clear()
            web._cooldowns_loaded = False

    def test_bind_host_is_not_wildcard(self):
        self.assertNotEqual(web.BIND_HOST, "0.0.0.0")
        self.assertNotIn("0.0.0.0", web.BIND_HOSTS)
        self.assertGreaterEqual(len(web.BIND_HOSTS), 2)
        self.assertEqual(web.BIND_PORT, 8082)
        self.assertEqual(web.RTD_COOLDOWN_SEC, 180)

    def test_proc_parsers_and_uptime_format(self):
        s1 = web.parse_proc_stat("cpu  100 0 50 800 50 0 0 0 0 0\n")
        s2 = web.parse_proc_stat("cpu  150 0 70 830 50 0 0 0 0 0\n")
        self.assertEqual(web.compute_cpu_percent(s1, s2), 70.0)
        self.assertEqual(web.compute_cpu_percent(s1, s1), 0.0)

        mem_text = (
            "MemTotal:        2000000 kB\n"
            "MemFree:          300000 kB\n"
            "MemAvailable:     500000 kB\n"
        )
        used, total, pct = web.parse_proc_meminfo(mem_text)
        self.assertEqual(total, 2000000 * 1024)
        self.assertEqual(used, 1500000 * 1024)
        self.assertEqual(pct, 75.0)

        self.assertEqual(web.parse_proc_uptime("93784.12 12345.00\n"), 93784)
        self.assertEqual(web.format_uptime_cn(93784), "1天 2小时 3分")
        self.assertEqual(web.format_uptime_cn(3720), "1小时 2分")
        self.assertEqual(web.format_uptime_cn(120), "2分钟")

    def test_rtd_cooldown_enforced_and_persisted(self):
        now = [1000.0]
        sid = "STEAM_0:1:00000000"
        ok_resp = (200, {
            "ok": True,
            "status": "ok",
            "effect_id": 8,
            "effect_name": "天降横财",
            "player_name": "In4",
            "detail": "+$2400 金币",
        })

        with patch.object(web, "call_bot_api", return_value=ok_resp) as mocked:
            code, body = web.trigger_web_rtd(sid, now_fn=lambda: now[0])
            self.assertEqual(code, 200)
            self.assertTrue(body["ok"])
            self.assertEqual(body["remaining_sec"], 180)
            self.assertEqual(mocked.call_count, 1)

            # 42 seconds later -> still in 180s cooldown, must NOT call bot_api again
            now[0] = 1042.2
            code, body = web.trigger_web_rtd(sid, now_fn=lambda: now[0])
            self.assertEqual(code, 429)
            self.assertFalse(body["ok"])
            self.assertEqual(body["status"], "cooldown")
            self.assertEqual(body["remaining_sec"], 138)
            self.assertEqual(body["message"], "roll骰子冷却中，请138秒后再试")
            self.assertEqual(mocked.call_count, 1)

            # Simulate process restart -> cooldown reloaded from JSON
            with web._rtd_lock:
                web._rtd_cooldowns.clear()
                web._cooldowns_loaded = False
            left, until = web.get_rtd_cooldown_left(sid, now=now[0])
            self.assertEqual(left, 138)
            self.assertAlmostEqual(until, 1180.0, places=1)

            # After 180s -> allowed again
            now[0] = 1180.1
            code, body = web.trigger_web_rtd(sid, now_fn=lambda: now[0])
            self.assertEqual(code, 200)
            self.assertTrue(body["ok"])
            self.assertEqual(mocked.call_count, 2)

    def test_failed_rtd_does_not_consume_cooldown(self):
        now = [2000.0]
        sid = "STEAM_0:1:00000001"
        dead_resp = (200, {"ok": False, "status": "dead", "player_name": "Mate"})

        with patch.object(web, "call_bot_api", return_value=dead_resp):
            code, body = web.trigger_web_rtd(sid, now_fn=lambda: now[0])
            self.assertEqual(code, 200)
            self.assertFalse(body["ok"])
            self.assertEqual(body["status"], "dead")
            self.assertIn("未消耗冷却", body["message"])

        left, _ = web.get_rtd_cooldown_left(sid, now=now[0])
        self.assertEqual(left, 0)

    def test_http_endpoints_and_no_token_leak(self):
        fake_status = (200, {
            "online": True,
            "hostname": "Test Server",
            "address": "127.0.0.1:27015",
            "game": "Sven Co-op 5.26",
            "map": "osprey",
            "max_players": 8,
            "player_count": 1,
            "players": [{
                "name": "PlayerOne",
                "steamid": "STEAM_0:1:12345",
                "frags": 42,
                "minutes": 18,
                "prestige": 1,
                "level": 55,
            }],
            "updated_at": int(time.time()),
            "snapshot_stale": False,
        })

        with patch.object(web, "STATUS_MONITOR_ENABLED", True), \
             patch.object(web, "call_bot_api", return_value=fake_status):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web.StatusWebHandler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as r:
                html = r.read().decode("utf-8")
                self.assertEqual(r.status, 200)
                self.assertNotIn("super-secret-token-xyz", html)
                self.assertIn("投票 RTD", html)
                self.assertIn("转生排行榜", html)
                self.assertIn("execCommand(\"copy\")", html)
                self.assertIn("resolveGameAddress", html)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview", timeout=2) as r:
                raw = r.read().decode("utf-8")
                self.assertNotIn("super-secret-token-xyz", raw)
                ov = json.loads(raw)
                self.assertEqual(ov["game"]["players"][0]["name"], "PlayerOne")
                self.assertEqual(ov["game"]["players"][0]["rtd_cooldown_left"], 0)

            # Non-JSON POST -> 415
            bad_req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/rtd",
                data=b"steamid=STEAM_0:1:12345",
                method="POST",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(bad_req, timeout=2)
            self.assertEqual(ctx.exception.code, 415)
            ctx.exception.close()

            # Invalid steamid -> 400
            bad_sid = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/rtd",
                data=json.dumps({"steamid": "bad;id"}).encode("utf-8"),
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx2:
                urllib.request.urlopen(bad_sid, timeout=2)
            self.assertEqual(ctx2.exception.code, 400)
            ctx2.exception.close()

    def test_watchdog_registers_status_web(self):
        watchdog_src = Path("server/server_watchdog.py").read_text(encoding="utf-8")
        self.assertIn("status_web_server.py", watchdog_src)
        self.assertIn("statusweb", watchdog_src)
        self.assertIn("+map deltareturn", watchdog_src)
        self.assertNotIn("-nomaster", watchdog_src)

        import geoip_watcher
        self.assertTrue(geoip_watcher.MASK_IP)
        self.assertEqual(geoip_watcher.format_ip("175.160.12.34"), "175.160.*.*")

    def test_steam_avatar_conversion_and_cache(self):
        self.assertEqual(web.steamid_to_steam64("STEAM_0:1:12345"), 76561197960290419)
        self.assertIsNone(web.steamid_to_steam64("../etc/passwd"))

        h = "84ea12a6e51ee01aaa0ecefda40d5df97b0fea19"
        urls = web.extract_steam_avatar_urls(
            f'<img src="https://steamcdn-a.akamaihd.net/steamcommunity/public/images/avatars/84/{h}.jpg">'
        )
        self.assertEqual(urls[0], f"https://avatars.steamstatic.com/{h}_medium.jpg")
        self.assertFalse(web.is_allowed_avatar_url("https://evil.example.com/a.jpg"))
        self.assertEqual(web.extract_steam_avatar_urls("https://evil.example.com/a.jpg"), [])

        fake_jpg = b"\xff\xd8\xff\xe0" + b"\x00" * 32
        cache_dir = self.root / "avatars"
        with patch.object(web, "AVATAR_CACHE_DIR", str(cache_dir)), \
             patch.object(web, "_fetch_remote_avatar_bytes", return_value=(fake_jpg, "image/jpeg")) as mocked:
            with web._avatar_lock:
                web._avatar_fail_until.clear()
                web._avatar_inflight.clear()
            c1, d1, t1 = web.get_cached_steam_avatar("STEAM_0:1:00000000")
            c2, d2, t2 = web.get_cached_steam_avatar("STEAM_0:1:00000000")
            self.assertEqual((c1, d1, t1), (200, fake_jpg, "image/jpeg"))
            self.assertEqual((c2, d2, t2), (200, fake_jpg, "image/jpeg"))
            self.assertEqual(mocked.call_count, 1)

            c_bad, _, _ = web.get_cached_steam_avatar("bad-id")
            self.assertEqual(c_bad, 400)

    def test_admins_txt_role_parsing(self):
        sample = (
            "// comment line\n"
            "*STEAM_0:1:11111111 #owner\n"
            "STEAM_0:1:22222222 // admin\n"
            "STEAM_0:1:11111111\n"  # owner must take precedence
            "INVALID_ID\n"
        )
        roles = web.parse_admins_txt(sample)
        self.assertEqual(roles["STEAM_0:1:11111111"], "owner")
        self.assertEqual(roles["STEAM_0:1:22222222"], "admin")
        self.assertNotIn("INVALID_ID", roles)

        admins_file = self.root / "admins.txt"
        admins_file.write_text("*STEAM_0:1:12345 #Owner\n", encoding="utf-8")
        fake_status = (200, {
            "online": True, "hostname": "T", "address": "127.0.0.1:27015",
            "game": "Sven", "map": "osprey", "max_players": 8, "player_count": 1,
            "players": [{"name": "Boss", "steamid": "STEAM_0:1:12345", "frags": 1, "minutes": 2, "prestige": 0, "level": 1}],
            "updated_at": int(time.time()), "snapshot_stale": False,
        })
        with patch.object(web, "ADMINS_FILE", str(admins_file)), \
             patch.object(web, "call_bot_api", return_value=fake_status):
            with web._admins_lock:
                web._admins_cache["mtime"] = -1.0
                web._admins_cache["roles"] = {}
            ov = web.build_overview()
            self.assertEqual(ov["game"]["players"][0]["role"], "owner")

    def test_web_chat_queue_and_game_log_sync(self):
        store_dir = self.root / "store"
        store_dir.mkdir(parents=True, exist_ok=True)
        in_file = store_dir / "web_chat_in.txt"
        log_file = store_dir / "web_chat_log.txt"
        hist_file = self.root / "web_chat_history.json"
        admins_file = self.root / "admins.txt"
        admins_file.write_text("*STEAM_0:1:12345 #owner\n", encoding="utf-8")

        with patch.object(web, "STORE_DIR", str(store_dir)), \
             patch.object(web, "WEB_CHAT_IN_FILE", str(in_file)), \
             patch.object(web, "WEB_CHAT_LOG_FILE", str(log_file)), \
             patch.object(web, "WEB_CHAT_HISTORY_FILE", str(hist_file)), \
             patch.object(web, "ADMINS_FILE", str(admins_file)):
            with web._chat_lock:
                web._chat_history.clear()
                web._chat_seen_keys.clear()
                web._chat_seen_order.clear()
                web._chat_last_send_by_ip.clear()
                web._chat_history_loaded = False
            with web._admins_lock:
                web._admins_cache["mtime"] = -1.0
                web._admins_cache["roles"] = {}

            # Empty message rejected
            code, body = web.send_web_chat_message("Alice", "   ", client_ip="10.0.0.1", now_fn=lambda: 100.0)
            self.assertEqual(code, 400)

            # Valid Chinese message queued cleanly
            code, body = web.send_web_chat_message("浅蓝", "大家好|换行\n测试", client_ip="10.0.0.1", now_fn=lambda: 100.0)
            self.assertEqual(code, 200)
            self.assertTrue(body["ok"])
            queued = in_file.read_text(encoding="utf-8").strip()
            self.assertTrue(queued.startswith("CHAT|"))
            self.assertIn("|浅蓝|大家好/换行 测试", queued)

            # Rate limit blocks immediate resend from same IP
            code2, _ = web.send_web_chat_message("浅蓝", "刷屏", client_ip="10.0.0.1", now_fn=lambda: 100.5)
            self.assertEqual(code2, 429)

            # Sync game chat log (pure UTF-8 Chinese, team flag, owner role, dedup)
            log_file.write_text(
                "MSG|555111|1|0|STEAM_0:1:12345|Boss|纯中文你好\n"
                "MSG|555111|2|1|STEAM_0:1:99999|Mate|队内消息\n",
                encoding="utf-8",
            )
            msgs1 = web.get_chat_messages(now_fn=lambda: 105.0)
            msgs2 = web.get_chat_messages(now_fn=lambda: 106.0)
            self.assertEqual(len(msgs1), 3)
            self.assertEqual(len(msgs2), 3)  # no duplicates
            self.assertEqual(msgs1[0]["source"], "web")
            self.assertEqual(msgs1[1]["message"], "纯中文你好")
            self.assertEqual(msgs1[1]["role"], "owner")
            self.assertTrue(msgs1[2]["team"])

            # Verify BotStatsBridge.as uses GetCommand() and avoids $s_* or HUD 1-4
            as_src = Path("plugins/BotStatsBridge.as").read_text(encoding="utf-8")
            self.assertIn("pParams.GetCommand()", as_src)
            self.assertIn("[来源于网站]", as_src)
            self.assertNotIn("pParams.GetArguments()", as_src)

    def test_player_profile_proxy_and_validation(self):
        admins_file = self.root / "admins.txt"
        admins_file.write_text("*STEAM_0:1:12345 #owner\n", encoding="utf-8")
        fake_player = (200, {
            "found": True,
            "name": "PlayerOne",
            "steamid": "STEAM_0:1:12345",
            "first_seen": "2026-12-01",
            "last_seen": "2026-12-27",
            "play_minutes": 120,
            "xp": {"prestige": 2, "level": 45, "current": 100, "need": 500, "pool": 0, "coins": 1, "max_hp": 125, "max_ap": 125, "unlocked_skills": ["玩家不屈"]},
            "money": 250000,
            "combat": {"kills": 100, "deaths": 3, "headshots": 40, "damage_dealt": 9000, "damage_taken": 500, "revives": 2, "top_killed_mobs": []},
            "weapon_mastery": [{"name": "手枪", "level": 100}],
            "records": {"best_chain": 30, "best_multi": 5, "best_hit": 1200, "best_dps": 3400, "fastest_mythic_ms": 9500},
        })
        with patch.object(web, "STATUS_MONITOR_ENABLED", True), \
             patch.object(web, "ADMINS_FILE", str(admins_file)), \
             patch.object(web, "call_bot_api", return_value=fake_player):
            with web._admins_lock:
                web._admins_cache["mtime"] = -1.0
                web._admins_cache["roles"] = {}
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web.StatusWebHandler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)

            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"http://127.0.0.1:{port}/api/player?q=", timeout=2)
            self.assertEqual(ctx.exception.code, 400)
            ctx.exception.close()

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/player?q=STEAM_0:1:12345", timeout=2) as r:
                raw = r.read().decode("utf-8")
                self.assertNotIn("super-secret-token-xyz", raw)
                d = json.loads(raw)
                self.assertTrue(d["found"])
                self.assertEqual(d["role"], "owner")
                self.assertEqual(d["steam_profile_url"], "https://steamcommunity.com/profiles/76561197960290419")
                self.assertEqual(d["records"]["best_chain"], 30)

    def test_xp_top_proxy_enriches_roles(self):
        admins_file = self.root / "admins.txt"
        admins_file.write_text("*STEAM_0:1:12345 #owner\n", encoding="utf-8")
        fake_top = (200, {
            "server_name": "Test",
            "total_players": 2,
            "top": [
                {"rank": 1, "name": "Boss", "steamid": "STEAM_0:1:12345", "prestige": 10, "level": 50, "total_xp": 999999, "total_kills": 5000},
                {"rank": 2, "name": "Buddy", "steamid": "STEAM_0:1:54321", "prestige": 1, "level": 20, "total_xp": 12345, "total_kills": 100},
            ],
        })
        with patch.object(web, "STATUS_MONITOR_ENABLED", True), \
             patch.object(web, "ADMINS_FILE", str(admins_file)), \
             patch.object(web, "call_bot_api", return_value=fake_top):
            with web._admins_lock:
                web._admins_cache["mtime"] = -1.0
                web._admins_cache["roles"] = {}
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web.StatusWebHandler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/xp_top?limit=999", timeout=2) as r:
                raw = r.read().decode("utf-8")
                self.assertNotIn("super-secret-token-xyz", raw)
                d = json.loads(raw)
                self.assertEqual(d["top"][0]["role"], "owner")
                self.assertEqual(d["top"][1]["role"], "")

    def test_mapvote_and_map_history_parsing(self):
        cfg = (
            "// comment\n"
            "addvotemap hl_c01_a1\n"
            "addvotemap of1a1\n"
            "addvotemap ba_tram1\n"
            "addvotemap afraidofmonsters_lobby\n"
            "addvotemap aom_intro\n"
            "addvotemap aomdc_1intro\n"
            "addvotemap dy_accident1\n"
            "addvotemap echoes-0\n"
            "addvotemap fi_lobby\n"
            "addvotemap poke646_lobby\n"
            "addvotemap po_c0m1\n"
            "addvotemap pv_intro\n"
            "addvotemap ragemap2018a\n"
            "addvotemap ragemap2023a\n"
            "addvotemap otokotati_no_kouzan\n"
            "addvotemap pizza_ya_san1\n"
            "addvotemap uboa_rampage\n"
            "addvotemap the_daikon_warfare1\n"
            "addvotemap osprey\n"
            "addvotemap osprey\n"  # duplicate ignored
        )
        maps = web.parse_mapvote_cfg(cfg)
        self.assertEqual(len(maps), 19)
        self.assertEqual({m["name"]: m["cat"] for m in maps}, {
            "hl_c01_a1": "hl", "of1a1": "op", "ba_tram1": "ba",
            "afraidofmonsters_lobby": "aomdc", "aom_intro": "aomdc", "aomdc_1intro": "aomdc",
            "dy_accident1": "decay", "echoes-0": "echoes", "fi_lobby": "fi",
            "poke646_lobby": "poke646", "po_c0m1": "poke646", "pv_intro": "poke646",
            "ragemap2018a": "ragemap", "ragemap2023a": "ragemap",
            "otokotati_no_kouzan": "takedeppo", "pizza_ya_san1": "takedeppo",
            "uboa_rampage": "takedeppo", "the_daikon_warfare1": "takedeppo",
            "osprey": "other",
        })

        log_dir = self.root / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "2026-12-27.log").write_text(
            'L 27/12/2026 - 10:00:00: Started map "osprey" (CRC "1")\n'
            'L 27/12/2026 - 11:00:00: Started map "ba_security1" (CRC "2")\n'
            'L 27/12/2026 - 12:00:00: Started map "osprey" (CRC "1")\n',
            encoding="utf-8",
        )
        map_file = self.root / "mapvote.cfg"
        map_file.write_text(cfg, encoding="utf-8")
        with patch.object(web, "MAPVOTE_FILE", str(map_file)), \
             patch.object(web, "LOGS_DIR", str(log_dir)):
            payload = web.get_maps_payload(force=True)
            self.assertEqual(payload["total"], 19)
            self.assertEqual(payload["categories"]["aomdc"], 3)
            self.assertEqual(payload["categories"]["decay"], 1)
            self.assertEqual(payload["categories"]["echoes"], 1)
            self.assertEqual(payload["categories"]["fi"], 1)
            self.assertEqual(payload["categories"]["poke646"], 3)
            self.assertEqual(payload["categories"]["ragemap"], 2)
            self.assertEqual(payload["categories"]["takedeppo"], 4)
            self.assertEqual(payload["popular"][0], {"map": "osprey", "count": 2})
            self.assertEqual(payload["recent"][0]["map"], "osprey")
            self.assertEqual(payload["recent"][0]["time"], "2026-12-27 12:00:00")

    def test_activity_and_watchdog_parsing(self):
        log_dir = self.root / "logs2"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "2026-12-27.log").write_text(
            'L 27/12/2026 - 10:00:00: "Boss<1><STEAM_0:1:12345><player>" has entered the game\n'
            'L 27/12/2026 - 10:05:00: "Boss<1><STEAM_0:1:12345><player>" disconnected\n',
            encoding="utf-8",
        )
        wd_file = self.root / "watchdog.log"
        wd_file.write_text("[2026-12-27 10:00:01] 已自动启动 Sven Co-op 服务端\n", encoding="utf-8")
        admins_file = self.root / "admins.txt"
        admins_file.write_text("*STEAM_0:1:12345 #owner\n", encoding="utf-8")
        with patch.object(web, "LOGS_DIR", str(log_dir)), \
             patch.object(web, "WATCHDOG_LOG_FILE", str(wd_file)), \
             patch.object(web, "ADMINS_FILE", str(admins_file)):
            with web._admins_lock:
                web._admins_cache["mtime"] = -1.0
                web._admins_cache["roles"] = {}
            payload = web.get_activity_payload(force=True)
            self.assertEqual(len(payload["events"]), 2)
            self.assertEqual(payload["events"][0]["type"], "leave")
            self.assertEqual(payload["events"][0]["role"], "owner")
            self.assertEqual(payload["events"][1]["type"], "join")
            self.assertEqual(payload["watchdog"][0]["time"], "2026-12-27 10:00:01")

    def test_rtd_daily_stats_tracking(self):
        stats_file = self.root / "web_rtd_stats.json"
        with patch.object(web, "RTD_STATS_FILE", str(stats_file)):
            with web._rtd_lock:
                web._rtd_stats_cache.update({"date": "", "players": {}, "total_rolls": 0, "loaded": False})
                web.record_rtd_stat_locked("STEAM_0:1:1", "LuckyOne", 19, 1798336800.0)
                web.record_rtd_stat_locked("STEAM_0:1:2", "DoomOne", 20, 1798336800.0)
                for idx in range(3, 7):
                    web.record_rtd_stat_locked(f"STEAM_0:1:{idx}", f"Luck{idx}", 1, 1798336800.0)
                    web.record_rtd_stat_locked(f"STEAM_0:1:{idx}", f"Luck{idx}", 12, 1798336800.0)
            snap = web.get_rtd_stats_snapshot(1798336800.0)
            self.assertEqual(snap["total_rolls"], 10)
            self.assertEqual(len(snap["lucky_top"]), 3)
            self.assertEqual(len(snap["unlucky_top"]), 3)
            self.assertEqual(snap["lucky_top"][0]["name"], "LuckyOne")
            self.assertEqual(snap["lucky_top"][0]["rare_good"], 1)
            self.assertEqual(snap["unlucky_top"][0]["name"], "DoomOne")
            self.assertEqual(snap["unlucky_top"][0]["rare_bad"], 1)

    def test_world_events_parser(self):
        ev_file = self.root / "bot_events.txt"
        ev_file.write_text(
            "EVENT|3|95|三倍金币狂潮\n"
            "BOSS|5|12000|40000|In4|18500|[世界BOSS] 巨兽\n",
            encoding="utf-8",
        )
        with patch.object(web, "BOT_EVENTS_FILE", str(ev_file)):
            we = web.get_world_events()
            self.assertEqual(we["event"]["name"], "三倍金币狂潮")
            self.assertEqual(we["event"]["left_sec"], 95)
            self.assertEqual(len(we["bosses"]), 1)
            self.assertEqual(we["bosses"][0]["tier"], 5)
            self.assertEqual(we["bosses"][0]["pct"], 30.0)
            self.assertEqual(we["bosses"][0]["mvp_name"], "In4")

    def test_web_supply_global_cooldown(self):
        store_dir = self.root / "sup_store"
        store_dir.mkdir(parents=True, exist_ok=True)
        req_file = store_dir / "web_supply_req.txt"
        cd_file = self.root / "web_supply_cooldown.json"
        with patch.object(web, "STORE_DIR", str(store_dir)), \
             patch.object(web, "WEB_SUPPLY_REQ_FILE", str(req_file)), \
             patch.object(web, "WEB_SUPPLY_CD_FILE", str(cd_file)):
            with web._supply_lock:
                web._supply_until = 0.0
                web._supply_loaded = True
            c1, b1 = web.trigger_web_supply_drop("浅蓝", now_fn=lambda: 5000.0, is_online=True)
            self.assertEqual(c1, 200)
            self.assertTrue(b1["ok"])
            self.assertIn("SUPPLY|", req_file.read_text(encoding="utf-8"))
            c2, b2 = web.trigger_web_supply_drop("另一个人", now_fn=lambda: 5120.0, is_online=True)
            self.assertEqual(c2, 429)
            self.assertEqual(b2["status"], "cooldown")

    def test_web_map_nomination_validation(self):
        store_dir = self.root / "nom_store"
        store_dir.mkdir(parents=True, exist_ok=True)
        req_file = store_dir / "web_nom_req.txt"
        map_file = self.root / "mapvote.cfg"
        map_file.write_text("addvotemap osprey\n", encoding="utf-8")
        with patch.object(web, "STORE_DIR", str(store_dir)), \
             patch.object(web, "WEB_NOM_REQ_FILE", str(req_file)), \
             patch.object(web, "MAPVOTE_FILE", str(map_file)), \
             patch.object(web, "LOGS_DIR", str(self.root / "no_logs")):
            web.get_maps_payload(force=True)
            with web._nom_lock:
                web._nom_last_by_ip.clear()
            c_bad, _ = web.queue_web_nomination("bad;map", "A", "10.0.0.1", now_fn=lambda: 100.0)
            self.assertEqual(c_bad, 400)
            c_miss, _ = web.queue_web_nomination("not_in_pool", "A", "10.0.0.1", now_fn=lambda: 100.0)
            self.assertEqual(c_miss, 404)
            c_ok, b_ok = web.queue_web_nomination("osprey", "浅蓝", "10.0.0.1", now_fn=lambda: 100.0)
            self.assertEqual(c_ok, 200)
            self.assertTrue(b_ok["ok"])
            self.assertIn("|osprey|浅蓝", req_file.read_text(encoding="utf-8"))

    def test_admin_auth_fail_closed_and_admins_edit(self):
        tok_file = self.root / "web_admin_token.txt"
        admins_file = self.root / "admins_edit.txt"
        admins_file.write_text("*STEAM_0:1:11111 #owner\n", encoding="utf-8")
        with patch.object(web, "ADMIN_TOKEN_FILE", str(tok_file)), \
             patch.object(web, "ADMINS_FILE", str(admins_file)):
            with web._admin_auth_lock:
                web._admin_fails_by_ip.clear()
            # Missing token file -> fail closed (403)
            c, _ = web.verify_admin_request("Bearer anything", "10.0.0.2")
            self.assertEqual(c, 403)

            tok_file.write_text("admin-secret-999\n", encoding="utf-8")
            c_bad, _ = web.verify_admin_request("Bearer wrong", "10.0.0.2")
            self.assertEqual(c_bad, 401)
            c_ok, _ = web.verify_admin_request("Bearer admin-secret-999", "10.0.0.2")
            self.assertEqual(c_ok, 200)

            with web._admins_lock:
                web._admins_cache["mtime"] = -1.0
            c_add, b_add = web.modify_admins_file("add", "STEAM_0:1:22222", "admin", "friend")
            self.assertEqual(c_add, 200)
            self.assertEqual(b_add["roles"]["STEAM_0:1:22222"], "admin")
            c_rm, b_rm = web.modify_admins_file("remove", "STEAM_0:1:22222")
            self.assertEqual(c_rm, 200)
            self.assertNotIn("STEAM_0:1:22222", b_rm["roles"])

    def test_daily_boards_delta_tracking(self):
        store_dir = self.root / "daily_store"
        store_dir.mkdir(parents=True, exist_ok=True)
        daily_file = self.root / "web_daily_boards.json"
        (store_dir / "pxp5_0_1_11111_a.txt").write_text("PXP5|1|2|10|0|100|0|0|0|0|0|0|0|0|END\n", encoding="utf-8")
        (store_dir / "bst1_0_1_11111.txt").write_text("BST1|STEAM_0:1:11111|1000|100|2|10|500|100|0|Alpha\n", encoding="utf-8")
        with patch.object(web, "STORE_DIR", str(store_dir)), \
             patch.object(web, "DAILY_BOARDS_FILE", str(daily_file)):
            with web._daily_lock:
                web._daily_state.update({"date": "", "since": "", "baseline": {}, "latest": {}, "last_sample_ts": 0.0, "loaded": False})
            p0 = web.get_daily_boards_payload(now_fn=lambda: 1798336800.0, force=True)
            self.assertEqual(p0["kills_top"], [])  # baseline initialized

            # Player gains kills, playtime, levels, deaths, headshots; wfx1 tracks all-time best_chain
            (store_dir / "pxp5_0_1_11111_b.txt").write_text("PXP5|2|2|15|0|140|0|0|0|0|0|0|0|0|END\n", encoding="utf-8")
            (store_dir / "bst1_0_1_11111.txt").write_text("BST1|STEAM_0:1:11111|2800|140|5|20|900|200|0|Alpha\n", encoding="utf-8")
            wfx_fields = ["F1", "2", "1", "0", "0", "77", "8", "1500", "4000", "12345"] + ["0"] * 28 + ["END"]
            (store_dir / "wfx1_0_1_11111_a.txt").write_text("|".join(wfx_fields) + "\n", encoding="utf-8")
            for idx, chain in ((22222, 60), (33333, 50), (44444, 40), (55555, 30)):
                extra = ["F1", "1", "1", "0", "0", str(chain), "1", "100", "100", "12345"] + ["0"] * 28 + ["END"]
                (store_dir / f"wfx1_0_1_{idx}_a.txt").write_text("|".join(extra) + "\n", encoding="utf-8")
                (store_dir / f"bst1_0_1_{idx}.txt").write_text(f"BST1|STEAM_0:1:{idx}|100|10|1|1|10|10|0|P{idx}\n", encoding="utf-8")
            p1 = web.get_daily_boards_payload(now_fn=lambda: 1798336900.0, force=True)
            self.assertEqual(p1["kills_top"][0]["value"], 40)
            self.assertEqual(p1["play_top"][0]["value"], 1800)
            self.assertEqual(p1["levels_top"][0]["value"], 5)
            self.assertEqual(p1["deaths_top"][0]["value"], 3)
            self.assertEqual(p1["headshots_top"][0]["value"], 10)
            self.assertEqual(len(p1["chain_top"]), 3)
            self.assertEqual([r["value"] for r in p1["chain_top"]], [77, 60, 50])

    def test_wiki_and_announcements_endpoints(self):
        ann_file = self.root / "web_announcements.json"
        ann_file.write_text(
            json.dumps({"changelog": [{"date": "2026-12-28", "tag": "map", "tag_label": "地图", "title": "测试更新", "items": ["新增 2 张社区地图"]}]}, ensure_ascii=False),
            encoding="utf-8",
        )
        with patch.object(web, "STATUS_MONITOR_ENABLED", True), \
             patch.object(web, "ANNOUNCEMENTS_FILE", str(ann_file)):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web.StatusWebHandler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as r:
                html = r.read().decode("utf-8")
                self.assertIn("百科图鉴", html)
                self.assertIn("服务器公告", html)
                self.assertIn("相关链接", html)
                for repo in (
                    "In4Th3KiRu/In4-SvenCoop-Addons",
                    "In4Th3KiRu/in4-menu-ui",
                    "melon5595/ProjectSvenDivision",
                    "hzqst/MetaHookSv",
                    "ocornut/imgui",
                    "mikke89/RmlUi",
                    "freetype/freetype",
                    "itfoundry/rajdhani",
                    "FoxPlays24/FoxPlays-SC-Plugins",
                    "wootguy/RockTheVote",
                ):
                    self.assertIn(repo, html)
                self.assertNotIn("in4-svencoop-server", html)
                self.assertIn("/favicon.svg", html)
                self.assertIn("hlBrand", html)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/favicon.svg", timeout=2) as r:
                self.assertIn("image/svg+xml", r.headers.get("Content-Type", ""))
                svg = r.read().decode("utf-8")
                self.assertIn("<svg", svg)
                self.assertIn("hlOrb", svg)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/wiki", timeout=2) as r:
                w = json.loads(r.read().decode("utf-8"))
                self.assertEqual(len(w["weapons"]), 28)
                self.assertEqual(sum(len(x["ults"]) for x in w["weapons"]), 84)
                self.assertEqual(len(w["skills"]), 11)
                self.assertEqual(len(w["rtd_effects"]), 20)
                cmds = " ".join(c["cmd"] for c in w["commands"])
                self.assertIn("!cs", cmds)
                self.assertNotIn("!ult admin", cmds)
                self.assertNotIn("!farm difficulty", cmds)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/announcements", timeout=2) as r:
                a = json.loads(r.read().decode("utf-8"))
                self.assertIn("title", a["pinned"])
                self.assertEqual(a["changelog"][0]["date"], "2026-12-28")
                self.assertTrue(len(a["changelog"]) >= 5)

        self.assertEqual(web.DEFAULT_ANNOUNCEMENTS["changelog"][0]["date"], "2027-01-02")
        self.assertEqual(web.PUBLIC_MASKED_HOST, "127.0.0.1")
        self.assertEqual(web.PUBLIC_MASKED_PORT, 8082)
        self.assertNotIn("0.0.0.0", web.BIND_HOSTS)

    def test_public_readonly_listener_blocks_writes_and_admin(self):
        self.assertEqual(web.PUBLIC_READONLY_HOST, "127.0.0.1")
        self.assertEqual(web.PUBLIC_READONLY_PORT, 8083)

        wd_file = self.root / "wd_ro.log"
        wd_file.write_text("[2026-12-27 10:00:01] internal restart\n", encoding="utf-8")
        log_dir = self.root / "logs_ro"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "2026-12-27.log").write_text(
            'L 27/12/2026 - 10:00:00: "Boss<1><STEAM_0:1:12345><player>" has entered the game\n',
            encoding="utf-8",
        )
        fake_status = (200, {
            "online": True, "hostname": "In4 Server", "address": "127.0.0.1:27015",
            "game": "Sven Co-op 5.26", "map": "osprey", "max_players": 8, "player_count": 0,
            "players": [], "updated_at": int(time.time()), "snapshot_stale": False,
        })
        with patch.object(web, "WATCHDOG_LOG_FILE", str(wd_file)), \
             patch.object(web, "LOGS_DIR", str(log_dir)), \
             patch.object(web, "call_bot_api", return_value=fake_status):
            with web._activity_lock:
                web._activity_cache["data"] = None
                web._activity_cache["ts"] = 0.0
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web.PublicReadonlyStatusWebHandler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as r:
                self.assertEqual(r.headers.get("X-Frame-Options"), "DENY")
                self.assertEqual(r.headers.get("Referrer-Policy"), "no-referrer")
                self.assertEqual(r.headers.get("X-Content-Type-Options"), "nosniff")
                html = r.read().decode("utf-8")
                self.assertIn("window.__SC_PUBLIC_READONLY__=true;", html)
                self.assertIn("本站为个人主机与开源项目状态只读展示页", html)
                self.assertIn("In4 个人主机与项目状态看板", html)
                self.assertNotIn("chatForm", html.split("<script>", 1)[0])
                self.assertNotIn("supplyBtn", html.split("<script>", 1)[0])
                self.assertNotIn("alertBtn", html.split("<script>", 1)[0])
                self.assertNotIn("recentBox", html.split("<script>", 1)[0])
                self.assertNotIn("copyAddrBtn", html.split("<script>", 1)[0])
                self.assertNotIn("127.0.0.1", html.split("<script>", 1)[0])
                self.assertNotIn("仅加入内网用户可用", html)
                self.assertIn("状态数据每 10 秒自动只读同步", html)
                self.assertNotIn("在线玩家手册", html.split("<script>", 1)[0])
                self.assertNotIn("view-wiki", html.split("<script>", 1)[0])
                self.assertNotIn("view-logs", html.split("<script>", 1)[0])
                self.assertNotIn("动态日志", html.split("<script>", 1)[0])
                self.assertNotIn("服务器公告", html.split("<script>", 1)[0])
                self.assertNotIn("游戏进程", html.split("<script>", 1)[0])
                self.assertIn("后端服务", html.split("<script>", 1)[0])
                self.assertIn("更新日志", html.split("<script>", 1)[0])
                self.assertNotIn("Tailscale", html.split("<script>", 1)[0])
                self.assertNotIn("WireGuard", html.split("<script>", 1)[0])
                self.assertNotIn("adminModal", html)
                self.assertNotIn("adminTokenInput", html)
                self.assertNotIn("/api/admin/", html)
                self.assertNotIn("STEAM_0:1:123456", html)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/robots.txt", timeout=2) as r:
                txt = r.read().decode("utf-8")
                self.assertIn("Disallow: /", txt)

            with web._public_cache_lock:
                web._public_cache.clear()
            with web._chat_lock:
                web._chat_history.append({"key": "priv1", "sender": "SecretUser", "text": "private-chat-msg", "source": "game", "time": "12:00:00"})
            with web._rtd_lock:
                web._recent_rtd.appendleft({
                    "ts": int(time.time()),
                    "time_text": "12:00:01",
                    "steamid": "STEAM_0:1:54321",
                    "player_name": "Finn Macauley",
                    "voter": "In4Th3KiRu",
                    "effect_id": 18,
                    "effect_name": "随机换位恶作剧",
                    "detail": "与 PonySparrow 互换位置",
                })
            fake_events = {
                "event": None,
                "bosses": [{"tier": 2, "hp": 100, "max_hp": 500, "pct": 20.0, "mvp_name": "Finn Macauley", "mvp_dmg": 400, "name": "史诗·测试怪"}],
            }
            try:
                with patch.object(web, "get_world_events", return_value=fake_events), \
                     urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview", timeout=2) as r:
                    self.assertEqual(r.headers.get("Cache-Control"), "public, max-age=3")
                    self.assertEqual(r.headers.get("X-Frame-Options"), "DENY")
                    raw_ov = r.read().decode("utf-8")
                    self.assertNotIn("private-chat-msg", raw_ov)
                    self.assertNotIn("SecretUser", raw_ov)
                    self.assertNotIn("STEAM_0:1:54321", raw_ov)
                    self.assertNotIn("Finn Macauley", raw_ov)
                    self.assertNotIn("In4Th3KiRu", raw_ov)
                    self.assertNotIn("PonySparrow", raw_ov)
                    ov = json.loads(raw_ov)
                    self.assertTrue(ov["public_readonly"])
                    self.assertEqual(ov["chat_messages"], [])
                    self.assertEqual(ov["game"]["address"], "")
                    self.assertNotIn("127.0.0.1", raw_ov)
                    self.assertEqual(ov["recent_rtd"][0]["player_name"], "Fin**********")
                    self.assertEqual(ov["recent_rtd"][0]["voter"], "In4*******")
                    self.assertEqual(ov["recent_rtd"][0]["steamid"], "")
                    self.assertEqual(ov["recent_rtd"][0]["detail"], "与 Pon******** 互换位置")
                    self.assertEqual(ov["world_events"]["bosses"][0]["mvp_name"], "Fin**********")
            finally:
                with web._chat_lock:
                    web._chat_history.clear()
                with web._rtd_lock:
                    web._recent_rtd.clear()

            with patch.object(web, "call_bot_api", return_value=(200, {"top": [{"rank": 1, "name": "In4Th3KiRu", "steamid": "STEAM_0:1:12345", "prestige": 50, "level": 299, "total_xp": 999, "total_kills": 100}]})):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/xp_top?limit=10", timeout=2) as r:
                    raw_top = r.read().decode("utf-8")
                    self.assertNotIn("In4Th3KiRu", raw_top)
                    self.assertNotIn("STEAM_0:1:12345", raw_top)
                    top = json.loads(raw_top)
                    self.assertEqual(top["top"][0]["name"], "In4*******")
                    self.assertEqual(top["top"][0]["steamid"], "")
                    self.assertEqual(top["top"][0].get("role", ""), "")

            self.assertEqual(web.mask_player_name(""), "匿名玩家")
            self.assertEqual(web.mask_player_name("STEAM_0:1:12345"), "匿名玩家")
            self.assertEqual(web.mask_player_name("A"), "*")
            self.assertEqual(web.mask_player_name("ab"), "a*")
            self.assertEqual(web.mask_player_name("ahusky"), "a*****")
            self.assertEqual(web.mask_player_name("abcdefg"), "abc****")
            self.assertEqual(web.mask_player_name("In4Th3KiRu"), "In4*******")

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/announcements", timeout=2) as r:
                raw_ann = r.read().decode("utf-8")
                for forbidden in ("Tailscale", "WireGuard", "联机", "投票 RTD", "全服暖心补给", "聊天传话", "中文聊天"):
                    self.assertNotIn(forbidden, raw_ann)
                ann = json.loads(raw_ann)
                self.assertEqual(ann["pinned"]["title"], "关于本站")

            for blocked_get in ("/api/admin/logs", "/api/admin/admins", "/api/wiki", "/api/activity", "/api/player?q=In4", "/api/avatar?steamid=STEAM_0:1:12345"):
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}{blocked_get}", timeout=2)
                self.assertEqual(ctx.exception.code, 403)
                ctx.exception.close()

            for post_path in ("/api/rtd", "/api/chat", "/api/supply", "/api/nominate", "/api/admin/restart"):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{post_path}",
                    data=b"{}",
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req, timeout=2)
                self.assertEqual(ctx.exception.code, 403)
                ctx.exception.close()

    def test_public_masked_domain_privacy_and_lan_only_admin(self):
        self.assertEqual(web.mask_player_name_short(""), "***")
        self.assertEqual(web.mask_player_name_short("STEAM_0:1:12345"), "***")
        self.assertEqual(web.mask_player_name_short("A"), "A***")
        self.assertEqual(web.mask_player_name_short("AB"), "A***")
        self.assertEqual(web.mask_player_name_short("老王"), "老***")
        self.assertEqual(web.mask_player_name_short("张三丰"), "张三***")
        self.assertEqual(web.mask_player_name_short("In4Th3KiRu"), "In***")

        wd_file = self.root / "wd_pm.log"
        wd_file.write_text("[2026-12-29 10:00:01] internal restart\n", encoding="utf-8")
        log_dir = self.root / "logs_pm"
        log_dir.mkdir(parents=True, exist_ok=True)
        (log_dir / "2026-12-29.log").write_text(
            'L 29/12/2026 - 10:00:00: "In4Th3KiRu<1><STEAM_0:1:12345><player>" has entered the game\n',
            encoding="utf-8",
        )
        fake_status = (200, {
            "online": True, "hostname": "In4 Server", "address": "127.0.0.1:27015",
            "game": "Sven Co-op 5.26", "map": "osprey", "max_players": 8, "player_count": 2,
            "players": [
                {"name": "In4Th3KiRu", "steamid": "STEAM_0:1:12345", "frags": 50, "minutes": 20, "prestige": 2, "level": 88},
                {"name": "老王", "steamid": "STEAM_0:0:99999", "frags": 10, "minutes": 5, "prestige": 0, "level": 12},
            ],
            "updated_at": int(time.time()), "snapshot_stale": False,
        })
        with patch.object(web, "WATCHDOG_LOG_FILE", str(wd_file)), \
             patch.object(web, "LOGS_DIR", str(log_dir)), \
             patch.object(web, "call_bot_api", return_value=fake_status):
            with web._activity_lock:
                web._activity_cache["data"] = None
                web._activity_cache["ts"] = 0.0
            with web._public_cache_lock:
                web._public_cache.clear()
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web.PublicMaskedStatusWebHandler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as r:
                html = r.read().decode("utf-8")
                body_part = html.split("<script>", 1)[0]
                self.assertIn("window.__SC_PUBLIC_MASKED__=true;", html)
                self.assertNotIn("copyAddrBtn", body_part)
                self.assertNotIn("127.0.0.1", body_part)
                self.assertNotIn('id="pageFoot"', body_part)
                self.assertNotIn("每名玩家强制 RTD 独立冷却 180 秒", body_part)
                self.assertIn("safe-area-inset", body_part)
                self.assertIn("#topWrap .players", body_part)
                self.assertIn("百科图鉴", html)
                self.assertIn("chatRoOverlay", html)

            for admin_path in ("/admin", "/adamin"):
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}{admin_path}", timeout=2)
                self.assertEqual(ctx.exception.code, 403)
                body_html = ctx.exception.read().decode("utf-8")
                self.assertIn("管理员控制台仅限内网用户操作", body_html)
                self.assertNotIn("127.0.0.1", body_html)
                ctx.exception.close()

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview", timeout=2) as r:
                raw_ov = r.read().decode("utf-8")
                self.assertNotIn("In4Th3KiRu", raw_ov)
                self.assertNotIn("老王", raw_ov)
                self.assertNotIn("STEAM_0:1:12345", raw_ov)
                self.assertNotIn("127.0.0.1", raw_ov)
                ov = json.loads(raw_ov)
                self.assertTrue(ov["public_masked"])
                self.assertFalse(ov["public_readonly"])
                self.assertEqual(ov["game"]["address"], "")
                self.assertEqual(ov["chat_messages"], [])
                self.assertEqual(ov["game"]["players"][0]["name"], "In***")
                self.assertEqual(ov["game"]["players"][1]["name"], "老***")
                self.assertEqual(ov["game"]["players"][0]["steamid"], "")

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/activity", timeout=2) as r:
                act = json.loads(r.read().decode("utf-8"))
                self.assertEqual(act["watchdog"], [])
                self.assertEqual(act["events"][0]["name"], "In***")
                self.assertEqual(act["events"][0]["steamid"], "")

            with patch.object(web, "call_bot_api", return_value=(200, {"top": [{"rank": 1, "name": "In4Th3KiRu", "steamid": "STEAM_0:1:12345", "prestige": 50, "level": 299, "total_xp": 999, "total_kills": 100}]})):
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/xp_top?limit=10", timeout=2) as r:
                    top = json.loads(r.read().decode("utf-8"))
                    self.assertEqual(top["top"][0]["name"], "In***")
                    self.assertEqual(top["top"][0]["steamid"], "")

            # Blocked endpoints on public masked domain (admin, avatar, profile, chat, rtd, nominate)
            for blocked_get in ("/api/admin/logs", "/api/admin/session", "/api/admin/steam/login", "/api/avatar?steamid=STEAM_0:1:12345", "/api/player?q=In4"):
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(f"http://127.0.0.1:{port}{blocked_get}", timeout=2)
                self.assertEqual(ctx.exception.code, 403)
                ctx.exception.close()

            for blocked_post in ("/api/chat", "/api/rtd", "/api/nominate", "/api/admin/login", "/api/admin/restart"):
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}{blocked_post}",
                    data=b"{}",
                    method="POST",
                    headers={"Content-Type": "application/json"},
                )
                with self.assertRaises(urllib.error.HTTPError) as ctx:
                    urllib.request.urlopen(req, timeout=2)
                self.assertEqual(ctx.exception.code, 403)
                ctx.exception.close()

    def test_status_monitor_disabled_keeps_admin_only(self):
        self.assertIs(web.STATUS_MONITOR_ENABLED, False)
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.StatusWebHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(NoRedirect)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(f"http://127.0.0.1:{port}/", timeout=2)
        self.assertEqual(ctx.exception.code, 302)
        self.assertEqual(ctx.exception.headers.get("Location"), "/admin")
        ctx.exception.close()

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/admin", timeout=2) as r:
            self.assertEqual(r.status, 200)

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as r:
            h = json.loads(r.read().decode("utf-8"))
            self.assertTrue(h["ok"])
            self.assertIs(h["monitor_enabled"], False)

        for blocked_get in (
            "/api/overview", "/api/maps", "/api/avatar?steamid=STEAM_0:1:12345",
            "/api/wiki", "/api/announcements", "/api/activity",
            "/api/daily_boards", "/api/xp_top", "/api/player?q=test",
        ):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"http://127.0.0.1:{port}{blocked_get}", timeout=2)
            self.assertEqual(ctx.exception.code, 403)
            ctx.exception.close()

        for blocked_post in ("/api/rtd", "/api/chat", "/api/supply", "/api/nominate"):
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}{blocked_post}",
                data=b"{}",
                method="POST",
                headers={"Content-Type": "application/json"},
            )
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(req, timeout=2)
            self.assertEqual(ctx.exception.code, 403)
            ctx.exception.close()

        fake_status = (200, {
            "online": True, "hostname": "黑山怪潮秘境", "address": "127.0.0.1:27015",
            "game": "Sven Co-op 5.26", "map": "deltareturn", "max_players": 8, "player_count": 0,
            "players": [], "updated_at": int(time.time()), "snapshot_stale": False,
        })
        with patch.object(web.admin_console, "verify_admin_session", return_value=(200, {"steamid": "STEAM_0:1:12345", "role": "owner"})), \
             patch.object(web.admin_console, "get_auth_status", return_value={"authenticated": True, "stage": "authenticated", "steamid": "STEAM_0:1:12345"}), \
             patch.object(web, "call_bot_api", return_value=fake_status):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview", timeout=2) as r:
                self.assertEqual(r.status, 200)
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/maps", timeout=2) as r:
                self.assertEqual(r.status, 200)
