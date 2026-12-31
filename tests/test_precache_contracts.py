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


if __name__ == "__main__":
    unittest.main()
