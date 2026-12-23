const int FAST_MAXSPEED = 324;
array<bool> g_BhopDisabled(33);

void ApplySpeedCvars()
{
    g_EngineFuncs.ServerCommand("sv_maxspeed " + FAST_MAXSPEED + "\n");
    g_EngineFuncs.ServerCommand("sv_airaccelerate 100\n");
}

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("Custom");
    g_Module.ScriptInfo.SetContactInfo("Sven Co-op FastMove + LongJump + AutoBhop");
    g_Hooks.RegisterHook(Hooks::Player::PlayerSpawn, @PlayerSpawn);
    g_Hooks.RegisterHook(Hooks::Player::PlayerPreThink, @PlayerPreThink);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect, @ClientDisconnect);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay, @ClientSay);
}

void MapInit()
{
    g_Game.PrecacheOther("item_longjump");
}

void MapStart()
{
    ApplySpeedCvars();
    g_Scheduler.SetTimeout("ApplySpeedCvars", 1.5f);
}

void GrantSpawnBuffs(int pIdx)
{
    CBasePlayer@ pPlayer = g_PlayerFuncs.FindPlayerByIndex(pIdx);
    if (pPlayer is null || !pPlayer.IsConnected() || !pPlayer.IsAlive())
        return;

    pPlayer.GiveNamedItem("item_longjump");
    pPlayer.SetMaxSpeed(FAST_MAXSPEED);
}

HookReturnCode PlayerSpawn(CBasePlayer@ pPlayer)
{
    if (pPlayer !is null && pPlayer.IsConnected())
    {
        g_Scheduler.SetTimeout("GrantSpawnBuffs", 0.25f, pPlayer.entindex());
    }
    return HOOK_CONTINUE;
}

HookReturnCode ClientDisconnect(CBasePlayer@ pPlayer)
{
    if (pPlayer !is null)
    {
        int idx = pPlayer.entindex();
        if (idx >= 0 && idx < 33)
        {
            g_BhopDisabled[idx] = false;
        }
    }
    return HOOK_CONTINUE;
}

HookReturnCode PlayerPreThink(CBasePlayer@ pPlayer, uint& out uiFlags)
{
    if (pPlayer is null || !pPlayer.IsAlive())
        return HOOK_CONTINUE;

    int idx = pPlayer.entindex();
    if (idx < 0 || idx >= 33 || g_BhopDisabled[idx])
        return HOOK_CONTINUE;

    if ((pPlayer.pev.button & IN_JUMP) != 0 &&
        (pPlayer.pev.flags & FL_ONGROUND) != 0 &&
        (pPlayer.pev.flags & FL_WATERJUMP) == 0 &&
        pPlayer.pev.waterlevel < 2 &&
        pPlayer.pev.movetype != MOVETYPE_FLY)
    {
        pPlayer.pev.oldbuttons &= ~IN_JUMP;
    }

    return HOOK_CONTINUE;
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
    if (cmd == "!bhop" || cmd == "/bhop" || cmd == ".bhop")
    {
        int idx = pPlayer.entindex();
        if (idx >= 0 && idx < 33)
        {
            g_BhopDisabled[idx] = !g_BhopDisabled[idx];
            string state = g_BhopDisabled[idx] ? "OFF" : "ON";
            g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[FastMove] Auto-Bhop is now " + state + ".\n");
        }
    }

    return HOOK_CONTINUE;
}
