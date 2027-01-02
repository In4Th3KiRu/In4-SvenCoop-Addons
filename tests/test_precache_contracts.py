import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLUGINS = ROOT / "plugins"


class PrecacheContractsTest(unittest.TestCase):
    def test_server_fun_events_precaches_dynamic_entities(self):
        src = (PLUGINS / "ServerFunEvents.as").read_text(encoding="utf-8")
        for ent in ("monster_headcrab", "item_healthkit", "item_battery", "ammo_buckshot", "ammo_556"):
            self.assertIn(f'g_Game.PrecacheOther("{ent}")', src)

    def test_roll_the_dice_precaches_headcrab(self):
        src = (PLUGINS / "RollTheDice.as").read_text(encoding="utf-8")
        self.assertIn('g_Game.PrecacheOther("monster_headcrab")', src)

    def test_buymenu_english_fallback_menus_are_ascii(self):
        src = (PLUGINS / "BuyMenu.as").read_text(encoding="utf-8")
        for sym in (
            "g_menuRootEn", "g_menuGunsEn", "g_menuHeavyEn", "g_menuGearEn",
            "g_menuModEn", "g_menuCso1En", "g_menuCso2En", "g_menuIns2En",
            "ModMenuCallback", "UseEnglishMenu", "$i_sdiv_active",
        ):
            self.assertIn(sym, src)
        self.assertIn('arg1 == "cn"', src)
        self.assertIn('arg1 == "en"', src)
        # Verify ItemNameEn block is strictly ASCII
        start = src.index("string ItemNameEn(")
        end = src.index("void BuildMenus()", start)
        block = src[start:end]
        self.assertTrue(all(ord(ch) < 128 for ch in block), "ItemNameEn must be pure ASCII")
        # Verify ALL English fallback menus are strictly ASCII and free of GoldSrc color escapes
        en_ranges = (
            ("@g_menuRootEn = CTextMenu(", "g_menuGearEn.Register();"),
            ("@g_menuModEn = CTextMenu(", "g_menuModEn.Register();"),
            ("@g_menuCso1En = CTextMenu(", "g_menuCso2En.Register();"),
            ("@g_menuIns2En = CTextMenu(", "g_menuIns2En.Register();"),
        )
        for begin_marker, end_marker in en_ranges:
            en_start = src.index(begin_marker)
            en_end = src.index(end_marker, en_start) + len(end_marker)
            en_block = src[en_start:en_end]
            self.assertTrue(all(ord(ch) < 128 for ch in en_block), f"{begin_marker} must be pure ASCII")
            for esc in ("\\\\y", "\\\\w", "\\\\r", "\\\\d"):
                self.assertNotIn(esc, en_block, f"{begin_marker} must not contain color escape {esc}")

        # Verify Chinese Mod Weapons submenu stays under 460 UTF-8 bytes and avoids banned glyphs
        mod_start = src.index("@g_menuMod = CTextMenu(")
        mod_end = src.index("g_menuMod.Register();", mod_start) + len("g_menuMod.Register();")
        mod_block = src[mod_start:mod_end]
        self.assertLess(len(mod_block.encode("utf-8")), 460, "g_menuMod must stay under 460 UTF-8 bytes")
        self.assertNotIn("★", mod_block)

        # Verify [Mod Weapons] is placed before [Gear] in both CN and EN root menus
        cn_root = src[src.index("@g_menuRoot = CTextMenu("):src.index("g_menuRoot.Register();")]
        self.assertLess(cn_root.index("[第三方军械库]"), cn_root.index("补给与装备"))
        en_root = src[src.index("@g_menuRootEn = CTextMenu("):src.index("g_menuRootEn.Register();")]
        self.assertLess(en_root.index("[Mod Weapons]"), en_root.index("Gear, Ammo & Packs"))

        # Verify RootMenuCallback dispatches by pItem.m_szName (pagination-safe)
        cb_start = src.index("void RootMenuCallback(")
        cb_end = src.index("void ModMenuCallback(", cb_start)
        cb_block = src[cb_start:cb_end]
        self.assertIn("pItem.m_szName", cb_block)
        self.assertNotIn("iSlot == 8", cb_block)
        self.assertNotIn("iSlot == 9", cb_block)


if __name__ == "__main__":
    unittest.main()
