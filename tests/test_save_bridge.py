"""Offline tests using synthetic saves only."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from server import bot_api_server as api


class SaveBridge(unittest.TestCase):
    key = "0_1_123"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        store = patch.object(api, "STORE_DIR", str(self.root))
        store.start()
        self.addCleanup(store.stop)

    def save(self, kind, bank, fields):
        path = self.root / f"{kind}_{self.key}_{bank}.txt"
        path.write_text("|".join(map(str, fields)) + "|END", encoding="utf8")

    def test_mastery(self):
        self.save("wm1", "a", ["WM2", 99] + [40, 0]*11)
        self.save("wm3", "b", ["WM3", 1] + [100, 0]*18 + [0]*28 + [1, 1, 1])
        self.save("wm3", "a", ["WM3", 2] + [2, 0]*18)
        self.save("ult1", "b", ["U1", 99, 1, 1] + [2]*28)
        self.assertEqual([v["level"] for v in api.parse_wm_levels(self.key)], [100]*18)
        self.save("wm3", "b", ["WM3", 3] + [100, 1]*18 + [0]*28 + [1, 1, 1])
        self.assertEqual([v["level"] for v in api.parse_wm_levels(self.key)], [40]*11)

    def test_record_banks(self):
        row = ["F1", 2, 3, 524287, 5, 62, 12, 4567, 8901, 12345] + [0]*28
        self.save("wfx1", "a", row)
        expected = dict(best_chain=62, best_multi=12, best_hit=4567,
                        best_dps=8901, fastest_mythic_ms=12345)
        for idx, value in [(1, 2), (2, 4), (3, 524288), (4, 6), (37, -1),
                           (37, "01"), (37, 1000000000)]:
            other = row.copy()
            other[1], other[5] = 3, 90
            other[idx] = value
            self.save("wfx1", "b", other)
            self.assertEqual(api.parse_records(self.key), expected)
        self.save("wfx1", "b", ["F1", 4, 1])
        self.assertEqual(api.parse_records(self.key), expected)
        self.save("wfx1", "b", ["F1", 4] + [0]*36)
        self.assertEqual(api.parse_records(self.key)["best_chain"], 0)
        self.assertIsNone(api.parse_records(self.key)["fastest_mythic_ms"])

    def test_player_records(self):
        for key, name in [(self.key, "星空"), ("0_1_456", "星空二号")]:
            (self.root / f"bst1_{key}.txt").write_text(
                f"BST1|1|60|20|0|1|300|0|0|{name}", encoding="utf8")
        self.save("wfx1", "b", ["F1", 1, 0, 0, 0, 15, 4, 321, 654, 0] + [0]*28)
        with patch.object(api, "get_log_index", return_value={"names": {}, "first": {}, "last": {}}):
            card = api.build_player("星空")
            self.assertEqual(card["records"]["best_chain"], 15)
            self.assertEqual(card["xp"]["best_chain"], 15)
            self.assertEqual(card["combat"]["kills"], 20)
            other = api.build_player("星空二号")
            self.assertIsNone(other["records"])
            self.assertEqual(other["xp"]["best_chain"], 0)
            self.assertFalse(api.build_player("无人")["found"])

    def test_xp(self):
        self.save("pxp1", "a", ["PXP4", 99, 1, 9, 0, 1, 2, 3, 128, 128, 1, 1, 1])
        row = ["PXP5", 2, 1, 37, 0, 0, 0, 3, 128, 128, 8, 8, 6, 1]
        self.save("pxp5", "b", row)
        profile = api.parse_pxp_all()[self.key]
        self.assertEqual((profile["level"], profile["max_ap"]), (37, 300))
        self.save("pxp5", "b", row[:-1] + [7])
        self.assertEqual(api.parse_pxp_all()[self.key]["level"], 9)

    def test_xp_cost(self):
        for level in (1, 2, 100, 101, 300, 301, 995, 1000, 1001, 3107, 3108, 5000):
            self.assertEqual(api.calc_total_xp(0, level, 0, 0),
                             sum(api.need_xp(i) for i in range(1, level)))
        self.assertEqual(api.need_xp(100), 5250)
        self.assertEqual(api.need_xp(300), 215250)
        self.assertEqual(api.need_xp(1000), 7845250)
        self.assertEqual(api.need_xp(3108), 50000000)

    def test_live_snapshot_staleness(self):
        live = self.root / "bot_live.txt"
        live.write_text("MAP|hl_c01\nMAX|8\nPLAYER|0_1_123|STEAM_0:1:123|5|12|Tester\n", encoding="utf8")
        with patch.object(api, "is_svends_alive", return_value=True), \
             patch.object(api, "read_server_cfg", return_value=("TestServer", False)):
            fresh = api.build_status()
            self.assertFalse(fresh["snapshot_stale"])
            self.assertEqual(fresh["player_count"], 1)
            self.assertEqual(fresh["map"], "hl_c01")

            old = time.time() - (api.LIVE_SNAPSHOT_MAX_AGE + 120)
            os.utime(live, (old, old))
            stale = api.build_status()
            self.assertTrue(stale["snapshot_stale"])
            self.assertEqual(stale["map"], "deltareturn")
            self.assertEqual(stale["player_count"], 0)
            self.assertEqual(stale["players"], [])
