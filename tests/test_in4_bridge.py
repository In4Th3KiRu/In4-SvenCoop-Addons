"""Offline contract tests for In4Bridge.as, BuyMenu.as v1 wiring, and optional sibling in4-sc-ui parity."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLIENT_REPO = ROOT.parent / "in4-sc-ui"


def read_lf(path: Path) -> str:
    raw = path.read_bytes()
    assert b"\r" not in raw, f"CRLF detected in {path}"
    return raw.decode("utf8")


def parse_buymenu_items(buy_src: str):
    items = []
    idx = 0
    for arr_name in ("g_items", "g_csoItems", "g_ins2Items"):
        pat = re.compile(
            arr_name + r'\.insertLast\(ShopItem\("([^"]+)",\s*"([^"]+)",\s*"([^"]+)",\s*(\d+),\s*(\d+)'
        )
        for m in pat.finditer(buy_src):
            idx += 1
            raw_cat = int(m.group(5))
            if arr_name == "g_csoItems":
                cat = 3
            elif arr_name == "g_ins2Items":
                cat = 4
            else:
                cat = raw_cat
            items.append({
                "idx": idx,
                "id": m.group(1),
                "name": m.group(2),
                "entity": m.group(3),
                "price": int(m.group(4)),
                "cat": cat,
            })
    return items


class In4BridgeContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bridge = read_lf(ROOT / "plugins" / "In4Bridge.as")
        cls.buymenu = read_lf(ROOT / "plugins" / "BuyMenu.as")

    def test_isolation_from_sdiv(self):
        self.assertIn('const string IN4_PREFIX          = "\\x01IN4|";', self.bridge)
        self.assertIn('CClientCommand("in4_hello"', self.bridge)
        self.assertIn('CClientCommand("in4_cmd"', self.bridge)
        self.assertIn('"$i_in4_active"', self.bridge)
        self.assertIn('in4_', self.bridge)
        for forbidden in ("SDIV", "sdiv", "SdivEmit", ".sdiv_", "$i_sdiv_"):
            # Only allow isolation mention in top header comments
            body = "\n".join(ln for ln in self.bridge.splitlines() if not ln.lstrip().startswith("//"))
            self.assertNotIn(forbidden, body, f"Forbidden SDIV reference in code: {forbidden}")

    def test_engine_red_lines(self):
        for name, src in (("In4Bridge.as", self.bridge), ("BuyMenu.as", self.buymenu)):
            self.assertIsNone(re.search(r'"\$s_', src), f"$s_* keyvalue forbidden in {name}")
            self.assertNotIn(".Exists()", src, f".Exists() forbidden in {name}")
        for forbidden_hud in ("HudMessage", "ShowHudText", "HudNumDisplay", "HUDTextParams", "MSG_BROADCAST", "MSG_ALL", "MSG_PVS", "m_flEffectSpeed"):
            self.assertNotIn(forbidden_hud, self.bridge, f"{forbidden_hud} forbidden in In4Bridge.as")
        self.assertIn("IN4_MAX_PAYLOAD     = 168", self.bridge)
        self.assertIn("TruncateUtf8(", self.bridge)
        self.assertIn("Sanitize(", self.bridge)
        # Regression guard: SendWire must NEVER sanitize '|' delimiters of the whole wire frame
        self.assertNotIn("Sanitize(payload)", self.bridge)
        # Regression guard: map-change resets g_Engine.time, so cooldowns MUST reset in ClearPlayerBridge/MapInit
        self.assertIn("g_in4[id].ResetCooldowns();", self.bridge)
        self.assertIn("g_in4[i].ResetCooldowns();", self.bridge)
        self.assertIn("st.nextBuyAt   > g_Engine.time", self.bridge)
        self.assertIn("st.nextUltAt   > g_Engine.time", self.bridge)
        self.assertIn("st.nextAwAt    > g_Engine.time", self.bridge)
        self.assertIn("st.nextWmAt    > g_Engine.time", self.bridge)
        self.assertIn("st.nextXpAt    > g_Engine.time", self.bridge)
        self.assertIn("MSG_ONE", self.bridge)
        self.assertIn("HUD_PRINTCONSOLE", self.bridge)
        self.assertIn("FL_FAKECLIENT", self.bridge)

    def test_buymenu_preserves_packs_and_fallback(self):
        items = parse_buymenu_items(self.buymenu)
        self.assertEqual(len(items), 48)
        by_id = {it["id"]: it for it in items}
        self.assertEqual(by_id["all"]["price"], 3000)
        self.assertEqual(by_id["full"]["price"], 10000)
        self.assertIn('arg1 == "fallback"', self.buymenu)
        self.assertIn("g_menuRoot.Open(25, 0, p)", self.buymenu)
        for key in ("$i_in4_active", "$i_in4_buy_req", "$i_in4_buy_seq", "$i_buy_money", "$i_buy_flags", "$i_buy_ap", "$i_buy_last", "$i_buy_ack", "$i_buy_open_seq"):
            self.assertIn(f'"{key}"', self.buymenu)
            self.assertIn(f'"{key}"', self.bridge)

    def test_utf8_truncation_contract(self):
        # Mirror In4Bridge::TruncateUtf8 semantics to validate byte boundaries
        def truncate_utf8(s: str, max_bytes: int) -> bytes:
            b = s.encode("utf8")
            if len(b) <= max_bytes:
                return b
            cut = max_bytes
            while cut > 0 and (b[cut] & 0xC0) == 0x80:
                cut -= 1
            return b[:cut]

        sample = "黑山军火商店" * 40
        out = truncate_utf8(sample, 168)
        self.assertLessEqual(len(out), 168)
        self.assertEqual(out.decode("utf8"), "黑山军火商店" * 9 + "黑山")

    def test_cross_repo_catalog_and_client_isolation(self):
        if not CLIENT_REPO.exists():
            self.skipTest("Sibling in4-sc-ui repo not present")

        cat_path = CLIENT_REPO / "catalog" / "shop_v1.json"
        cat = json.loads(read_lf(cat_path))
        self.assertEqual(cat["catalog_ver"], 1)
        self.assertEqual(cat["proto_ver"], 1)
        self.assertEqual(cat["default_hotkey"], "O")

        server_items = parse_buymenu_items(self.buymenu)
        client_items = cat["items"]
        self.assertEqual(len(client_items), len(server_items))
        for sv, cl in zip(server_items, client_items):
            self.assertEqual(cl["idx"], sv["idx"])
            self.assertEqual(cl["id"], sv["id"])
            self.assertEqual(cl["name"], sv["name"])
            self.assertEqual(cl["price"], sv["price"])
            self.assertEqual(cl["cat"], sv["cat"])

        # Verify 1:1 parity for ult_v1.json vs WeaponMastery.as (28 guns x 3 ults = 84)
        wm_src = read_lf(ROOT / "plugins" / "WeaponMastery.as")
        def wm_arr(name):
            m = re.search(r"const array<[^>]+>\s+" + name + r"\s*=\s*\{(.*?)\};", wm_src, re.S)
            return json.loads("[" + m.group(1) + "]")

        ult_cat = json.loads(read_lf(CLIENT_REPO / "catalog" / "ult_v1.json"))
        self.assertEqual(ult_cat["ult_ver"], 1)
        tags = wm_arr("tags")
        u_names = wm_arr("uNames")
        u_time = wm_arr("uTime")
        u_wait = wm_arr("uWait")
        u_brief = wm_arr("uBrief")
        self.assertEqual(len(ult_cat["guns"]), 28)
        for j, g in enumerate(ult_cat["guns"]):
            self.assertEqual(g["idx"], j)
            self.assertEqual(g["tag"], tags[j])
            self.assertEqual(len(g["ults"]), 3)
            for s in range(3):
                k = j * 3 + s
                self.assertEqual(g["ults"][s]["name"], u_names[k])
                self.assertEqual(g["ults"][s]["time"], u_time[k])
                self.assertEqual(g["ults"][s]["wait"], u_wait[k])
                self.assertEqual(g["ults"][s]["brief"], u_brief[k])

        for key in ("$i_wm_lim_lo", "$i_wm_lim_hi", "$i_wm_pik_lo", "$i_wm_pik_hi",
                    "$i_wm_ult_meta", "$i_wm_ult_ack", "$i_wm_open_seq",
                    "$i_in4_ult_req", "$i_in4_ult_seq",
                    "$i_wm_aw_meta", "$i_wm_aw_rk_lo", "$i_wm_aw_rk_mid", "$i_wm_aw_rk_hi",
                    "$i_wm_aw_ack", "$i_wm_aw_open_seq",
                    "$i_in4_aw_req", "$i_in4_aw_seq",
                    "$i_wm_meta", "$i_wm_fx_mask", "$i_wm_ack", "$i_wm_open_wm_seq",
                    "$i_in4_wm_req", "$i_in4_wm_seq"):
            self.assertIn(f'"{key}"', wm_src)
            self.assertIn(f'"{key}"', self.bridge)
        self.assertIn('key=="fallback"', wm_src)
        self.assertIsNone(re.search(r'"\$s_', wm_src))

        # Verify 1:1 parity for wm_v1.json vs WeaponMastery.as + CombatFeedback.as
        cf_src = read_lf(ROOT / "plugins" / "CombatFeedback.as")
        def cf_arr(name):
            m = re.search(r"const array<[^>]+>\s+" + name + r"\s*=\s*\{(.*?)\};", cf_src, re.S)
            return json.loads("[" + m.group(1) + "]")
        wm_cat = json.loads(read_lf(CLIENT_REPO / "catalog" / "wm_v1.json"))
        self.assertEqual(wm_cat["wm_ver"], 1)
        self.assertEqual(len(wm_cat["skills"]), 18)
        wm_names = wm_arr("NAMES")
        for i, sk in enumerate(wm_cat["skills"]):
            self.assertEqual(sk["idx"], i)
            self.assertEqual(sk["name"], wm_names[i])
        self.assertEqual(wm_cat["fx_labels"], cf_arr("fxLabels"))
        self.assertEqual(wm_cat["fx_presets"], cf_arr("fxPreset"))
        self.assertEqual(wm_cat["fx_skins"], cf_arr("fxSkinNames"))
        self.assertEqual(wm_cat["fx_unlock"], cf_arr("fxUnlock"))
        self.assertEqual(wm_cat["milestones"], cf_arr("fxMilestones"))
        self.assertEqual(wm_cat["thresholds"], cf_arr("fxThresholds"))

        # Verify 1:1 parity for aw_v1.json vs WeaponMastery.as (28 guns x 5 stages + crowns + gates)
        aw_cat = json.loads(read_lf(CLIENT_REPO / "catalog" / "aw_v1.json"))
        self.assertEqual(aw_cat["aw_ver"], 1)
        crowns = wm_arr("crowns")
        gates = wm_arr("gates")
        milestones = wm_arr("milestones")
        self.assertEqual(aw_cat["gates"], gates)
        self.assertEqual(len(aw_cat["guns"]), 28)
        for j, g in enumerate(aw_cat["guns"]):
            self.assertEqual(g["idx"], j)
            self.assertEqual(g["tag"], tags[j])
            self.assertEqual(g["crown"], crowns[j])
            self.assertEqual(g["stages"], milestones[j].split("|"))

        # Verify 1:1 parity for xp_v1.json vs PlayerXP.as
        xp_src = read_lf(ROOT / "plugins" / "PlayerXP.as")
        def xp_arr(name):
            m = re.search(r"const array<[^>]+>\s+" + name + r"\s*=\s*\{(.*?)\};", xp_src, re.S)
            return json.loads("[" + m.group(1) + "]")
        xp_cat = json.loads(read_lf(CLIENT_REPO / "catalog" / "xp_v1.json"))
        self.assertEqual(xp_cat["xp_ver"], 1)
        self.assertEqual([s["short"] for s in xp_cat["skills"]], xp_arr("SKILL_SHORT"))
        self.assertEqual([s["brief"] for s in xp_cat["skills"]], xp_arr("SKILL_BRIEF"))
        self.assertEqual(xp_cat["auras"], xp_arr("AURA_NAMES"))
        for key in ("$i_pxp_pres", "$i_pxp_lv", "$i_pxp_coins", "$i_pxp_umsk", "$i_pxp_emsk",
                    "$i_pxp_hp", "$i_pxp_ap", "$i_pxp_flags", "$i_pxp_ack", "$i_pxp_open_seq",
                    "$i_in4_xp_req", "$i_in4_xp_seq"):
            self.assertIn(f'"{key}"', xp_src)
            self.assertIn(f'"{key}"', self.bridge)
        self.assertIsNone(re.search(r'"\$s_', xp_src))

        # Verify LF & isolation in client C++ files
        for rel in ("src/in4_state.h", "src/in4_input.cpp", "src/plugin_main.cpp",
                    "src/in4_net.cpp", "src/in4_config.cpp", "src/shd_theme.cpp",
                    "src/ui_home.cpp", "src/ui_buy.cpp", "src/ui_ult.cpp", "src/ui_aw.cpp", "src/ui_wm.cpp", "src/ui_xp.cpp", "src/ui_tools.cpp", "src/ui_maps.cpp", "src/ui_farm.cpp"):
            src = read_lf(CLIENT_REPO / rel)
            code = "\n".join(ln for ln in src.splitlines() if not ln.lstrip().startswith("//"))
            self.assertNotIn("SDIV", code, f"Unexpected SDIV ref in {rel}")

        state_h = read_lf(CLIENT_REPO / "src" / "in4_state.h")
        input_cpp = read_lf(CLIENT_REPO / "src" / "in4_input.cpp")
        main_cpp = read_lf(CLIENT_REPO / "src" / "plugin_main.cpp")
        net_cpp = read_lf(CLIENT_REPO / "src" / "in4_net.cpp")

        self.assertIn("kDefaultHotkey  = 'O'", state_h)
        self.assertIn("vk == VK_HOME", input_cpp)
        self.assertIn("if (!g_panelOpen && !g_overlayMouse)", input_cpp)
        self.assertIn("CallWindowProcW(g_origWndProc", input_cpp)
        self.assertIn("IniFilename = nullptr", main_cpp)
        self.assertIn("ScopedImGuiContext", main_cpp)
        self.assertIn("ParseResult::Ignored", net_cpp)
        self.assertIn("kWirePrefix", state_h)
        self.assertIn(r"\x01IN4|", state_h)

    def test_padm_inspect_and_live_edit_contracts(self):
        # Verify $i_in4_inspect wiring across all 4 server plugins
        for name in ("In4Bridge.as", "PlayerXP.as", "BuyMenu.as", "WeaponMastery.as"):
            src = read_lf(ROOT / "plugins" / name)
            self.assertIn('"$i_in4_inspect"', src, f"Missing $i_in4_inspect in {name}")
            self.assertIsNone(re.search(r'"\$s_', src), f"$s_* forbidden in {name}")

        # Verify padm ops and admin gate in In4Bridge.as
        self.assertIn('if (scope == "padm")', self.bridge)
        for op in ("inspect", "xp_set", "xp_add", "coin_set", "coin_add", "xp_reset",
                   "money_set", "money_add", "wm_set", "aw_set", "ult_op", "heal"):
            self.assertIn(f'"{op}"', self.bridge)
        self.assertIn("PushAdminTargetSnapshot(", self.bridge)
        self.assertIn("RefreshInspectFlags(", self.bridge)
        padm_block = self.bridge[self.bridge.index('if (scope == "padm")'):]
        self.assertIn("g_PlayerFuncs.AdminLevel(p) < ADMIN_YES", padm_block)


if __name__ == "__main__":
    unittest.main()
