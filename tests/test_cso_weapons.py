"""Offline contract tests for the curated 16-weapon CSO pack and plugin integration."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGINS = ROOT / "plugins"
CSO_SCRIPTS = ROOT / "cso_pack" / "scripts"

SELECTED_WEAPONS = [
    "weapon_dualsword",
    "weapon_thanatos9",
    "weapon_janus9",
    "weapon_desperado",
    "weapon_bloodhunter",
    "weapon_gunkata",
    "weapon_skull11",
    "weapon_volcano",
    "weapon_crow3",
    "weapon_ethereal",
    "weapon_plasmagun",
    "weapon_augex",
    "weapon_buffak",
    "weapon_svdex",
    "weapon_aeolis",
    "weapon_m134hero",
]

VANILLA_AMMOS = {
    "", "9mm", "357", "buckshot", "556", "m40a1", "bolts",
    "rockets", "uranium", "ARgrenades", "sporeclip", "Snarks",
    "Hand Grenade", "Satchel Charge", "Trip Mine", "Hornets",
}


class CsoWeaponsContractTest(unittest.TestCase):
    def test_cso_scripts_zero_custom_ammo_and_redlines(self):
        if not CSO_SCRIPTS.is_dir():
            self.skipTest("cso_pack/scripts not included in public export")
        as_files = sorted(CSO_SCRIPTS.rglob("*.as"))
        self.assertEqual(len(as_files), 22)

        for f in as_files:
            raw = f.read_bytes()
            self.assertNotIn(b"\r\n", raw, f"CRLF detected in {f}")
            txt = raw.decode("utf-8")

            for m in re.finditer(r"g_ItemRegistry\.RegisterWeapon\s*\(([^)]+)\)", txt):
                args = [a.strip().strip('"') for a in m.group(1).split(",")]
                for idx in (2, 3):
                    if idx < len(args) and args[idx]:
                        self.assertIn(args[idx], VANILLA_AMMOS, f"Non-vanilla ammo {args[idx]} in {f.name}")

            for m in re.finditer(r"(?:hudParams|m_hudParams\w*)\.channel\s*=\s*(\d+)\s*;", txt):
                self.assertGreater(int(m.group(1)), 4, f"HUD channel conflict in {f.name}")

            self.assertNotIn("$s_", txt, f"$s_* string keyvalue in {f.name}")
            self.assertNotIn("m_flEffectSpeed", txt, f"m_flEffectSpeed touched in {f.name}")
            self.assertNotIn("SetMaxSpeedOverride", txt, f"SetMaxSpeedOverride in {f.name}")

        common = (CSO_SCRIPTS / "custom_weapons" / "cso" / "csocommon.as").read_text(encoding="utf-8")
        self.assertIn("bUseDroppedItemEffect\t\t= false;", common)

        base = (CSO_SCRIPTS / "custom_weapons" / "cso" / "csobaseweapon.as").read_text(encoding="utf-8")
        self.assertIn("HasKeyvalue( cso::KVN_CSO_HAS_SHIELD )", base)

        loader = (CSO_SCRIPTS / "plugins" / "CsoWeapons.as").read_text(encoding="utf-8")
        loader_code = "\n".join(line for line in loader.splitlines() if not line.strip().startswith("//"))
        self.assertNotIn("ReadCSOPlayerModels", loader_code)
        self.assertNotIn("PlayerSpawn", loader_code)
        for w in SELECTED_WEAPONS:
            self.assertIn(f"weapon_{w.removeprefix('weapon_')}", loader_code)

        # Ensure CsoWeapons.as is NOT placed in plugins/ root (avoids incomplete public export)
        self.assertFalse((PLUGINS / "CsoWeapons.as").exists())

    def test_plugins_integrate_all_16_cso_weapons(self):
        wm = (PLUGINS / "WeaponMastery.as").read_text(encoding="utf-8")
        xp = (PLUGINS / "PlayerXP.as").read_text(encoding="utf-8")
        bm = (PLUGINS / "BuyMenu.as").read_text(encoding="utf-8")
        cf = (PLUGINS / "CombatFeedback.as").read_text(encoding="utf-8")

        for w in SELECTED_WEAPONS:
            self.assertIn(f'"{w}"', wm, f"{w} missing in WeaponMastery.as")
            self.assertIn(f'"{w}"', xp, f"{w} missing in PlayerXP.as")
            self.assertIn(f'"{w}"', bm, f"{w} missing in BuyMenu.as")

        # Key safety guards for uid == -1 custom weapons
        self.assertIn("IsCustomWeapon(state.name)", wm)
        self.assertIn("if(uid>=0) AwDamage(p,data,s,hit,m,dist);", wm)
        self.assertIn("else CustomAwDamage(p,data,s,hit,m,dist);", wm)
        self.assertIn("GroupAwakenRank", wm)
        self.assertIn("GroupAwakenOverflow", wm)
        self.assertIn("customPctGate", wm)
        self.assertIn("(skill == 5 && (s.weapon == \"weapon_m249\" || uid < 0))", wm)
        self.assertIn('"Resonance AW"', wm)
        self.assertIn("if(uid>=0 && LiveU(data,uid)) ImpactU(p,data,hit,m);", wm)
        self.assertIn("s.uid<0 && s.skill>=0", cf)
        wm_raw = (PLUGINS / "WeaponMastery.as").read_bytes()
        self.assertNotIn(b"\r\n", wm_raw)
        self.assertIsNone(re.search(r'"\$s_', wm))

        # Lv.100 max-mastery combat stat boosts (melee 300% speed / 500% reach; ranged 200% clip / 200% ROF / 300% reload)
        for sym in ("$i_wm_cmax", "SyncCustomMaxMask", "CustomClipCap", "ShortenBy"):
            self.assertIn(sym, wm)

        if CSO_SCRIPTS.is_dir():
            cso_base = (CSO_SCRIPTS / "custom_weapons" / "cso" / "csobaseweapon.as").read_text(encoding="utf-8")
            self.assertIn("bool IsMasteryMaxed( int iSkill )", cso_base)
            self.assertIn('HasKeyvalue( "$i_wm_cmax" )', cso_base)

            ds = (CSO_SCRIPTS / "custom_weapons" / "cso" / "weapon_dualsword.as").read_text(encoding="utf-8")
            self.assertIn("float flSpd = IsMasteryMaxed(0) ? 3.0f : 1.0f;", ds)
            self.assertIn("if( IsMasteryMaxed(0) ) flRange *= 5.0f;", ds)

            t9 = (CSO_SCRIPTS / "custom_weapons" / "cso" / "weapon_thanatos9.as").read_text(encoding="utf-8")
            self.assertIn("float flRad = CSOW_RADIUS1 * (bMax ? 5.0f : 1.0f);", t9)
            self.assertIn("0.085f / (IsMasteryMaxed(0) ? 3.0f : 1.0f)", t9)

            j9 = (CSO_SCRIPTS / "custom_weapons" / "cso" / "weapon_janus9.as").read_text(encoding="utf-8")
            self.assertIn("float flMult = IsMasteryMaxed(0) ? 5.0f : 1.0f;", j9)
            self.assertIn("CSOW_TIME_DELAY_HIT / (IsMasteryMaxed(0) ? 3.0f : 1.0f)", j9)

            m134 = (CSO_SCRIPTS / "custom_weapons" / "cso" / "weapon_m134hero.as").read_text(encoding="utf-8")
            self.assertIn("if( IsMasteryMaxed(5) ) flDerSpeed *= 0.5f;", m134)

            gk = (CSO_SCRIPTS / "custom_weapons" / "cso" / "weapon_gunkata.as").read_text(encoding="utf-8")
            self.assertIn("if( v < 0 ) v = -v;", gk)

            crow = (CSO_SCRIPTS / "custom_weapons" / "cso" / "includes" / "csobaseweapon-crow.as").read_text(encoding="utf-8")
            self.assertIn("IsMasteryMaxed(2) ? (CSOW_MAX_CLIP * 2) : CSOW_MAX_CLIP", crow)
            self.assertIn("float flRSpd = IsMasteryMaxed(2) ? 3.0f : 1.0f;", crow)

        # BuyMenu CSO menus stay strictly under 460 UTF-8 bytes and avoid banned glyphs
        self.assertIn("g_csoItems", bm)
        self.assertIn('"!cso"', bm)
        cso_items = re.findall(
            r'g_csoItems\.insertLast\(ShopItem\("([^"]+)",\s*"([^"]+)",\s*"([^"]+)",\s*(\d+),\s*(\d+)',
            bm,
        )
        self.assertEqual(len(cso_items), 17)  # 16 weapons + csoall pack

        for cat_num, title in ((10, "=== CSO军械库 1/2 (!cso) ===\n"), (11, "=== CSO军械库 2/2 (!cso) ===\n")):
            body = title
            for item_id, name, ent, price, cat in cso_items:
                if int(cat) == cat_num:
                    pf = "\\r" if item_id == "csoall" else "\\w"
                    body += f"{pf}{name} \\y${price}\\w\n"
            if cat_num == 10:
                body += "\\y下一页 (步枪/狙/机枪/全套)\\w\n"
            self.assertLess(len(body.encode("utf-8")), 460, f"CSO menu page {cat_num} too large")
            self.assertNotIn("★", body)


if __name__ == "__main__":
    unittest.main()
