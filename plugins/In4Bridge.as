// In4Bridge.as — Standalone In4 UI Bridge v3 (Vanilla Sven Co-op 5.26, pure LF)
// Completely isolated from ProjectSvenDivision (\x01SDIV| / .sdiv_hello / $i_sdiv_active):
//   - Wire prefix:    \x01IN4| (TextMsg / HUD_PRINTCONSOLE, payload <= 168B, UTF-8 safe)
//   - Handshake cmd:  .in4_hello <0|1> [clientVer]
//   - Action cmd:     .in4_cmd buy <idx|98|99> | ult <gun> <0|1|2|9> | aw <1|2|3> <arg> | sync <buy|ult|aw|all>
//   - Activation key: $i_in4_active (1=active, 0=vanilla CTextMenu fallback)
//   - Zero $s_* CustomKeyvalues (pure $i_* integer IPC with BuyMenu.as and WeaponMastery.as)
//   - Zero HUD text channels 1~4 occupied
//   - Players who never activate receive ZERO \x01IN4| packets.
// Load order: independent of damage chain; place after PlayerXP.

const string IN4_PREFIX          = "\x01IN4|";
const uint   IN4_MAX_PAYLOAD     = 168; // 5B prefix + 168B + NUL + dest <= 175B < 192B
const int    IN4_PROTO_VER       = 1;
const int    IN4_SHOP_VER        = 1;
const int    IN4_ULT_VER         = 1;
const int    IN4_AW_VER          = 1;
const int    IN4_SHOP_ITEM_COUNT = 28;
const int    IN4_ULT_GUN_COUNT   = 28;
const int    IN4_AW_GUN_COUNT    = 28;
const string IN4_CAPS            = "buy,ult,aw";
const string IN4_STORE_DIR       = "scripts/plugins/store/";
const float  IN4_DIFF_INTERVAL   = 0.15f;
const float  IN4_BUY_COOLDOWN    = 0.15f;
const float  IN4_ULT_COOLDOWN    = 0.15f;
const float  IN4_AW_COOLDOWN     = 0.15f;
const float  IN4_SYNC_COOLDOWN   = 0.50f;
const float  IN4_RL_ACK_COOLDOWN = 0.50f;

// Buy ACK codes aligned with client in4_net / ui_buy
const int IN4_ACK_OK          = 0;
const int IN4_ACK_NO_MONEY    = 1;
const int IN4_ACK_DEAD        = 2;
const int IN4_ACK_NO_STEAMID  = 3;
const int IN4_ACK_BAD_ITEM    = 4;
const int IN4_ACK_RATE_LIMIT  = 5;
const int IN4_ACK_RTD         = 6;
const int IN4_ACK_NO_LAST     = 7;

// Ult ACK codes aligned with client in4_net / ui_ult
const int IN4_ULT_ACK_OK      = 0;
const int IN4_ULT_ACK_LOCKED  = 1;
const int IN4_ULT_ACK_BUSY    = 2;
const int IN4_ULT_ACK_BAD     = 3;
const int IN4_ULT_ACK_AUTO_ON = 4;
const int IN4_ULT_ACK_AUTO_OF = 5;
const int IN4_ULT_ACK_RL      = 6;

// Awakening ACK codes aligned with client in4_net / ui_aw
const int IN4_AW_ACK_HUD_ON   = 0;
const int IN4_AW_ACK_HUD_OFF  = 1;
const int IN4_AW_ACK_FX_ON    = 2;
const int IN4_AW_ACK_FX_OFF   = 3;
const int IN4_AW_ACK_MOD_R1   = 4;
const int IN4_AW_ACK_MOD_R2   = 5;
const int IN4_AW_ACK_MOD_R3   = 6;
const int IN4_AW_ACK_BAD      = 7;
const int IN4_AW_ACK_RL       = 8;

class In4State
{
    bool  active      = false;
    int   wireSeq     = 0;
    int   buyReqSeq   = 0;
    int   ultReqSeq   = 0;
    int   awReqSeq    = 0;
    float nextBuyAt   = 0.0f;
    float nextUltAt   = 0.0f;
    float nextAwAt    = 0.0f;
    float nextSyncAt  = 0.0f;
    float nextRlAckAt = 0.0f;

    // Last-sent !buy snapshot cache (state diff engine)
    bool  hasSent     = false;
    int   lastMoney   = -1;
    int   lastFlags   = -1;
    int   lastAp      = -1;
    int   lastBuyIdx  = -1;
    int   lastAckRaw  = 0;
    int   lastOpenSeq = 0;

    // Last-sent !ult snapshot cache (state diff engine)
    bool  hasUltSent     = false;
    int   ultSeq         = 0;
    int   lastUltLimLo   = -1;
    int   lastUltLimHi   = -1;
    int   lastUltPikLo   = -1;
    int   lastUltPikHi   = -1;
    int   lastUltMeta    = -1;
    int   lastUltAckRaw  = 0;
    int   lastUltOpenSeq = 0;

    // Last-sent !aw snapshot cache (state diff engine)
    bool  hasAwSent     = false;
    int   awSeq         = 0;
    int   lastAwMeta    = -1;
    int   lastAwRkLo    = -1;
    int   lastAwRkMid   = -1;
    int   lastAwRkHi    = -1;
    int   lastAwAckRaw  = 0;
    int   lastAwOpenSeq = 0;
    array<int> lastAwAx(IN4_AW_GUN_COUNT, -1);

    void ResetSnapshot()
    {
        hasSent     = false;
        lastMoney   = -1;
        lastFlags   = -1;
        lastAp      = -1;
        lastBuyIdx  = -1;
        lastAckRaw  = 0;
        lastOpenSeq = 0;

        hasUltSent     = false;
        lastUltLimLo   = -1;
        lastUltLimHi   = -1;
        lastUltPikLo   = -1;
        lastUltPikHi   = -1;
        lastUltMeta    = -1;
        lastUltAckRaw  = 0;
        lastUltOpenSeq = 0;

        hasAwSent     = false;
        lastAwMeta    = -1;
        lastAwRkLo    = -1;
        lastAwRkMid   = -1;
        lastAwRkHi    = -1;
        lastAwAckRaw  = 0;
        lastAwOpenSeq = 0;
        for (uint j = 0; j < lastAwAx.length(); ++j)
            lastAwAx[j] = -1;
    }

    void ResetCooldowns()
    {
        nextBuyAt   = 0.0f;
        nextUltAt   = 0.0f;
        nextAwAt    = 0.0f;
        nextSyncAt  = 0.0f;
        nextRlAckAt = 0.0f;
    }
}

array<In4State@>    g_in4(33);
CClientCommand@     g_cmdIn4Hello = null;
CClientCommand@     g_cmdIn4Cmd   = null;
CScheduledFunction@ g_diffTimer   = null;

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("In4Bridge v3 - Isolated \\x01IN4| UI Bridge (!buy + !ult + !aw)");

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
        }
    }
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
        g_in4[id].active    = false;
        g_in4[id].buyReqSeq = 0;
        g_in4[id].ultReqSeq = 0;
        g_in4[id].awReqSeq  = 0;
        g_in4[id].ResetCooldowns();
        g_in4[id].ResetSnapshot();
    }
    if (p !is null)
    {
        CustomKeyvalues@ kv = p.GetCustomKeyvalues();
        if (kv !is null)
        {
            kv.SetKeyvalue("$i_in4_active",  0);
            kv.SetKeyvalue("$i_in4_buy_req", 0);
            kv.SetKeyvalue("$i_in4_buy_seq", 0);
            kv.SetKeyvalue("$i_in4_ult_req", 0);
            kv.SetKeyvalue("$i_in4_ult_seq", 0);
            kv.SetKeyvalue("$i_in4_aw_req",  0);
            kv.SetKeyvalue("$i_in4_aw_seq",  0);
        }
    }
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
    SendWire(p, "HELLO|" + IN4_PROTO_VER + "|" + IN4_SHOP_VER + "|" + IN4_CAPS + "|" + IN4_ULT_VER + "|" + permFlags + "|" + IN4_AW_VER, true);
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

    int ackSeq  = raw & 0xFF;
    int code    = (raw >> 8) & 0xFF;
    int itemIdx = (raw >> 16) & 0xFF;
    int money   = GetKvInt(kv, "$i_buy_money", 0);
    if (money < 0) money = 0;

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

// ==================== !ult Diff Emitter (Single ~74B Packet) ====================

string EncodePacked2BitDigits(int lo, int hi, int maxDigit)
{
    string outStr = "";
    for (int j = 0; j < 14; ++j)
    {
        int v = (lo >> (j * 2)) & 3;
        if (v > maxDigit) v = maxDigit;
        outStr += "" + v;
    }
    for (int j = 14; j < IN4_ULT_GUN_COUNT; ++j)
    {
        int v = (hi >> ((j - 14) * 2)) & 3;
        if (v > maxDigit) v = maxDigit;
        outStr += "" + v;
    }
    return outStr;
}

void PushUltSnapshot(CBasePlayer@ p, In4State@ st, bool force)
{
    if (p is null || st is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null || !kv.HasKeyvalue("$i_wm_ult_meta")) return;

    int limLo = GetKvInt(kv, "$i_wm_lim_lo", 0);
    int limHi = GetKvInt(kv, "$i_wm_lim_hi", 0);
    int pikLo = GetKvInt(kv, "$i_wm_pik_lo", 0);
    int pikHi = GetKvInt(kv, "$i_wm_pik_hi", 0);
    int meta  = GetKvInt(kv, "$i_wm_ult_meta", 0);

    bool changed = (!st.hasUltSent)
                || limLo != st.lastUltLimLo
                || limHi != st.lastUltLimHi
                || pikLo != st.lastUltPikLo
                || pikHi != st.lastUltPikHi
                || meta  != st.lastUltMeta;

    if (!force && !changed) return;

    if (++st.ultSeq > 999999999) st.ultSeq = 1;
    st.hasUltSent   = true;
    st.lastUltLimLo = limLo;
    st.lastUltLimHi = limHi;
    st.lastUltPikLo = pikLo;
    st.lastUltPikHi = pikHi;
    st.lastUltMeta  = meta;

    int curGun = (meta & 0x3F) - 1;
    if (curGun < -1 || curGun >= IN4_ULT_GUN_COUNT) curGun = -1;
    int flags = ((meta & 64) != 0 ? 1 : 0)
              | ((meta & 128) != 0 ? 2 : 0)
              | ((meta & 256) != 0 ? 4 : 0);

    string limStr = EncodePacked2BitDigits(limLo, limHi, 3);
    string pikStr = EncodePacked2BitDigits(pikLo, pikHi, 2);
    SendWire(p, "ULT|" + st.ultSeq + "|" + curGun + "|" + flags + "|" + limStr + "|" + pikStr, true);
}

void PushPendingUltAck(CBasePlayer@ p, In4State@ st)
{
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int raw = GetKvInt(kv, "$i_wm_ult_ack", 0);
    if (raw <= 0 || raw == st.lastUltAckRaw) return;
    st.lastUltAckRaw = raw;

    int ackSeq = raw & 0xFF;
    int code   = (raw >> 8) & 0xFF;
    int gunIdx = (raw >> 16) & 0x3F;
    int slot   = (raw >> 22) & 0x3;
    SendWire(p, "ACK|ult|" + ackSeq + "|" + code + "|" + gunIdx + "|" + slot, true);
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

// ==================== !aw Diff Emitter (AWH ~55B + 2x AWX <= 125B) ====================

string EncodePacked3BitRanks(int lo, int mid, int hi)
{
    string outStr = "";
    for (int j = 0; j < 10; ++j)
    {
        int r = (lo >> (j * 3)) & 7;
        if (r > 5) r = 5;
        outStr += "" + r;
    }
    for (int j = 0; j < 10; ++j)
    {
        int r = (mid >> (j * 3)) & 7;
        if (r > 5) r = 5;
        outStr += "" + r;
    }
    for (int j = 0; j < 8; ++j)
    {
        int r = (hi >> (j * 3)) & 7;
        if (r > 5) r = 5;
        outStr += "" + r;
    }
    return outStr;
}

void PushAwSnapshot(CBasePlayer@ p, In4State@ st, bool force)
{
    if (p is null || st is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null || !kv.HasKeyvalue("$i_wm_aw_meta")) return;

    int meta  = GetKvInt(kv, "$i_wm_aw_meta", 0);
    int rkLo  = GetKvInt(kv, "$i_wm_aw_rk_lo", 0);
    int rkMid = GetKvInt(kv, "$i_wm_aw_rk_mid", 0);
    int rkHi  = GetKvInt(kv, "$i_wm_aw_rk_hi", 0);

    bool headChanged = (!st.hasAwSent)
                    || meta  != st.lastAwMeta
                    || rkLo  != st.lastAwRkLo
                    || rkMid != st.lastAwRkMid
                    || rkHi  != st.lastAwRkHi;

    bool part0Changed = !st.hasAwSent;
    bool part1Changed = !st.hasAwSent;
    array<int> curAx(IN4_AW_GUN_COUNT, 0);
    for (int j = 0; j < IN4_AW_GUN_COUNT; ++j)
    {
        int v = GetKvInt(kv, "$i_wm_ax_" + j, 0);
        if (v < 0) v = 0;
        if (v > 9999999) v = 9999999;
        curAx[j] = v;
        if (v != st.lastAwAx[j])
        {
            if (j < 14) part0Changed = true;
            else part1Changed = true;
        }
    }

    if (!force && !headChanged && !part0Changed && !part1Changed) return;

    if (++st.awSeq > 999999999) st.awSeq = 1;
    st.hasAwSent = true;

    if (force || headChanged)
    {
        st.lastAwMeta  = meta;
        st.lastAwRkLo  = rkLo;
        st.lastAwRkMid = rkMid;
        st.lastAwRkHi  = rkHi;

        int curGun = (meta & 0x3F) - 1;
        if (curGun < -1 || curGun >= IN4_AW_GUN_COUNT) curGun = -1;
        int showAw = (meta & 64) != 0 ? 1 : 0;
        int fxOn   = (meta & 128) != 0 ? 2 : 0;
        int modeR  = (meta >> 8) & 3;
        if (modeR < 1 || modeR > 3) modeR = 2;
        int flags  = showAw | fxOn | (modeR << 2);
        int coll   = (meta >> 10) & 0x3F;
        if (coll > IN4_AW_GUN_COUNT) coll = IN4_AW_GUN_COUNT;

        string ranks = EncodePacked3BitRanks(rkLo, rkMid, rkHi);
        SendWire(p, "AWH|" + st.awSeq + "|" + curGun + "|" + coll + "|" + flags + "|" + ranks, true);
    }

    if (force || part0Changed)
    {
        string list0 = "";
        for (int j = 0; j < 14; ++j)
        {
            st.lastAwAx[j] = curAx[j];
            if (j > 0) list0 += ",";
            list0 += "" + curAx[j];
        }
        SendWire(p, "AWX|" + st.awSeq + "|0|" + list0, true);
    }

    if (force || part1Changed)
    {
        string list1 = "";
        for (int j = 14; j < IN4_AW_GUN_COUNT; ++j)
        {
            st.lastAwAx[j] = curAx[j];
            if (j > 14) list1 += ",";
            list1 += "" + curAx[j];
        }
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

    int ackSeq = raw & 0xFF;
    int code   = (raw >> 8) & 0xFF;
    int val    = (raw >> 16) & 0xFF;
    SendWire(p, "ACK|aw|" + ackSeq + "|" + code + "|" + val, true);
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

void TickDiff()
{
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (!IsActivePlayer(p, i)) continue;
        In4State@ st = g_in4[i];
        PushPendingOpen(p, st);
        PushBuySnapshot(p, st, false);
        PushPendingAck(p, st);
        PushPendingUltOpen(p, st);
        PushUltSnapshot(p, st, false);
        PushPendingUltAck(p, st);
        PushPendingAwOpen(p, st);
        PushAwSnapshot(p, st, false);
        PushPendingAwAck(p, st);
    }
}

void ApplyState(CBasePlayer@ p, bool enable, bool persist)
{
    if (p is null || !p.IsConnected() || (p.pev.flags & FL_FAKECLIENT) != 0) return;
    const int id = p.entindex();
    if (id < 1 || id >= int(g_in4.length()) || g_in4[id] is null) return;
    In4State@ st = g_in4[id];

    if (!enable && st.active)
        SendWire(p, "CLOSE|*", true);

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
        if (!enable)
        {
            kv.SetKeyvalue("$i_in4_buy_req", 0);
            kv.SetKeyvalue("$i_in4_ult_req", 0);
            kv.SetKeyvalue("$i_in4_aw_req",  0);
        }
    }

    if (persist) SavePref(p, enable);

    if (enable)
    {
        SendHello(p);
        PushBuySnapshot(p, st, true);
        PushUltSnapshot(p, st, true);
        PushAwSnapshot(p, st, true);
    }
}

void RestorePrefDelayed(EHandle hPlr, int attempt)
{
    CBasePlayer@ p = cast<CBasePlayer@>(hPlr.GetEntity());
    if (p is null || !p.IsConnected()) return;
    int pref = LoadPref(p);
    if (pref < 0)
    {
        if (attempt < 3)
            g_Scheduler.SetTimeout("RestorePrefDelayed", 2.0f, hPlr, attempt + 1);
        return;
    }
    if (pref == 1)
        ApplyState(p, true, false);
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
    if (!IsActivePlayer(p, id)) return;
    if (args.ArgC() < 3) return;

    In4State@ st = g_in4[id];
    string scope = args.Arg(1);
    scope.ToLowercase();

    // Self-heal cooldown timestamps if map change reset g_Engine.time
    if (st.nextSyncAt  > g_Engine.time + IN4_SYNC_COOLDOWN + 2.0f)   st.nextSyncAt  = 0.0f;
    if (st.nextBuyAt   > g_Engine.time + IN4_BUY_COOLDOWN + 2.0f)    st.nextBuyAt   = 0.0f;
    if (st.nextUltAt   > g_Engine.time + IN4_ULT_COOLDOWN + 2.0f)    st.nextUltAt   = 0.0f;
    if (st.nextAwAt    > g_Engine.time + IN4_AW_COOLDOWN + 2.0f)     st.nextAwAt    = 0.0f;
    if (st.nextRlAckAt > g_Engine.time + IN4_RL_ACK_COOLDOWN + 2.0f) st.nextRlAckAt = 0.0f;

    if (scope == "sync")
    {
        string target = args.Arg(2);
        target.ToLowercase();
        if (g_Engine.time >= st.nextSyncAt)
        {
            st.nextSyncAt = g_Engine.time + IN4_SYNC_COOLDOWN;
            SendHello(p);
            if (target == "buy" || target == "all") PushBuySnapshot(p, st, true);
            if (target == "ult" || target == "all") PushUltSnapshot(p, st, true);
            if (target == "aw"  || target == "all") PushAwSnapshot(p, st, true);
        }
        return;
    }

    if (scope == "buy")
    {
        int itemIdx = ParseStrictInt(args.Arg(2), 99);
        bool allowed = (itemIdx >= 1 && itemIdx <= IN4_SHOP_ITEM_COUNT) || itemIdx == 98 || itemIdx == 99;
        if (!allowed)
        {
            SendWire(p, "ACK|buy|0|" + IN4_ACK_BAD_ITEM + "|0|" + (st.lastMoney >= 0 ? st.lastMoney : 0), true);
            return;
        }
        if (g_Engine.time < st.nextBuyAt)
        {
            if (g_Engine.time >= st.nextRlAckAt)
            {
                st.nextRlAckAt = g_Engine.time + IN4_RL_ACK_COOLDOWN;
                SendWire(p, "ACK|buy|0|" + IN4_ACK_RATE_LIMIT + "|" + itemIdx + "|" + (st.lastMoney >= 0 ? st.lastMoney : 0), true);
            }
            return;
        }
        st.nextBuyAt = g_Engine.time + IN4_BUY_COOLDOWN;

        CustomKeyvalues@ kv = p.GetCustomKeyvalues();
        if (kv is null) return;
        if (++st.buyReqSeq > 999999999) st.buyReqSeq = 1;
        kv.SetKeyvalue("$i_in4_buy_req", itemIdx);
        kv.SetKeyvalue("$i_in4_buy_seq", st.buyReqSeq);
        return;
    }

    if (scope == "ult" && args.ArgC() >= 4)
    {
        int gunIdx = ParseStrictInt(args.Arg(2), IN4_ULT_GUN_COUNT - 1);
        int slot   = ParseStrictInt(args.Arg(3), 9);
        bool validSlot = (slot >= 0 && slot <= 2) || slot == 9;
        if (gunIdx < 0 || !validSlot)
        {
            SendWire(p, "ACK|ult|0|" + IN4_ULT_ACK_BAD + "|0|0", true);
            return;
        }
        if (g_Engine.time < st.nextUltAt)
        {
            if (g_Engine.time >= st.nextRlAckAt)
            {
                st.nextRlAckAt = g_Engine.time + IN4_RL_ACK_COOLDOWN;
                SendWire(p, "ACK|ult|0|" + IN4_ULT_ACK_RL + "|" + gunIdx + "|" + (slot == 9 ? 0 : slot), true);
            }
            return;
        }
        st.nextUltAt = g_Engine.time + IN4_ULT_COOLDOWN;

        CustomKeyvalues@ kv = p.GetCustomKeyvalues();
        if (kv is null) return;
        if (++st.ultReqSeq > 999999999) st.ultReqSeq = 1;
        kv.SetKeyvalue("$i_in4_ult_req", gunIdx | (slot << 8));
        kv.SetKeyvalue("$i_in4_ult_seq", st.ultReqSeq);
        return;
    }

    if (scope == "aw")
    {
        int action = ParseStrictInt(args.Arg(2), 3);
        int argVal = (args.ArgC() >= 4) ? ParseStrictInt(args.Arg(3), 3) : 0;
        bool valid = (action == 1) || (action == 2) || (action == 3 && argVal >= 1 && argVal <= 3);
        if (!valid)
        {
            SendWire(p, "ACK|aw|0|" + IN4_AW_ACK_BAD + "|0", true);
            return;
        }
        if (g_Engine.time < st.nextAwAt)
        {
            if (g_Engine.time >= st.nextRlAckAt)
            {
                st.nextRlAckAt = g_Engine.time + IN4_RL_ACK_COOLDOWN;
                SendWire(p, "ACK|aw|0|" + IN4_AW_ACK_RL + "|0", true);
            }
            return;
        }
        st.nextAwAt = g_Engine.time + IN4_AW_COOLDOWN;

        CustomKeyvalues@ kv = p.GetCustomKeyvalues();
        if (kv is null) return;
        if (++st.awReqSeq > 999999999) st.awReqSeq = 1;
        kv.SetKeyvalue("$i_in4_aw_req", action | (argVal << 8));
        kv.SetKeyvalue("$i_in4_aw_seq", st.awReqSeq);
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
    string head = cmd[0];
    head.ToLowercase();
    if (head != "!in4" && head != "/in4") return HOOK_CONTINUE;

    args.ShouldHide = true;
    CBasePlayer@ p = args.GetPlayer();
    if (p is null || !p.IsConnected()) return HOOK_HANDLED;
    const int id = p.entindex();
    if (id < 1 || id >= int(g_in4.length()) || g_in4[id] is null) return HOOK_HANDLED;

    string sub = (cmd.ArgC() >= 2) ? cmd[1] : "status";
    sub.ToLowercase();

    if (sub == "off")
    {
        ApplyState(p, false, true);
        Tell(p, "已关闭图形化菜单桥接，!buy / !ult / !aw 已切回经典文字菜单。");
    }
    else if (sub == "on")
    {
        ApplyState(p, true, true);
        Tell(p, "已激活 In4 UI 桥接 (v3: buy, ult, aw)，按 O 键打开图形化主目录。");
    }
    else if (sub == "sync" || sub == "reload")
    {
        if (!g_in4[id].active)
            ApplyState(p, true, true);
        else
        {
            SendHello(p);
            PushBuySnapshot(p, g_in4[id], true);
            PushUltSnapshot(p, g_in4[id], true);
            PushAwSnapshot(p, g_in4[id], true);
        }
        Tell(p, "已重新同步 In4 UI 握手、商店、大招与觉醒状态快照。");
    }
    else
    {
        string state = g_in4[id].active ? "已激活 (v3: buy, ult, aw)" : "未开启 (经典菜单)";
        Tell(p, "图形 UI 状态: " + state + " | 用法: !in4 on / off / sync | 临时经典菜单: !buy / !ult / !aw fallback");
    }
    return HOOK_HANDLED;
}
