// SdivBridge.as — Central ProjectSvenDivision Open Bridge v1 Handshake Plugin
// Pure LF | Vanilla Sven Co-op 5.26 compatible (no Metamod asqcvar/QueryCvar2 required!)
// Activation:
//   - Toggle "启用服务端桥接协议" OFF->ON in Home menu (client sends .sdiv_hello 0/1 automatically)
//   - Or type "!sdiv on" / "!sdiv off" in chat (persisted per SteamID in store/sdiv_<key>.txt)
// Writes player CustomKeyvalue $i_sdiv_active (1=active, 0=off/vanilla).
// Players who never opt in receive ZERO bridge packets and keep the classic HUD.

const string SDIV_SERVER_NAME = "In4 DarkRealm";
const string SDIV_CAPS        = "xp,boss,hit,dmg,panel";
const int    SDIV_PROTO_VER   = 1;
const string SDIV_PREFIX      = "\x01SDIV|";
const string SDIV_STORE_DIR   = "scripts/plugins/store/";

array<bool> g_sdivActive(33, false);
CClientCommand@ g_cmdSdivHello = null;

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("ProjectSvenDivision Open Bridge v1 Handshake (Vanilla 5.26)");

    g_Hooks.RegisterHook(Hooks::Player::ClientPutInServer, @OnJoin);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect,  @OnLeave);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay,         @OnChat);

    @g_cmdSdivHello = CClientCommand("sdiv_hello", "ProjectSvenDivision Open Bridge handshake", @OnCmdHello);
}

void PluginExit()
{
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p !is null) SetBridgeFlag(p, 0);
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
    return SDIV_STORE_DIR + "sdiv_" + key + ".txt";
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

void SetBridgeFlag(CBasePlayer@ p, int active)
{
    if (p is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv !is null) kv.SetKeyvalue("$i_sdiv_active", active);
}

void SendHello(CBasePlayer@ p)
{
    if (p is null || !p.IsConnected()) return;
    string payload = "HELLO|" + SDIV_PROTO_VER + "|" + SDIV_SERVER_NAME + "|" + SDIV_CAPS;
    NetworkMessage m(MSG_ONE, NetworkMessages::TextMsg, p.edict());
        m.WriteByte(HUD_PRINTCONSOLE);
        m.WriteString(SDIV_PREFIX + payload);
    m.End();
}

void ApplyBridgeState(CBasePlayer@ p, bool enable, bool persist)
{
    if (p is null || !p.IsConnected() || (p.pev.flags & FL_FAKECLIENT) != 0) return;
    const int id = p.entindex();
    if (id < 1 || id >= int(g_sdivActive.length())) return;

    g_sdivActive[id] = enable;
    SetBridgeFlag(p, enable ? 1 : 0);
    if (persist) SavePref(p, enable);
    if (enable) SendHello(p);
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
        ApplyBridgeState(p, true, false);
}

HookReturnCode OnJoin(CBasePlayer@ p)
{
    if (p is null) return HOOK_CONTINUE;
    const int id = p.entindex();
    if (id >= 1 && id < int(g_sdivActive.length()))
        g_sdivActive[id] = false;
    SetBridgeFlag(p, 0);
    g_Scheduler.SetTimeout("RestorePrefDelayed", 1.5f, EHandle(p), 1);
    return HOOK_CONTINUE;
}

HookReturnCode OnLeave(CBasePlayer@ p)
{
    if (p is null) return HOOK_CONTINUE;
    const int id = p.entindex();
    if (id >= 1 && id < int(g_sdivActive.length()))
        g_sdivActive[id] = false;
    SetBridgeFlag(p, 0);
    return HOOK_CONTINUE;
}

void OnCmdHello(const CCommand@ args)
{
    CBasePlayer@ p = g_ConCommandSystem.GetCurrentPlayer();
    if (p is null || !p.IsConnected()) return;
    int ver = (args.ArgC() >= 2) ? atoi(args.Arg(1)) : 1;
    ApplyBridgeState(p, ver > 0, true);
}

void Tell(CBasePlayer@ p, const string& in msg)
{
    g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[SDIV] " + msg + "\n");
}

HookReturnCode OnChat(SayParameters@ args)
{
    const CCommand@ cmd = args.GetArguments();
    if (cmd.ArgC() < 1) return HOOK_CONTINUE;
    string head = cmd[0];
    head.ToLowercase();
    if (head != "!sdiv" && head != "/sdiv") return HOOK_CONTINUE;

    args.ShouldHide = true;
    CBasePlayer@ p = args.GetPlayer();
    if (p is null || !p.IsConnected()) return HOOK_HANDLED;
    const int id = p.entindex();
    if (id < 1 || id >= int(g_sdivActive.length())) return HOOK_HANDLED;

    string sub = (cmd.ArgC() >= 2) ? cmd[1] : "status";
    sub.ToLowercase();

    if (sub == "off")
    {
        ApplyBridgeState(p, false, true);
        Tell(p, "已切回经典文字 HUD（已记住你的偏好，输入 !sdiv on 随时开启桥接）。");
    }
    else if (sub == "on")
    {
        ApplyBridgeState(p, true, true);
        Tell(p, "已激活全境封锁 2 桥接 HUD（已记住你的偏好，换图/重连自动连接）。");
    }
    else
    {
        string state = g_sdivActive[id] ? "已激活" : "未开启";
        Tell(p, "桥接状态: " + state + " | 用法: !sdiv on / !sdiv off（原版 5.26 无 Metamod 模式）");
    }
    return HOOK_HANDLED;
}
