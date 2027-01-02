"""Offline contract tests for LightFarm.as finite wave quotas and anti-chain-split limits."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class LightFarmLimitContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = (ROOT / "plugins" / "LightFarm.as").read_bytes()
        assert b"\r" not in raw, "CRLF detected in LightFarm.as"
        cls.src = raw.decode("utf8")

    def test_engine_red_lines(self):
        self.assertIsNone(re.search(r'"\$s_', self.src), "$s_* keyvalue is forbidden")
        self.assertNotIn(".Exists()", self.src, ".Exists() is forbidden in Sven Co-op 5.26")
        self.assertIn('kv.HasKeyvalue("$i_lf_seeded")', self.src)
        self.assertIn('kv.SetKeyvalue("$i_lf_seeded", 1)', self.src)

    def test_plan_b_constants_and_caps(self):
        for snippet in (
            "const float SITE_SECONDS = 35.0f;",
            "const float SITE_MERGE_RADIUS = 320.0f;",
            "const float SITE_COOLDOWN_RADIUS = 320.0f;",
            "const float SITE_COOLDOWN_SECONDS = 45.0f;",
            "const uint MAX_SPLITS = 6;",
            "const int SPLIT_CHILDREN = 2;",
            "const int BLOOD_MAX_ELITES = 15;",
            "const float CORPSE_SECONDS = 1.5f;",
            "int mode = 3;",
            "int previousMode=3,",
            "return players <= 2 ? 12 : (players <= 5 ? 18 : 24);",
            "return players <= 2 ? 8 : (players <= 5 ? 14 : 18);",
            "return mode == 3 ? 5 : (mode == 2 ? 3 : 2);",
            "return mode == 3 ? 18 : (mode == 2 ? 12 : 6);",
            "return mode == 3 ? 9 : (mode == 2 ? 6 : 3);",
        ):
            self.assertIn(snippet, self.src)

    def test_no_infinite_site_refresh_on_farm_kill(self):
        self.assertNotIn("own.site.expires =", self.src)
        self.assertIn("if (s.budget > 0) --s.budget;", self.src)
        self.assertIn("if (sites[i].budget <= 0 && sites[i].granted >= siteCap)", self.src)
        self.assertIn("AddSiteCooldown(sites[i].pos, now);", self.src)
        self.assertIn("if (InSiteCooldown(pos, now)) return;", self.src)

    def test_no_recursive_chain_splitting(self):
        self.assertIn("bool isSplit = false;", self.src)
        self.assertIn("x.isSplit = parent !is null;", self.src)
        self.assertIn("if(!x.isSplit && (Has(x,9)||bonus==9)) AddSplit(x,e);", self.src)
        self.assertIn("if (parent is null || parent.isSplit || splits.length() >= MAX_SPLITS) return;", self.src)
        self.assertIn("if(inherit && !y.elite && !y.isSplit) nearby.insertLast(y);", self.src)
        self.assertIn("uint64 ban=y.isSplit ? (Bit(SPLIT)|Bit(50)) : 0;", self.src)
        self.assertIn("uint64 ban=x.isSplit ? (Bit(SPLIT)|Bit(50)) : 0;", self.src)

    def test_blood_moon_capped_and_kind_stored_on_extra(self):
        self.assertIn("bloodLeft=BLOOD_MAX_ELITES;", self.src)
        self.assertIn("const bool blood=normal && opt[4] && g_Engine.time<bloodEnd && bloodLeft>0;", self.src)
        self.assertIn("if(blood && bloodLeft>0) --bloodLeft;", self.src)
        self.assertIn("x.kind = s.kind;", self.src)
        self.assertNotIn("x.site.kind", self.src)
        self.assertNotIn("parent.site.kind", self.src)


if __name__ == "__main__":
    unittest.main()
