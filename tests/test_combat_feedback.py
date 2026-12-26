"""Offline contracts shared by the private and exported plugin tree."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def source(name):
    return (ROOT / "plugins" / (name + ".as")).read_text(encoding="utf8")


def values(code, name):
    body = re.search(r"\b" + name + r"\s*=\s*\{(.*?)\};", code, re.S)
    return json.loads("[" + body.group(1) + "]")


WM = source("WeaponMastery")
FX = source("CombatFeedback")
XP = source("PlayerXP")
LF = source("LightFarm")


class FeedbackContracts(unittest.TestCase):
    def test_recipes_match_loadouts(self):
        self.assertIn('#include "CombatFeedback"', WM)
        tags = values(WM, "tags")
        self.assertEqual(len(tags), 28)
        self.assertEqual(len(values(WM, "uNames")), 3 * len(tags))
        for name, slots, limit in (("fxEnds", 28, 18), ("fxForms", 84, 18),
                                   ("fxColors", 28, 12), ("fxHues", 84, 12)):
            nums = values(FX, name)
            self.assertEqual(len(nums), slots)
            self.assertTrue(all(0 <= i < limit for i in nums))
        self.assertEqual(values(FX, "fxUnlock"), [0, 10000, 30000, 50000, 100000, 200000])
        self.assertEqual(values(FX, "fxThresholds"), [100, 1000, 5000, 10000, 100000, 1000000])

    def test_viewer_only_and_budget(self):
        for token in ("MSG_PVS", "MSG_BROADCAST", "MSG_ALL", "ScreenShakeAll",
                      "TakeDamage(", "g_EntityFuncs.", "g_Hooks.", "SetInterval(",
                      ".Unregister(", "Math.Random", ".m_flEffectSpeed"):
            self.assertNotIn(token, FX)
        messages = re.findall(r"NetworkMessage \w+\((.*)\);", FX)
        self.assertEqual(len(messages), 2)
        for line in messages:
            self.assertTrue(line.startswith("MSG_ONE_UNRELIABLE,"))
            self.assertTrue(line.endswith(",p.edict()"))
        self.assertNotIn("TE_EXPLOSION", WM)
        self.assertIn("fxUsed>=(key?160:144)", FX)
        self.assertEqual(values(FX, "fxLimits"), [10, 12, 6, 8])
        flags = int(re.search(r"FX_BASE=(\d+)", FX).group(1))
        self.assertEqual(flags & (512 | 262144), 0)
        self.assertIn("if(!FxOn(v,FX_TEAM)", FX)

    def test_producers_and_consumers(self):
        self.assertNotIn("$s_lf_fxname", LF + FX)
        for key, producer, consumer in [
            ("$i_wma_skin", WM, XP), ("$i_wma_feedback", WM, XP),
            ("$i_wma_streak", WM, XP), ("$i_pxp_fx", XP, FX),
            ("$i_sfx_mute", source("KillSoundFX"), FX),
            ("$i_lf_block", LF, FX), ("$i_lf_fxspawn", LF, FX)
        ]:
            self.assertIn('SetKeyvalue("' + key + '"', producer)
            self.assertIn('"' + key + '"', consumer)
        self.assertIn("!feedback && now >= dp.sdivNextDmgAt", XP)
        self.assertIn("SdivEmit::FxTitle(", XP)
        self.assertIn("SdivEmit::FxTier(", WM)
        self.assertEqual(len(values(source("SdivEmit"), "fxTitles")), 14)
        self.assertEqual(len(values(WM, "FX_TITLES_EN")), 14)

    def test_menu_size_and_lifecycle(self):
        ids = values(FX, "fxPages")
        self.assertEqual(sorted(i for i in ids if i != -1), list(range(24)))
        labels = values(FX, "fxLabels") + ["彩色弹道", "近战刀光", "枪口闪光",
                                      "档位 [标准] 点击切换", "外观 [黄金圣光] 点击切换"]
        self.assertEqual(len(labels), 24)
        for page in range(4):
            lines = ["战斗特效 4/4 [关] 限流 !aw fx 总开关"]
            lines.extend("7: [关] " + labels[i] for i in ids[page*7:page*7+6])
            lines.extend(["7: 返回首页", "0: 退出"])
            self.assertLess(len("\n".join(lines).encode("utf8")), 460)
        callback = WM[WM.index("void UltSelect("):WM.index("void UltMenu(")]
        self.assertNotIn("CloseAw(", callback)
        self.assertIn('SetTimeout("UltMenu"', callback)
        self.assertIn("if(seq!=awSeq[id]) return;", WM)
        self.assertIn("FxReset(p,d);", WM)
        self.assertIn("if(d is null || d.token!=s.life)", FX)

    def test_feedback_save_separate(self):
        self.assertIn("wfx1_", FX)
        self.assertIn("v.length()!=39", FX)
        self.assertIn("if(ReadLineFrom(path)==row)", FX)
        self.assertIn("FxLoad(data,0); FxLoad(data,1);", WM)
        self.assertIn("Number(vals[3],7)", WM)
        self.assertNotIn("wm3_", FX)
        self.assertNotIn("ult1_", FX)
        self.assertNotIn("pxp5_", FX)
