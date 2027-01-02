import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGINS = ROOT / "plugins"


class ChangelevelDelayTest(unittest.TestCase):
    def test_changelevel_delay_contracts_and_red_lines(self):
        path = PLUGINS / "ChangelevelDelay.as"
        raw = path.read_bytes()
        self.assertNotIn(b"\r\n", raw, "ChangelevelDelay.as must use pure LF line endings")
        src = raw.decode("utf-8")

        # Confirmed constants & countdown behavior
        self.assertIn("const int   CLD_DEFAULT_DELAY   = 50;", src)
        self.assertIn("const int   CLD_ALL_READY_DELAY = 3;", src)
        self.assertIn('const string CLD_PROXY_CLASS    = "info_cld_proxy";', src)

        # Wraps both trigger_changelevel and game_end with proxy entity
        self.assertIn('FindEntityByClassname(ent, "trigger_changelevel")', src)
        self.assertIn('FindEntityByClassname(ent, "game_end")', src)
        self.assertIn('RegisterCustomEntity("CldProxy", CLD_PROXY_CLASS)', src)
        self.assertIn("void Use(CBaseEntity@ pActivator, CBaseEntity@ pCaller, USE_TYPE useType, float flValue)", src)

        # Solo pass-through, game_end default pass-through, multiplayer countdown, arrival broadcast, all-arrived acceleration
        self.assertIn("if (!IsEnabled() || connectedCount <= 1 || (t.isGameEnd && !IsGameEndDelayed()))", src)
        self.assertIn('CCVar("delay_game_end", 0,', src)
        self.assertIn("if (IsGameEndDelayed())", src)
        self.assertIn("if (!g_countdownActive && IsGameEndDelayed() && !g_gameEndScanned)", src)
        self.assertIn("已到达换图点", src)
        self.assertIn("AccelerateIfAllArrived", src)
        self.assertIn("g_remainingSec = CLD_ALL_READY_DELAY;", src)

        # Non-spot trigger messaging must not suggest !goto when there is no trigger spot
        self.assertIn("if (g_hasTriggerSpot)", src)
        trigger_start = src.index("void TriggerTarget(")
        trigger_end = src.index("void CountdownTick(", trigger_start)
        trigger_block = src[trigger_start:trigger_end]
        self.assertIn("if (g_hasTriggerSpot)", trigger_block)
        else_idx = trigger_block.index("        else\n        {\n")
        self.assertNotIn("!goto", trigger_block[else_idx:])

        # AFK integration via AfkDetector's $i_afk_status
        self.assertIn('kv.HasKeyvalue("$i_afk_status")', src)
        self.assertIn('kv.GetKeyvalue("$i_afk_status").GetInteger() == 1', src)

        # Player !go / !skip ready commands handled before admin check
        say_start = src.index("HookReturnCode OnClientSay(")
        say_end = src.index("HookReturnCode OnLeave(", say_start)
        say_block = src[say_start:say_end]
        go_pos = say_block.index('"!go"')
        skip_pos = say_block.index('"!skip"')
        admin_pos = say_block.index("g_PlayerFuncs.AdminLevel(p) < ADMIN_YES")
        self.assertLess(go_pos, admin_pos)
        self.assertLess(skip_pos, admin_pos)
        self.assertIn("RecordPlayerReady(p);", say_block)
        self.assertNotIn('"!wait"', src)

        # Admin-only !cd commands including gameend toggle
        self.assertIn("g_PlayerFuncs.AdminLevel(p) < ADMIN_YES", src)
        for sub in ('sub == "status"', 'sub == "now"', 'sub == "cancel"', 'sub == "add"', 'sub == "delay"', 'sub == "gameend"', 'sub == "on"', 'sub == "off"'):
            self.assertIn(sub, src)

        # Pure ASCII HUD_PRINTCENTER
        pc_start = src.index("void PrintCenterStatus(")
        pc_end = src.index("void BroadcastCountdownMilestone(", pc_start)
        pc_block = src[pc_start:pc_end]
        self.assertIn("HUD_PRINTCENTER", pc_block)
        self.assertTrue(all(ord(ch) < 128 for ch in pc_block), "PrintCenterStatus must be pure ASCII")

        # Engine red lines from DECISIONS.md
        self.assertNotIn("$s_", src)
        self.assertNotIn("HudMessage", src)
        self.assertNotIn("CTextMenu", src)
        self.assertNotIn("m_flEffectSpeed", src)
        self.assertNotIn(".Exists()", src)
        self.assertNotIn("★", src)


if __name__ == "__main__":
    unittest.main()
