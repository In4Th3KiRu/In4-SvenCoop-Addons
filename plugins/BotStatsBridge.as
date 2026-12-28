// BotStatsBridge 1.0 | Sven Co-op 5.x | QQ机器人实时状态快照 + 玩家详细战绩采集桥接插件
// 文件路径: /path/to/svends/svencoop/scripts/plugins/BotStatsBridge.as
// default_plugins.txt: "plugin" { "name" "BotStatsBridge" "script" "BotStatsBridge" "adminlevel" "ADMIN_NO" }
// 输出文件:
//   scripts/plugins/store/bot_live.txt           (每3秒刷新：当前地图、人数上限、在线玩家列表)
//   scripts/plugins/store/bst1_<SteamKey>.txt    (每20秒/退服/换图落盘：昵称、在线时长、死亡、爆头、输出、承伤、常杀怪物)
// 零 HUD 通道占用、零聊天指令、零游戏逻辑干扰

const float LIVE_TICK = 3.0f;
const float SAVE_TICK = 20.0f;
const float CHAT_TICK = 0.4f;
const int   MAX_MOBS_TRACKED = 24;
const string WEB_CHAT_IN_FILE  = "scripts/plugins/store/web_chat_in.txt";
const string WEB_CHAT_LOG_FILE = "scripts/plugins/store/web_chat_log.txt";
const uint   WEB_CHAT_MAX_LINES = 40;
const uint   WEB_CHAT_MAX_BYTES = 180;

class BotPlayerStats
{
    string key;
    string steamId;
    string lastName;
    int    playSec = 0;
    int    kills = 0;
    int    deaths = 0;
    int    headshots = 0;
    int    dmgDealt = 0;
    int    dmgTaken = 0;
    int    revives = 0;
    float  joinTime = 0.0f;
    float  lastCountedTime = 0.0f;
    bool   dirty = false;

    array<string> mobNames;
    array<int>    mobCounts;
}

class LastMobHit
{
    EHandle victim;
    EHandle attacker;
    float   time = 0.0f;
    int     hitgroup = 0;
}

array<BotPlayerStats@> g_stats(33);
array<LastMobHit@>     g_mobHits;
array<EHandle>         g_recentKilled(32);
uint                   g_killCursor = 0;

CScheduledFunction@ g_liveTimer = null;
CScheduledFunction@ g_saveTimer = null;
CScheduledFunction@ g_chatTimer = null;

array<string>       g_chatLines;
int                 g_chatBootId = 0;
int                 g_chatSeq = 0;
string              g_lastWebChatId = "";

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("BotStatsBridge 1.1 - Live Status, Stats & Web Chat Bridge");

    g_Hooks.RegisterHook(Hooks::Player::ClientPutInServer,  @OnJoin);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect,   @OnLeave);
    g_Hooks.RegisterHook(Hooks::Player::PlayerKilled,       @OnPlayerKilled);
    g_Hooks.RegisterHook(Hooks::Player::PlayerTakeDamage,   @OnPlayerDamage);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay,          @OnClientSay);
    g_Hooks.RegisterHook(Hooks::Monster::MonsterTakeDamage, @OnMonsterDamage);
    g_Hooks.RegisterHook(Hooks::Monster::MonsterKilled,     @OnMonsterKilled);
    g_Hooks.RegisterHook(Hooks::Game::MapChange,            @OnMapChange);
}

void PluginExit()
{
    Cleanup();
}

void Cleanup()
{
    if (g_liveTimer !is null && !g_liveTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_liveTimer);
    @g_liveTimer = null;

    if (g_saveTimer !is null && !g_saveTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_saveTimer);
    @g_saveTimer = null;

    if (g_chatTimer !is null && !g_chatTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_chatTimer);
    @g_chatTimer = null;

    SaveAll();
    for (uint i = 0; i < g_stats.length(); ++i)
        @g_stats[i] = null;
    g_mobHits.resize(0);
    for (uint i = 0; i < g_recentKilled.length(); ++i)
        g_recentKilled[i] = EHandle();
}

HookReturnCode OnMapChange(const string& in nextMap)
{
    Cleanup();
    return HOOK_CONTINUE;
}

void MapInit()
{
    Cleanup();
    g_mobHits.resize(g_Engine.maxEntities);
    g_killCursor = 0;
    g_chatBootId = Math.RandomLong(100000, 999999);
    g_chatSeq = 0;
    g_chatLines.resize(0);

    @g_liveTimer = g_Scheduler.SetInterval("WriteLiveSnapshot", LIVE_TICK, g_Scheduler.REPEAT_INFINITE_TIMES);
    @g_saveTimer = g_Scheduler.SetInterval("SaveAll",           SAVE_TICK, g_Scheduler.REPEAT_INFINITE_TIMES);
    @g_chatTimer = g_Scheduler.SetInterval("CheckWebChatQueue", CHAT_TICK, g_Scheduler.REPEAT_INFINITE_TIMES);
    WriteLiveSnapshot();
}

// ==================== 工具与存档 ====================

int ParseNonNeg(const string& in s, int maxVal)
{
    if (s.Length() == 0 || s.Length() > 10) return 0;
    int n = atoi(s);
    if (n < 0) return 0;
    if (n > maxVal) return maxVal;
    return n;
}

string CleanField(const string& in s)
{
    string outStr = s;
    outStr.Replace("\r", "");
    outStr.Replace("\n", "");
    outStr.Replace("|", "/");
    return outStr;
}

string TruncateUtf8Safe(const string& in s, uint maxBytes)
{
    uint len = s.Length();
    if (len <= maxBytes) return s;
    uint cut = maxBytes;
    while (cut > 0)
    {
        uint8 ch = uint8(s[cut]);
        if ((ch & 0xC0) != 0x80) break;
        --cut;
    }
    return s.SubString(0, cut);
}

bool IsChatCommand(const string& in s)
{
    if (s.Length() < 2) return false;
    uint8 c0 = uint8(s[0]);
    if (c0 != 0x21 && c0 != 0x2F && c0 != 0x2E) return false; // ! / .
    uint8 c1 = uint8(s[1]);
    return (c1 >= 0x41 && c1 <= 0x5A) || (c1 >= 0x61 && c1 <= 0x7A);
}

void FlushWebChatLog()
{
    File@ wf = g_FileSystem.OpenFile(WEB_CHAT_LOG_FILE, OpenFile::WRITE);
    if (wf is null || !wf.IsOpen()) return;
    for (uint i = 0; i < g_chatLines.length(); ++i)
        wf.Write(g_chatLines[i] + "\n");
    wf.Close();
}

void CheckWebChatQueue()
{
    File@ f = g_FileSystem.OpenFile(WEB_CHAT_IN_FILE, OpenFile::READ);
    if (f is null || !f.IsOpen()) return;

    array<string> lines;
    while (!f.EOFReached())
    {
        string line;
        f.ReadLine(line);
        line.Trim();
        if (!line.IsEmpty())
            lines.insertLast(line);
    }
    f.Close();

    if (lines.length() == 0) return;

    // Clear queue immediately to prevent duplicate broadcasts
    File@ cf = g_FileSystem.OpenFile(WEB_CHAT_IN_FILE, OpenFile::WRITE);
    if (cf !is null && cf.IsOpen())
        cf.Close();

    for (uint i = 0; i < lines.length(); ++i)
    {
        array<string>@ parts = lines[i].Split("|");
        if (parts.length() >= 3 && parts[0] == "ANNOUNCE")
        {
            string aId = parts[1];
            string aBody = CleanField(parts[2]);
            if (aId.IsEmpty() || aBody.IsEmpty() || aId == g_lastWebChatId) continue;
            g_lastWebChatId = aId;
            string annMsg = TruncateUtf8Safe("[服主公告] " + aBody, WEB_CHAT_MAX_BYTES);
            g_EngineFuncs.ServerPrint(annMsg + "\n");
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, annMsg + "\n");
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTCENTER, TruncateUtf8Safe(aBody, 120) + "\n");
            continue;
        }
        if (parts.length() >= 3 && parts[0] == "KICK")
        {
            string kId = parts[1];
            string targetSid = CleanField(parts[2]);
            string reason = (parts.length() >= 4) ? CleanField(parts[3]) : "管理员移出";
            reason.Replace("\"", "");
            reason.Replace(";", "");
            if (kId.IsEmpty() || targetSid.IsEmpty() || kId == g_lastWebChatId) continue;
            g_lastWebChatId = kId;
            for (int j = 1; j <= g_Engine.maxClients; ++j)
            {
                CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
                if (q is null || !q.IsConnected()) continue;
                if (g_EngineFuncs.GetPlayerAuthId(q.edict()) == targetSid)
                {
                    int uid = g_EngineFuncs.GetPlayerUserId(q.edict());
                    string nm = CleanField(string(q.pev.netname));
                    g_EngineFuncs.ServerCommand("kick #" + uid + " \"" + TruncateUtf8Safe(reason, 60) + "\"\n");
                    g_EngineFuncs.ServerExecute();
                    g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[管理台] 已将 " + nm + " 移出服务器。\n");
                    break;
                }
            }
            continue;
        }
        if (parts.length() >= 4 && parts[0] == "BAN")
        {
            string bId = parts[1];
            string targetSid = parts[2];
            int mins = atoi(parts[3]);
            if (mins < 0) mins = 0;
            if (mins > 525600) mins = 525600;
            string reason = (parts.length() >= 5) ? CleanField(parts[4]) : "管理员封禁";
            reason.Replace("\"", "");
            reason.Replace(";", "");
            if (bId.IsEmpty() || targetSid.IsEmpty() || bId == g_lastWebChatId) continue;
            g_lastWebChatId = bId;
            g_EngineFuncs.ServerCommand("banid " + mins + " " + targetSid + " kick\nwriteid\n");
            g_EngineFuncs.ServerExecute();
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[管理台] 已封禁 " + targetSid + (mins == 0 ? "（永久）" : ("（" + mins + " 分钟）")) + "。\n");
            continue;
        }
        if (parts.length() >= 3 && parts[0] == "UNBAN")
        {
            string uId = parts[1];
            string targetSid = parts[2];
            if (uId.IsEmpty() || targetSid.IsEmpty() || uId == g_lastWebChatId) continue;
            g_lastWebChatId = uId;
            g_EngineFuncs.ServerCommand("removeid " + targetSid + "\nwriteid\n");
            g_EngineFuncs.ServerExecute();
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[管理台] 已解除对 " + targetSid + " 的封禁。\n");
            continue;
        }
        if (parts.length() >= 4 && parts[0] == "SLAP")
        {
            string sId = parts[1];
            string targetSid = parts[2];
            int dmg = atoi(parts[3]);
            if (dmg < 0) dmg = 0;
            if (dmg > 200) dmg = 200;
            if (sId.IsEmpty() || targetSid.IsEmpty() || sId == g_lastWebChatId) continue;
            g_lastWebChatId = sId;
            for (int j = 1; j <= g_Engine.maxClients; ++j)
            {
                CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
                if (q is null || !q.IsConnected() || !q.IsAlive()) continue;
                if (g_EngineFuncs.GetPlayerAuthId(q.edict()) != targetSid) continue;
                if (dmg > 0) q.TakeDamage(q.pev, q.pev, float(dmg), DMG_GENERIC);
                q.pev.velocity.x += Math.RandomFloat(-200.0f, 200.0f);
                q.pev.velocity.y += Math.RandomFloat(-200.0f, 200.0f);
                q.pev.velocity.z += 220.0f;
                g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[管理台] 拍打了 " + string(q.pev.netname) + "（-" + dmg + " HP）。\n");
                break;
            }
            continue;
        }
        if (parts.length() >= 3 && parts[0] == "SLAY")
        {
            string kId = parts[1];
            string targetSid = parts[2];
            if (kId.IsEmpty() || targetSid.IsEmpty() || kId == g_lastWebChatId) continue;
            g_lastWebChatId = kId;
            for (int j = 1; j <= g_Engine.maxClients; ++j)
            {
                CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
                if (q is null || !q.IsConnected() || !q.IsAlive()) continue;
                if (g_EngineFuncs.GetPlayerAuthId(q.edict()) != targetSid) continue;
                q.Killed(q.pev, GIB_NEVER);
                g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[管理台] 已处死 " + string(q.pev.netname) + "。\n");
                break;
            }
            continue;
        }
        if (parts.length() >= 4 && (parts[0] == "SET_HP" || parts[0] == "SET_AP"))
        {
            string vId = parts[1];
            string targetSid = parts[2];
            int val = atoi(parts[3]);
            if (vId.IsEmpty() || targetSid.IsEmpty() || vId == g_lastWebChatId) continue;
            g_lastWebChatId = vId;
            bool isHp = (parts[0] == "SET_HP");
            if (isHp) { if (val < 1) val = 1; if (val > 1000) val = 1000; }
            else { if (val < 0) val = 0; if (val > 1000) val = 1000; }
            for (int j = 1; j <= g_Engine.maxClients; ++j)
            {
                CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
                if (q is null || !q.IsConnected() || !q.IsAlive()) continue;
                if (g_EngineFuncs.GetPlayerAuthId(q.edict()) != targetSid) continue;
                if (isHp) q.pev.health = float(val);
                else q.pev.armorvalue = float(val);
                g_PlayerFuncs.ClientPrint(q, HUD_PRINTTALK, "[管理台] 你的" + (isHp ? "生命值" : "护甲值") + "已被设为 " + val + "。\n");
                break;
            }
            continue;
        }
        if (parts.length() >= 4 && parts[0] == "TP_TO")
        {
            string tId = parts[1];
            string fromSid = parts[2];
            string toSid = parts[3];
            if (tId.IsEmpty() || fromSid.IsEmpty() || toSid.IsEmpty() || fromSid == toSid || tId == g_lastWebChatId) continue;
            g_lastWebChatId = tId;
            CBasePlayer@ src = null;
            CBasePlayer@ dst = null;
            for (int j = 1; j <= g_Engine.maxClients; ++j)
            {
                CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
                if (q is null || !q.IsConnected()) continue;
                string auth = g_EngineFuncs.GetPlayerAuthId(q.edict());
                if (auth == fromSid) @src = q;
                if (auth == toSid) @dst = q;
            }
            if (src !is null && dst !is null && dst.IsAlive())
            {
                Vector pos = dst.pev.origin + Vector(0.0f, 0.0f, 16.0f);
                src.SetOrigin(pos);
                NetworkMessage msg(MSG_BROADCAST, NetworkMessages::SVC_TEMPENTITY);
                msg.WriteByte(TE_TELEPORT);
                msg.WriteCoord(pos.x);
                msg.WriteCoord(pos.y);
                msg.WriteCoord(pos.z);
                msg.End();
                g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[管理台] 已将 " + string(src.pev.netname) + " 传送至 " + string(dst.pev.netname) + " 身边。\n");
            }
            continue;
        }
        if (parts.length() >= 3 && parts[0] == "NEXTMAP")
        {
            string nId = parts[1];
            string mapName = CleanField(parts[2]);
            mapName.ToLowercase();
            if (nId.IsEmpty() || mapName.IsEmpty() || nId == g_lastWebChatId) continue;
            g_lastWebChatId = nId;
            if (g_EngineFuncs.IsMapValid(mapName))
            {
                g_EngineFuncs.ServerCommand("mp_nextmap_cycle " + mapName + "\n");
                g_EngineFuncs.ServerExecute();
                g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[管理台] 下一张地图已设置为：" + mapName + "。\n");
            }
            continue;
        }
        if (parts.length() >= 3 && parts[0] == "VOX")
        {
            string voxId = parts[1];
            string voxLine = CleanField(parts[2]);
            voxLine.Replace("\"", "");
            voxLine.Replace(";", "");
            if (voxId.IsEmpty() || voxLine.IsEmpty() || voxId == g_lastWebChatId) continue;
            g_lastWebChatId = voxId;
            NetworkMessage vmsg(MSG_ALL, NetworkMessages::SVC_STUFFTEXT, null);
            vmsg.WriteString("spk \"" + voxLine + "\"");
            vmsg.End();
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[VOX] " + voxLine + "\n");
            continue;
        }
        if (parts.length() >= 2 && parts[0] == "HEAL_ALL")
        {
            string hId = parts[1];
            if (hId.IsEmpty() || hId == g_lastWebChatId) continue;
            g_lastWebChatId = hId;
            int cnt = 0;
            for (int j = 1; j <= g_Engine.maxClients; ++j)
            {
                CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
                if (q is null || !q.IsConnected() || !q.IsAlive()) continue;
                float mh = (q.pev.max_health > 0.0f) ? q.pev.max_health : 100.0f;
                float ma = 100.0f;
                CustomKeyvalues@ kv = q.GetCustomKeyvalues();
                if (kv !is null && kv.HasKeyvalue("$f_pxp_max_ap"))
                {
                    float v = kv.GetKeyvalue("$f_pxp_max_ap").GetFloat();
                    if (v > ma) ma = v;
                }
                q.pev.health = mh;
                q.pev.armorvalue = ma;
                ++cnt;
            }
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[管理台] 已为全服 " + cnt + " 名在线玩家补满血甲！\n");
            continue;
        }
        if (parts.length() < 4 || parts[0] != "CHAT") continue;
        string msgId = parts[1];
        string sender = CleanField(parts[2]);
        string body = CleanField(parts[3]);
        if (msgId.IsEmpty() || body.IsEmpty() || msgId == g_lastWebChatId) continue;
        g_lastWebChatId = msgId;

        if (sender.IsEmpty()) sender = "访客";
        string outMsg = "[来源于网站] " + sender + ": " + body;
        outMsg = TruncateUtf8Safe(outMsg, WEB_CHAT_MAX_BYTES);
        g_EngineFuncs.ServerPrint(outMsg + "\n");
        g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, outMsg + "\n");
    }
}

HookReturnCode OnClientSay(SayParameters@ pParams)
{
    if (pParams is null) return HOOK_CONTINUE;
    CBasePlayer@ p = pParams.GetPlayer();
    if (p is null || !p.IsConnected()) return HOOK_CONTINUE;

    // MUST use GetCommand() in 5.26 so pure Chinese/CJK UTF-8 bytes are preserved
    string msg = CleanField(pParams.GetCommand());
    msg.Trim();
    if (msg.IsEmpty() || IsChatCommand(msg)) return HOOK_CONTINUE;

    int isTeam = (pParams.GetSayType() == ClientSayType::CLIENTSAY_SAYTEAM) ? 1 : 0;
    string sid = CleanField(g_EngineFuncs.GetPlayerAuthId(p.edict()));
    string nm = CleanField(string(p.pev.netname));
    ++g_chatSeq;
    string rec = "MSG|" + g_chatBootId + "|" + g_chatSeq + "|" + isTeam + "|" + sid + "|" + nm + "|" + TruncateUtf8Safe(msg, 160);
    g_chatLines.insertLast(rec);
    while (g_chatLines.length() > WEB_CHAT_MAX_LINES)
        g_chatLines.removeAt(0);
    FlushWebChatLog();
    return HOOK_CONTINUE;
}

string SteamKeyFromId(const string& in id)
{
    if (id.Length() < 11 || id.SubString(0, 6) != "STEAM_") return "";
    array<string>@ f = id.SubString(6).Split(":");
    if (f.length() != 3) return "";
    if (f[1] != "0" && f[1] != "1") return "";
    return f[0] + "_" + f[1] + "_" + f[2];
}

string StatsPath(const string& in key)
{
    return "scripts/plugins/store/bst1_" + key + ".txt";
}

void LoadStats(BotPlayerStats@ st)
{
    File@ f = g_FileSystem.OpenFile(StatsPath(st.key), OpenFile::READ);
    if (f is null || !f.IsOpen()) return;

    while (!f.EOFReached())
    {
        string line;
        f.ReadLine(line);
        line.Trim();
        if (line.IsEmpty()) continue;

        array<string>@ p = line.Split("|");
        if (p.length() >= 9 && p[0] == "BST1")
        {
            st.steamId   = p[1];
            st.playSec   = ParseNonNeg(p[2], 999999999);
            st.kills     = ParseNonNeg(p[3], 999999999);
            st.deaths    = ParseNonNeg(p[4], 999999999);
            st.headshots = ParseNonNeg(p[5], 999999999);
            st.dmgDealt  = ParseNonNeg(p[6], 2000000000);
            st.dmgTaken  = ParseNonNeg(p[7], 2000000000);
            st.revives   = ParseNonNeg(p[8], 999999999);
            if (p.length() >= 10 && st.lastName.IsEmpty())
                st.lastName = p[9];
        }
        else if (p.length() == 3 && p[0] == "MOB")
        {
            string mCls = p[1];
            int cnt = ParseNonNeg(p[2], 999999999);
            if (!mCls.IsEmpty() && cnt > 0 && int(st.mobNames.length()) < MAX_MOBS_TRACKED)
            {
                st.mobNames.insertLast(mCls);
                st.mobCounts.insertLast(cnt);
            }
        }
    }
    f.Close();
}

void FlushPlayTime(BotPlayerStats@ st)
{
    if (st is null) return;
    float now = g_Engine.time;
    if (st.lastCountedTime > 0.0f && now > st.lastCountedTime)
    {
        int delta = int(now - st.lastCountedTime);
        if (delta > 0 && delta < 3600)
        {
            st.playSec += delta;
            st.lastCountedTime += float(delta);
            st.dirty = true;
        }
    }
    else
    {
        st.lastCountedTime = now;
    }
}

void SaveStats(BotPlayerStats@ st)
{
    if (st is null || st.key.IsEmpty()) return;
    FlushPlayTime(st);
    if (!st.dirty) return;

    File@ f = g_FileSystem.OpenFile(StatsPath(st.key), OpenFile::WRITE);
    if (f is null || !f.IsOpen()) return;

    f.Write("BST1|" + st.steamId + "|" + st.playSec + "|" + st.kills + "|" + st.deaths
        + "|" + st.headshots + "|" + st.dmgDealt + "|" + st.dmgTaken + "|" + st.revives
        + "|" + CleanField(st.lastName) + "\n");

    for (uint i = 0; i < st.mobNames.length(); ++i)
        f.Write("MOB|" + st.mobNames[i] + "|" + st.mobCounts[i] + "\n");

    f.Close();
    st.dirty = false;
}

void SaveAll()
{
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p !is null && p.IsConnected())
        {
            BotPlayerStats@ st = GetStats(p);
            if (st !is null)
            {
                string nm = string(p.pev.netname);
                if (!nm.IsEmpty() && nm != st.lastName) { st.lastName = nm; st.dirty = true; }
                SaveStats(st);
            }
        }
        else if (i < int(g_stats.length()) && g_stats[i] !is null)
        {
            SaveStats(g_stats[i]);
            @g_stats[i] = null;
        }
    }
}

BotPlayerStats@ GetStats(CBasePlayer@ p)
{
    if (p is null) return null;
    int id = p.entindex();
    if (id < 1 || id >= int(g_stats.length())) return null;
    if (g_stats[id] !is null) return g_stats[id];

    string sid = g_EngineFuncs.GetPlayerAuthId(p.edict());
    string key = SteamKeyFromId(sid);
    if (key.IsEmpty()) return null;

    BotPlayerStats@ st = BotPlayerStats();
    st.key = key;
    st.steamId = sid;
    st.lastName = string(p.pev.netname);
    st.joinTime = g_Engine.time;
    st.lastCountedTime = g_Engine.time;
    LoadStats(st);
    string curName = string(p.pev.netname);
    if (!curName.IsEmpty()) st.lastName = curName;
    st.dirty = true;
    @g_stats[id] = st;
    return st;
}

void AddMobKill(BotPlayerStats@ st, const string& in cls)
{
    if (st is null || cls.IsEmpty()) return;
    for (uint i = 0; i < st.mobNames.length(); ++i)
    {
        if (st.mobNames[i] == cls)
        {
            ++st.mobCounts[i];
            st.dirty = true;
            return;
        }
    }
    if (int(st.mobNames.length()) < MAX_MOBS_TRACKED)
    {
        st.mobNames.insertLast(cls);
        st.mobCounts.insertLast(1);
        st.dirty = true;
        return;
    }
    // 替换当前击杀数最少的一项
    uint minIdx = 0;
    for (uint i = 1; i < st.mobCounts.length(); ++i)
        if (st.mobCounts[i] < st.mobCounts[minIdx]) minIdx = i;
    if (st.mobCounts[minIdx] <= 1)
    {
        st.mobNames[minIdx] = cls;
        st.mobCounts[minIdx] = 1;
        st.dirty = true;
    }
}

void WriteLiveSnapshot()
{
    File@ f = g_FileSystem.OpenFile("scripts/plugins/store/bot_live.txt", OpenFile::WRITE);
    if (f is null || !f.IsOpen()) return;

    f.Write("MAP|" + string(g_Engine.mapname) + "\n");
    f.Write("MAX|" + g_Engine.maxClients + "\n");
    f.Write("UPTIME|" + int(g_Engine.time) + "\n");

    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p is null || !p.IsConnected()) continue;
        BotPlayerStats@ st = GetStats(p);
        string sid = g_EngineFuncs.GetPlayerAuthId(p.edict());
        string key = SteamKeyFromId(sid);
        int mins = (st !is null && g_Engine.time >= st.joinTime) ? int((g_Engine.time - st.joinTime) / 60.0f) : 0;
        if (mins < 0) mins = 0;
        int frags = int(p.pev.frags);
        string nm = CleanField(string(p.pev.netname));
        f.Write("PLAYER|" + key + "|" + sid + "|" + frags + "|" + mins + "|" + nm + "\n");
    }
    f.Close();
}

// ==================== 游戏事件钩子 ====================

HookReturnCode OnJoin(CBasePlayer@ p)
{
    if (p !is null)
    {
        int id = p.entindex();
        if (id >= 1 && id < int(g_stats.length()))
        {
            SaveStats(g_stats[id]);
            @g_stats[id] = null;
        }
        GetStats(p);
        WriteLiveSnapshot();
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnLeave(CBasePlayer@ p)
{
    if (p !is null)
    {
        int id = p.entindex();
        if (id >= 1 && id < int(g_stats.length()))
        {
            SaveStats(g_stats[id]);
            @g_stats[id] = null;
        }
        WriteLiveSnapshot();
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnPlayerKilled(CBasePlayer@ p, CBaseEntity@ attacker, int gib)
{
    if (p !is null && p.IsConnected())
    {
        BotPlayerStats@ st = GetStats(p);
        if (st !is null)
        {
            ++st.deaths;
            st.dirty = true;
        }
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnPlayerDamage(DamageInfo@ info)
{
    CBasePlayer@ p = cast<CBasePlayer@>(info.pVictim);
    if (p is null || !p.IsConnected() || !p.IsAlive() || info.flDamage <= 0.0f) return HOOK_CONTINUE;
    BotPlayerStats@ st = GetStats(p);
    if (st is null) return HOOK_CONTINUE;

    int dmg = int(info.flDamage + 0.5f);
    if (dmg > 500) dmg = 500;
    if (st.dmgTaken <= 2000000000 - dmg) st.dmgTaken += dmg;
    st.dirty = true;
    return HOOK_CONTINUE;
}

HookReturnCode OnMonsterDamage(DamageInfo@ hit)
{
    CBaseEntity@ m = hit.pVictim;
    if (m is null || m.IsPlayer() || !m.IsAlive() || hit.flDamage <= 0.0f) return HOOK_CONTINUE;
    CBasePlayer@ p = cast<CBasePlayer@>(hit.pAttacker);
    if (p is null || !p.IsConnected() || m.IsPlayerAlly() || m.IRelationship(p, true) <= 0)
        return HOOK_CONTINUE;

    BotPlayerStats@ st = GetStats(p);
    if (st !is null)
    {
        float cap = (m.pev.health > 0.0f) ? (m.pev.health + 200.0f) : 500.0f;
        float eff = (hit.flDamage > cap) ? cap : hit.flDamage;
        int dmg = int(eff + 0.5f);
        if (dmg > 0 && st.dmgDealt <= 2000000000 - dmg)
        {
            st.dmgDealt += dmg;
            st.dirty = true;
        }
    }

    int idx = m.entindex();
    if (idx >= 1 && idx < int(g_mobHits.length()))
    {
        CBaseMonster@ mon = cast<CBaseMonster@>(m);
        LastMobHit@ r = LastMobHit();
        r.victim = EHandle(m);
        r.attacker = EHandle(p);
        r.time = g_Engine.time;
        r.hitgroup = (mon !is null) ? mon.m_LastHitGroup : 0;
        @g_mobHits[idx] = r;
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnMonsterKilled(CBaseMonster@ m, CBaseEntity@ attacker, int gib)
{
    if (m is null || m.IsPlayer()) return HOOK_CONTINUE;
    CBasePlayer@ p = cast<CBasePlayer@>(attacker);
    if (p is null || !p.IsConnected() || m.IsPlayerAlly() || m.IRelationship(p, true) <= 0)
        return HOOK_CONTINUE;

    CBaseEntity@ victim = m;
    for (uint i = 0; i < g_recentKilled.length(); ++i)
        if (g_recentKilled[i].GetEntity() is victim) return HOOK_CONTINUE;
    g_recentKilled[g_killCursor % g_recentKilled.length()] = EHandle(m);
    ++g_killCursor;

    BotPlayerStats@ st = GetStats(p);
    if (st is null) return HOOK_CONTINUE;

    ++st.kills;
    int idx = m.entindex();
    if (idx >= 1 && idx < int(g_mobHits.length()))
    {
        LastMobHit@ r = g_mobHits[idx];
        if (r !is null && r.victim.GetEntity() is victim && r.attacker.GetEntity() is attacker
            && g_Engine.time - r.time <= 0.5f && r.hitgroup == 1)
            ++st.headshots;
    }
    AddMobKill(st, m.GetClassname());
    st.dirty = true;
    return HOOK_CONTINUE;
}
