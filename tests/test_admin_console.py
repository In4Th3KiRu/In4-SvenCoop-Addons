#!/usr/bin/env python3
"""Unit tests for standalone /admin console, Steam OpenID 2.0 + password 2FA, and mod queues."""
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

import admin_console as adm
import status_web_server as web


class AdminConsoleTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        with adm._lock:
            adm._steam_states.clear()
            adm._pre_sessions.clear()
            adm._sessions.clear()
            adm._pw_fails.clear()

    def tearDown(self):
        self._tmp.cleanup()

    def test_steam64_conversion_and_role_match(self):
        self.assertEqual(adm.steam64_to_steamid("76561198066682893"), "STEAM_0:1:53208582")
        self.assertEqual(adm.steam64_to_steamid("bad"), "")
        roles = {"STEAM_0:1:53208582": "owner", "STEAM_1:0:999": "admin"}
        self.assertEqual(adm.match_admin_role("STEAM_0:1:53208582", roles), "owner")
        self.assertEqual(adm.match_admin_role("STEAM_1:1:53208582", roles), "owner")
        self.assertEqual(adm.match_admin_role("STEAM_0:0:999", roles), "admin")
        self.assertEqual(adm.match_admin_role("STEAM_0:1:123", roles), "")

    def test_mesh_host_allowlist_blocks_open_redirect(self):
        self.assertEqual(adm.resolve_mesh_host("127.0.0.2:8082"), "127.0.0.2:8082")
        self.assertEqual(adm.resolve_mesh_host("evil.example.com"), "127.0.0.1:8082")

    def test_public_https_hosts_config_and_secure_cookies(self):
        hosts_file = self.root / "web_public_hosts.txt"
        hosts_file.write_text("# public domains\nstatus.example.com\nwww.status.example.com\nbad/host\n", encoding="utf-8")
        with patch.object(adm, "WEB_PUBLIC_HOSTS_FILE", str(hosts_file)):
            self.assertEqual(adm.resolve_mesh_host("status.example.com"), "status.example.com")
            self.assertEqual(adm.resolve_mesh_host("WWW.STATUS.EXAMPLE.COM"), "www.status.example.com")
            self.assertEqual(adm.resolve_mesh_host("evil.example.com"), "127.0.0.1:8082")
            self.assertTrue(adm.is_https_host("status.example.com"))
            self.assertFalse(adm.is_https_host("127.0.0.1:8082"))
            self.assertTrue(adm.is_https_host("127.0.0.1:8082", "https"))

            url, state_cookie = adm.start_steam_login("status.example.com", "203.0.113.10")
            self.assertIn("openid.return_to=https%3A%2F%2Fstatus.example.com%2Fapi%2Fadmin%2Fsteam%2Fcallback", url)
            self.assertIn("openid.realm=https%3A%2F%2Fstatus.example.com%2F", url)
            self.assertIn("; Secure", state_cookie)

            url_lan, lan_cookie = adm.start_steam_login("127.0.0.1:8082", "100.65.4.10")
            self.assertIn("openid.return_to=http%3A%2F%2F127.0.0.1%3A8082%2Fapi%2Fadmin%2Fsteam%2Fcallback", url_lan)
            self.assertNotIn("; Secure", lan_cookie)

    def test_full_2fa_flow_and_live_revocation(self):
        audit_file = self.root / "audit.log"
        roles = {"STEAM_0:1:53208582": "owner"}
        with patch.object(adm, "ADMIN_AUDIT_FILE", str(audit_file)):
            # Step 1: start login
            url, state_cookie = adm.start_steam_login("127.0.0.1:8082", "100.65.4.10")
            self.assertIn("https://steamcommunity.com/openid/login?", url)
            state_val = state_cookie.split(";", 1)[0].split("=", 1)[1]

            # Bad state rejected
            ok, redir, _, _ = adm.handle_steam_callback(
                {"state": "wrong", "openid.mode": "id_res"},
                f"{adm.COOKIE_STATE}={state_val}",
                "100.65.4.10",
                lambda: roles,
            )
            self.assertFalse(ok)
            self.assertIn("steam_err=state", redir)

            # Password without Steam Step 1 rejected
            c, body, _ = adm.complete_admin_login("secret", "", "100.65.4.10", lambda: "secret", lambda: roles)
            self.assertEqual(c, 401)
            self.assertFalse(body["ok"])

            # Non-admin SteamID rejected
            cb_qs = {
                "state": state_val,
                "openid.mode": "id_res",
                "openid.claimed_id": "https://steamcommunity.com/openid/id/76561198000000001",
            }
            with patch.object(adm, "_post_openid_verify", return_value="ns:http://specs.openid.net/auth/2.0\nis_valid:true\n"):
                ok, redir, _, _ = adm.handle_steam_callback(
                    cb_qs, f"{adm.COOKIE_STATE}={state_val}", "100.65.4.10", lambda: roles
                )
            self.assertFalse(ok)
            self.assertIn("steam_err=not_admin", redir)

            # Valid admin SteamID gets pre-auth cookie
            _, state_cookie2 = adm.start_steam_login("127.0.0.1:8082", "100.65.4.10")
            state_val2 = state_cookie2.split(";", 1)[0].split("=", 1)[1]
            cb_qs_ok = {
                "state": state_val2,
                "openid.mode": "id_res",
                "openid.claimed_id": "https://steamcommunity.com/openid/id/76561198066682893",
            }
            with patch.object(adm, "_post_openid_verify", return_value="ns:http://specs.openid.net/auth/2.0\nis_valid:true\n"):
                ok, redir, cookies, _ = adm.handle_steam_callback(
                    cb_qs_ok, f"{adm.COOKIE_STATE}={state_val2}", "100.65.4.10", lambda: roles
                )
            self.assertTrue(ok)
            self.assertEqual(redir, "/admin?steam=ok")
            pre_cookie = [c for c in cookies if c.startswith(f"{adm.COOKIE_PRE}=")][0].split(";", 1)[0]

            # Wrong password fails
            c, _, _ = adm.complete_admin_login("wrong", pre_cookie, "100.65.4.10", lambda: "secret", lambda: roles)
            self.assertEqual(c, 401)

            # Correct password issues full session
            c, body, cookies = adm.complete_admin_login("secret", pre_cookie, "100.65.4.10", lambda: "secret", lambda: roles)
            self.assertEqual(c, 200)
            self.assertTrue(body["ok"])
            sess_cookie = [c for c in cookies if c.startswith(f"{adm.COOKIE_SESS}=")][0].split(";", 1)[0]

            # Active session valid while in admins.txt (in-memory only, requires re-login after restart)
            c, sess = adm.verify_admin_session(sess_cookie, "100.65.4.10", lambda: roles)
            self.assertEqual(c, 200)
            self.assertEqual(sess["steamid"], "STEAM_0:1:53208582")

            # Live revocation when removed from admins.txt
            c, _ = adm.verify_admin_session(sess_cookie, "100.65.4.10", lambda: {})
            self.assertEqual(c, 403)

            # Audit log recorded
            logs = adm.get_audit_logs()
            self.assertTrue(any(r["action"] == "login_ok" for r in logs))

    def test_mod_control_queues_and_validation(self):
        pxp_f = self.root / "web_pxp_admin.txt"
        wm_f = self.root / "web_wm_admin.txt"
        buy_f = self.root / "web_buy_admin.txt"
        lf_f = self.root / "web_lf_admin.txt"
        sfe_f = self.root / "web_sfe_admin.txt"
        hs_f = self.root / "web_hs_admin.txt"
        hp_f = self.root / "web_hpbar_admin.txt"
        sup_f = self.root / "web_supply_req.txt"
        chat_f = self.root / "web_chat_in.txt"
        nom_f = self.root / "web_nom_list.txt"
        nom_f.write_text("osprey\n", encoding="utf-8")

        with patch.object(adm, "WEB_PXP_ADMIN_FILE", str(pxp_f)), \
             patch.object(adm, "WEB_WM_ADMIN_FILE", str(wm_f)), \
             patch.object(adm, "WEB_BUY_ADMIN_FILE", str(buy_f)), \
             patch.object(adm, "WEB_LF_ADMIN_FILE", str(lf_f)), \
             patch.object(adm, "WEB_SFE_ADMIN_FILE", str(sfe_f)), \
             patch.object(adm, "WEB_HS_ADMIN_FILE", str(hs_f)), \
             patch.object(adm, "WEB_HPBAR_ADMIN_FILE", str(hp_f)), \
             patch.object(adm, "WEB_SUPPLY_REQ_FILE", str(sup_f)), \
             patch.object(adm, "WEB_CHAT_IN_FILE", str(chat_f)), \
             patch.object(adm, "WEB_NOM_LIST_FILE", str(nom_f)):
            self.assertEqual(adm.queue_pxp_action("RESET", "STEAM_0:1:123")[0], 200)
            self.assertEqual(adm.queue_pxp_action("COIN_SET", "STEAM_0:1:123", amount=50)[0], 200)
            self.assertEqual(adm.queue_pxp_action("SET", "bad_id", 10, 1)[0], 400)
            self.assertTrue(pxp_f.read_text(encoding="utf-8").startswith("RESET|"))
            self.assertIn("COIN_SET|", pxp_f.read_text(encoding="utf-8"))

            wm_f.write_text("", encoding="utf-8")
            self.assertEqual(adm.queue_player_bundle("STEAM_0:1:123", {})[0], 400)
            self.assertEqual(adm.queue_player_bundle("bad_id", {"apply_xp": True, "level": 10})[0], 400)
            self.assertEqual(adm.queue_player_bundle("STEAM_0:1:123", {
                "apply_xp": True, "level": 200, "prestige": 3,
                "apply_coins": True, "coins_mode": "set", "coins": 40,
                "apply_money": True, "money": 500000,
                "apply_wm": True, "wm_group": 0, "wm_level": 100,
                "apply_aw": True, "aw_weapon": -1, "aw_level": 5,
            })[0], 200)
            wm_lines = wm_f.read_text(encoding="utf-8").splitlines()
            self.assertTrue(wm_lines[0].startswith("SET|"))
            self.assertTrue(wm_lines[1].startswith("AW_SET|"))

            self.assertEqual(adm.queue_wm_action("RESET", "STEAM_0:1:123", 0)[0], 200)
            self.assertEqual(adm.queue_wm_action("SET", "STEAM_0:1:123", 3, 50)[0], 200)
            self.assertEqual(adm.queue_wm_action("MAX", "ALL", 0)[0], 200)
            self.assertEqual(adm.queue_aw_action("STEAM_0:1:123", -1, 5)[0], 200)
            self.assertEqual(adm.queue_aw_action("ALL", 28, 5)[0], 400)
            self.assertEqual(adm.queue_ult_action("UNLOCK", "STEAM_0:1:123", True)[0], 200)
            self.assertEqual(adm.queue_ult_action("RESETCD", "ALL")[0], 200)
            self.assertEqual(adm.queue_ult_action("STOP")[0], 200)
            self.assertEqual(adm.queue_combat_fx_quiet(True)[0], 200)
            wm_txt = wm_f.read_text(encoding="utf-8")
            for tok in ("SET|", "MAX|", "AW_SET|", "ULT_UNLOCK|", "ULT_RESETCD|", "ULT_STOP|", "FX_QUIET|"):
                self.assertIn(tok, wm_txt)

            self.assertEqual(adm.queue_money_action("ALL_ADD", amount=50000)[0], 200)
            self.assertIn("ALL_ADD|", buy_f.read_text(encoding="utf-8"))

            code, body = adm.queue_lightfarm_action("MODE", mode=3)
            self.assertEqual(code, 200)
            self.assertEqual(body["mod_state"]["lf_mode"], 3)
            code, body = adm.queue_lightfarm_action("BLOOD")
            self.assertEqual(code, 200)
            self.assertGreater(body["mod_state"]["lf_blood_until"], 0)
            self.assertTrue(body["mod_state"]["lf_last_blood"])
            code, body = adm.queue_lightfarm_action("OPT", opt_idx=4, opt_val=0)
            self.assertEqual(code, 200)
            self.assertEqual(body["mod_state"]["lf_blood_until"], 0.0)
            code, body = adm.queue_lightfarm_action("CLEAR")
            self.assertEqual(code, 200)
            self.assertTrue(body["mod_state"]["lf_last_clear"])
            code, body = adm.queue_lightfarm_action("SWEEP")
            self.assertEqual(code, 200)
            self.assertEqual(body["mod_state"]["lf_mode"], 0)
            self.assertTrue(body["mod_state"]["lf_last_sweep"])
            self.assertEqual(adm.queue_lightfarm_action("TUNE", opt_idx=2, opt_val=0)[0], 200)
            self.assertEqual(adm.queue_lightfarm_action("TUNED", opt_val=1)[0], 200)
            self.assertEqual(adm.queue_lightfarm_action("PCT", opt_val=110)[0], 200)
            self.assertEqual(adm.queue_lightfarm_action("TUNE_RESET")[0], 200)
            self.assertEqual(adm.queue_lightfarm_action("TRAIT", opt_idx=9, opt_val=0)[0], 200)
            self.assertEqual(adm.queue_lightfarm_action("TRAIT_RESET")[0], 200)
            lf_txt = lf_f.read_text(encoding="utf-8")
            for tok in ("MODE|", "BLOOD|", "CLEAR|", "SWEEP|", "TUNE|", "TUNED|", "PCT|", "TUNE_RESET|", "TRAIT|", "TRAIT_RESET|"):
                self.assertIn(tok, lf_txt)

            # Live snapshot exported by LightFarm.as must be the single source of truth
            lf_state_f = self.root / "web_lf_state.json"
            lf_state_f.write_text(
                json.dumps({
                    "mode": 1, "ready": True, "tuned": False, "pct": 90,
                    "opt_mask": 0x3FFF,  # bit 14 (娱乐词条) OFF
                    "tune_mask": 0x1F,
                    "traits_disabled": [3, 46],
                    "blood_active": True, "blood_left": 18, "blood_elites": 9,
                    "revision": 7, "map": "osprey",
                }),
                encoding="utf-8",
            )
            with patch.object(adm, "WEB_LF_STATE_FILE", str(lf_state_f)):
                merged = adm.load_mod_state()
                self.assertTrue(merged["lf_live_synced"])
                self.assertEqual(merged["lf_mode"], 1)
                self.assertFalse(merged["lf_tuned"])
                self.assertEqual(merged["lf_pct"], 90)
                self.assertTrue(merged["lf_opts"]["0"])
                self.assertFalse(merged["lf_opts"]["14"])
                self.assertEqual(merged["lf_traits_disabled"], [3, 46])
                self.assertGreater(merged["lf_blood_until"], 0)
                self.assertEqual(merged["lf_blood_elites"], 9)
                self.assertEqual(merged["lf_live_map"], "osprey")
                self.assertEqual(merged["lf_live_rev"], 7)

            self.assertEqual(adm.queue_sfe_action("TRIGGER", event_id=2)[0], 200)
            self.assertEqual(adm.queue_sfe_action("TRIGGER", event_id=12)[0], 200)
            self.assertEqual(adm.queue_sfe_action("TRIGGER", event_id=13)[0], 400)
            self.assertEqual(adm.queue_sfe_action("NEG_ON", enabled=False)[0], 200)
            self.assertEqual(adm.queue_sfe_action("EV_OPT", event_id=5, enabled=False)[0], 200)
            self.assertEqual(adm.queue_sfe_action("EV_OPT", event_id=11, enabled=False)[0], 200)
            self.assertEqual(adm.queue_sfe_action("CONFIG", duration=60, min_int=180, max_int=300, gold_mult=5, xp_mult=3, warn_enabled=True, neg_enabled=True, neg_weight=35)[0], 200)
            self.assertEqual(adm.queue_sfe_action("CONFIG", gold_mult=9)[0], 400)
            self.assertEqual(adm.queue_sfe_action("CONFIG", neg_weight=80)[0], 400)
            self.assertEqual(adm.queue_sfe_action("RESET_CFG")[0], 200)
            sfe_txt = sfe_f.read_text(encoding="utf-8")
            for tok in ("TRIGGER|", "NEG_ON|", "EV_OPT|", "CONFIG|", "RESET_CFG|"):
                self.assertIn(tok, sfe_txt)
            self.assertTrue(sfe_txt.startswith("TRIGGER|"))

            sfe_state_f = self.root / "web_sfe_state.json"
            sfe_state_f.write_text(
                json.dumps({
                    "auto": True, "warn_enabled": True, "neg_enabled": False, "neg_weight": 35,
                    "active_id": 10, "active_name": "断电惊魂", "active_left": 28,
                    "pending_id": 0, "pending_name": "", "pending_left": 0,
                    "next_wait": 0, "ev_mask": 0xBEF,  # bit 4 (id 5) & bit 10 (id 11) OFF
                    "duration": 60, "min_int": 180, "max_int": 300,
                    "gold_mult": 5, "xp_mult": 3, "map": "osprey",
                    "bosses": [{"tier": 3, "hp": 1200, "max_hp": 2000, "pct": 60.0, "mvp_name": "In4", "mvp_dmg": 800, "name": "传说·巨兽"}],
                }),
                encoding="utf-8",
            )
            with patch.object(adm, "WEB_LF_STATE_FILE", str(lf_state_f)), patch.object(adm, "WEB_SFE_STATE_FILE", str(sfe_state_f)):
                sm = adm.load_mod_state()
                self.assertTrue(sm["sfe_live_synced"])
                self.assertEqual(sm["sfe_active_id"], 10)
                self.assertFalse(sm["sfe_neg_enabled"])
                self.assertEqual(sm["sfe_neg_weight"], 35)
                self.assertEqual(sm["sfe_gold_mult"], 5)
                self.assertEqual(sm["sfe_xp_mult"], 3)
                self.assertFalse(sm["sfe_ev_enabled"]["5"])
                self.assertFalse(sm["sfe_ev_enabled"]["11"])
                self.assertTrue(sm["sfe_ev_enabled"]["12"])
                self.assertEqual(len(sm["sfe_bosses"]), 1)

            rtd_state_f = self.root / "web_rtd_state.json"
            rtd_state_f.write_text(
                json.dumps({
                    "enabled": True, "cd": 45, "sfx": False, "preset": 1,
                    "fx_mask": 0xFEFDF,  # bit 5 (id 6) & bit 12 (id 13) OFF
                    "map": "osprey",
                    "players": [{"steamid": "STEAM_0:1:00000000", "name": "In4", "alive": True, "effect_id": 1, "effect_name": "绝对无敌", "effect_left": 10, "cd_left": 30}],
                }),
                encoding="utf-8",
            )
            with patch.object(adm, "WEB_RTD_STATE_FILE", str(rtd_state_f)):
                rm = adm.load_mod_state()
                self.assertTrue(rm["rtd_live_synced"])
                self.assertEqual(rm["rtd_cd"], 45)
                self.assertFalse(rm["rtd_sfx"])
                self.assertEqual(rm["rtd_preset"], 1)
                self.assertFalse(rm["rtd_fx_enabled"]["6"])
                self.assertFalse(rm["rtd_fx_enabled"]["13"])
                self.assertTrue(rm["rtd_fx_enabled"]["19"])
                self.assertEqual(len(rm["rtd_players"]), 1)

            self.assertEqual(adm.queue_rtd_force_fx("ALL", 19)[0], 200)
            self.assertEqual(adm.queue_rtd_reset("ALL")[0], 200)
            sup_txt = sup_f.read_text(encoding="utf-8")
            self.assertIn("FORCE_FX|", sup_txt)
            self.assertIn("RTD_RESET|", sup_txt)

            self.assertEqual(adm.queue_headshot_mult(18)[0], 200)
            self.assertEqual(adm.queue_headshot_mult(200)[0], 400)
            self.assertTrue(hs_f.read_text(encoding="utf-8").startswith("SET|"))
            hs_cfg_f = self.root / "web_hs_cfg.txt"
            cmb_cfg_f = self.root / "web_combat_cfg.txt"
            with patch.object(adm, "WEB_HS_CFG_FILE", str(hs_cfg_f)), patch.object(adm, "WEB_COMBAT_CFG_FILE", str(cmb_cfg_f)):
                self.assertEqual(adm.queue_headshot_mult(18)[0], 200)
                self.assertEqual(adm.load_persistent_hs_mult(), 18.0)
                code_c, body_c = adm.queue_combat_cfg("SET", mult=2.5, newbie_exempt=True, relax_caps=True, armor_pierce=True)
                self.assertEqual(code_c, 200)
                self.assertEqual(body_c["mod_state"]["combat_dmg_mult"], 2.5)
                self.assertTrue(body_c["mod_state"]["combat_relax_caps"])
                self.assertTrue(body_c["mod_state"]["combat_armor_pierce"])
                self.assertEqual(adm.queue_combat_cfg("SET", mult=20.0)[0], 400)
                pc = adm.load_persistent_combat_cfg()
                self.assertTrue(pc["combat_persisted"])
                self.assertEqual(pc["combat_dmg_mult"], 2.5)
                self.assertTrue(adm.load_mod_state()["combat_persisted"])
                self.assertEqual(adm.queue_combat_cfg("RESET")[0], 200)
                self.assertEqual(adm.load_persistent_combat_cfg()["combat_dmg_mult"], 1.0)

            self.assertEqual(adm.queue_hpbar_enabled(False)[0], 200)
            self.assertTrue(hp_f.read_text(encoding="utf-8").startswith("SET|"))

            self.assertEqual(adm.queue_player_util("KICK", "STEAM_0:1:123", 'bad"reason;test')[0], 200)
            self.assertEqual(adm.queue_player_util("BAN", "STEAM_0:1:123", "spam", value=30)[0], 200)
            self.assertEqual(adm.queue_player_util("SLAP", "STEAM_0:1:123", value=15)[0], 200)
            self.assertEqual(adm.queue_player_util("SLAY", "STEAM_0:1:123")[0], 200)
            self.assertEqual(adm.queue_player_util("SET_HP", "STEAM_0:1:123", value=200)[0], 200)
            self.assertEqual(adm.queue_player_util("SET_AP", "STEAM_0:1:123", value=150)[0], 200)
            self.assertEqual(adm.queue_player_util("TP_TO", "STEAM_0:1:123", target_steamid="STEAM_0:1:456")[0], 200)
            self.assertEqual(adm.queue_player_util("TP_TO", "STEAM_0:1:123", target_steamid="STEAM_0:1:123")[0], 400)
            ban_f = self.root / "banned.cfg"
            ban_f.write_text("banid 0 STEAM_0:1:77777\nbanid 60 STEAM_0:1:66666\n", encoding="utf-8")
            with patch.object(adm, "BANNED_CFG_FILE", str(ban_f)):
                self.assertEqual(len(adm.get_ban_list()), 2)
                self.assertEqual(adm.queue_unban("STEAM_0:1:77777")[0], 200)
                self.assertEqual([b["steamid"] for b in adm.get_ban_list()], ["STEAM_0:1:66666"])
                self.assertIn("UNBAN|", chat_f.read_text(encoding="utf-8"))
            self.assertEqual(adm.queue_nextmap("osprey")[0], 200)
            self.assertEqual(adm.queue_vox("attention warning")[0], 200)
            self.assertEqual(adm.queue_vox('bad";quit')[0], 400)
            ln_f = self.root / "web_admin_live_notice.json"
            with patch.object(adm, "ADMIN_LIVE_NOTICE_FILE", str(ln_f)):
                self.assertIsNone(adm.get_live_notice())
                self.assertEqual(adm.set_live_notice("set", "今晚维护通知", actor="STEAM_0:1:123")[0], 200)
                self.assertEqual(adm.get_live_notice()["text"], "今晚维护通知")
                self.assertEqual(adm.set_live_notice("clear")[0], 200)
                self.assertIsNone(adm.get_live_notice())
            chat_txt = chat_f.read_text(encoding="utf-8")
            self.assertNotIn('"', chat_txt)
            self.assertNotIn(";", chat_txt)
            for tok in ("BAN|", "SLAP|", "SLAY|", "SET_HP|", "SET_AP|", "TP_TO|", "NEXTMAP|", "VOX|"):
                self.assertIn(tok, chat_txt)

            self.assertEqual(adm.clear_map_nominations()[0], 200)
            self.assertEqual(nom_f.read_text(encoding="utf-8"), "")
            meta = adm.get_meta_payload()
            self.assertEqual(len(meta["lf_opts"]), 15)
            self.assertEqual(len(meta["lf_tunes"]), 7)
            self.assertEqual(len(meta["lf_traits"]), 50)
            self.assertEqual(len(meta["wm_weapons"]), 28)

    def test_admins_rbac_hierarchy_enforced(self):
        admins_f = self.root / "admins_rbac.txt"
        admins_f.write_text("*STEAM_0:1:11111 #owner\nSTEAM_0:1:22222 #admin\n", encoding="utf-8")
        with patch.object(web, "ADMINS_FILE", str(admins_f)):
            with web._admins_lock:
                web._admins_cache["mtime"] = -1.0
            # Admin cannot add or remove anyone
            self.assertEqual(web.modify_admins_file("add", "STEAM_0:1:33333", "admin", "new", actor_role="admin")[0], 403)
            self.assertEqual(web.modify_admins_file("remove", "STEAM_0:1:22222", actor_role="admin")[0], 403)
            self.assertEqual(web.modify_admins_file("remove", "STEAM_0:1:11111", actor_role="admin")[0], 403)
            # Owner cannot remove, demote, or add owner via web
            self.assertEqual(web.modify_admins_file("remove", "STEAM_0:1:11111", actor_role="owner")[0], 403)
            self.assertEqual(web.modify_admins_file("add", "STEAM_0:1:11111", "admin", "demote", actor_role="owner")[0], 403)
            self.assertEqual(web.modify_admins_file("add", "STEAM_0:1:44444", "owner", "rogue", actor_role="owner")[0], 403)
            # Owner can add and remove regular admin
            self.assertEqual(web.modify_admins_file("add", "STEAM_0:1:33333", "admin", "ok", actor_role="owner")[0], 200)
            self.assertEqual(web.modify_admins_file("remove", "STEAM_0:1:33333", actor_role="owner")[0], 200)

    def test_offline_maintenance_backup_purge_and_restore(self):
        store = self.root / "off_store"
        backups = self.root / "off_backups"
        store.mkdir(exist_ok=True)
        (store / "pxp5_0_1_99999_a.txt").write_text("lv=10\n", encoding="utf-8")
        (store / "wm3_0_1_99999_a.txt").write_text("wm=5\n", encoding="utf-8")
        (store / "buy1_0_1_88888_a.txt").write_text("money=500\n", encoding="utf-8")
        (store / "bst1_0_1_88888.txt").write_text("BST1|STEAM_0:1:88888|10|20|1|5|1000|100|0|TestNick\n", encoding="utf-8")
        with patch.object(adm, "STORE_DIR", str(store)), \
             patch.object(adm, "BACKUPS_DIR", str(backups)):
            self.assertEqual(adm.steamid_to_store_key("STEAM_0:1:99999"), "0_1_99999")
            self.assertEqual(adm.store_key_to_steamid("0_1_99999"), "STEAM_0:1:99999")
            with patch.object(adm, "_is_sven_running", return_value=True):
                self.assertEqual(adm.offline_purge_player("STEAM_0:1:99999")[0], 409)
            code, bres = adm.create_store_backup("test")
            self.assertEqual(code, 200)
            bname = bres["backup"]
            with patch.object(adm, "_is_sven_running", return_value=False):
                self.assertEqual(adm.offline_restore_backup("../evil")[0], 400)
                pcode, pres = adm.offline_purge_player("STEAM_0:1:99999")
                self.assertEqual(pcode, 200)
                self.assertEqual(pres["deleted"], 2)
                self.assertFalse((store / "pxp5_0_1_99999_a.txt").exists())
                self.assertTrue((store / "buy1_0_1_88888_a.txt").exists())
                rcode, _ = adm.offline_restore_backup(bname)
                self.assertEqual(rcode, 200)
                self.assertTrue((store / "pxp5_0_1_99999_a.txt").exists())
            st = adm.get_offline_status()
            self.assertEqual(len(st["players"]), 2)
            by_sid = {p["steamid"]: p for p in st["players"]}
            self.assertEqual(by_sid["STEAM_0:1:88888"]["name"], "TestNick")

    def test_http_routes_and_public_readonly_block(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), web.StatusWebHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.shutdown)

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None

        opener = urllib.request.build_opener(NoRedirect)
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(f"http://127.0.0.1:{port}/adamin", timeout=2)
        self.assertEqual(ctx.exception.code, 302)
        self.assertEqual(ctx.exception.headers.get("Location"), "/admin")
        ctx.exception.close()

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/admin", timeout=2) as r:
            html = r.read().decode("utf-8")
            self.assertIn("In4 管理员控制台", html)
            self.assertIn("/api/admin/steam/login", html)
            self.assertIn('id="adminWm"', html)
            self.assertIn("setWatermark(st.steamid)", html)
            self.assertIn('id="mapGrid"', html)
            self.assertIn('data-map-cat="aomdc"', html)
            self.assertIn('data-map-cat="decay"', html)
            self.assertIn('id="mapConfirmModal"', html)
            self.assertIn("openMapConfirm", html)
            self.assertNotIn('id="mapSelect"', html)
            self.assertIn('id="sidebar"', html)
            self.assertIn('id="sbCollapseBtn"', html)
            self.assertIn('data-group="system"', html)
            self.assertIn('data-group="players"', html)
            self.assertIn('data-group="gameplay"', html)
            self.assertIn('data-group="security"', html)
            self.assertIn('id="pane-overview"', html)
            self.assertIn('id="pane-sys-maps"', html)
            self.assertIn('id="pane-sys-mapvote"', html)
            self.assertIn('id="pane-sys-services"', html)
            self.assertIn('id="pane-sys-backups"', html)
            self.assertNotIn('id="pane-sys-autoann"', html)
            self.assertIn('id="aaTipsBox"', html)
            self.assertIn('id="pane-sys-siteann"', html)
            self.assertIn('id="pane-mod-rates"', html)
            self.assertIn('id="pane-players-archive"', html)
            self.assertIn('id="pane-mod-lf"', html)
            self.assertIn('id="pane-players-data"', html)
            self.assertIn('id="bndApplyBtn"', html)
            self.assertIn('id="ultUnlockOnBtn"', html)
            self.assertNotIn('id="pane-players-aw"', html)
            self.assertIn('id="pane-mod-combat"', html)
            self.assertIn('id="lfTraitsGrid"', html)
            self.assertIn('id="hsMultInput"', html)
            self.assertIn('id="hpbarSwitch"', html)
            self.assertIn('id="fxActiveSwitch"', html)
            self.assertIn('id="rtdResetAllBtn"', html)
            self.assertIn("&lt;&lt;&lt;", html)

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            opener.open(f"http://127.0.0.1:{port}/", timeout=2)
        self.assertEqual(ctx.exception.code, 302)
        self.assertEqual(ctx.exception.headers.get("Location"), "/admin")
        ctx.exception.close()

        with patch.object(web, "STATUS_MONITOR_ENABLED", True):
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2) as r:
                main_html = r.read().decode("utf-8")
                self.assertIn('href="/admin"', main_html)
                self.assertNotIn("adminModal", main_html)

        pub_srv = ThreadingHTTPServer(("127.0.0.1", 0), web.PublicReadonlyStatusWebHandler)
        pport = pub_srv.server_address[1]
        pt = threading.Thread(target=pub_srv.serve_forever, daemon=True)
        pt.start()
        self.addCleanup(pub_srv.shutdown)

        for blocked in (
            "/admin", "/adamin", "/api/admin/session", "/api/admin/steam/login", "/api/admin/meta",
            "/api/admin/players/archive", "/api/admin/players/chat", "/api/admin/services", "/api/admin/backups", "/api/admin/mapvote",
            "/api/admin/site_announcements", "/api/admin/auto_announce", "/api/admin/event_rates",
        ):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"http://127.0.0.1:{pport}{blocked}", timeout=2)
            self.assertEqual(ctx.exception.code, 403)
            ctx.exception.close()

    def test_players_archive_aggregates_pxp_buy_wm_and_bst(self):
        with tempfile.TemporaryDirectory() as td:
            orig_store = adm.STORE_DIR
            try:
                adm.STORE_DIR = td
                k = "0_1_12345678"
                # PXP5 (15 fields ending END)
                pxp_fields = ["PXP5", "12", "3", "120", "4500", "999", "8000", "25", "7", "7", "4", "4", "1", "0", "END"]
                (pathlib.Path(td) / f"pxp5_{k}_a.txt").write_text("|".join(pxp_fields) + "\n", encoding="utf-8")
                # BUY1 (4 fields)
                (pathlib.Path(td) / f"buy1_{k}_b.txt").write_text("BUY1|5|550000|END\n", encoding="utf-8")
                # WM3 (70 fields: tag, rev, 18*(lv, xp), ... END)
                wm_fields = ["WM3", "9"] + [str(v) for i in range(18) for v in (i + 1, 0)] + ["0"] * 31 + ["END"]
                self.assertEqual(len(wm_fields), 70)
                (pathlib.Path(td) / f"wm3_{k}_a.txt").write_text("|".join(wm_fields) + "\n", encoding="utf-8")
                # BST1 + MOB
                (pathlib.Path(td) / f"bst1_{k}.txt").write_text(
                    "BST1|1|7200|350|12|120|99999|1000|5|TestOwner\nMOB|monster_headcrab|40\n",
                    encoding="utf-8",
                )
                res = adm.get_players_archive(
                    online_players=[{"steamid": "STEAM_0:1:12345678", "name": "TestOwner"}],
                    admin_roles={"STEAM_0:1:12345678": "owner"},
                )
                self.assertEqual(res["summary"]["total_players"], 1)
                self.assertEqual(res["summary"]["online_count"], 1)
                self.assertEqual(res["summary"]["total_money"], 550000)
                p = res["players"][0]
                self.assertEqual(p["name"], "TestOwner")
                self.assertEqual(p["role"], "owner")
                self.assertTrue(p["online"])
                self.assertEqual(p["prestige"], 3)
                self.assertEqual(p["level"], 120)
                self.assertEqual(p["money"], 550000)
                self.assertEqual(p["kills"], 350)
                self.assertEqual(p["wm_total_lv"], sum(range(1, 19)))
                self.assertEqual(p["mobs"][0]["count"], 40)
            finally:
                adm.STORE_DIR = orig_store

    def test_services_status_and_restart_allowlist(self):
        orig_wd = adm.WATCHDOG_LOG_FILE
        orig_pause = adm.WATCHDOG_PAUSE_FILE
        with tempfile.TemporaryDirectory() as td:
            try:
                wd = pathlib.Path(td) / "watchdog.log"
                import time as _t
                now_s = _t.strftime("%Y-%m-%d %H:%M:%S", _t.localtime(_t.time() - 600))
                old_s = _t.strftime("%Y-%m-%d %H:%M:%S", _t.localtime(_t.time() - 100000))
                wd.write_text(
                    f"[{old_s}] 已自动启动 Sven Co-op 服务端（原因: 进程崩溃/异常退出）\n"
                    f"[{now_s}] 已自动启动 Sven Co-op 服务端（原因: 开机/守护首次启动）\n"
                    f"[{now_s}] 已自动启动 Sven Co-op 服务端（原因: 进程崩溃/异常退出）\n"
                    "[2026-12-28 10:00:00] 已自动拉起 fastdl_server.py (Tailscale FastDL)\n"
                    "[2026-12-28 10:05:00] 警告: 示例告警\n",
                    encoding="utf-8",
                )
                adm.WATCHDOG_LOG_FILE = str(wd)
                adm.WATCHDOG_PAUSE_FILE = str(pathlib.Path(td) / ".watchdog_pause")
                fake_ps = "\n".join([
                    "101 3600 120000 12.5 ./svends_i686 -port 27015",
                    "102 3600 15000 0.2 python3 /path/to/svends/server_watchdog.py",
                    "103 1800 32000 0.5 python3 /path/to/svends/status_web_server.py",
                    "104 1800 18000 0.1 python3 /path/to/svends/fastdl_server.py",
                ])
                st = adm.get_services_status(proc_output=fake_ps)
                self.assertFalse(st["paused"])
                self.assertEqual(st["online_count"], 4)
                self.assertEqual(st["total_count"], 6)
                self.assertEqual(st["restart_events"], 2)
                self.assertEqual(st["crash_24h"], 1)
                self.assertEqual(st["last_crash_time"], now_s)
                by_key = {x["key"]: x for x in st["services"]}
                self.assertTrue(by_key["sven"]["alive"])
                self.assertFalse(by_key["botapi"]["alive"])
                self.assertFalse(by_key["sven"]["restartable"])
                self.assertTrue(by_key["fastdl"]["restartable"])
                # Disallow restarting sven / statusweb / watchdog / arbitrary string
                for bad in ("sven", "statusweb", "watchdog", "rm -rf"):
                    code, body = adm.restart_helper_service(bad)
                    self.assertEqual(code, 400)
                    self.assertFalse(body["ok"])
            finally:
                adm.WATCHDOG_LOG_FILE = orig_wd
                adm.WATCHDOG_PAUSE_FILE = orig_pause

    def test_backups_list_and_mapvote_backup_restore(self):
        with tempfile.TemporaryDirectory() as td:
            orig_bk = adm.BACKUPS_DIR
            orig_mv = adm.MAPVOTE_FILE
            orig_store = adm.STORE_DIR
            try:
                bk_dir = pathlib.Path(td) / "backups"
                bk_dir.mkdir()
                mv_file = pathlib.Path(td) / "mapvote.cfg"
                store_dir = pathlib.Path(td) / "store"
                store_dir.mkdir()
                adm.BACKUPS_DIR = str(bk_dir)
                adm.MAPVOTE_FILE = str(mv_file)
                adm.STORE_DIR = str(store_dir)
                mv_file.write_text("addvotemap osprey\naddvotemap hl_c00\n", encoding="utf-8")
                code, bres = adm.create_mapvote_backup("mapvote_test")
                self.assertEqual(code, 200)
                bname = bres["backup"]
                # Overwrite and restore
                mv_file.write_text("addvotemap stadium4\n", encoding="utf-8")
                code2, rres = adm.restore_mapvote_backup(bname)
                self.assertEqual(code2, 200)
                self.assertIn("osprey", mv_file.read_text(encoding="utf-8"))
                # Create fake purge backup with BST1 name inside tar
                import tarfile
                pdir = bk_dir / "purge_0_1_999_20261228_120000"
                pdir.mkdir()
                bst_tmp = pathlib.Path(td) / "bst1_0_1_999.txt"
                bst_tmp.write_text("BST1|1|10|1|0|0|100|0|0|OldPlayer\n", encoding="utf-8")
                with tarfile.open(pdir / "store_backup.tar.gz", "w:gz") as tf:
                    tf.add(bst_tmp, arcname="bst1_0_1_999.txt")
                listing = adm.get_backups_list()
                by_name = {x["name"]: x for x in listing["backups"]}
                self.assertEqual(by_name["purge_0_1_999_20261228_120000"]["kind"], "purge")
                self.assertEqual(by_name["purge_0_1_999_20261228_120000"]["player_name"], "OldPlayer")
                self.assertEqual(by_name[bname]["kind"], "mapvote")
                self.assertTrue(by_name[bname]["has_mapvote"])
            finally:
                adm.BACKUPS_DIR = orig_bk
                adm.MAPVOTE_FILE = orig_mv
                adm.STORE_DIR = orig_store

    def test_mapvote_manager_scan_save_and_validation(self):
        with tempfile.TemporaryDirectory() as td:
            orig_mv = adm.MAPVOTE_FILE
            orig_off = adm.MAPS_OFFICIAL_DIR
            orig_add = adm.MAPS_ADDON_DIR
            orig_bk = adm.BACKUPS_DIR
            try:
                mv = pathlib.Path(td) / "mapvote.cfg"
                off = pathlib.Path(td) / "maps_off"
                add = pathlib.Path(td) / "maps_add"
                bk = pathlib.Path(td) / "backups"
                off.mkdir(); add.mkdir(); bk.mkdir()
                (off / "osprey.bsp").write_bytes(b"")
                (off / "hl_c01_a1.bsp").write_bytes(b"")
                (add / "aomdc_start.bsp").write_bytes(b"")
                mv.write_text("addvotemap osprey\naddvotemap ghost_map\n", encoding="utf-8")
                adm.MAPVOTE_FILE = str(mv)
                adm.MAPS_OFFICIAL_DIR = str(off)
                adm.MAPS_ADDON_DIR = str(add)
                adm.BACKUPS_DIR = str(bk)
                payload = adm.get_mapvote_manager_payload(
                    web.classify_map, web.parse_mapvote_cfg, {"osprey": 7}
                )
                self.assertEqual(payload["enabled_count"], 2)
                self.assertEqual(payload["disk_count"], 3)
                self.assertEqual(payload["missing_count"], 2)
                self.assertEqual(payload["orphan_count"], 1)
                by_name = {x["name"]: x for x in payload["maps"]}
                self.assertTrue(by_name["ghost_map"]["missing_bsp"])
                self.assertEqual(by_name["osprey"]["play_count"], 7)
                # Reject invalid map name and empty list
                self.assertEqual(adm.save_mapvote_maps([])[0], 400)
                self.assertEqual(adm.save_mapvote_maps(["../evil"])[0], 400)
                code, sres = adm.save_mapvote_maps(["osprey", "hl_c01_a1", "osprey"])
                self.assertEqual(code, 200)
                self.assertEqual(sres["count"], 2)
                txt = mv.read_text(encoding="utf-8")
                self.assertEqual(txt, "addvotemap osprey\naddvotemap hl_c01_a1\n")
                self.assertNotIn("\r", txt)
                self.assertTrue(sres["backup"].startswith("mapvote_web_"))
            finally:
                adm.MAPVOTE_FILE = orig_mv
                adm.MAPS_OFFICIAL_DIR = orig_off
                adm.MAPS_ADDON_DIR = orig_add
                adm.BACKUPS_DIR = orig_bk

    def test_player_chat_history_parses_say_team_and_cmds(self):
        with tempfile.TemporaryDirectory() as td:
            orig_logs = adm.LOGS_DIR
            try:
                adm.LOGS_DIR = td
                lp = pathlib.Path(td) / "2026-12-28.log"
                lp.write_text(
                    'L 28/12/2026 - 10:00:00: Started map "osprey"\n'
                    'L 28/12/2026 - 10:01:00: "Alice<1><STEAM_0:0:123><player>" say "!xp"\n'
                    'L 28/12/2026 - 10:02:00: "Alice<1><STEAM_0:0:123><player>" say "这图真刺激"\n'
                    'L 28/12/2026 - 10:03:00: "Alice<1><STEAM_0:0:123><player>" say_team "掩护我"\n'
                    'L 28/12/2026 - 10:04:00: "Bob<2><STEAM_0:1:456><player>" say "别人的话"\n',
                    encoding="utf-8",
                )
                code, body = adm.get_player_chat_history("STEAM_0:0:123")
                self.assertEqual(code, 200)
                self.assertEqual(body["total"], 3)
                self.assertEqual(body["chat_count"], 2)
                self.assertEqual(body["messages"][0]["text"], "掩护我")
                self.assertTrue(body["messages"][0]["team"])
                self.assertEqual(body["messages"][0]["map"], "osprey")
                self.assertTrue(body["messages"][2]["is_cmd"])
                self.assertEqual(adm.get_player_chat_history("bad_id")[0], 400)
            finally:
                adm.LOGS_DIR = orig_logs

    def test_event_rates_strict_integer_and_persistence(self):
        with tempfile.TemporaryDirectory() as td:
            orig_store = adm.STORE_DIR
            orig_file = adm.WEB_EVENT_RATES_FILE
            try:
                adm.STORE_DIR = td
                adm.WEB_EVENT_RATES_FILE = str(pathlib.Path(td) / "web_event_rates.cfg")
                # Default when missing is 2x disabled
                d0 = adm.load_event_rates()
                self.assertFalse(d0["xp_enabled"])
                self.assertEqual(d0["xp_mult"], 2)
                self.assertFalse(d0["gold_enabled"])
                self.assertEqual(d0["gold_mult"], 2)
                # Reject non-integers and out-of-range
                for bad in (1.5, "2.5", 0, 11, -2, True, "abc"):
                    self.assertEqual(adm.save_event_rates(True, bad, False, 2)[0], 400)
                    self.assertEqual(adm.save_event_rates(False, 2, True, bad)[0], 400)
                code, res = adm.save_event_rates(True, 3, True, 2)
                self.assertEqual(code, 200)
                self.assertEqual(res["rates"]["xp_mult"], 3)
                self.assertEqual(res["rates"]["gold_mult"], 2)
                raw = pathlib.Path(adm.WEB_EVENT_RATES_FILE).read_text(encoding="utf-8")
                self.assertEqual(raw, "RATES1|1|3|1|2|1\n")
                self.assertNotIn("\r", raw)
                loaded = adm.load_event_rates()
                self.assertTrue(loaded["xp_enabled"])
                self.assertEqual(loaded["xp_mult"], 3)
                self.assertEqual(loaded["rev"], 1)
            finally:
                adm.STORE_DIR = orig_store
                adm.WEB_EVENT_RATES_FILE = orig_file

    def test_auto_announce_cfg_save_load_and_limits(self):
        with tempfile.TemporaryDirectory() as td:
            orig_store = adm.STORE_DIR
            orig_file = adm.WEB_AUTO_ANN_FILE
            try:
                adm.STORE_DIR = td
                adm.WEB_AUTO_ANN_FILE = str(pathlib.Path(td) / "web_auto_announce.cfg")
                d0 = adm.load_auto_announce_cfg()
                self.assertTrue(d0["using_default"])
                self.assertEqual(d0["interval"], 80)
                self.assertEqual(adm.save_auto_announce_cfg(True, 10, ["hi"])[0], 400)
                self.assertEqual(adm.save_auto_announce_cfg(True, 60, ["", "  "])[0], 400)
                code, res = adm.save_auto_announce_cfg(True, 45, ["[提示] 测试一\n换行", "[提示] 测试二"])
                self.assertEqual(code, 200)
                self.assertFalse(res["cfg"]["using_default"])
                self.assertEqual(res["cfg"]["interval"], 45)
                loaded = adm.load_auto_announce_cfg()
                self.assertEqual(len(loaded["tips"]), 2)
                self.assertNotIn("\n", loaded["tips"][0])
                raw = pathlib.Path(adm.WEB_AUTO_ANN_FILE).read_text(encoding="utf-8")
                self.assertNotIn("\r", raw)
            finally:
                adm.STORE_DIR = orig_store
                adm.WEB_AUTO_ANN_FILE = orig_file

    def test_site_announcements_cfg_save_and_load(self):
        with tempfile.TemporaryDirectory() as td:
            orig_file = adm.ANNOUNCEMENTS_FILE
            try:
                adm.ANNOUNCEMENTS_FILE = str(pathlib.Path(td) / "web_announcements.json")
                code, res = adm.save_site_announcements_cfg(
                    {"title": "欢迎测试", "updated_at": "2026-12-28", "items": ["第一条"]},
                    [{"date": "2026-12-28", "tag": "活动", "title": "周末双倍", "items": ["双倍经验与金币"]}],
                )
                self.assertEqual(code, 200)
                got = adm.get_site_announcements_cfg({"pinned": {}, "changelog": [{"date": "2026-12-01", "title": "旧"}]})
                self.assertEqual(got["pinned"]["title"], "欢迎测试")
                self.assertEqual(len(got["custom_changelog"]), 1)
                self.assertEqual(len(got["builtin_changelog"]), 1)
                self.assertEqual(adm.save_site_announcements_cfg({"title": "", "items": ["x"]}, [])[0], 400)
            finally:
                adm.ANNOUNCEMENTS_FILE = orig_file

    def test_resolve_admin_steam_names_local_universe_and_remote_cache(self):
        self.assertIn("<th>Steam 昵称</th>", adm.ADMIN_HTML)
        self.assertEqual(adm._extract_steam_name_from_html("<h1>Demo_Nick</h1>"), "Demo_Nick")
        self.assertEqual(
            adm._extract_steam_name_from_html("<steamID><![CDATA[XmlNick]]></steamID>"),
            "XmlNick",
        )
        with tempfile.TemporaryDirectory() as td:
            orig_store = adm.STORE_DIR
            try:
                adm.STORE_DIR = td
                with adm._steam_name_lock:
                    adm._steam_name_cache.clear()
                # Store has STEAM_0 file while admins.txt lists STEAM_1
                (pathlib.Path(td) / "bst1_0_1_93085308.txt").write_text(
                    "BST1|STEAM_0:1:93085308|10|2|1|0|100|60|0|StoreNick\n",
                    encoding="utf-8",
                )
                roles = {
                    "STEAM_0:1:1000": "owner",
                    "STEAM_1:1:93085308": "admin",
                    "STEAM_1:0:65478176": "admin",
                }
                online = [{"steamid": "STEAM_0:1:1000", "name": "LiveOwner"}]
                with patch.object(adm, "_fetch_remote_steam_name", return_value="RemoteNick") as m_rem:
                    names = adm.resolve_admin_steam_names(roles, online_players=online)
                    self.assertEqual(names["STEAM_0:1:1000"], "LiveOwner")
                    self.assertEqual(names["STEAM_1:1:93085308"], "StoreNick")
                    self.assertEqual(names["STEAM_1:0:65478176"], "RemoteNick")
                    self.assertEqual(m_rem.call_count, 1)
                    # Second call hits cache without another remote fetch
                    names2 = adm.resolve_admin_steam_names(roles, online_players=online)
                    self.assertEqual(names2["STEAM_1:0:65478176"], "RemoteNick")
                    self.assertEqual(m_rem.call_count, 1)
            finally:
                adm.STORE_DIR = orig_store


if __name__ == "__main__":
    unittest.main()
