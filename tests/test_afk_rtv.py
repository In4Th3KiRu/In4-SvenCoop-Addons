import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGINS = ROOT / "plugins"


class AfkRtvAndFunnelTest(unittest.TestCase):
    def test_afk_detector_contracts_and_red_lines(self):
        path = PLUGINS / "AfkDetector.as"
        raw = path.read_bytes()
        self.assertNotIn(b"\r\n", raw, "AfkDetector.as must use pure LF line endings")
        src = raw.decode("utf-8")

        self.assertIn("const int   AFK_DEFAULT_TIMEOUT = 120;", src)
        for btn in ("IN_FORWARD", "IN_BACK", "IN_MOVELEFT", "IN_MOVERIGHT", "IN_JUMP", "IN_DUCK", "IN_ATTACK", "IN_ATTACK2", "IN_USE", "IN_RELOAD"):
            self.assertIn(btn, src)
        self.assertIn("p.IsAlive() && !p.GetObserver().IsObserver()", src)
        self.assertIn('kv.SetKeyvalue("$i_afk_status", status);', src)
        self.assertIn('kv.SetKeyvalue("$i_afk_sec", sec);', src)
        self.assertIn('cmd == "!afk"', src)

        # Engine red lines from DECISIONS.md
        self.assertNotIn("$s_", src)
        self.assertNotIn("HudMessage", src)
        self.assertNotIn("CTextMenu", src)
        self.assertNotIn("m_flEffectSpeed", src)
        self.assertNotIn(".Exists()", src)
        self.assertNotIn("★", src)

        # OnSpawn / OnKilled must NOT reset lastActiveTime
        spawn_block = src[src.index("HookReturnCode OnSpawn("):src.index("HookReturnCode OnKilled(")]
        killed_block = src[src.index("HookReturnCode OnKilled("):src.index("HookReturnCode OnPreThink(")]
        self.assertNotIn("st.lastActiveTime  = now", spawn_block)
        self.assertNotIn("st.lastActiveTime  = now", killed_block)

    def test_rockthevote_consumes_afk_keys_and_excludes_afks(self):
        path = PLUGINS / "RockTheVote" / "RockTheVote.as"
        raw = path.read_bytes()
        self.assertNotIn(b"\r\n", raw, "RockTheVote.as must use pure LF line endings")
        src = raw.decode("utf-8")

        self.assertIn('pkv.HasKeyvalue("$i_afk_status")', src)
        self.assertIn('pkv.HasKeyvalue("$i_afk_sec")', src)
        self.assertIn("int getAfkPlayerCount()", src)
        self.assertIn("已排除 ", src)
        self.assertNotIn(".Exists()", src)

        try_rtv = src[src.index("int tryRtv("):src.index("int unRtv(")]
        self.assertIn("loadCrossPluginAfkState();", try_rtv)
        self.assertIn('pkv.SetKeyvalue("$i_afk_status", 0);', try_rtv)
        self.assertIn('pkv.SetKeyvalue("$i_afk_sec", 0);', try_rtv)

    def test_playerxp_optional_funnel_toggle(self):
        path = PLUGINS / "PlayerXP.as"
        raw = path.read_bytes()
        self.assertNotIn(b"\r\n", raw, "PlayerXP.as must use pure LF line endings")
        src = raw.decode("utf-8")

        self.assertIn('const string NO_XP_FUNNEL_FILE = "scripts/plugins/store/pxp_no_funnel.txt";', src)
        self.assertIn('CCVar("xp_funnel", 1,', src)
        self.assertIn("bool IsXpFunnelEnabled()", src)

        add_block = src[src.index("void AddXPWithFunnel("):src.index("void AddFragsSafe(")]
        self.assertIn("if (!IsXpFunnelEnabled())", add_block)
        self.assertIn("GrantXP(p, d, totalGained, false);", add_block)

        drain_block = src[src.index("void DrainPool("):src.index("HookReturnCode OnMonsterKilled(")]
        self.assertIn("if (!IsXpFunnelEnabled())", drain_block)
        self.assertIn("d.pool = 0;", drain_block)


if __name__ == "__main__":
    unittest.main()
