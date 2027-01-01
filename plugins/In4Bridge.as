// In4Bridge.as — Standalone In4 UI Bridge v5 (Vanilla Sven Co-op 5.26, pure LF)
// Completely isolated from ProjectSvenDivision (\x01SDIV| / .sdiv_hello / $i_sdiv_active):
//   - Wire prefix:    \x01IN4| (TextMsg / HUD_PRINTCONSOLE, payload <= 168B, UTF-8 safe)
//   - Handshake cmd:  .in4_hello <0|1> [clientVer]
//   - Action cmd:     .in4_cmd buy|ult|aw|wm|xp|sync ...
//   - Activation key: $i_in4_active (1=active, 0=vanilla CTextMenu fallback)
//   - Zero $s_* CustomKeyvalues (pure $i_* integer IPC with BuyMenu, WeaponMastery, PlayerXP)
//   - Zero HUD text channels 1~4 occupied
//   - Players who never activate receive ZERO \x01IN4| packets.
// Load order: independent of damage chain; place after PlayerXP.

const string IN4_PREFIX          = "\x01IN4|";
const uint   IN4_MAX_PAYLOAD     = 168; // 5B prefix + 168B + NUL + dest <= 175B < 192B
const int    IN4_PROTO_VER       = 1;
const int    IN4_SHOP_VER        = 1;
const int    IN4_ULT_VER         = 1;
const int    IN4_AW_VER          = 1;
const int    IN4_WM_VER          = 1;
const int    IN4_XP_VER          = 1;
const int    IN4_FARM_VER        = 1;
const int    IN4_SHOP_ITEM_COUNT = 28;
const int    IN4_ULT_GUN_COUNT   = 28;
const int    IN4_AW_GUN_COUNT    = 28;
const int    IN4_WM_SKILL_COUNT  = 18;
const int    IN4_XP_SKILL_COUNT  = 11;
const string IN4_CAPS            = "buy,ult,aw,wm,xp,farm";
const string IN4_STORE_DIR       = "scripts/plugins/store/";
const float  IN4_DIFF_INTERVAL   = 0.15f;
const float  IN4_BUY_COOLDOWN    = 0.15f;
const float  IN4_ULT_COOLDOWN    = 0.15f;
const float  IN4_AW_COOLDOWN     = 0.15f;
const float  IN4_WM_COOLDOWN     = 0.15f;
const float  IN4_XP_COOLDOWN     = 0.15f;
const float  IN4_FARM_COOLDOWN   = 0.15f;
const float  IN4_PADM_COOLDOWN   = 0.15f;
const float  IN4_SYNC_COOLDOWN   = 0.50f;
const float  IN4_RL_ACK_COOLDOWN = 0.50f;

const string IN4_WEB_PXP_FILE    = "scripts/plugins/store/web_pxp_admin.txt";
const string IN4_WEB_BUY_FILE    = "scripts/plugins/store/web_buy_admin.txt";
const string IN4_WEB_WM_FILE     = "scripts/plugins/store/web_wm_admin.txt";

// PADM (Admin Player/Mastery Edit) ACK codes
const int IN4_PADM_ACK_XP_SET    = 1;
const int IN4_PADM_ACK_XP_ADD    = 2;
const int IN4_PADM_ACK_COIN      = 3;
const int IN4_PADM_ACK_XP_RESET  = 4;
const int IN4_PADM_ACK_MONEY     = 5;
const int IN4_PADM_ACK_WM        = 6;
const int IN4_PADM_ACK_AW        = 7;
const int IN4_PADM_ACK_ULT       = 8;
const int IN4_PADM_ACK_BAD       = 9;
const int IN4_PADM_ACK_RL        = 10;
const int IN4_PADM_ACK_HEAL      = 11;

int g_admQueueSeq = 0;

// Buy ACK codes
const int IN4_ACK_OK          = 0;
const int IN4_ACK_NO_MONEY    = 1;
const int IN4_ACK_DEAD        = 2;
const int IN4_ACK_NO_STEAMID  = 3;
const int IN4_ACK_BAD_ITEM    = 4;
const int IN4_ACK_RATE_LIMIT  = 5;
const int IN4_ACK_RTD         = 6;
const int IN4_ACK_NO_LAST     = 7;

// Ult ACK codes
const int IN4_ULT_ACK_OK      = 0;
const int IN4_ULT_ACK_LOCKED  = 1;
const int IN4_ULT_ACK_BUSY    = 2;
const int IN4_ULT_ACK_BAD     = 3;
const int IN4_ULT_ACK_AUTO_ON = 4;
const int IN4_ULT_ACK_AUTO_OF = 5;
const int IN4_ULT_ACK_RL      = 6;

// Awakening ACK codes
const int IN4_AW_ACK_BAD      = 7;
const int IN4_AW_ACK_RL       = 8;

// WM / FX / Record ACK codes
const int IN4_WM_ACK_BAD      = 10;
const int IN4_WM_ACK_RL       = 11;

// XP ACK codes
const int IN4_XP_ACK_BAD      = 10;
const int IN4_XP_ACK_RL       = 11;

// Farm Admin ACK codes
const int IN4_FM_ACK_BAD      = 9;
const int IN4_FM_ACK_RL       = 10;

class In4State
{
    bool  active      = false;
    int   wireSeq     = 0;
    int   buyReqSeq   = 0;
    int   ultReqSeq   = 0;
    int   awReqSeq    = 0;
    int   wmReqSeq    = 0;
    int   xpReqSeq    = 0;
    int   farmReqSeq  = 0;
    float nextBuyAt   = 0.0f;
    float nextUltAt   = 0.0f;
    float nextAwAt    = 0.0f;
    float nextWmAt    = 0.0f;
    float nextXpAt    = 0.0f;
    float nextFarmAt  = 0.0f;
    float nextPadmAt  = 0.0f;
    float nextSyncAt  = 0.0f;
    float nextRlAckAt = 0.0f;

    // Last-sent !buy snapshot cache
    bool  hasSent     = false;
    int   lastMoney   = -1;
    int   lastFlags   = -1;
    int   lastAp      = -1;
    int   lastBuyIdx  = -1;
    int   lastAckRaw  = 0;
    int   lastOpenSeq = 0;

    // Last-sent !ult snapshot cache
    bool  hasUltSent     = false;
    int   ultSeq         = 0;
    int   lastUltLimLo   = -1;
    int   lastUltLimHi   = -1;
    int   lastUltPikLo   = -1;
    int   lastUltPikHi   = -1;
    int   lastUltMeta    = -1;
    int   lastUltAckRaw  = 0;
    int   lastUltOpenSeq = 0;

    // Last-sent !aw snapshot cache
    bool  hasAwSent     = false;
    int   awSeq         = 0;
    int   lastAwMeta    = -1;
    int   lastAwRkLo    = -1;
    int   lastAwRkMid   = -1;
    int   lastAwRkHi    = -1;
    int   lastAwAckRaw  = 0;
    int   lastAwOpenSeq = 0;
    array<int> lastAwAx(IN4_AW_GUN_COUNT, -1);

    // Last-sent !wm / !fx / !record snapshot cache
    bool  hasWmSent     = false;
    int   wmSeq         = 0;
    int   lastWmMeta    = -1;
    int   lastWmFxMask  = -1;
    int   lastWmAckRaw  = 0;
    int   lastWmOpenSeq = 0;
    array<int> lastWmSk(IN4_WM_SKILL_COUNT, -1);
    array<int> lastWmRec(8, -1);
    array<int> lastWmKl(IN4_AW_GUN_COUNT, -1);

    // Last-sent !xp snapshot cache
    bool  hasXpSent     = false;
    int   xpSeq         = 0;
    int   lastXpAckRaw  = 0;
    int   lastXpOpenSeq = 0;
    array<int> lastXp1(7, -1);
    array<int> lastXp2(7, -1);

    // Last-sent admin !farm snapshot cache
    bool  hasFarmSent   = false;
    int   farmSeq       = 0;
    int   lastFarmAck   = 0;
    array<int> lastFm1(5, -1);
    array<int> lastFm2(4, -1);
    int    playersSeq     = 0;
    string lastPlayersSig = "";
    int    inspectSlot    = 0;
    int    admSeq         = 0;
    int    padmReqSeq     = 0;
    string lastAdm1Sig    = "";
    string lastAdmWSig    = "";
    string lastAdmASig    = "";

    void ResetSnapshot()
    {
        hasSent = false; lastMoney = -1; lastFlags = -1; lastAp = -1; lastBuyIdx = -1;
        lastAckRaw = 0; lastOpenSeq = 0;

        hasUltSent = false; lastUltLimLo = -1; lastUltLimHi = -1; lastUltPikLo = -1; lastUltPikHi = -1;
        lastUltMeta = -1; lastUltAckRaw = 0; lastUltOpenSeq = 0;

        hasAwSent = false; lastAwMeta = -1; lastAwRkLo = -1; lastAwRkMid = -1; lastAwRkHi = -1;
        lastAwAckRaw = 0; lastAwOpenSeq = 0;
        for (uint j = 0; j < lastAwAx.length(); ++j) lastAwAx[j] = -1;

        hasWmSent = false; lastWmMeta = -1; lastWmFxMask = -1; lastWmAckRaw = 0; lastWmOpenSeq = 0;
        for (uint i = 0; i < lastWmSk.length(); ++i) lastWmSk[i] = -1;
        for (uint i = 0; i < lastWmRec.length(); ++i) lastWmRec[i] = -1;
        for (uint i = 0; i < lastWmKl.length(); ++i) lastWmKl[i] = -1;

        hasXpSent = false; lastXpAckRaw = 0; lastXpOpenSeq = 0;
        for (uint i = 0; i < lastXp1.length(); ++i) lastXp1[i] = -1;
        for (uint i = 0; i < lastXp2.length(); ++i) lastXp2[i] = -1;

        hasFarmSent = false; lastFarmAck = 0;
        for (uint i = 0; i < lastFm1.length(); ++i) lastFm1[i] = -1;
        for (uint i = 0; i < lastFm2.length(); ++i) lastFm2[i] = -1;
        lastPlayersSig = "";
        lastAdm1Sig = ""; lastAdmWSig = ""; lastAdmASig = "";
    }

    void ResetCooldowns()
    {
        nextBuyAt = 0.0f; nextUltAt = 0.0f; nextAwAt = 0.0f; nextWmAt = 0.0f;
        nextXpAt = 0.0f; nextFarmAt = 0.0f; nextPadmAt = 0.0f; nextSyncAt = 0.0f; nextRlAckAt = 0.0f;
    }
}

array<In4State@>    g_in4(33);
CClientCommand@     g_cmdIn4Hello = null;
CClientCommand@     g_cmdIn4Cmd   = null;
CScheduledFunction@ g_diffTimer   = null;

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("In4Bridge v6.2 - Isolated \\x01IN4| UI Bridge (!buy+!ult+!aw+!wm+!xp+!farm+padm)");

    for (uint i = 1; i < g_in4.length(); ++i)
        @g_in4[i] = In4State();

    g_Hooks.RegisterHook(Hooks::Player::ClientPutInServer, @OnJoin);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect,  @OnLeave);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay,         @OnChat);
    g_Hooks.RegisterHook(Hooks::Game::MapChange,           @OnMapChange);

    @g_cmdIn4Hello = CClientCommand("in4_hello", "In4 UI Bridge handshake (0|1)", @OnCmdHello);
    @g_cmdIn4Cmd   = CClientCommand("in4_cmd",   "In4 UI Bridge action command",  @OnCmdAction);
}

void MapInit()
{
    StopDiffTimer();
    for (uint i = 1; i < g_in4.length(); ++i)
    {
        if (g_in4[i] !is null)
        {
            g_in4[i].ResetCooldowns();
            g_in4[i].buyReqSeq = 0;
            g_in4[i].ultReqSeq = 0;
            g_in4[i].awReqSeq  = 0;
            g_in4[i].wmReqSeq  = 0;
            g_in4[i].xpReqSeq  = 0;
            g_in4[i].farmReqSeq = 0;
            g_in4[i].padmReqSeq = 0;
            g_in4[i].inspectSlot = 0;
        }
    }
    RefreshInspectFlags();
    @g_diffTimer = g_Scheduler.SetInterval("TickDiff", IN4_DIFF_INTERVAL, g_Scheduler.REPEAT_INFINITE_TIMES);
}

HookReturnCode OnMapChange(const string& in nextMap)
{
    BroadcastCloseAll();
    StopDiffTimer();
    return HOOK_CONTINUE;
}

void PluginExit()
{
    BroadcastCloseAll();
    StopDiffTimer();
}

void StopDiffTimer()
{
    if (g_diffTimer !is null && !g_diffTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_diffTimer);
    @g_diffTimer = null;
}

void BroadcastCloseAll()
{
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p !is null)
        {
            if (IsActivePlayer(p, i))
                SendWire(p, "CLOSE|*", true);
            ClearPlayerBridge(p, i);
        }
    }
}

// ==================== Utilities & Safe Wire Framing ====================

string Sanitize(const string& in s)
{
    if (s.IsEmpty()) return "";
    string outStr = s;
    outStr.Replace("|", "/");
    outStr.Replace("\r", "");
    outStr.Replace("\n", " ");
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

int ParseStrictInt(const string& in s, int maxVal)
{
    if (s.IsEmpty() || s.Length() > 9) return -1;
    int n = atoi(s);
    if (n < 0 || n > maxVal || s != "" + n) return -1;
    return n;
}

int ParseSignedInt(const string& in s, int minVal, int maxVal, bool& out ok)
{
    ok = false;
    if (s.IsEmpty() || s.Length() > 10) return 0;
    int n = atoi(s);
    if (n < minVal || n > maxVal) return 0;
    if (s != "" + n) return 0;
    ok = true;
    return n;
}

string NextAdmRid()
{
    if (++g_admQueueSeq > 999999999) g_admQueueSeq = 1;
    return "in4_" + g_admQueueSeq + "_" + int(g_Engine.time * 100.0f);
}

bool AppendAdminQueueLine(const string& in path, const string& in line)
{
    if (path.IsEmpty() || line.IsEmpty()) return false;
    array<string> existing;
    File@ rf = g_FileSystem.OpenFile(path, OpenFile::READ);
    if (rf !is null && rf.IsOpen())
    {
        while (!rf.EOFReached())
        {
            string ln;
            rf.ReadLine(ln);
            ln.Trim();
            if (!ln.IsEmpty()) existing.insertLast(ln);
        }
        rf.Close();
    }
    existing.insertLast(line);

    File@ wf = g_FileSystem.OpenFile(path, OpenFile::WRITE);
    if (wf is null || !wf.IsOpen()) return false;
    for (uint i = 0; i < existing.length(); ++i)
        wf.Write(existing[i] + "\n");
    wf.Close();
    return true;
}

void RefreshInspectFlags()
{
    array<bool> watched(33, false);
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ adm = g_PlayerFuncs.FindPlayerByIndex(i);
        if (!IsActivePlayer(adm, i)) continue;
        if (g_PlayerFuncs.AdminLevel(adm) < ADMIN_YES) continue;
        int sl = g_in4[i].inspectSlot;
        if (sl >= 1 && sl <= 32) watched[sl] = true;
    }
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(i);
        if (q is null || !q.IsConnected() || (q.pev.flags & FL_FAKECLIENT) != 0) continue;
        CustomKeyvalues@ kv = q.GetCustomKeyvalues();
        if (kv !is null) kv.SetKeyvalue("$i_in4_inspect", watched[i] ? 1 : 0);
    }
}

string SteamKey(CBasePlayer@ p)
{
    if (p is null) return "";
    string id = g_EngineFuncs.GetPlayerAuthId(p.edict());
    if (id.IsEmpty() || id == "STEAM_ID_PENDING" || id == "UNKNOWN"
        || id == "BOT" || id == "STEAM_ID_LAN" || id == "VALVE_ID_LAN")
        return "";
    if (id.Length() > 6 && id.SubString(0, 6) == "STEAM_")
        id = id.SubString(6);
    id.Replace(":", "_");
    return id;
}

string PrefPath(const string& in key)
{
    return IN4_STORE_DIR + "in4_" + key + ".txt";
}

int LoadPref(CBasePlayer@ p)
{
    string key = SteamKey(p);
    if (key.IsEmpty()) return -1;
    File@ f = g_FileSystem.OpenFile(PrefPath(key), OpenFile::READ);
    if (f is null || !f.IsOpen()) return 0;
    string line;
    f.ReadLine(line);
    f.Close();
    line.Trim();
    return (line == "1") ? 1 : 0;
}

void SavePref(CBasePlayer@ p, bool enabled)
{
    string key = SteamKey(p);
    if (key.IsEmpty()) return;
    File@ f = g_FileSystem.OpenFile(PrefPath(key), OpenFile::WRITE);
    if (f is null || !f.IsOpen()) return;
    f.Write(enabled ? "1\n" : "0\n");
    f.Close();
}

int GetKvInt(CustomKeyvalues@ kv, const string& in key, int defVal = 0)
{
    if (kv is null || !kv.HasKeyvalue(key)) return defVal;
    return kv.GetKeyvalue(key).GetInteger();
}

void SetBridgeFlag(CBasePlayer@ p, int active)
{
    if (p is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv !is null) kv.SetKeyvalue("$i_in4_active", active);
}

void ClearPlayerBridge(CBasePlayer@ p, int id)
{
    if (id >= 1 && id < int(g_in4.length()) && g_in4[id] !is null)
    {
        g_in4[id].active = false;
        g_in4[id].buyReqSeq = 0; g_in4[id].ultReqSeq = 0; g_in4[id].awReqSeq = 0;
        g_in4[id].wmReqSeq = 0; g_in4[id].xpReqSeq = 0; g_in4[id].farmReqSeq = 0;
        g_in4[id].padmReqSeq = 0; g_in4[id].inspectSlot = 0;
        g_in4[id].ResetCooldowns();
        g_in4[id].ResetSnapshot();
    }
    if (p !is null)
    {
        CustomKeyvalues@ kv = p.GetCustomKeyvalues();
        if (kv !is null)
        {
            kv.SetKeyvalue("$i_in4_active",  0);
            kv.SetKeyvalue("$i_in4_inspect", 0);
            kv.SetKeyvalue("$i_in4_buy_req", 0); kv.SetKeyvalue("$i_in4_buy_seq", 0);
            kv.SetKeyvalue("$i_in4_ult_req", 0); kv.SetKeyvalue("$i_in4_ult_seq", 0);
            kv.SetKeyvalue("$i_in4_aw_req",  0); kv.SetKeyvalue("$i_in4_aw_seq",  0);
            kv.SetKeyvalue("$i_in4_wm_req",  0); kv.SetKeyvalue("$i_in4_wm_seq",  0);
            kv.SetKeyvalue("$i_in4_xp_req",  0); kv.SetKeyvalue("$i_in4_xp_seq",  0);
            kv.SetKeyvalue("$i_in4_farm_req", 0); kv.SetKeyvalue("$i_in4_farm_seq", 0);
        }
    }
    RefreshInspectFlags();
}

bool IsActivePlayer(CBasePlayer@ p, int id)
{
    if (p is null || !p.IsConnected() || (p.pev.flags & FL_FAKECLIENT) != 0)
        return false;
    if (id < 1 || id >= int(g_in4.length()) || g_in4[id] is null)
        return false;
    return g_in4[id].active;
}

void SendWire(CBasePlayer@ p, const string& in payload, bool reliable = true)
{
    if (p is null || !p.IsConnected() || (p.pev.flags & FL_FAKECLIENT) != 0) return;
    const int id = p.entindex();
    if (!IsActivePlayer(p, id) || payload.IsEmpty()) return;

    // Strip CR/LF only here; NEVER call Sanitize() on the whole wire frame or '|' delimiters break!
    string clean = payload;
    clean.Replace("\r", "");
    clean.Replace("\n", " ");
    string safe = TruncateUtf8(clean, IN4_MAX_PAYLOAD);
    if (safe.IsEmpty()) return;

    NetworkMessage m(reliable ? MSG_ONE : MSG_ONE_UNRELIABLE, NetworkMessages::TextMsg, p.edict());
        m.WriteByte(HUD_PRINTCONSOLE);
        m.WriteString(IN4_PREFIX + safe);
    m.End();
}

void SendHello(CBasePlayer@ p)
{
    int permFlags = (g_PlayerFuncs.AdminLevel(p) >= ADMIN_YES) ? 1 : 0;
    SendWire(p, "HELLO|" + IN4_PROTO_VER + "|" + IN4_SHOP_VER + "|" + IN4_CAPS
                + "|" + IN4_ULT_VER + "|" + permFlags + "|" + IN4_AW_VER
                + "|" + IN4_WM_VER + "|" + IN4_XP_VER + "|" + IN4_FARM_VER, true);
}

// ==================== !buy Diff Emitter ====================

void PushBuySnapshot(CBasePlayer@ p, In4State@ st, bool force)
{
    if (p is null || st is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;

    int money = GetKvInt(kv, "$i_buy_money", -1);
    if (money < 0) return;

    int buyFlags = GetKvInt(kv, "$i_buy_flags", 0);
    int maxAp    = GetKvInt(kv, "$i_buy_ap", 100);
    int lastIdx  = GetKvInt(kv, "$i_buy_last", 0);
    if (maxAp < 0) maxAp = 100;
    if (lastIdx < 0 || lastIdx > IN4_SHOP_ITEM_COUNT) lastIdx = 0;

    int wireFlags = ((buyFlags & 1) != 0 ? 1 : 0)
                  | (p.IsAlive() ? 2 : 0)
                  | (((buyFlags & 2) != 0 && lastIdx > 0) ? 4 : 0);

    bool changed = (!st.hasSent)
                || money != st.lastMoney
                || wireFlags != st.lastFlags
                || maxAp != st.lastAp
                || lastIdx != st.lastBuyIdx;

    if (!force && !changed) return;

    if (++st.wireSeq > 999999999) st.wireSeq = 1;
    st.hasSent    = true;
    st.lastMoney  = money;
    st.lastFlags  = wireFlags;
    st.lastAp     = maxAp;
    st.lastBuyIdx = lastIdx;

    SendWire(p, "BUY|" + st.wireSeq + "|" + money + "|" + wireFlags + "|" + maxAp + "|" + lastIdx, true);
}

void PushPendingAck(CBasePlayer@ p, In4State@ st)
{
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int raw = GetKvInt(kv, "$i_buy_ack", 0);
    if (raw <= 0 || raw == st.lastAckRaw) return;
    st.lastAckRaw = raw;
    int ackSeq = raw & 0xFF, code = (raw >> 8) & 0xFF, itemIdx = (raw >> 16) & 0xFF;
    int money = GetKvInt(kv, "$i_buy_money", 0); if (money < 0) money = 0;
    SendWire(p, "ACK|buy|" + ackSeq + "|" + code + "|" + itemIdx + "|" + money, true);
}

void PushPendingOpen(CBasePlayer@ p, In4State@ st)
{
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int openSeq = GetKvInt(kv, "$i_buy_open_seq", 0);
    if (openSeq <= 0 || openSeq == st.lastOpenSeq) return;
    st.lastOpenSeq = openSeq;
    PushBuySnapshot(p, st, true);
    SendWire(p, "OPEN|buy", true);
}

// ==================== !ult Diff Emitter ====================

string EncodePacked2BitDigits(int lo, int hi, int maxDigit)
{
    string outStr = "";
    for (int j = 0; j < 14; ++j) { int v = (lo >> (j * 2)) & 3; if (v > maxDigit) v = maxDigit; outStr += "" + v; }
    for (int j = 14; j < IN4_ULT_GUN_COUNT; ++j) { int v = (hi >> ((j - 14) * 2)) & 3; if (v > maxDigit) v = maxDigit; outStr += "" + v; }
    return outStr;
}

void PushUltSnapshot(CBasePlayer@ p, In4State@ st, bool force)
{
    if (p is null || st is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null || !kv.HasKeyvalue("$i_wm_ult_meta")) return;

    int limLo = GetKvInt(kv, "$i_wm_lim_lo", 0), limHi = GetKvInt(kv, "$i_wm_lim_hi", 0);
    int pikLo = GetKvInt(kv, "$i_wm_pik_lo", 0), pikHi = GetKvInt(kv, "$i_wm_pik_hi", 0);
    int meta  = GetKvInt(kv, "$i_wm_ult_meta", 0);
    bool changed = (!st.hasUltSent) || limLo != st.lastUltLimLo || limHi != st.lastUltLimHi
                || pikLo != st.lastUltPikLo || pikHi != st.lastUltPikHi || meta != st.lastUltMeta;
    if (!force && !changed) return;

    if (++st.ultSeq > 999999999) st.ultSeq = 1;
    st.hasUltSent = true; st.lastUltLimLo = limLo; st.lastUltLimHi = limHi;
    st.lastUltPikLo = pikLo; st.lastUltPikHi = pikHi; st.lastUltMeta = meta;

    int curGun = (meta & 0x3F) - 1; if (curGun < -1 || curGun >= IN4_ULT_GUN_COUNT) curGun = -1;
    int flags = ((meta & 64) != 0 ? 1 : 0) | ((meta & 128) != 0 ? 2 : 0) | ((meta & 256) != 0 ? 4 : 0);
    SendWire(p, "ULT|" + st.ultSeq + "|" + curGun + "|" + flags + "|"
                + EncodePacked2BitDigits(limLo, limHi, 3) + "|" + EncodePacked2BitDigits(pikLo, pikHi, 2), true);
}

void PushPendingUltAck(CBasePlayer@ p, In4State@ st)
{
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int raw = GetKvInt(kv, "$i_wm_ult_ack", 0);
    if (raw <= 0 || raw == st.lastUltAckRaw) return;
    st.lastUltAckRaw = raw;
    SendWire(p, "ACK|ult|" + (raw & 0xFF) + "|" + ((raw >> 8) & 0xFF) + "|" + ((raw >> 16) & 0x3F) + "|" + ((raw >> 22) & 3), true);
}

void PushPendingUltOpen(CBasePlayer@ p, In4State@ st)
{
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int openSeq = GetKvInt(kv, "$i_wm_open_seq", 0);
    if (openSeq <= 0 || openSeq == st.lastUltOpenSeq) return;
    st.lastUltOpenSeq = openSeq;
    PushUltSnapshot(p, st, true);
    SendWire(p, "OPEN|ult", true);
}

// ==================== !aw Diff Emitter ====================

string EncodePacked3BitRanks(int lo, int mid, int hi)
{
    string outStr = "";
    for (int j = 0; j < 10; ++j) { int r = (lo >> (j * 3)) & 7; if (r > 5) r = 5; outStr += "" + r; }
    for (int j = 0; j < 10; ++j) { int r = (mid >> (j * 3)) & 7; if (r > 5) r = 5; outStr += "" + r; }
    for (int j = 0; j < 8; ++j)  { int r = (hi >> (j * 3)) & 7; if (r > 5) r = 5; outStr += "" + r; }
    return outStr;
}

void PushAwSnapshot(CBasePlayer@ p, In4State@ st, bool force)
{
    if (p is null || st is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null || !kv.HasKeyvalue("$i_wm_aw_meta")) return;

    int meta = GetKvInt(kv, "$i_wm_aw_meta", 0);
    int rkLo = GetKvInt(kv, "$i_wm_aw_rk_lo", 0), rkMid = GetKvInt(kv, "$i_wm_aw_rk_mid", 0), rkHi = GetKvInt(kv, "$i_wm_aw_rk_hi", 0);
    bool headChanged = (!st.hasAwSent) || meta != st.lastAwMeta || rkLo != st.lastAwRkLo || rkMid != st.lastAwRkMid || rkHi != st.lastAwRkHi;
    bool part0Changed = !st.hasAwSent, part1Changed = !st.hasAwSent;
    array<int> curAx(IN4_AW_GUN_COUNT, 0);
    for (int j = 0; j < IN4_AW_GUN_COUNT; ++j)
    {
        int v = GetKvInt(kv, "$i_wm_ax_" + j, 0); if (v < 0) v = 0; if (v > 9999999) v = 9999999;
        curAx[j] = v;
        if (v != st.lastAwAx[j]) { if (j < 14) part0Changed = true; else part1Changed = true; }
    }
    if (!force && !headChanged && !part0Changed && !part1Changed) return;

    if (++st.awSeq > 999999999) st.awSeq = 1;
    st.hasAwSent = true;
    if (force || headChanged)
    {
        st.lastAwMeta = meta; st.lastAwRkLo = rkLo; st.lastAwRkMid = rkMid; st.lastAwRkHi = rkHi;
        int curGun = (meta & 0x3F) - 1; if (curGun < -1 || curGun >= IN4_AW_GUN_COUNT) curGun = -1;
        int modeR = (meta >> 8) & 3; if (modeR < 1 || modeR > 3) modeR = 2;
        int flags = ((meta & 64) != 0 ? 1 : 0) | ((meta & 128) != 0 ? 2 : 0) | (modeR << 2);
        int coll = (meta >> 10) & 0x3F; if (coll > IN4_AW_GUN_COUNT) coll = IN4_AW_GUN_COUNT;
        SendWire(p, "AWH|" + st.awSeq + "|" + curGun + "|" + coll + "|" + flags + "|" + EncodePacked3BitRanks(rkLo, rkMid, rkHi), true);
    }
    if (force || part0Changed)
    {
        string list0 = "";
        for (int j = 0; j < 14; ++j) { st.lastAwAx[j] = curAx[j]; if (j > 0) list0 += ","; list0 += "" + curAx[j]; }
        SendWire(p, "AWX|" + st.awSeq + "|0|" + list0, true);
    }
    if (force || part1Changed)
    {
        string list1 = "";
        for (int j = 14; j < IN4_AW_GUN_COUNT; ++j) { st.lastAwAx[j] = curAx[j]; if (j > 14) list1 += ","; list1 += "" + curAx[j]; }
        SendWire(p, "AWX|" + st.awSeq + "|1|" + list1, true);
    }
}

void PushPendingAwAck(CBasePlayer@ p, In4State@ st)
{
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int raw = GetKvInt(kv, "$i_wm_aw_ack", 0);
    if (raw <= 0 || raw == st.lastAwAckRaw) return;
    st.lastAwAckRaw = raw;
    SendWire(p, "ACK|aw|" + (raw & 0xFF) + "|" + ((raw >> 8) & 0xFF) + "|" + ((raw >> 16) & 0xFF), true);
}

void PushPendingAwOpen(CBasePlayer@ p, In4State@ st)
{
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int openSeq = GetKvInt(kv, "$i_wm_aw_open_seq", 0);
    if (openSeq <= 0 || openSeq == st.lastAwOpenSeq) return;
    st.lastAwOpenSeq = openSeq;
    PushAwSnapshot(p, st, true);
    SendWire(p, "OPEN|aw", true);
}

// ==================== !wm / !fx / !record Diff Emitter ====================

void PushWmSnapshot(CBasePlayer@ p, In4State@ st, bool force)
{
    if (p is null || st is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null || !kv.HasKeyvalue("$i_wm_meta")) return;

    int meta = GetKvInt(kv, "$i_wm_meta", 0);
    int fxMask = GetKvInt(kv, "$i_wm_fx_mask", 0); if (fxMask < 0) fxMask = 0; if (fxMask > 524287) fxMask = 524287;
    bool headChanged = (!st.hasWmSent) || meta != st.lastWmMeta || fxMask != st.lastWmFxMask;

    bool skChanged = !st.hasWmSent;
    array<int> curSk(IN4_WM_SKILL_COUNT, 0);
    for (int i = 0; i < IN4_WM_SKILL_COUNT; ++i) { curSk[i] = GetKvInt(kv, "$i_wm_sk_" + i, 0); if (curSk[i] != st.lastWmSk[i]) skChanged = true; }

    array<string> recKeys = { "$i_wm_st_total", "$i_wm_st_cred", "$i_wm_st_chain", "$i_wm_st_best",
                              "$i_wm_st_multi", "$i_wm_st_single", "$i_wm_st_dps", "$i_wm_st_fast" };
    bool recChanged = !st.hasWmSent;
    array<int> curRec(8, 0);
    for (int i = 0; i < 8; ++i) { int v = GetKvInt(kv, recKeys[i], 0); if (v < 0) v = 0; if (v > 999999999) v = 999999999; curRec[i] = v; if (v != st.lastWmRec[i]) recChanged = true; }

    bool kl0Changed = !st.hasWmSent, kl1Changed = !st.hasWmSent;
    array<int> curKl(IN4_AW_GUN_COUNT, 0);
    for (int j = 0; j < IN4_AW_GUN_COUNT; ++j)
    {
        int v = GetKvInt(kv, "$i_wm_kl_" + j, 0); if (v < 0) v = 0; if (v > 9999999) v = 9999999;
        curKl[j] = v;
        if (v != st.lastWmKl[j]) { if (j < 14) kl0Changed = true; else kl1Changed = true; }
    }
    if (!force && !headChanged && !skChanged && !recChanged && !kl0Changed && !kl1Changed) return;

    if (++st.wmSeq > 999999999) st.wmSeq = 1;
    st.hasWmSent = true;
    if (force || headChanged)
    {
        st.lastWmMeta = meta; st.lastWmFxMask = fxMask;
        int curGrp = (meta & 0x1F) - 1; if (curGrp < -1 || curGrp >= IN4_WM_SKILL_COUNT) curGrp = -1;
        int flags = ((meta & 32) != 0 ? 1 : 0) | ((meta & 64) != 0 ? 2 : 0) | ((meta & 128) != 0 ? 4 : 0);
        int fxMode = (meta >> 8) & 3;
        int fxCol = (meta >> 10) & 7; if (fxCol > 5) fxCol = 0;
        int modeFX = (meta >> 13) & 7;
        SendWire(p, "WMH|" + st.wmSeq + "|" + curGrp + "|" + flags + "|" + fxMode + "|" + fxCol + "|" + fxMask + "|" + modeFX, true);
    }
    if (force || skChanged)
    {
        string lvStr = "", prStr = "";
        for (int i = 0; i < IN4_WM_SKILL_COUNT; ++i)
        {
            st.lastWmSk[i] = curSk[i];
            int lv = curSk[i] & 0xFF; if (lv > 100) lv = 100;
            int pr = (curSk[i] >> 8) & 0xFF; if (pr > 99) pr = 99;
            if (i > 0) { lvStr += ","; prStr += ","; }
            lvStr += "" + lv; prStr += "" + pr;
        }
        SendWire(p, "WML|" + st.wmSeq + "|" + lvStr, true);
        SendWire(p, "WMP|" + st.wmSeq + "|" + prStr, true);
    }
    if (force || recChanged)
    {
        string rStr = "";
        for (int i = 0; i < 8; ++i) { st.lastWmRec[i] = curRec[i]; if (i > 0) rStr += "|"; rStr += "" + curRec[i]; }
        SendWire(p, "WMR|" + st.wmSeq + "|" + rStr, true);
    }
    if (force || kl0Changed)
    {
        string k0 = "";
        for (int j = 0; j < 14; ++j) { st.lastWmKl[j] = curKl[j]; if (j > 0) k0 += ","; k0 += "" + curKl[j]; }
        SendWire(p, "WMK|" + st.wmSeq + "|0|" + k0, true);
    }
    if (force || kl1Changed)
    {
        string k1 = "";
        for (int j = 14; j < IN4_AW_GUN_COUNT; ++j) { st.lastWmKl[j] = curKl[j]; if (j > 14) k1 += ","; k1 += "" + curKl[j]; }
        SendWire(p, "WMK|" + st.wmSeq + "|1|" + k1, true);
    }
}

void PushPendingWmAck(CBasePlayer@ p, In4State@ st)
{
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int raw = GetKvInt(kv, "$i_wm_ack", 0);
    if (raw <= 0 || raw == st.lastWmAckRaw) return;
    st.lastWmAckRaw = raw;
    SendWire(p, "ACK|wm|" + (raw & 0xFF) + "|" + ((raw >> 8) & 0xFF) + "|" + ((raw >> 16) & 0xFF), true);
}

void PushPendingWmOpen(CBasePlayer@ p, In4State@ st)
{
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int openRaw = GetKvInt(kv, "$i_wm_open_wm_seq", 0);
    if (openRaw <= 0 || openRaw == st.lastWmOpenSeq) return;
    st.lastWmOpenSeq = openRaw;
    int tab = openRaw & 3;
    PushWmSnapshot(p, st, true);
    SendWire(p, tab == 1 ? "OPEN|fx" : (tab == 2 ? "OPEN|record" : "OPEN|wm"), true);
}

// ==================== !xp Diff Emitter (XP1 + XP2) ====================

void PushXpSnapshot(CBasePlayer@ p, In4State@ st, bool force)
{
    if (p is null || st is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null || !kv.HasKeyvalue("$i_pxp_lv")) return;

    array<string> k1 = { "$i_pxp_pres", "$i_pxp_lv", "$i_pxp_xp", "$i_pxp_need", "$i_pxp_pool", "$i_pxp_coins", "$i_pxp_kills" };
    array<string> k2 = { "$i_pxp_umsk", "$i_pxp_emsk", "$i_pxp_hp", "$i_pxp_ap", "$i_pxp_flags", "$i_pxp_aura", "$i_pxp_gear" };

    bool c1 = !st.hasXpSent, c2 = !st.hasXpSent;
    array<int> v1(7, 0), v2(7, 0);
    for (int i = 0; i < 7; ++i)
    {
        int a = GetKvInt(kv, k1[i], 0); if (a < 0) a = 0; if (a > 999999999) a = 999999999;
        v1[i] = a; if (a != st.lastXp1[i]) c1 = true;
        int b = GetKvInt(kv, k2[i], 0); if (b < 0) b = 0; if (b > 999999999) b = 999999999;
        v2[i] = b; if (b != st.lastXp2[i]) c2 = true;
    }
    if (!force && !c1 && !c2) return;

    if (++st.xpSeq > 999999999) st.xpSeq = 1;
    st.hasXpSent = true;
    if (force || c1)
    {
        string s = "";
        for (int i = 0; i < 7; ++i) { st.lastXp1[i] = v1[i]; if (i > 0) s += "|"; s += "" + v1[i]; }
        SendWire(p, "XP1|" + st.xpSeq + "|" + s, true);
    }
    if (force || c2)
    {
        string s = "";
        for (int i = 0; i < 7; ++i) { st.lastXp2[i] = v2[i]; if (i > 0) s += "|"; s += "" + v2[i]; }
        SendWire(p, "XP2|" + st.xpSeq + "|" + s, true);
    }
}

void PushPendingXpAck(CBasePlayer@ p, In4State@ st)
{
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int raw = GetKvInt(kv, "$i_pxp_ack", 0);
    if (raw <= 0 || raw == st.lastXpAckRaw) return;
    st.lastXpAckRaw = raw;
    SendWire(p, "ACK|xp|" + (raw & 0xFF) + "|" + ((raw >> 8) & 0xFF) + "|" + ((raw >> 16) & 0xFF), true);
}

void PushPendingXpOpen(CBasePlayer@ p, In4State@ st)
{
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int openSeq = GetKvInt(kv, "$i_pxp_open_seq", 0);
    if (openSeq <= 0 || openSeq == st.lastXpOpenSeq) return;
    st.lastXpOpenSeq = openSeq;
    PushXpSnapshot(p, st, true);
    SendWire(p, "OPEN|xp", true);
}

void PushOnlinePlayers(CBasePlayer@ p, In4State@ st, bool force)
{
    if (p is null || st is null || g_PlayerFuncs.AdminLevel(p) < ADMIN_YES) return;
    string sig = "";
    array<int> slots;
    array<string> names;
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(i);
        if (q is null || !q.IsConnected()) continue;
        string nm = string(q.pev.netname);
        nm.Replace("|", " ");
        nm.Replace("\r", "");
        nm.Replace("\n", " ");
        nm = TruncateUtf8(nm, 64);
        slots.insertLast(i);
        names.insertLast(nm);
        sig += "" + i + ":" + nm + ";";
    }
    if (!force && sig == st.lastPlayersSig) return;
    st.lastPlayersSig = sig;
    if (++st.playersSeq > 999999999) st.playersSeq = 1;
    SendWire(p, "PLRS|" + st.playersSeq, true);
    for (uint k = 0; k < slots.length(); ++k)
    {
        SendWire(p, "PLR|" + slots[k] + "|" + names[k], true);
    }
}

void PushAdminTargetSnapshot(CBasePlayer@ p, In4State@ st, bool force)
{
    if (p is null || st is null || g_PlayerFuncs.AdminLevel(p) < ADMIN_YES) return;
    int sl = st.inspectSlot;
    if (sl < 1 || sl > g_Engine.maxClients) return;

    CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(sl);
    if (q is null || !q.IsConnected() || (q.pev.flags & FL_FAKECLIENT) != 0)
    {
        if (force || st.lastAdm1Sig != "EMPTY")
        {
            st.lastAdm1Sig = "EMPTY";
            st.lastAdmWSig = "";
            st.lastAdmASig = "";
            SendWire(p, "ADM1|0|0|0|0|0|0|0|0", true);
        }
        return;
    }

    CustomKeyvalues@ qkv = q.GetCustomKeyvalues();
    if (qkv is null) return;

    int pres  = GetKvInt(qkv, "$i_pxp_pres", 0);
    int lv    = GetKvInt(qkv, "$i_pxp_lv", 1);
    int coins = GetKvInt(qkv, "$i_pxp_coins", 0);
    int hpT   = GetKvInt(qkv, "$i_pxp_hp", 0);
    int apT   = GetKvInt(qkv, "$i_pxp_ap", 0);
    int money = GetKvInt(qkv, "$i_buy_money", 0);
    if (pres < 0) pres = 0;
    if (lv < 1) lv = 1;
    if (coins < 0) coins = 0;
    if (hpT < 0) hpT = 0; if (hpT > 8) hpT = 8;
    if (apT < 0) apT = 0; if (apT > 8) apT = 8;
    if (money < 0) money = 0;

    string sig1 = "" + sl + "|" + pres + "|" + lv + "|" + coins + "|" + money + "|" + hpT + "|" + apT;

    bool hasWm = qkv.HasKeyvalue("$i_wm_sk_0");
    string wPayload = "";
    if (hasWm)
    {
        for (int k = 0; k < IN4_WM_SKILL_COUNT; ++k)
        {
            int skLv = GetKvInt(qkv, "$i_wm_sk_" + k, 0) & 0xFF;
            if (skLv < 0) skLv = 0;
            if (skLv > 100) skLv = 100;
            if (k > 0) wPayload += ",";
            wPayload += "" + skLv;
        }
    }

    bool hasAw = qkv.HasKeyvalue("$i_wm_aw_rk_lo");
    string aPayload = "";
    if (hasAw)
    {
        int rkLo  = GetKvInt(qkv, "$i_wm_aw_rk_lo", 0);
        int rkMid = GetKvInt(qkv, "$i_wm_aw_rk_mid", 0);
        int rkHi  = GetKvInt(qkv, "$i_wm_aw_rk_hi", 0);
        for (int j = 0; j < IN4_AW_GUN_COUNT; ++j)
        {
            int r = 0;
            if (j < 10) r = (rkLo >> (j * 3)) & 7;
            else if (j < 20) r = (rkMid >> ((j - 10) * 3)) & 7;
            else r = (rkHi >> ((j - 20) * 3)) & 7;
            if (r > 5) r = 5;
            aPayload += "" + r;
        }
    }

    bool c1 = force || sig1 != st.lastAdm1Sig;
    bool cW = hasWm && (force || ("" + sl + "|" + wPayload) != st.lastAdmWSig);
    bool cA = hasAw && (force || ("" + sl + "|" + aPayload) != st.lastAdmASig);
    if (!c1 && !cW && !cA) return;

    if (++st.admSeq > 999999999) st.admSeq = 1;
    if (c1)
    {
        st.lastAdm1Sig = sig1;
        SendWire(p, "ADM1|" + st.admSeq + "|" + sig1, true);
    }
    if (cW)
    {
        st.lastAdmWSig = "" + sl + "|" + wPayload;
        SendWire(p, "ADMW|" + st.admSeq + "|" + sl + "|" + wPayload, true);
    }
    if (cA)
    {
        st.lastAdmASig = "" + sl + "|" + aPayload;
        SendWire(p, "ADMA|" + st.admSeq + "|" + sl + "|" + aPayload, true);
    }
}

void PushFarmSnapshot(CBasePlayer@ p, In4State@ st, bool force)
{
    if (p is null || st is null || g_PlayerFuncs.AdminLevel(p) < ADMIN_YES) return;
    PushOnlinePlayers(p, st, force);
    PushAdminTargetSnapshot(p, st, force);
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null || !kv.HasKeyvalue("$i_lf_meta")) return;

    array<string> k1 = { "$i_lf_meta", "$i_lf_opt_mask", "$i_lf_tune_mask", "$i_lf_dis_lo", "$i_lf_dis_hi" };
    array<string> k2 = { "$i_lf_live", "$i_lf_sys", "$i_lf_perf", "$i_lf_ent" };
    bool c1 = !st.hasFarmSent, c2 = !st.hasFarmSent;
    array<int> v1(5, 0), v2(4, 0);
    for (int i = 0; i < 5; ++i) { v1[i] = GetKvInt(kv, k1[i], 0); if (v1[i] != st.lastFm1[i]) c1 = true; }
    for (int i = 0; i < 4; ++i) { v2[i] = GetKvInt(kv, k2[i], 0); if (v2[i] != st.lastFm2[i]) c2 = true; }
    if (!force && !c1 && !c2) return;

    if (++st.farmSeq > 999999999) st.farmSeq = 1;
    st.hasFarmSent = true;
    if (force || c1)
    {
        for (int i = 0; i < 5; ++i) st.lastFm1[i] = v1[i];
        int meta = v1[0];
        SendWire(p, "FM1|" + st.farmSeq + "|" + (meta & 3) + "|" + ((meta & 4) != 0 ? 1 : 0)
                    + "|" + ((meta & 8) != 0 ? 1 : 0) + "|" + ((meta >> 4) & 0xFF)
                    + "|" + v1[1] + "|" + v1[2] + "|" + v1[3] + "|" + v1[4], true);
    }
    if (force || c2)
    {
        for (int i = 0; i < 4; ++i) st.lastFm2[i] = v2[i];
        int lv = v2[0], sy = v2[1], pf = v2[2], en = v2[3];
        SendWire(p, "FM2|" + st.farmSeq + "|" + (lv & 0x3FF) + "|" + ((lv >> 10) & 0x3FF) + "|" + ((lv >> 20) & 0x3FF)
                    + "|" + (sy & 0x3FF) + "|" + ((sy >> 10) & 0xFF) + "|" + ((sy >> 18) & 0xFF)
                    + "|" + ((sy >> 26) & 1) + "|" + ((sy >> 27) & 1)
                    + "|" + (pf & 0xFF) + "|" + ((pf >> 8) & 0xFF) + "|" + ((pf >> 16) & 0xFF) + "|" + ((pf >> 24) & 0xFF)
                    + "|" + (en & 0xFFFF) + "|" + ((en >> 16) & 0xFFFF), true);
    }
}

void PushPendingFarmAck(CBasePlayer@ p, In4State@ st)
{
    if (p is null || st is null || g_PlayerFuncs.AdminLevel(p) < ADMIN_YES) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int raw = GetKvInt(kv, "$i_lf_ack", 0);
    if (raw <= 0 || raw == st.lastFarmAck) return;
    st.lastFarmAck = raw;
    SendWire(p, "ACK|farm|" + (raw & 0xFF) + "|" + ((raw >> 8) & 0xFF) + "|" + ((raw >> 16) & 0xFF), true);
}

void TickDiff()
{
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (!IsActivePlayer(p, i)) continue;
        In4State@ st = g_in4[i];
        PushPendingOpen(p, st);      PushBuySnapshot(p, st, false); PushPendingAck(p, st);
        PushPendingUltOpen(p, st);   PushUltSnapshot(p, st, false); PushPendingUltAck(p, st);
        PushPendingAwOpen(p, st);    PushAwSnapshot(p, st, false);  PushPendingAwAck(p, st);
        PushPendingWmOpen(p, st);    PushWmSnapshot(p, st, false);  PushPendingWmAck(p, st);
        PushPendingXpOpen(p, st);    PushXpSnapshot(p, st, false);  PushPendingXpAck(p, st);
        PushFarmSnapshot(p, st, false); PushPendingFarmAck(p, st);
    }
}

void ApplyState(CBasePlayer@ p, bool enable, bool persist)
{
    if (p is null || !p.IsConnected() || (p.pev.flags & FL_FAKECLIENT) != 0) return;
    const int id = p.entindex();
    if (id < 1 || id >= int(g_in4.length()) || g_in4[id] is null) return;
    In4State@ st = g_in4[id];

    if (!enable && st.active) SendWire(p, "CLOSE|*", true);

    st.active = enable;
    st.ResetSnapshot();
    SetBridgeFlag(p, enable ? 1 : 0);

    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv !is null)
    {
        st.lastOpenSeq    = GetKvInt(kv, "$i_buy_open_seq", 0);
        st.lastAckRaw     = GetKvInt(kv, "$i_buy_ack", 0);
        st.lastUltOpenSeq = GetKvInt(kv, "$i_wm_open_seq", 0);
        st.lastUltAckRaw  = GetKvInt(kv, "$i_wm_ult_ack", 0);
        st.lastAwOpenSeq  = GetKvInt(kv, "$i_wm_aw_open_seq", 0);
        st.lastAwAckRaw   = GetKvInt(kv, "$i_wm_aw_ack", 0);
        st.lastWmOpenSeq  = GetKvInt(kv, "$i_wm_open_wm_seq", 0);
        st.lastWmAckRaw   = GetKvInt(kv, "$i_wm_ack", 0);
        st.lastXpOpenSeq  = GetKvInt(kv, "$i_pxp_open_seq", 0);
        st.lastXpAckRaw   = GetKvInt(kv, "$i_pxp_ack", 0);
        st.lastFarmAck    = GetKvInt(kv, "$i_lf_ack", 0);
        if (!enable)
        {
            kv.SetKeyvalue("$i_in4_buy_req", 0); kv.SetKeyvalue("$i_in4_ult_req", 0);
            kv.SetKeyvalue("$i_in4_aw_req", 0);  kv.SetKeyvalue("$i_in4_wm_req", 0);
            kv.SetKeyvalue("$i_in4_xp_req", 0);  kv.SetKeyvalue("$i_in4_farm_req", 0);
        }
    }

    if (persist) SavePref(p, enable);
    if (enable)
    {
        SendHello(p);
        PushBuySnapshot(p, st, true); PushUltSnapshot(p, st, true);
        PushAwSnapshot(p, st, true);  PushWmSnapshot(p, st, true);
        PushXpSnapshot(p, st, true);  PushFarmSnapshot(p, st, true);
    }
}

void RestorePrefDelayed(EHandle hPlr, int attempt)
{
    CBasePlayer@ p = cast<CBasePlayer@>(hPlr.GetEntity());
    if (p is null || !p.IsConnected()) return;
    int pref = LoadPref(p);
    if (pref < 0)
    {
        if (attempt < 3) g_Scheduler.SetTimeout("RestorePrefDelayed", 2.0f, hPlr, attempt + 1);
        return;
    }
    if (pref == 1) ApplyState(p, true, false);
}

// ==================== Hooks & Client Commands ====================

HookReturnCode OnJoin(CBasePlayer@ p)
{
    if (p is null) return HOOK_CONTINUE;
    ClearPlayerBridge(p, p.entindex());
    g_Scheduler.SetTimeout("RestorePrefDelayed", 1.5f, EHandle(p), 1);
    return HOOK_CONTINUE;
}

HookReturnCode OnLeave(CBasePlayer@ p)
{
    if (p is null) return HOOK_CONTINUE;
    ClearPlayerBridge(p, p.entindex());
    return HOOK_CONTINUE;
}

void OnCmdHello(const CCommand@ args)
{
    CBasePlayer@ p = g_ConCommandSystem.GetCurrentPlayer();
    if (p is null || !p.IsConnected() || (p.pev.flags & FL_FAKECLIENT) != 0) return;
    int enable = (args.ArgC() >= 2) ? ParseStrictInt(args.Arg(1), 1) : 1;
    if (enable < 0) enable = 0;
    ApplyState(p, enable == 1, true);
}

void OnCmdAction(const CCommand@ args)
{
    CBasePlayer@ p = g_ConCommandSystem.GetCurrentPlayer();
    if (p is null || !p.IsConnected() || (p.pev.flags & FL_FAKECLIENT) != 0) return;
    const int id = p.entindex();
    if (!IsActivePlayer(p, id) || args.ArgC() < 3) return;

    In4State@ st = g_in4[id];
    string scope = args.Arg(1); scope.ToLowercase();

    // Self-heal cooldown timestamps if map change reset g_Engine.time
    if (st.nextSyncAt  > g_Engine.time + IN4_SYNC_COOLDOWN + 2.0f)   st.nextSyncAt  = 0.0f;
    if (st.nextBuyAt   > g_Engine.time + IN4_BUY_COOLDOWN + 2.0f)    st.nextBuyAt   = 0.0f;
    if (st.nextUltAt   > g_Engine.time + IN4_ULT_COOLDOWN + 2.0f)    st.nextUltAt   = 0.0f;
    if (st.nextAwAt    > g_Engine.time + IN4_AW_COOLDOWN + 2.0f)     st.nextAwAt    = 0.0f;
    if (st.nextWmAt    > g_Engine.time + IN4_WM_COOLDOWN + 2.0f)     st.nextWmAt    = 0.0f;
    if (st.nextXpAt    > g_Engine.time + IN4_XP_COOLDOWN + 2.0f)     st.nextXpAt    = 0.0f;
    if (st.nextFarmAt  > g_Engine.time + IN4_FARM_COOLDOWN + 2.0f)   st.nextFarmAt  = 0.0f;
    if (st.nextPadmAt  > g_Engine.time + IN4_PADM_COOLDOWN + 2.0f)   st.nextPadmAt  = 0.0f;
    if (st.nextRlAckAt > g_Engine.time + IN4_RL_ACK_COOLDOWN + 2.0f) st.nextRlAckAt = 0.0f;

    if (scope == "sync")
    {
        string target = args.Arg(2); target.ToLowercase();
        if (g_Engine.time >= st.nextSyncAt)
        {
            st.nextSyncAt = g_Engine.time + IN4_SYNC_COOLDOWN;
            SendHello(p);
            if (target == "buy" || target == "all") PushBuySnapshot(p, st, true);
            if (target == "ult" || target == "all") PushUltSnapshot(p, st, true);
            if (target == "aw"  || target == "all") PushAwSnapshot(p, st, true);
            if (target == "wm"  || target == "all") PushWmSnapshot(p, st, true);
            if (target == "xp"  || target == "all") PushXpSnapshot(p, st, true);
            if (target == "farm" || target == "all") PushFarmSnapshot(p, st, true);
        }
        return;
    }

    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;

    if (scope == "buy")
    {
        int itemIdx = ParseStrictInt(args.Arg(2), 99);
        if (!((itemIdx >= 1 && itemIdx <= IN4_SHOP_ITEM_COUNT) || itemIdx == 98 || itemIdx == 99))
        { SendWire(p, "ACK|buy|0|" + IN4_ACK_BAD_ITEM + "|0|" + (st.lastMoney >= 0 ? st.lastMoney : 0), true); return; }
        if (g_Engine.time < st.nextBuyAt)
        { if (g_Engine.time >= st.nextRlAckAt) { st.nextRlAckAt = g_Engine.time + IN4_RL_ACK_COOLDOWN; SendWire(p, "ACK|buy|0|" + IN4_ACK_RATE_LIMIT + "|" + itemIdx + "|" + (st.lastMoney >= 0 ? st.lastMoney : 0), true); } return; }
        st.nextBuyAt = g_Engine.time + IN4_BUY_COOLDOWN;
        if (++st.buyReqSeq > 999999999) st.buyReqSeq = 1;
        kv.SetKeyvalue("$i_in4_buy_req", itemIdx); kv.SetKeyvalue("$i_in4_buy_seq", st.buyReqSeq);
        return;
    }

    if (scope == "ult" && args.ArgC() >= 4)
    {
        int gunIdx = ParseStrictInt(args.Arg(2), IN4_ULT_GUN_COUNT - 1);
        int slot   = ParseStrictInt(args.Arg(3), 9);
        if (gunIdx < 0 || !((slot >= 0 && slot <= 2) || slot == 9))
        { SendWire(p, "ACK|ult|0|" + IN4_ULT_ACK_BAD + "|0|0", true); return; }
        if (g_Engine.time < st.nextUltAt)
        { if (g_Engine.time >= st.nextRlAckAt) { st.nextRlAckAt = g_Engine.time + IN4_RL_ACK_COOLDOWN; SendWire(p, "ACK|ult|0|" + IN4_ULT_ACK_RL + "|" + gunIdx + "|" + (slot == 9 ? 0 : slot), true); } return; }
        st.nextUltAt = g_Engine.time + IN4_ULT_COOLDOWN;
        if (++st.ultReqSeq > 999999999) st.ultReqSeq = 1;
        kv.SetKeyvalue("$i_in4_ult_req", gunIdx | (slot << 8)); kv.SetKeyvalue("$i_in4_ult_seq", st.ultReqSeq);
        return;
    }

    if (scope == "aw")
    {
        int action = ParseStrictInt(args.Arg(2), 3);
        int argVal = (args.ArgC() >= 4) ? ParseStrictInt(args.Arg(3), 3) : 0;
        if (!((action == 1) || (action == 2) || (action == 3 && argVal >= 1 && argVal <= 3)))
        { SendWire(p, "ACK|aw|0|" + IN4_AW_ACK_BAD + "|0", true); return; }
        if (g_Engine.time < st.nextAwAt)
        { if (g_Engine.time >= st.nextRlAckAt) { st.nextRlAckAt = g_Engine.time + IN4_RL_ACK_COOLDOWN; SendWire(p, "ACK|aw|0|" + IN4_AW_ACK_RL + "|0", true); } return; }
        st.nextAwAt = g_Engine.time + IN4_AW_COOLDOWN;
        if (++st.awReqSeq > 999999999) st.awReqSeq = 1;
        kv.SetKeyvalue("$i_in4_aw_req", action | (argVal << 8)); kv.SetKeyvalue("$i_in4_aw_seq", st.awReqSeq);
        return;
    }

    if (scope == "wm")
    {
        int action = ParseStrictInt(args.Arg(2), 8);
        int argVal = (args.ArgC() >= 4) ? ParseStrictInt(args.Arg(3), 18) : 0;
        bool valid = (action >= 1 && action <= 3) || action == 8
                  || (action == 4 && argVal >= 0 && argVal <= 3)
                  || (action == 5 && argVal >= 0 && argVal <= 5)
                  || (action == 6 && argVal >= 0 && argVal <= 18)
                  || (action == 7 && argVal >= 0 && argVal <= 2);
        if (!valid) { SendWire(p, "ACK|wm|0|" + IN4_WM_ACK_BAD + "|0", true); return; }
        if (g_Engine.time < st.nextWmAt)
        { if (g_Engine.time >= st.nextRlAckAt) { st.nextRlAckAt = g_Engine.time + IN4_RL_ACK_COOLDOWN; SendWire(p, "ACK|wm|0|" + IN4_WM_ACK_RL + "|0", true); } return; }
        st.nextWmAt = g_Engine.time + IN4_WM_COOLDOWN;
        if (++st.wmReqSeq > 999999999) st.wmReqSeq = 1;
        kv.SetKeyvalue("$i_in4_wm_req", action | (argVal << 8)); kv.SetKeyvalue("$i_in4_wm_seq", st.wmReqSeq);
        return;
    }

    if (scope == "xp")
    {
        int action = ParseStrictInt(args.Arg(2), 10);
        int argVal = (args.ArgC() >= 4) ? ParseStrictInt(args.Arg(3), 10) : 0;
        bool valid = (action >= 1 && action <= 3) || (action >= 6 && action <= 8)
                  || ((action == 4 || action == 5) && argVal >= 0 && argVal < IN4_XP_SKILL_COUNT)
                  || (action == 9 && argVal >= 0 && argVal <= 2)
                  || (action == 10 && argVal >= 0 && argVal <= 6);
        if (!valid) { SendWire(p, "ACK|xp|0|" + IN4_XP_ACK_BAD + "|0", true); return; }
        if (g_Engine.time < st.nextXpAt)
        { if (g_Engine.time >= st.nextRlAckAt) { st.nextRlAckAt = g_Engine.time + IN4_RL_ACK_COOLDOWN; SendWire(p, "ACK|xp|0|" + IN4_XP_ACK_RL + "|0", true); } return; }
        st.nextXpAt = g_Engine.time + IN4_XP_COOLDOWN;
        if (++st.xpReqSeq > 999999999) st.xpReqSeq = 1;
        kv.SetKeyvalue("$i_in4_xp_req", action | (argVal << 8)); kv.SetKeyvalue("$i_in4_xp_seq", st.xpReqSeq);
        return;
    }

    if (scope == "farm")
    {
        if (g_PlayerFuncs.AdminLevel(p) < ADMIN_YES) { SendWire(p, "ACK|farm|0|" + IN4_FM_ACK_BAD + "|0", true); return; }
        int action = ParseStrictInt(args.Arg(2), 9);
        int argVal = (args.ArgC() >= 4) ? ParseStrictInt(args.Arg(3), 120) : 0;
        bool valid = (action == 1 && argVal >= 0 && argVal <= 3)
                  || (action == 2 && argVal >= 0 && argVal < 15)
                  || (action == 3 && argVal >= 0 && argVal < 7)
                  || (action == 4 && argVal >= 80 && argVal <= 120)
                  || (action == 5 || action == 6 || action == 8 || action == 9)
                  || (action == 7 && argVal >= 1 && argVal <= 50);
        if (!valid) { SendWire(p, "ACK|farm|0|" + IN4_FM_ACK_BAD + "|0", true); return; }
        if (g_Engine.time < st.nextFarmAt)
        { if (g_Engine.time >= st.nextRlAckAt) { st.nextRlAckAt = g_Engine.time + IN4_RL_ACK_COOLDOWN; SendWire(p, "ACK|farm|0|" + IN4_FM_ACK_RL + "|0", true); } return; }
        st.nextFarmAt = g_Engine.time + IN4_FARM_COOLDOWN;
        if (++st.farmReqSeq > 999999999) st.farmReqSeq = 1;
        kv.SetKeyvalue("$i_in4_farm_req", action | (argVal << 8)); kv.SetKeyvalue("$i_in4_farm_seq", st.farmReqSeq);
        return;
    }

    if (scope == "padm")
    {
        if (g_PlayerFuncs.AdminLevel(p) < ADMIN_YES)
        {
            SendWire(p, "ACK|padm|0|" + IN4_PADM_ACK_BAD + "|0", true);
            return;
        }
        string op = args.Arg(2); op.ToLowercase();

        if (op == "inspect")
        {
            int sl = (args.ArgC() >= 4) ? ParseStrictInt(args.Arg(3), 32) : 0;
            if (sl < 0) { SendWire(p, "ACK|padm|0|" + IN4_PADM_ACK_BAD + "|0", true); return; }
            st.inspectSlot = sl;
            st.lastAdm1Sig = ""; st.lastAdmWSig = ""; st.lastAdmASig = "";
            RefreshInspectFlags();
            if (sl > 0) PushAdminTargetSnapshot(p, st, true);
            return;
        }

        if (g_Engine.time < st.nextPadmAt)
        {
            if (g_Engine.time >= st.nextRlAckAt)
            {
                st.nextRlAckAt = g_Engine.time + IN4_RL_ACK_COOLDOWN;
                SendWire(p, "ACK|padm|0|" + IN4_PADM_ACK_RL + "|0", true);
            }
            return;
        }
        st.nextPadmAt = g_Engine.time + IN4_PADM_COOLDOWN;
        if (++st.padmReqSeq > 255) st.padmReqSeq = 1;
        int pseq = st.padmReqSeq;

        if (args.ArgC() < 4) { SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true); return; }
        int sl = ParseStrictInt(args.Arg(3), 32);
        if (sl < 0) { SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true); return; }

        string sid = "";
        if (sl == 0)
        {
            sid = "ALL";
        }
        else
        {
            CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(sl);
            if (q is null || !q.IsConnected() || (q.pev.flags & FL_FAKECLIENT) != 0)
            {
                SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true);
                return;
            }
            sid = g_EngineFuncs.GetPlayerAuthId(q.edict());
            if (sid.IsEmpty() || sid == "STEAM_ID_PENDING" || sid == "UNKNOWN")
            {
                SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true);
                return;
            }
        }

        string rid = NextAdmRid();

        if (op == "xp_set" && sl > 0 && args.ArgC() >= 6)
        {
            int lv = ParseStrictInt(args.Arg(4), 99999999);
            int pr = ParseStrictInt(args.Arg(5), 999999);
            if (lv < 1 || pr < 0 || !AppendAdminQueueLine(IN4_WEB_PXP_FILE, "SET|" + rid + "|" + sid + "|" + lv + "|" + pr))
            { SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true); return; }
            SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_XP_SET + "|" + sl, true);
            return;
        }
        if (op == "xp_add" && sl > 0 && args.ArgC() >= 5)
        {
            int amt = ParseStrictInt(args.Arg(4), 99999999);
            if (amt < 1 || !AppendAdminQueueLine(IN4_WEB_PXP_FILE, "ADDXP|" + rid + "|" + sid + "|" + amt))
            { SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true); return; }
            SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_XP_ADD + "|" + sl, true);
            return;
        }
        if (op == "coin_set" && sl > 0 && args.ArgC() >= 5)
        {
            int coins = ParseStrictInt(args.Arg(4), 999999);
            if (coins < 0 || !AppendAdminQueueLine(IN4_WEB_PXP_FILE, "COIN_SET|" + rid + "|" + sid + "|" + coins))
            { SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true); return; }
            SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_COIN + "|" + sl, true);
            return;
        }
        if (op == "coin_add" && sl > 0 && args.ArgC() >= 5)
        {
            bool ok = false;
            int delta = ParseSignedInt(args.Arg(4), -999999, 999999, ok);
            if (!ok || delta == 0 || !AppendAdminQueueLine(IN4_WEB_PXP_FILE, "COIN|" + rid + "|" + sid + "|" + delta))
            { SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true); return; }
            SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_COIN + "|" + sl, true);
            return;
        }
        if (op == "xp_reset" && sl > 0)
        {
            if (!AppendAdminQueueLine(IN4_WEB_PXP_FILE, "RESET|" + rid + "|" + sid))
            { SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true); return; }
            SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_XP_RESET + "|" + sl, true);
            return;
        }
        if (op == "money_set" && sl > 0 && args.ArgC() >= 5)
        {
            int amt = ParseStrictInt(args.Arg(4), 999999999);
            if (amt < 0 || !AppendAdminQueueLine(IN4_WEB_BUY_FILE, "SET|" + rid + "|" + sid + "|" + amt))
            { SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true); return; }
            SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_MONEY + "|" + sl, true);
            return;
        }
        if (op == "money_add" && args.ArgC() >= 5)
        {
            int amt = ParseStrictInt(args.Arg(4), 999999999);
            string line = (sl == 0) ? ("ALL_ADD|" + rid + "|" + amt) : ("ADD|" + rid + "|" + sid + "|" + amt);
            if (amt < 1 || !AppendAdminQueueLine(IN4_WEB_BUY_FILE, line))
            { SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true); return; }
            SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_MONEY + "|" + sl, true);
            return;
        }
        if (op == "wm_set" && args.ArgC() >= 6)
        {
            int grp = ParseStrictInt(args.Arg(4), IN4_WM_SKILL_COUNT);
            int lv  = ParseStrictInt(args.Arg(5), 100);
            if (grp < 0 || lv < 0 || !AppendAdminQueueLine(IN4_WEB_WM_FILE, "SET|" + rid + "|" + sid + "|" + grp + "|" + lv))
            { SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true); return; }
            SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_WM + "|" + grp, true);
            return;
        }
        if (op == "aw_set" && args.ArgC() >= 6)
        {
            bool gunOk = false;
            int gun = ParseSignedInt(args.Arg(4), -1, IN4_AW_GUN_COUNT - 1, gunOk);
            int rnk = ParseStrictInt(args.Arg(5), 5);
            if (!gunOk || rnk < 0 || !AppendAdminQueueLine(IN4_WEB_WM_FILE, "AW_SET|" + rid + "|" + sid + "|" + gun + "|" + rnk))
            { SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true); return; }
            SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_AW + "|" + rnk, true);
            return;
        }
        if (op == "ult_op" && args.ArgC() >= 5)
        {
            int subOp = ParseStrictInt(args.Arg(4), 8);
            string line = "";
            if (subOp == 1) line = "ULT_RESETCD|" + rid + "|" + sid;
            else if (subOp == 2) line = "ULT_UNLOCK|" + rid + "|" + sid + "|1";
            else if (subOp == 3) line = "ULT_UNLOCK|" + rid + "|" + sid + "|0";
            else if (subOp == 4) line = "ULT_TEST|" + rid + "|" + sid + "|1";
            else if (subOp == 5) line = "ULT_TEST|" + rid + "|" + sid + "|0";
            else if (subOp == 6) line = "ULT_STOP|" + rid;
            else if (subOp == 7) line = "FX_QUIET|" + rid + "|1";
            else if (subOp == 8) line = "FX_QUIET|" + rid + "|0";
            if (line.IsEmpty() || !AppendAdminQueueLine(IN4_WEB_WM_FILE, line))
            { SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true); return; }
            SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_ULT + "|" + subOp, true);
            return;
        }
        if (op == "heal")
        {
            int healed = 0;
            for (int hi = 1; hi <= g_Engine.maxClients; ++hi)
            {
                if (sl > 0 && hi != sl) continue;
                CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(hi);
                if (q is null || !q.IsConnected() || !q.IsAlive()) continue;
                float maxHp = q.pev.max_health > 100.0f ? q.pev.max_health : 100.0f;
                float maxAp = 100.0f;
                CustomKeyvalues@ qkv = q.GetCustomKeyvalues();
                if (qkv !is null && qkv.HasKeyvalue("$f_pxp_max_ap"))
                {
                    float liveAp = qkv.GetKeyvalue("$f_pxp_max_ap").GetFloat();
                    if (liveAp > maxAp) maxAp = liveAp;
                }
                q.pev.health = maxHp;
                q.pev.armorvalue = maxAp;
                g_PlayerFuncs.ClientPrint(q, HUD_PRINTTALK, "[管理台] 管理员已为你恢复满血满甲！\n");
                ++healed;
            }
            if (sl > 0 && healed == 0)
            { SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true); return; }
            SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_HEAL + "|" + sl, true);
            return;
        }

        SendWire(p, "ACK|padm|" + pseq + "|" + IN4_PADM_ACK_BAD + "|0", true);
    }
}

void Tell(CBasePlayer@ p, const string& in msg)
{
    g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[IN4-UI] " + msg + "\n");
}

HookReturnCode OnChat(SayParameters@ args)
{
    const CCommand@ cmd = args.GetArguments();
    if (cmd.ArgC() < 1) return HOOK_CONTINUE;
    string head = cmd[0]; head.ToLowercase();
    if (head != "!in4" && head != "/in4") return HOOK_CONTINUE;

    args.ShouldHide = true;
    CBasePlayer@ p = args.GetPlayer();
    if (p is null || !p.IsConnected()) return HOOK_HANDLED;
    const int id = p.entindex();
    if (id < 1 || id >= int(g_in4.length()) || g_in4[id] is null) return HOOK_HANDLED;

    string sub = (cmd.ArgC() >= 2) ? cmd[1] : "status"; sub.ToLowercase();
    if (sub == "off")
    {
        ApplyState(p, false, true);
        Tell(p, "已关闭图形化菜单桥接，!buy / !ult / !aw / !wm / !xp 已切回经典文字菜单。");
    }
    else if (sub == "on")
    {
        ApplyState(p, true, true);
        Tell(p, "已激活 In4 UI 桥接 (v5: buy, ult, aw, wm, xp)，按 O 键打开图形化主目录。");
    }
    else if (sub == "sync" || sub == "reload")
    {
        if (!g_in4[id].active) ApplyState(p, true, true);
        else
        {
            SendHello(p);
            PushBuySnapshot(p, g_in4[id], true); PushUltSnapshot(p, g_in4[id], true);
            PushAwSnapshot(p, g_in4[id], true);  PushWmSnapshot(p, g_in4[id], true);
            PushXpSnapshot(p, g_in4[id], true);
        }
        Tell(p, "已重新同步 In4 UI 全部状态快照。");
    }
    else
    {
        string state = g_in4[id].active ? "已激活 (v5: buy, ult, aw, wm, xp)" : "未开启 (经典菜单)";
        Tell(p, "图形 UI 状态: " + state + " | 用法: !in4 on / off / sync | 临时经典: !xxx fallback");
    }
    return HOOK_HANDLED;
}
