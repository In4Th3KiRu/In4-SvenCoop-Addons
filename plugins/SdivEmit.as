// SdivEmit.as — Stateless ProjectSvenDivision Open Bridge v1 Emitter Include
// Pure LF | Zero hooks, zero commands, zero per-plugin state arrays.
// Safe to #include from multiple plugins simultaneously (reads $i_sdiv_active written by SdivBridge.as).

namespace SdivEmit
{

// The classic HUD and the existing STREAK payload must use the same thresholds.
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

void SendXp(CBasePlayer@ p, int prestige, int level, int xp, int xpNeed,
            int deltaXp, int leveledUp, const string& in multBadge = "")
{
    if (!IsActive(p)) return;
    string msg = "XP|" + prestige + "|" + level + "|" + xp + "|" + (xpNeed > 0 ? xpNeed : 1)
        + "|" + deltaXp + "|" + leveledUp + "|" + TruncateUtf8(Sanitize(multBadge), 48);
    SendRaw(p, msg, (deltaXp > 0 || leveledUp > 0));
}

void SendStreak(CBasePlayer@ p, int count, int tier, const string& in tierName,
                float remainSec, float maxSec, int addPt, float mult, bool flash = false)
{
    if (!IsActive(p)) return;
    string msg = "STK|" + count + "|" + tier + "|" + TruncateUtf8(Sanitize(tierName), 24)
        + "|" + formatFloat(remainSec, "", 0, 2)
        + "|" + formatFloat(maxSec, "", 0, 2)
        + "|" + addPt
        + "|" + formatFloat(mult, "", 0, 2)
        + "|" + (flash ? 1 : 0);
    SendRaw(p, msg, false);
}

void SendKill(CBasePlayer@ p, int seq, const string& in mob, const string& in tags, int pts)
{
    if (!IsActive(p)) return;
    string msg = "KILL|" + seq + "|" + TruncateUtf8(Sanitize(mob), 44)
        + "|" + TruncateUtf8(Sanitize(tags), 48) + "|" + pts;
    SendRaw(p, msg, false);
}

void SendAction(CBasePlayer@ p, const string& in kind, const string& in text)
{
    if (!IsActive(p)) return;
    string msg = "ACT|" + TruncateUtf8(Sanitize(kind), 12) + "|" + TruncateUtf8(Sanitize(text), 120);
    SendRaw(p, msg, false);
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
    string msg = "HIT|" + idx + "|" + total + "|" + flags
        + "|" + TruncateUtf8(Sanitize(affix), 30)
        + "|" + TruncateUtf8(Sanitize(name), 36)
        + "|" + hp + "|" + (maxHp > 0 ? maxHp : 1) + "|" + lastDmg
        + "|" + TruncateUtf8(Sanitize(extra), 28);
    SendRaw(p, msg, false);
}

void SendBoss(CBasePlayer@ p, int idx, int total,
              const string& in affix, const string& in name, int hp, int maxHp)
{
    if (!IsActive(p)) return;
    string msg = "BOSS|" + idx + "|" + total
        + "|" + TruncateUtf8(Sanitize(affix), 42)
        + "|" + TruncateUtf8(Sanitize(name), 48)
        + "|" + hp + "|" + (maxHp > 0 ? maxHp : 1);
    SendRaw(p, msg, false);
}

void SendBossRank(CBasePlayer@ p, const string& in packedRanks)
{
    if (!IsActive(p)) return;
    SendRaw(p, "BRANK|" + TruncateUtf8(packedRanks, MAX_PAYLOAD - 6), false);
}

void ClearBoss(CBasePlayer@ p)
{
    if (!IsActive(p)) return;
    SendRaw(p, "BOSSCLR", true);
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
