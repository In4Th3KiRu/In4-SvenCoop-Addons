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
        for sym in ("g_menuRootEn", "g_menuGunsEn", "g_menuHeavyEn", "g_menuGearEn", "UseEnglishMenu", "$i_sdiv_active"):
            self.assertIn(sym, src)
        self.assertIn('arg1 == "cn"', src)
        self.assertIn('arg1 == "en"', src)
        # Verify ItemNameEn block is strictly ASCII
        start = src.index("string ItemNameEn(")
        end = src.index("void BuildMenus()", start)
        block = src[start:end]
        self.assertTrue(all(ord(ch) < 128 for ch in block), "ItemNameEn must be pure ASCII")
        # Verify g_menuRootEn menu entries are strictly ASCII
        en_start = src.index("@g_menuRootEn = CTextMenu(")
        en_end = src.index("g_menuGearEn.Register();", en_start)
        en_block = src[en_start:en_end]
        self.assertTrue(all(ord(ch) < 128 for ch in en_block), "English fallback menus must be pure ASCII")


if __name__ == "__main__":
    unittest.main()
