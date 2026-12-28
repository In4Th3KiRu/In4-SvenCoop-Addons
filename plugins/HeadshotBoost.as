float g_HeadshotMult = 10.0f;
const string WEB_HS_ADMIN_FILE = "scripts/plugins/store/web_hs_admin.txt";
const string WEB_HS_CFG_FILE   = "scripts/plugins/store/web_hs_cfg.txt";
CScheduledFunction@ g_hsWebTimer = null;
string g_lastHsAdminId = "";

void SaveHeadshotConfig()
{
    File@ wf = g_FileSystem.OpenFile(WEB_HS_CFG_FILE, OpenFile::WRITE);
    if (wf is null || !wf.IsOpen()) return;
    wf.Write("" + g_HeadshotMult + "\n");
    wf.Close();
}

void LoadHeadshotConfig()
{
    File@ rf = g_FileSystem.OpenFile(WEB_HS_CFG_FILE, OpenFile::READ);
    if (rf is null || !rf.IsOpen()) return;
    string line;
    if (!rf.EOFReached())
    {
        rf.ReadLine(line);
        line.Trim();
        float val = atof(line);
        if (val >= 1.0f && val <= 100.0f)
            g_HeadshotMult = val;
    }
    rf.Close();
}

void ApplyHeadshotMult()
{
    g_EngineFuncs.ServerCommand("sk_monster_head " + g_HeadshotMult + "\n");
    g_EngineFuncs.ServerCommand("sk_monster_head1 " + g_HeadshotMult + "\n");
    g_EngineFuncs.ServerCommand("sk_monster_head2 " + g_HeadshotMult + "\n");
    g_EngineFuncs.ServerCommand("sk_monster_head3 " + g_HeadshotMult + "\n");
}

void StopHsWebTimer()
{
    if (g_hsWebTimer !is null && !g_hsWebTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_hsWebTimer);
    @g_hsWebTimer = null;
}

void PollWebHsAdmin()
{
    File@ f = g_FileSystem.OpenFile(WEB_HS_ADMIN_FILE, OpenFile::READ);
    if (f is null || !f.IsOpen()) return;
    array<string> lines;
    while (!f.EOFReached())
    {
        string line;
        f.ReadLine(line);
        line.Trim();
        if (!line.IsEmpty()) lines.insertLast(line);
    }
    f.Close();
    if (lines.length() == 0) return;

    File@ cf = g_FileSystem.OpenFile(WEB_HS_ADMIN_FILE, OpenFile::WRITE);
    if (cf !is null && cf.IsOpen()) cf.Close();

    for (uint i = 0; i < lines.length(); ++i)
    {
        array<string>@ parts = lines[i].Split("|");
        if (parts.length() < 3 || parts[0] != "SET") continue;
        string rid = parts[1];
        if (rid.IsEmpty() || rid == g_lastHsAdminId) continue;
        g_lastHsAdminId = rid;
        float val = atof(parts[2]);
        if (val >= 1.0f && val <= 100.0f)
        {
            g_HeadshotMult = val;
            SaveHeadshotConfig();
            ApplyHeadshotMult();
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[Headshot] [管理台] 爆头倍率已调整为 " + g_HeadshotMult + "x（已永久保存）！\n");
        }
    }
}

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("Custom");
    g_Module.ScriptInfo.SetContactInfo("Sven Co-op Headshot Multiplier Plugin");
    LoadHeadshotConfig();
    g_Hooks.RegisterHook(Hooks::Player::ClientSay, @ClientSay);
}

void PluginExit()
{
    StopHsWebTimer();
}

void MapStart()
{
    LoadHeadshotConfig();
    ApplyHeadshotMult();
    g_Scheduler.SetTimeout("ApplyHeadshotMult", 1.5f);
    StopHsWebTimer();
    @g_hsWebTimer = g_Scheduler.SetInterval("PollWebHsAdmin", 0.5f, g_Scheduler.REPEAT_INFINITE_TIMES);
}

HookReturnCode ClientSay(SayParameters@ pParams)
{
    CBasePlayer@ pPlayer = pParams.GetPlayer();
    if (pPlayer is null || !pPlayer.IsConnected())
        return HOOK_CONTINUE;

    const CCommand@ args = pParams.GetArguments();
    if (args.ArgC() < 1)
        return HOOK_CONTINUE;

    string cmd = args.Arg(0).ToLowercase();
    if (cmd == "!hs" || cmd == ".hs")
    {
        if (args.ArgC() == 1)
        {
            g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[Headshot] Current headshot multiplier: " + g_HeadshotMult + "x\n");
            return HOOK_CONTINUE;
        }

        if (g_PlayerFuncs.AdminLevel(pPlayer) < ADMIN_YES)
        {
            g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[Headshot] Admin only to change multiplier.\n");
            return HOOK_CONTINUE;
        }

        float val = atof(args.Arg(1));
        if (val >= 1.0f && val <= 100.0f)
        {
            g_HeadshotMult = val;
            SaveHeadshotConfig();
            ApplyHeadshotMult();
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[Headshot] Headshot multiplier changed to " + g_HeadshotMult + "x (saved)!\n");
        }
        else
        {
            g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[Headshot] Usage: !hs <1-100> (e.g. !hs 6 or !hs 18)\n");
        }
    }

    return HOOK_CONTINUE;
}
