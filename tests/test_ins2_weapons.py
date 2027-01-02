"""Offline contract tests for the curated 3-weapon INS2 pack and plugin integration."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGINS = ROOT / "plugins"
INS2_SCRIPTS = ROOT / "ins2_pack" / "scripts"

SELECTED_INS2 = [
    "weapon_ins2mp5sd",
    "weapon_ins2saiga12",
    "weapon_ins2pzschreck",
]


class Ins2WeaponsContractTest(unittest.TestCase):
    def test_ins2_scripts_zero_custom_ammo_and_redlines(self):
        if not INS2_SCRIPTS.is_dir():
            self.skipTest("ins2_pack/scripts not included in public export")
        as_files = sorted(INS2_SCRIPTS.rglob("*.as"))
        self.assertEqual(len(as_files), 6)

        for f in as_files:
            raw = f.read_bytes()
            self.assertNotIn(b"\r\n", raw, f"CRLF detected in {f}")
            txt = raw.decode("utf-8")
            code_only = "\n".join(line for line in txt.splitlines() if not line.strip().startswith("//"))

            for m in re.finditer(r"params\.channel\s*=\s*(\d+)\s*;", code_only):
                self.assertGreater(int(m.group(1)), 4, f"HUD channel conflict in {f.name}")

            self.assertNotIn("$s_", code_only, f"$s_* keyvalue in {f.name}")
            self.assertNotIn("m_flEffectSpeed", code_only, f"m_flEffectSpeed touched in {f.name}")
            self.assertNotIn("SetMaxSpeedOverride", code_only, f"SetMaxSpeedOverride in {f.name}")
            self.assertNotIn("HudMessage", code_only, f"HudMessage in {f.name}")

        base = (INS2_SCRIPTS / "maps" / "ins2" / "base.as").read_text(encoding="utf-8")
        self.assertIn("bool ShouldUseCustomAmmo = false;", base)

        loader = (INS2_SCRIPTS / "plugins" / "Ins2Weapons.as").read_text(encoding="utf-8")
        loader_code = "\n".join(line for line in loader.splitlines() if not line.strip().startswith("//"))
        self.assertNotIn("BuyMenu", loader_code)
        self.assertFalse((PLUGINS / "Ins2Weapons.as").exists())

        # Lv.100 combat stat boosts
        self.assertIn("bool IsMasteryMaxed( int iSkill )", base)
        self.assertIn('HasKeyvalue( "$i_wm_cmax" )', base)
        pz = (INS2_SCRIPTS / "maps" / "ins2" / "explo" / "weapon_ins2pzschreck.as").read_text(encoding="utf-8")
        self.assertIn("IsMasteryMaxed(8) ? 0.2f : 0.4f", pz)

    def test_plugins_integrate_all_3_ins2_weapons(self):
        wm = (PLUGINS / "WeaponMastery.as").read_text(encoding="utf-8")
        xp = (PLUGINS / "PlayerXP.as").read_text(encoding="utf-8")
        bm = (PLUGINS / "BuyMenu.as").read_text(encoding="utf-8")
        br = (PLUGINS / "In4Bridge.as").read_text(encoding="utf-8")

        for w in SELECTED_INS2:
            self.assertIn(f'"{w}"', wm, f"{w} missing in WeaponMastery.as")
            self.assertIn(f'"{w}"', xp, f"{w} missing in PlayerXP.as")
            self.assertIn(f'"{w}"', bm, f"{w} missing in BuyMenu.as")

        self.assertIn('"proj_ins2pzschreck"', wm)
        self.assertIn('"proj_ins2pzschreck"', xp)
        self.assertIn("GroupAwakenRank", wm)
        self.assertIn("CustomAwDamage", wm)
        self.assertIn("else CustomAwDamage(p,data,s,hit,m,dist);", wm)
        self.assertIn('"Resonance AW"', wm)
        self.assertIn("g_ins2Items", bm)
        self.assertIn('"!ins2"', bm)
        self.assertIn("IN4_SHOP_ITEM_COUNT = 48;", br)

        ins_items = re.findall(
            r'g_ins2Items\.insertLast\(ShopItem\("([^"]+)",\s*"([^"]+)",\s*"([^"]+)",\s*(\d+),\s*(\d+)',
            bm,
        )
        self.assertEqual(len(ins_items), 3)
        menu_body = "=== INS2战术军械库 (!ins2) ===\n"
        for _, name, _, price, _ in ins_items:
            menu_body += f"\\w{name} \\y${price}\\w\n"
        menu_body += "\\y前往 CSO 军械库 (!cso)\\w\n"
        self.assertLess(len(menu_body.encode("utf-8")), 460)
        self.assertNotIn("★", menu_body)


if __name__ == "__main__":
    unittest.main()
