const float SWAP_MAX_DIST = 96.0f;
const float SWAP_COOLDOWN = 0.8f;

array<float> g_LastSwapTime(33);

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("Custom");
    g_Module.ScriptInfo.SetContactInfo("Sven Co-op Press E to Swap Blocking Player");
    g_Hooks.RegisterHook(Hooks::Player::PlayerPreThink, @PlayerPreThink);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect, @ClientDisconnect);
}

void MapInit()
{
    for (uint i = 0; i < 33; i++)
    {
        g_LastSwapTime[i] = 0.0f;
    }
}

HookReturnCode ClientDisconnect(CBasePlayer@ pPlayer)
{
    if (pPlayer !is null)
    {
        int idx = pPlayer.entindex();
        if (idx >= 0 && idx < 33)
        {
            g_LastSwapTime[idx] = 0.0f;
        }
    }
    return HOOK_CONTINUE;
}

HookReturnCode PlayerPreThink(CBasePlayer@ pPlayer, uint& out uiFlags)
{
    if (pPlayer is null || !pPlayer.IsConnected() || !pPlayer.IsAlive())
        return HOOK_CONTINUE;

    // 仅在刚按下 E 键的那一帧触发，按住不放不会鬼畜来回换
    if ((pPlayer.pev.button & IN_USE) == 0 || (pPlayer.pev.oldbuttons & IN_USE) != 0)
        return HOOK_CONTINUE;

    int idx = pPlayer.entindex();
    if (idx < 0 || idx >= 33)
        return HOOK_CONTINUE;

    if (g_Engine.time - g_LastSwapTime[idx] < SWAP_COOLDOWN)
        return HOOK_CONTINUE;

    Math.MakeVectors(pPlayer.pev.v_angle);
    Vector vecSrc = pPlayer.GetGunPosition();
    Vector vecEnd = vecSrc + g_Engine.v_forward * SWAP_MAX_DIST;

    TraceResult tr;
    g_Utility.TraceLine(vecSrc, vecEnd, dont_ignore_monsters, pPlayer.edict(), tr);

    if (tr.pHit is null)
        return HOOK_CONTINUE;

    CBaseEntity@ pHit = g_EntityFuncs.Instance(tr.pHit);
    CBasePlayer@ pTarget = cast<CBasePlayer@>(pHit);
    if (pTarget is null || !pTarget.IsConnected() || !pTarget.IsAlive() || pTarget.entindex() == idx)
        return HOOK_CONTINUE;

    int tIdx = pTarget.entindex();

    // 记录双方位置与蹲姿状态，防止通风管内卡墙
    Vector posA = pPlayer.pev.origin;
    bool duckA = (pPlayer.pev.flags & FL_DUCKING) != 0;

    Vector posB = pTarget.pev.origin;
    bool duckB = (pTarget.pev.flags & FL_DUCKING) != 0;

    if (duckB)
    {
        pPlayer.pev.flags |= FL_DUCKING;
        pPlayer.pev.view_ofs = Vector(0, 0, 12);
    }
    if (duckA)
    {
        pTarget.pev.flags |= FL_DUCKING;
        pTarget.pev.view_ofs = Vector(0, 0, 12);
    }

    pPlayer.pev.velocity = Vector(0, 0, 0);
    pTarget.pev.velocity = Vector(0, 0, 0);

    pPlayer.SetOrigin(posB);
    pTarget.SetOrigin(posA);

    g_LastSwapTime[idx] = g_Engine.time;
    if (tIdx >= 0 && tIdx < 33)
    {
        g_LastSwapTime[tIdx] = g_Engine.time;
    }

    g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTCENTER, "Swapped position with " + string(pTarget.pev.netname) + "!\n");
    g_PlayerFuncs.ClientPrint(pTarget, HUD_PRINTCENTER, string(pPlayer.pev.netname) + " swapped position with you!\n");

    return HOOK_CONTINUE;
}
