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

        # Solo pass-through, multiplayer countdown, arrival broadcast, all-arrived acceleration
        self.assertIn("if (!IsEnabled() || connectedCount <= 1)", src)
        self.assertIn("已到达换图点", src)
        self.assertIn("AccelerateIfAllArrived", src)
        self.assertIn("g_remainingSec = CLD_ALL_READY_DELAY;", src)

        # AFK integration via AfkDetector's $i_afk_status
        self.assertIn('kv.HasKeyvalue("$i_afk_status")', src)
        self.assertIn('kv.GetKeyvalue("$i_afk_status").GetInteger() == 1', src)

        # Admin-only !cd commands, no player !wait / !go commands
        self.assertIn("g_PlayerFuncs.AdminLevel(p) < ADMIN_YES", src)
        for sub in ('sub == "status"', 'sub == "now"', 'sub == "cancel"', 'sub == "add"', 'sub == "delay"', 'sub == "on"', 'sub == "off"'):
            self.assertIn(sub, src)
        self.assertNotIn('"!wait"', src)
        self.assertNotIn('"!go"', src)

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
