array<CTextMenu@> g_GotoMenus(33);
dictionary g_LastGotoTime;
const float GOTO_COOLDOWN = 3.0f;

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("Custom");
    g_Module.ScriptInfo.SetContactInfo("Sven Co-op Safe Goto Menu Plugin");
    g_Hooks.RegisterHook(Hooks::Player::ClientSay, @ClientSay);
}

void MapInit()
{
    for (uint i = 0; i < g_GotoMenus.length(); i++)
    {
        @g_GotoMenus[i] = null;
    }
    g_LastGotoTime.deleteAll();
}

bool IsSpotClear(CBasePlayer@ pCaller, CBasePlayer@ pTarget, const Vector& in basePos, const Vector& in cand, HULL_NUMBER hull)
{
    // 1. 检查队友到目标点之间没有隔墙（防止穿墙传到地图外）
    TraceResult trLine;
    g_Utility.TraceLine(basePos, cand, ignore_monsters, pTarget.edict(), trLine);
    if (trLine.flFraction < 1.0f)
        return false;

    // 2. 用完整人物碰撞箱探测目标点是否被墙体、怪物或其他玩家占用
    TraceResult trHull;
    g_Utility.TraceHull(cand, cand, dont_ignore_monsters, hull, pCaller.edict(), trHull);
    return (trHull.fStartSolid == 0 && trHull.fAllSolid == 0 && trHull.flFraction >= 1.0f);
}

bool FindSafeSpotNear(CBasePlayer@ pCaller, CBasePlayer@ pTarget, Vector& out outPos, bool& out needDuck)
{
    Vector basePos = pTarget.pev.origin;
    bool targetDuck = (pTarget.pev.flags & FL_DUCKING) != 0;

    Math.MakeVectors(Vector(0.0f, pTarget.pev.angles.y, 0.0f));
    Vector fwd = g_Engine.v_forward;
    Vector right = g_Engine.v_right;

    array<Vector> offsets;
    // 第一圈：身后 / 左 / 右 / 身前 / 四个斜角（48 单位间距，确保不重叠）
    offsets.insertLast(fwd * -48.0f);
    offsets.insertLast(right * 48.0f);
    offsets.insertLast(right * -48.0f);
    offsets.insertLast(fwd * 48.0f);
    offsets.insertLast((fwd * -1.0f + right) * 38.0f);
    offsets.insertLast((fwd * -1.0f - right) * 38.0f);
    offsets.insertLast((fwd + right) * 38.0f);
    offsets.insertLast((fwd - right) * 38.0f);

    // 适应楼梯 / 斜坡：略微抬高 24 单位
    offsets.insertLast(fwd * -48.0f + Vector(0, 0, 24));
    offsets.insertLast(right * 48.0f + Vector(0, 0, 24));
    offsets.insertLast(right * -48.0f + Vector(0, 0, 24));
    offsets.insertLast(fwd * 48.0f + Vector(0, 0, 24));

    // 第二圈：稍远一点（68 单位，绕开栏杆或箱子）
    offsets.insertLast(fwd * -68.0f);
    offsets.insertLast(right * 68.0f);
    offsets.insertLast(right * -68.0f);
    offsets.insertLast(fwd * 68.0f);

    // 实在没平地空位时尝试传到队友头顶
    offsets.insertLast(Vector(0, 0, targetDuck ? 42.0f : 76.0f));

    // pass 0: 优先找站立空位（若队友没蹲着）；pass 1: 找蹲姿空位（适合通风管等低矮空间）
    int startPass = targetDuck ? 1 : 0;
    for (int pass = startPass; pass <= 1; pass++)
    {
        HULL_NUMBER hull = (pass == 0) ? human_hull : head_hull;
        for (uint i = 0; i < offsets.length(); i++)
        {
            Vector cand = basePos + offsets[i];
            if (IsSpotClear(pCaller, pTarget, basePos, cand, hull))
            {
                outPos = cand;
                needDuck = (pass == 1);
                return true;
            }
        }
    }

    // 如果队友蹲着但周围有站立空位，补测一次 pass 0
    if (targetDuck)
    {
        for (uint i = 0; i < offsets.length(); i++)
        {
            Vector cand = basePos + offsets[i] + Vector(0, 0, 18);
            if (IsSpotClear(pCaller, pTarget, basePos, cand, human_hull))
            {
                outPos = cand;
                needDuck = false;
                return true;
            }
        }
    }

    return false;
}

void TeleportPlayerTo(CBasePlayer@ pCaller, CBasePlayer@ pTarget)
{
    if (pCaller is null || !pCaller.IsConnected())
        return;

    if (!pCaller.IsAlive())
    {
        g_PlayerFuncs.ClientPrint(pCaller, HUD_PRINTTALK, "[Goto] You must be alive to teleport.\n");
        return;
    }

    if (pTarget is null || !pTarget.IsConnected() || !pTarget.IsAlive())
    {
        g_PlayerFuncs.ClientPrint(pCaller, HUD_PRINTTALK, "[Goto] Target player is not alive or disconnected.\n");
        return;
    }

    if (pCaller.entindex() == pTarget.entindex())
    {
        g_PlayerFuncs.ClientPrint(pCaller, HUD_PRINTTALK, "[Goto] You cannot teleport to yourself.\n");
        return;
    }

    string authId = g_EngineFuncs.GetPlayerAuthId(pCaller.edict());
    float lastTime = 0.0f;
    if (g_LastGotoTime.get(authId, lastTime))
    {
        float elapsed = g_Engine.time - lastTime;
        if (elapsed >= 0.0f && elapsed < GOTO_COOLDOWN)
        {
            int remain = int(GOTO_COOLDOWN - elapsed) + 1;
            g_PlayerFuncs.ClientPrint(pCaller, HUD_PRINTTALK, "[Goto] Please wait " + remain + "s before using !goto again.\n");
            return;
        }
    }

    Vector safePos;
    bool needDuck = false;
    if (!FindSafeSpotNear(pCaller, pTarget, safePos, needDuck))
    {
        g_PlayerFuncs.ClientPrint(pCaller, HUD_PRINTTALK, "[Goto] No free space near " + string(pTarget.pev.netname) + ", try again in a moment.\n");
        return;
    }

    if (needDuck)
    {
        pCaller.pev.flags |= FL_DUCKING;
        pCaller.pev.view_ofs = Vector(0, 0, 12);
    }

    pCaller.pev.velocity = Vector(0, 0, 0);
    pCaller.SetOrigin(safePos);
    pCaller.pev.angles = pTarget.pev.angles;
    g_LastGotoTime.set(authId, g_Engine.time);

    g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[Goto] " + string(pCaller.pev.netname) + " teleported to " + string(pTarget.pev.netname) + ".\n");
}

void GotoDelayed(int callerIdx, int targetIdx)
{
    CBasePlayer@ pCaller = g_PlayerFuncs.FindPlayerByIndex(callerIdx);
    CBasePlayer@ pTarget = g_PlayerFuncs.FindPlayerByIndex(targetIdx);
    TeleportPlayerTo(pCaller, pTarget);
}

void GotoMenuCallback(CTextMenu@ menu, CBasePlayer@ pPlayer, int iSlot, const CTextMenuItem@ pItem)
{
    if (pItem is null || pPlayer is null || !pPlayer.IsConnected())
        return;

    int targetIdx = 0;
    pItem.m_pUserData.retrieve(targetIdx);
    g_Scheduler.SetTimeout("GotoDelayed", 0.05f, pPlayer.entindex(), targetIdx);
}

void OpenGotoMenu(CBasePlayer@ pCaller)
{
    int idx = pCaller.entindex();
    if (idx < 0 || idx >= 33)
        return;

    array<CBasePlayer@> targets;
    for (int i = 1; i <= g_Engine.maxClients; i++)
    {
        CBasePlayer@ pOther = g_PlayerFuncs.FindPlayerByIndex(i);
        if (pOther !is null && pOther.IsConnected() && pOther.IsAlive() && pOther.entindex() != idx)
        {
            targets.insertLast(pOther);
        }
    }

    if (targets.length() == 0)
    {
        g_PlayerFuncs.ClientPrint(pCaller, HUD_PRINTTALK, "[Goto] No other alive players to teleport to.\n");
        return;
    }

    CTextMenu@ menu = CTextMenu(@GotoMenuCallback);
    menu.SetTitle("Select a player to Goto:\n");

    for (uint i = 0; i < targets.length(); i++)
    {
        menu.AddItem(string(targets[i].pev.netname), any(targets[i].entindex()));
    }

    menu.Register();
    @g_GotoMenus[idx] = menu;
    menu.Open(20, 0, pCaller);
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

    if (cmd == "!goto" || cmd == "/goto" || cmd == ".goto")
    {
        if (!pPlayer.IsAlive())
        {
            g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[Goto] You must be alive to teleport.\n");
            return HOOK_CONTINUE;
        }

        if (args.ArgC() == 1)
        {
            OpenGotoMenu(pPlayer);
            return HOOK_CONTINUE;
        }

        string query = args.Arg(1).ToLowercase();
        CBasePlayer@ matched = null;
        int matchCount = 0;

        for (int i = 1; i <= g_Engine.maxClients; i++)
        {
            CBasePlayer@ pOther = g_PlayerFuncs.FindPlayerByIndex(i);
            if (pOther !is null && pOther.IsConnected() && pOther.IsAlive() && pOther.entindex() != pPlayer.entindex())
            {
                string name = string(pOther.pev.netname).ToLowercase();
                if (name.Find(query) != String::INVALID_INDEX)
                {
                    @matched = pOther;
                    matchCount++;
                }
            }
        }

        if (matchCount == 1)
        {
            TeleportPlayerTo(pPlayer, matched);
        }
        else if (matchCount > 1)
        {
            g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[Goto] Multiple players matched, opening menu...\n");
            OpenGotoMenu(pPlayer);
        }
        else
        {
            g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[Goto] No alive player matched \"" + args.Arg(1) + "\".\n");
        }
    }

    return HOOK_CONTINUE;
}
