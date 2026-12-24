// SdivBridge.as — Central ProjectSvenDivision Open Bridge v2 Handshake Plugin (v0.9.21+)
// Pure LF | Vanilla Sven Co-op 5.26 compatible (no Metamod asqcvar/QueryCvar2 required!)
// Activation:
//   - Toggle "启用服务端桥接协议" OFF->ON in Home menu (client sends .sdiv_hello 0/1 automatically)
//   - Or type "!sdiv on" / "!sdiv off" / "!sdiv reload" in chat (persisted in store/sdiv_<key>.txt)
// Writes player CustomKeyvalue $i_sdiv_active (1=active, 0=off/vanilla). Zero $s_* string keyvalues.
// Players who never opt in receive ZERO bridge packets and keep the classic HUD.

#include "SdivEmit"

const string SDIV_SERVER_NAME = "In4 DarkRealm";
const string SDIV_CAPS        = "dmg,panel,widgets";
const int    SDIV_PROTO_VER   = 2;
const string SDIV_PREFIX      = "\x01SDIV|";
const string SDIV_STORE_DIR   = "scripts/plugins/store/";

array<bool> g_sdivActive(33, false);
CClientCommand@ g_cmdSdivHello = null;
CClientCommand@ g_cmdSdivOpt   = null;

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("ProjectSvenDivision Open Bridge v2 Handshake (Vanilla 5.26)");

    g_Hooks.RegisterHook(Hooks::Player::ClientPutInServer, @OnJoin);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect,  @OnLeave);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay,         @OnChat);

    @g_cmdSdivHello = CClientCommand("sdiv_hello", "ProjectSvenDivision Open Bridge handshake", @OnCmdHello);
    @g_cmdSdivOpt   = CClientCommand("sdiv_opt",   "ProjectSvenDivision v2 widget option feedback", @OnCmdOpt);
}

void PluginExit()
{
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p !is null)
        {
            if (SdivEmit::IsActive(p)) SdivEmit::ClearAllWidgets(p);
            SetBridgeFlag(p, 0);
        }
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

void PushWidgetDefsDelayed(EHandle hPlr)
{
    CBasePlayer@ p = cast<CBasePlayer@>(hPlr.GetEntity());
    if (p is null || !SdivEmit::IsActive(p)) return;
    SdivEmit::RegisterDefaultWidgets(p);
}

void ApplyBridgeState(CBasePlayer@ p, bool enable, bool persist)
{
    if (p is null || !p.IsConnected() || (p.pev.flags & FL_FAKECLIENT) != 0) return;
    const int id = p.entindex();
    if (id < 1 || id >= int(g_sdivActive.length())) return;

    if (!enable && g_sdivActive[id])
        SdivEmit::ClearAllWidgets(p);

    g_sdivActive[id] = enable;
    SetBridgeFlag(p, enable ? 1 : 0);
    if (persist) SavePref(p, enable);
    if (enable)
    {
        SendHello(p);
        // Send declarative v2 widget definitions immediately and once more after 0.6s
        // to handle client connect ordering cleanly.
        SdivEmit::RegisterDefaultWidgets(p);
        g_Scheduler.SetTimeout("PushWidgetDefsDelayed", 0.6f, EHandle(p));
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

// Handles client v2 Home -> Server Bridge toggle feedback (.sdiv_opt <widgetId> <optKey> <0|1>)
// cleanly so console never logs Unknown command. Client persists preference locally.
void OnCmdOpt(const CCommand@ args)
{
    CBasePlayer@ p = g_ConCommandSystem.GetCurrentPlayer();
    if (p is null || !p.IsConnected() || args.ArgC() < 4) return;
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
        Tell(p, "已激活 ProjectSvenDivision v0.9.21+ 桥接 HUD（已下发 5 个全境 2 面板）。");
    }
    else if (sub == "reload" || sub == "sync")
    {
        if (!g_sdivActive[id])
        {
            ApplyBridgeState(p, true, true);
        }
        else
        {
            SendHello(p);
            SdivEmit::RegisterDefaultWidgets(p);
        }
        Tell(p, "已重新下发 Open Bridge v2 握手与 5 个自定义面板定义。");
    }
    else
    {
        string state = g_sdivActive[id] ? "已激活 (Open Bridge v2)" : "未开启";
        Tell(p, "桥接状态: " + state + " | 用法: !sdiv on / off / reload（原版 5.26 无 Metamod 模式）");
    }
    return HOOK_HANDLED;
}
