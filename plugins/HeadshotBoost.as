float g_HeadshotMult = 10.0f;

void ApplyHeadshotMult()
{
    g_EngineFuncs.ServerCommand("sk_monster_head " + g_HeadshotMult + "\n");
    g_EngineFuncs.ServerCommand("sk_monster_head1 " + g_HeadshotMult + "\n");
    g_EngineFuncs.ServerCommand("sk_monster_head2 " + g_HeadshotMult + "\n");
    g_EngineFuncs.ServerCommand("sk_monster_head3 " + g_HeadshotMult + "\n");
}

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("Custom");
    g_Module.ScriptInfo.SetContactInfo("Sven Co-op Headshot Multiplier Plugin");
    g_Hooks.RegisterHook(Hooks::Player::ClientSay, @ClientSay);
}

void MapStart()
{
    ApplyHeadshotMult();
    g_Scheduler.SetTimeout("ApplyHeadshotMult", 1.5f);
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
            ApplyHeadshotMult();
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[Headshot] Headshot multiplier changed to " + g_HeadshotMult + "x!\n");
        }
        else
        {
            g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[Headshot] Usage: !hs <1-100> (e.g. !hs 6 or !hs 18)\n");
        }
    }

    return HOOK_CONTINUE;
}
