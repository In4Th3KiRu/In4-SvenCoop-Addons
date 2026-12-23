array<bool> g_HasSaved(33);
array<Vector> g_SavedOrigin(33);
array<Vector> g_SavedAngles(33);
array<bool> g_SavedDucking(33);

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("Custom");
    g_Module.ScriptInfo.SetContactInfo("Sven Co-op Save/Load Position Plugin");
    g_Hooks.RegisterHook(Hooks::Player::ClientSay, @ClientSay);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect, @ClientDisconnect);
}

void MapInit()
{
    for (uint i = 0; i < g_HasSaved.length(); i++)
    {
        g_HasSaved[i] = false;
        g_SavedDucking[i] = false;
    }
}

HookReturnCode ClientDisconnect(CBasePlayer@ pPlayer)
{
    if (pPlayer !is null)
    {
        int idx = pPlayer.entindex();
        if (idx >= 0 && idx < 33)
        {
            g_HasSaved[idx] = false;
            g_SavedDucking[idx] = false;
        }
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
    int idx = pPlayer.entindex();
    if (idx < 0 || idx >= 33)
        return HOOK_CONTINUE;

    if (cmd == "!s" || cmd == "/s" || cmd == ".s")
    {
        if (pPlayer.IsAlive())
        {
            g_SavedOrigin[idx] = pPlayer.pev.origin;
            g_SavedDucking[idx] = ((pPlayer.pev.flags & FL_DUCKING) != 0);
        }
        else
        {
            // 死亡时保存位置：稍微抬高并设为蹲姿，防止复活传送后卡进地板
            g_SavedOrigin[idx] = pPlayer.pev.origin + Vector(0, 0, 18);
            g_SavedDucking[idx] = true;
        }

        g_SavedAngles[idx] = pPlayer.pev.v_angle;
        g_HasSaved[idx] = true;

        g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[SavePos] Position saved! Type !p anytime to teleport back.\n");
    }
    else if (cmd == "!p" || cmd == "/p" || cmd == ".p")
    {
        if (!pPlayer.IsAlive())
        {
            g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[SavePos] You must be alive to teleport.\n");
            return HOOK_CONTINUE;
        }

        if (!g_HasSaved[idx])
        {
            g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[SavePos] No saved position yet! Type !s first.\n");
            return HOOK_CONTINUE;
        }

        if (g_SavedDucking[idx])
        {
            pPlayer.pev.flags |= FL_DUCKING;
            pPlayer.pev.view_ofs = Vector(0, 0, 12);
        }

        pPlayer.pev.velocity = Vector(0, 0, 0);
        pPlayer.SetOrigin(g_SavedOrigin[idx]);
        pPlayer.pev.angles = g_SavedAngles[idx];
        pPlayer.pev.v_angle = g_SavedAngles[idx];
        pPlayer.pev.fixangle = 1;

        g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[SavePos] Teleported to your saved position!\n");
    }

    return HOOK_CONTINUE;
}
