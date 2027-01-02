import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "ChatSounds.as"
CFG = ROOT / "plugins" / "cfg" / "ChatSounds.txt"


def parse_cfg(text: str):
    fastdl = []
    cache_only = []
    aliases = []
    section = None
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("//") or line.startswith("#"):
            continue
        if line == "[fastdl]":
            section = "fastdl"
            continue
        if line == "[cache_only]":
            section = "cache_only"
            continue
        if line == "[aliases]":
            section = "aliases"
            continue
        parts = line.split()
        assert len(parts) == 2, f"Invalid cfg line: {raw!r}"
        if section == "fastdl":
            fastdl.append((parts[0], parts[1]))
        elif section == "cache_only":
            cache_only.append((parts[0], parts[1]))
        elif section == "aliases":
            aliases.append((parts[0], parts[1]))
    return fastdl, cache_only, aliases


class ChatSoundsTest(unittest.TestCase):
    def test_plugin_line_endings_and_safety_rules(self):
        raw = PLUGIN.read_bytes()
        self.assertNotIn(b"\r\n", raw, "ChatSounds.as must use pure LF")
        src = raw.decode("utf-8")

        # No banned HUD / string KV / physics / star or emoji chars
        self.assertNotIn("HudMessage", src)
        self.assertNotIn("$s_", src)
        self.assertNotIn("m_flEffectSpeed", src)
        self.assertNotIn("★", src)
        for ch in src:
            self.assertLess(ord(ch), 0x1F000, f"Unexpected emoji char U+{ord(ch):X}")

    def test_plugin_audio_isolation_and_chat_contracts(self):
        src = PLUGIN.read_text(encoding="utf-8")
        self.assertIn("pParams.GetCommand()", src)
        self.assertNotIn("CLIENTSAY_NO", src)
        self.assertIn('g_EntityFuncs.Create("info_target"', src)
        self.assertIn("CHAN_STATIC", src)
        self.assertIn("g_SoundSystem.PlaySound(", src)
        self.assertIn("g_SoundSystem.StopSound(", src)
        self.assertIn("ATTN_NONE", src)
        self.assertIn("0.45f", src)
        self.assertIn("g_SoundSystem.PrecacheSound(e.path)", src)
        self.assertIn('g_Game.PrecacheGeneric("sound/" + e.path)', src)
        # Normal sound playback must NOT set ShouldHide = true
        m = re.search(r"PlayChatSound\(p, entry, pitch\);(.*?)return HOOK_CONTINUE;", src, re.S)
        self.assertIsNotNone(m)
        self.assertNotIn("ShouldHide", m.group(1))
        # Admin checks required for server-wide toggle/cd/cacheonly
        self.assertIn('sub == "toggle" && IsAdmin(p)', src)
        self.assertIn('sub == "cd" && IsAdmin(p)', src)
        self.assertIn('sub == "cacheonly" && IsAdmin(p)', src)

    def test_cfg_dual_pool_integrity(self):
        raw = CFG.read_bytes()
        self.assertNotIn(b"\r\n", raw, "ChatSounds.txt must use pure LF")
        text = raw.decode("utf-8")
        fastdl, cache_only, aliases = parse_cfg(text)

        self.assertGreaterEqual(len(fastdl), 150)
        self.assertLessEqual(len(fastdl), 200)
        self.assertEqual(len(fastdl) + len(cache_only), 1098)
        self.assertGreaterEqual(len(aliases), 25)

        seen_triggers = set()
        fastdl_triggers = set()
        paths = set()
        for trig, path in fastdl:
            self.assertNotIn(trig, seen_triggers, f"Duplicate trigger: {trig}")
            seen_triggers.add(trig)
            fastdl_triggers.add(trig)
            self.assertTrue(path.startswith("nullplay/chatsnd/"), path)
            self.assertTrue(path.endswith(".wav"), path)
            paths.add(path)

        for trig, path in cache_only:
            self.assertNotIn(trig, seen_triggers, f"Duplicate trigger: {trig}")
            seen_triggers.add(trig)
            self.assertTrue(path.startswith("nullplay/chatsnd/"), path)
            self.assertTrue(path.endswith(".wav"), path)
            paths.add(path)

        # Preserve exact Linux casing for the two uppercase WAV files
        self.assertIn("nullplay/chatsnd/dadadaREMIX.wav", paths)
        self.assertIn("nullplay/chatsnd/X.wav", paths)

        # Every Chinese alias must point to an existing Tier-1 [fastdl] trigger
        seen_aliases = set()
        for alias, target in aliases:
            self.assertNotIn(alias, seen_aliases, f"Duplicate alias: {alias}")
            seen_aliases.add(alias)
            self.assertIn(target, fastdl_triggers, f"Alias {alias} target {target} not in [fastdl]")


if __name__ == "__main__":
    unittest.main()
