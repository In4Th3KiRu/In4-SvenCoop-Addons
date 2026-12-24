// SdivEmit.as — Stateless ProjectSvenDivision Open Bridge v2 Emitter Include (v0.9.21+)
// Pure LF | Zero hooks, zero commands, zero per-plugin state arrays, zero $s_* CustomKeyvalues.
// Safe to #include from multiple plugins simultaneously (reads $i_sdiv_active written by SdivBridge.as).
// Routes legacy helper signatures (SendXp/SendStreak/SendKill/SendAction/SendHit/SendBoss/SendBossRank)
// seamlessly onto v0.9.21 declarative WDEF/WBLK/WOPT/WSET/WCLR widgets while keeping DMG/PANEL/WPN/RLD.

namespace SdivEmit
{

// The classic HUD and the STREAK payload must use the same thresholds.
int FxTier(int count)
{
    if(count>=1000) return 13;
    if(count>=500) return 12;
    if(count>=300) return 11;
    if(count>=200) return 10;
    if(count>=150) return 9;
    if(count>=100) return 8;
    if(count>=75) return 7;
    if(count>=50) return 6;
    if(count>=30) return 5;
    if(count>=20) return 4;
    if(count>=10) return 3;
    if(count>=5) return 2;
    return count>=3?1:0;
}
const array<string> fxTitles={"","初露锋芒","杀戮开始","势不可挡","大杀特杀","杀人如麻","主宰战场","人形兵器","超神","战争机器","死神降临","黑山灾难","行走的天灾","黑山之神"};
string FxTitle(int count) { return fxTitles[FxTier(count)]; }

const string WIRE_PREFIX = "\x01SDIV|";
const uint   MAX_PAYLOAD = 168; // 6-byte prefix + 168 + '\0' + dest < 192B GoldSrc UserMsg limit

// Widget IDs (5 <= client cap of 10)
const string WID_XP     = "in4_xp";
const string WID_STREAK = "in4_streak";
const string WID_FEED   = "in4_feed";
const string WID_HIT    = "in4_hit";
const string WID_BOSS   = "in4_boss";

const int DMG_NORMAL   = 0;
const int DMG_HEAVY    = 1;
const int DMG_KILL     = 2;
const int DMG_ALLY     = 4;
const int DMG_HEADSHOT = 8;

const int HIT_DEAD       = 1;
const int HIT_ALLY       = 2;
const int HIT_BREAKABLE  = 4;
const int HIT_INVINCIBLE = 8;

string Sanitize(const string& in s, bool keepLines = false)
{
    if (s.IsEmpty()) return "";
    string outStr = s;
    outStr.Replace("|", "/");
    outStr.Replace("\r", "");
    if (keepLines) outStr.Replace("\n", "~");
    else outStr.Replace("\n", " ");
    return outStr;
}

// Sanitizes a value placed inside a semicolon-delimited WBLK field.
string SanitizeField(const string& in s)
{
    string outStr = Sanitize(s, false);
    outStr.Replace(";", " ");
    return outStr;
}

string TruncateUtf8(const string& in s, uint maxBytes)
{
    uint len = s.Length();
    if (len <= maxBytes) return s;
    uint cut = maxBytes;
    while (cut > 0)
    {
        uint8 ch = s[cut];
        if ((ch & 0xC0) != 0x80) break;
        --cut;
    }
    return s.SubString(0, cut);
}

bool IsActive(CBasePlayer@ p)
{
    if (p is null || !p.IsConnected() || (p.pev.flags & FL_FAKECLIENT) != 0)
        return false;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null || !kv.HasKeyvalue("$i_sdiv_active"))
        return false;
    return kv.GetKeyvalue("$i_sdiv_active").GetInteger() != 0;
}

void SendRaw(CBasePlayer@ p, const string& in payload, bool reliable = false)
{
    if (!IsActive(p) || payload.IsEmpty()) return;
    string safe = TruncateUtf8(payload, MAX_PAYLOAD);
    NetworkMessage m(reliable ? MSG_ONE : MSG_ONE_UNRELIABLE, NetworkMessages::TextMsg, p.edict());
        m.WriteByte(HUD_PRINTCONSOLE);
        m.WriteString(WIRE_PREFIX + safe);
    m.End();
}

// ==================== Open Bridge v2 Widget Primitives ====================

void WidgetDef(CBasePlayer@ p, const string& in wid, const string& in style,
               float xPct, float yPct, float widthDp,
               const string& in accentHex, const string& in title)
{
    if (!IsActive(p) || wid.IsEmpty()) return;
    string msg = "WDEF|" + TruncateUtf8(Sanitize(wid), 24)
        + "|" + TruncateUtf8(Sanitize(style), 14)
        + "|" + formatFloat(xPct, "", 0, 1)
        + "|" + formatFloat(yPct, "", 0, 1)
        + "|" + formatFloat(widthDp, "", 0, 0)
        + "|" + TruncateUtf8(Sanitize(accentHex), 8)
        + "|" + TruncateUtf8(Sanitize(title), 32);
    SendRaw(p, msg, true);
}

void WidgetBlock(CBasePlayer@ p, const string& in wid, const string& in btype,
                 const string& in key, const string& in label,
                 const string& in colorHex = "", const string& in extra = "")
{
    if (!IsActive(p) || wid.IsEmpty()) return;
    string msg = "WBLK|" + TruncateUtf8(Sanitize(wid), 24)
        + "|" + TruncateUtf8(Sanitize(btype), 10)
        + "|" + TruncateUtf8(Sanitize(key), 20)
        + "|" + TruncateUtf8(Sanitize(label, true), 48)
        + "|" + TruncateUtf8(Sanitize(colorHex), 8)
        + "|" + TruncateUtf8(Sanitize(extra), 40);
    SendRaw(p, msg, true);
}

void WidgetOpt(CBasePlayer@ p, const string& in wid, const string& in optKey,
               bool defVal, const string& in label)
{
    if (!IsActive(p) || wid.IsEmpty() || optKey.IsEmpty()) return;
    string msg = "WOPT|" + TruncateUtf8(Sanitize(wid), 24)
        + "|" + TruncateUtf8(Sanitize(optKey), 20)
        + "|bool|" + (defVal ? 1 : 0)
        + "|" + TruncateUtf8(Sanitize(label), 48);
    SendRaw(p, msg, true);
}

void WidgetSetOne(CBasePlayer@ p, const string& in wid, float durSec,
                  const string& in key, const string& in value, bool reliable = false)
{
    if (!IsActive(p) || wid.IsEmpty() || key.IsEmpty()) return;
    string head = "WSET|" + TruncateUtf8(Sanitize(wid), 24) + "|"
        + formatFloat(durSec, "", 0, 1) + "|" + key + "=";
    uint cap = (MAX_PAYLOAD > head.Length()) ? (MAX_PAYLOAD - head.Length()) : 0;
    SendRaw(p, head + TruncateUtf8(value, cap), reliable);
}

void WidgetSetPairs(CBasePlayer@ p, const string& in wid, float durSec,
                    const array<string>& in pairs, bool reliable = false)
{
    if (!IsActive(p) || wid.IsEmpty()) return;
    string safeId = TruncateUtf8(Sanitize(wid), 24);
    string head = "WSET|" + safeId + "|" + formatFloat(durSec, "", 0, 1);
    string contHead = "WSET+|" + safeId;
    string buf = head;
    bool sentFirst = false;

    for (uint i = 0; i < pairs.length(); ++i)
    {
        string item = pairs[i];
        if (item.IsEmpty()) continue;
        if (buf.Length() + 1 + item.Length() > MAX_PAYLOAD)
        {
            if (sentFirst || buf.Length() > head.Length())
            {
                SendRaw(p, buf, reliable);
                sentFirst = true;
                buf = contHead;
            }
            uint cap = (MAX_PAYLOAD > buf.Length() + 1) ? (MAX_PAYLOAD - buf.Length() - 1) : 0;
            if (item.Length() > cap) item = TruncateUtf8(item, cap);
        }
        if (!item.IsEmpty()) buf += "|" + item;
    }
    if (buf.Length() > head.Length() || !sentFirst)
        SendRaw(p, buf, reliable);
}

void WidgetClear(CBasePlayer@ p, const string& in wid)
{
    if (!IsActive(p) || wid.IsEmpty()) return;
    SendRaw(p, "WCLR|" + TruncateUtf8(Sanitize(wid), 24), true);
}

void ClearAllWidgets(CBasePlayer@ p)
{
    if (!IsActive(p)) return;
    SendRaw(p, "WCLR|*", true);
}

// Sends the 5 In4 server HUD widgets once per handshake (called by SdivBridge.as).
void RegisterDefaultWidgets(CBasePlayer@ p)
{
    if (!IsActive(p)) return;

    // 1. XP hairline bar (left lower-mid)
    WidgetDef(p, WID_XP, "frameless", 2.0f, 74.0f, 260.0f, "#4CE0FF", "等级与经验");
    WidgetBlock(p, WID_XP, "bar", "xp", "", "#4CE0FF", "hairline");

    // 2. Killstreak hero counter (right upper-mid)
    WidgetDef(p, WID_STREAK, "frameless", 98.0f, 30.0f, 240.0f, "#FF8C1E", "连杀计数");
    WidgetBlock(p, WID_STREAK, "hero", "stk", "STREAK", "#FF8C1E", "");

    // 3. Kill & action scrolling feed (left mid)
    WidgetDef(p, WID_FEED, "frameless", 2.0f, 56.0f, 300.0f, "#4CE0FF", "击杀与奖励流");
    WidgetBlock(p, WID_FEED, "feed", "kill", "", "#4CE0FF", "");
    WidgetBlock(p, WID_FEED, "feed", "act", "", "#FFB830", "action");

    // 4. Compact hit feedback bar with white damage trail (upper center)
    WidgetDef(p, WID_HIT, "frameless", 50.0f, 18.0f, 300.0f, "#FF5252", "命中反馈");
    WidgetBlock(p, WID_HIT, "meter", "hit", "", "#FF5252", "dmg_opt=show_dmg;dead_opt=show_dead");
    WidgetOpt(p, WID_HIT, "show_dmg", true, "显示伤害跳字");
    WidgetOpt(p, WID_HIT, "show_dead", true, "保留已击杀目标");

    // 5. 16-segment hero Boss HP bar + Top-3 DPS ranking strip (top center)
    WidgetDef(p, WID_BOSS, "frameless_c", 50.0f, 5.5f, 540.0f, "#FFB830", "首领与输出榜");
    WidgetBlock(p, WID_BOSS, "bar", "boss", "BOSS", "#FFB830", "hero");
    WidgetBlock(p, WID_BOSS, "list", "rank", "", "#FFB830", "chips");
}

// ==================== Compatible High-Level Emitters ====================

void SendXp(CBasePlayer@ p, int prestige, int level, int xp, int xpNeed,
            int deltaXp, int leveledUp, const string& in multBadge = "")
{
    if (!IsActive(p)) return;
    int safeNeed = (xpNeed > 0) ? xpNeed : 1;
    string pStr = (prestige > 0) ? ("P" + prestige) : "";
    string badge = SanitizeField(multBadge);
    string val = "" + xp + "/" + safeNeed + ";" + deltaXp + ";" + pStr + ";" + level + ";" + badge;
    WidgetSetOne(p, WID_XP, 0.0f, "xp", val, (deltaXp > 0 || leveledUp > 0));
}

void SendStreak(CBasePlayer@ p, int count, int tier, const string& in tierName,
                float remainSec, float maxSec, int addPt, float mult, bool flash = false)
{
    if (!IsActive(p)) return;
    if (count <= 0)
    {
        WidgetClear(p, WID_STREAK);
        return;
    }
    int safeTier = (tier < 1) ? 1 : ((tier > 4) ? 4 : tier);
    float safeMax = (maxSec > 0.1f) ? maxSec : 1.0f;
    float safeRem = (remainSec < 0.0f) ? 0.0f : remainSec;
    string sub = (addPt > 0 ? ("+" + addPt + " XP") : "") + ",x" + formatFloat(mult, "", 0, 2);
    string val = "" + count + ";" + safeTier + ";" + TruncateUtf8(SanitizeField(tierName), 24)
        + ";" + formatFloat(safeRem, "", 0, 1) + "/" + formatFloat(safeMax, "", 0, 1) + ";" + sub;
    WidgetSetOne(p, WID_STREAK, safeRem + 1.0f, "stk", val, false);
}

void SendKill(CBasePlayer@ p, int seq, const string& in mob, const string& in tags, int pts)
{
    if (!IsActive(p)) return;
    string safeMob = TruncateUtf8(SanitizeField(mob), 36);
    string safeTags = TruncateUtf8(SanitizeField(tags), 36);
    string val = "+kill;" + safeMob + ";" + safeTags + ";+" + pts;
    WidgetSetOne(p, WID_FEED, 6.0f, "kill", val, false);
}

void SendAction(CBasePlayer@ p, const string& in kind, const string& in text)
{
    if (!IsActive(p)) return;
    string safeKind = TruncateUtf8(SanitizeField(kind), 10);
    if (safeKind.IsEmpty()) safeKind = "bonus";
    string safeText = TruncateUtf8(SanitizeField(text), 116);
    string val = "+" + safeKind + ";" + safeText + ";;";
    WidgetSetOne(p, WID_FEED, 6.0f, "act", val, false);
}

void SendDamagePop(CBasePlayer@ p, const Vector& in pos, int dmg, int flags = DMG_NORMAL)
{
    if (!IsActive(p) || dmg <= 0) return;
    string msg = "DMG|" + int(pos.x) + "," + int(pos.y) + "," + int(pos.z) + "|" + dmg + "|" + flags;
    SendRaw(p, msg, false);
}

void SendHit(CBasePlayer@ p, int idx, int total, int flags,
             const string& in affix, const string& in name,
             int hp, int maxHp, int lastDmg, const string& in extra = "")
{
    if (!IsActive(p)) return;
    int safeMax = (maxHp > 0) ? maxHp : 1;
    string val = "" + flags
        + ";" + TruncateUtf8(SanitizeField(affix), 28)
        + ";" + TruncateUtf8(SanitizeField(name), 32)
        + ";" + hp + "/" + safeMax
        + ";" + lastDmg
        + ";" + TruncateUtf8(SanitizeField(extra), 24);
    WidgetSetOne(p, WID_HIT, 4.5f, "hit", val, false);
}

void SendBoss(CBasePlayer@ p, int idx, int total,
              const string& in affix, const string& in name, int hp, int maxHp)
{
    if (!IsActive(p)) return;
    int safeMax = (maxHp > 0) ? maxHp : 1;
    string val = "" + hp + "/" + safeMax
        + ";" + TruncateUtf8(SanitizeField(affix), 36)
        + ";" + TruncateUtf8(SanitizeField(name), 44);
    WidgetSetOne(p, WID_BOSS, 8.0f, "boss", val, false);
}

void SendBossRank(CBasePlayer@ p, const string& in packedRanks)
{
    if (!IsActive(p) || packedRanks.IsEmpty()) return;
    WidgetSetOne(p, WID_BOSS, 8.0f, "rank", Sanitize(packedRanks, false), false);
}

void ClearBoss(CBasePlayer@ p)
{
    if (!IsActive(p)) return;
    WidgetClear(p, WID_BOSS);
}

void SendMobHp(CBasePlayer@ p, int entIdx, const Vector& in headPos,
               int hp, int maxHp, int flags = 0, const string& in name = "")
{
    if (!IsActive(p)) return;
    int safeMax = (maxHp > 0) ? maxHp : 1;
    string msg = "MOBHP|" + entIdx + "|" + int(headPos.x) + "," + int(headPos.y) + "," + int(headPos.z)
        + "|" + hp + "|" + safeMax + "|" + flags + "|" + TruncateUtf8(Sanitize(name), 32);
    SendRaw(p, msg, false);
}

void SendBuffs(CBasePlayer@ p, const string& in packedBuffs)
{
    if (!IsActive(p)) return;
    SendRaw(p, "BUFF|" + TruncateUtf8(Sanitize(packedBuffs), MAX_PAYLOAD - 5), false);
}

void SendWeaponMeta(CBasePlayer@ p, int maxClip, float reloadSec)
{
    if (!IsActive(p)) return;
    SendRaw(p, "WPN|" + maxClip + "|" + formatFloat(reloadSec, "", 0, 2), false);
}

void SendReload(CBasePlayer@ p, float durSec, int maxClip, bool isShell = false)
{
    if (!IsActive(p)) return;
    SendRaw(p, "RLD|" + formatFloat(durSec, "", 0, 2) + "|" + maxClip + "|" + (isShell ? 1 : 0), false);
}

void SendPanel(CBasePlayer@ p, const string& in slotId, int ch, float dur,
               int r, int g, int b, const string& in text)
{
    if (!IsActive(p) || slotId.IsEmpty()) return;
    string safeSlot = TruncateUtf8(Sanitize(slotId), 24);
    string body = Sanitize(text, true);
    string header = "PANEL|" + safeSlot + "|" + ch + "|"
        + formatFloat(dur, "", 0, 2) + "|" + r + "," + g + "," + b + "|";

    uint firstCap = (MAX_PAYLOAD > header.Length()) ? (MAX_PAYLOAD - header.Length()) : 0;
    string first = TruncateUtf8(body, firstCap);
    SendRaw(p, header + first, false);

    uint pos = first.Length();
    string contHeader = "PANEL+|" + safeSlot + "|";
    uint contCap = (MAX_PAYLOAD > contHeader.Length()) ? (MAX_PAYLOAD - contHeader.Length()) : 0;
    int chunks = 0;
    while (pos < body.Length() && contCap > 0 && chunks < 3)
    {
        string chunk = TruncateUtf8(body.SubString(pos), contCap);
        if (chunk.IsEmpty()) break;
        SendRaw(p, contHeader + chunk, false);
        pos += chunk.Length();
        ++chunks;
    }
}

void ClearPanel(CBasePlayer@ p, const string& in slotId)
{
    if (!IsActive(p) || slotId.IsEmpty()) return;
    SendRaw(p, "PANELCLR|" + TruncateUtf8(Sanitize(slotId), 24), true);
}

} // namespace SdivEmit
