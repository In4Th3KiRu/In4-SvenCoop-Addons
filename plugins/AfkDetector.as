// AfkDetector 1.0 | Sven Co-op 5.26 | 玩家挂机自动判定插件
// 默认 2 分钟（120 秒）无主动移动/操作行为判定为挂机，供 RockTheVote 自动排除出 RTV 人数统计。
// 跨插件键值（纯 $i_*，零 HUD 1~4 占用，无额外地图实体）：
//   $i_afk_status : 0 = 正常活跃，1 = 挂机
//   $i_afk_sec    : 0 或已挂机秒数
// 玩家指令: !afk / /afk / .afk（仅查询状态，不重置自身挂机计时）
// 管理员控制台参数: as_command afk.timeout <秒>（默认 120，下限 10）

const int   AFK_DEFAULT_TIMEOUT = 120;
const int   AFK_MIN_TIMEOUT     = 10;
const float AFK_TICK_INTERVAL   = 1.0f;
const float AFK_SPAWN_GRACE     = 0.6f;
const float AFK_ANGLE_THRESHOLD = 1.5f;
const int   AFK_ACTIVE_BUTTONS  = IN_FORWARD | IN_BACK | IN_MOVELEFT | IN_MOVERIGHT
                                | IN_JUMP | IN_DUCK | IN_ATTACK | IN_ATTACK2
                                | IN_USE | IN_RELOAD;

class AfkPlayerState
{
    bool   active          = false;
    bool   isAfk           = false;
    float  lastActiveTime  = 0.0f;
    float  spawnGraceUntil = 0.0f;
    Vector lastAngles      = Vector(0, 0, 0);
    Vector lastOrigin      = Vector(0, 0, 0);
}

array<AfkPlayerState> g_afkStates(33);
CCVar@                g_cvarTimeout = null;
CScheduledFunction@   g_afkTimer    = null;

float AbsF(float v)
{
    return v < 0.0f ? -v : v;
}

float AngleDelta(float a, float b)
{
    float d = a - b;
    while (d > 180.0f) d -= 360.0f;
    while (d < -180.0f) d += 360.0f;
    return AbsF(d);
}

int GetAfkTimeout()
{
    if (g_cvarTimeout is null) return AFK_DEFAULT_TIMEOUT;
    int t = g_cvarTimeout.GetInt();
    return (t < AFK_MIN_TIMEOUT) ? AFK_MIN_TIMEOUT : t;
}

void WriteAfkKeys(CBasePlayer@ p, int status, int sec)
{
    if (p is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    kv.SetKeyvalue("$i_afk_status", status);
    kv.SetKeyvalue("$i_afk_sec", sec);
}

string FormatIdleDuration(int sec)
{
    if (sec < 0) sec = 0;
    if (sec < 60) return "" + sec + "秒";
    int mins = sec / 60;
    int rem = sec % 60;
    if (rem == 0) return "" + mins + "分钟";
    return "" + mins + "分" + rem + "秒";
}

void ClearSlot(int idx)
{
    if (idx < 0 || idx >= int(g_afkStates.length())) return;
    g_afkStates[idx].active          = false;
    g_afkStates[idx].isAfk           = false;
    g_afkStates[idx].lastActiveTime  = 0.0f;
    g_afkStates[idx].spawnGraceUntil = 0.0f;
    g_afkStates[idx].lastAngles      = Vector(0, 0, 0);
    g_afkStates[idx].lastOrigin      = Vector(0, 0, 0);
}

void InitSlot(CBasePlayer@ p, float now)
{
    if (p is null) return;
    int idx = p.entindex();
    if (idx < 1 || idx >= int(g_afkStates.length())) return;
    AfkPlayerState@ st = g_afkStates[idx];
    st.active          = true;
    st.isAfk           = false;
    st.lastActiveTime  = now;
    st.spawnGraceUntil = now + AFK_SPAWN_GRACE;
    st.lastAngles      = p.pev.v_angle;
    st.lastOrigin      = p.pev.origin;
    WriteAfkKeys(p, 0, 0);
}

void ExitAfk(CBasePlayer@ p, AfkPlayerState@ st, float now)
{
    if (p is null || st is null) return;
    st.lastActiveTime = now;
    if (st.isAfk)
    {
        st.isAfk = false;
        WriteAfkKeys(p, 0, 0);
        g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[AFK] " + p.pev.netname + " 已恢复活动，重新计入 RTV 投票统计。\n");
    }
    else
    {
        WriteAfkKeys(p, 0, 0);
    }
}

void StopAfkTimer()
{
    if (g_afkTimer !is null)
    {
        if (!g_afkTimer.HasBeenRemoved())
            g_Scheduler.RemoveTimer(g_afkTimer);
        @g_afkTimer = null;
    }
}

void ResetAll()
{
    for (uint i = 0; i < g_afkStates.length(); ++i)
        ClearSlot(int(i));
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p !is null && p.IsConnected())
            InitSlot(p, g_Engine.time);
    }
}

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("AfkDetector 1.0 - AFK detection for RockTheVote");

    @g_cvarTimeout = CCVar("timeout", AFK_DEFAULT_TIMEOUT, "AFK timeout in seconds before excluding from RTV", ConCommandFlag::AdminOnly);

    g_Hooks.RegisterHook(Hooks::Player::ClientPutInServer, @OnJoin);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect,  @OnLeave);
    g_Hooks.RegisterHook(Hooks::Player::PlayerPreThink,    @OnPreThink);
    g_Hooks.RegisterHook(Hooks::Player::PlayerSpawn,       @OnSpawn);
    g_Hooks.RegisterHook(Hooks::Player::PlayerKilled,      @OnKilled);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay,         @OnClientSay);
    g_Hooks.RegisterHook(Hooks::Game::MapChange,           @OnMapChange);

    ResetAll();
    if (g_afkTimer is null)
        @g_afkTimer = g_Scheduler.SetInterval("AfkTick", AFK_TICK_INTERVAL, g_Scheduler.REPEAT_INFINITE_TIMES);
}

void PluginExit()
{
    StopAfkTimer();
    for (uint i = 0; i < g_afkStates.length(); ++i)
        ClearSlot(int(i));
}

HookReturnCode OnMapChange(const string& in nextMap)
{
    StopAfkTimer();
    for (uint i = 0; i < g_afkStates.length(); ++i)
        ClearSlot(int(i));
    return HOOK_CONTINUE;
}

void MapInit()
{
    StopAfkTimer();
    ResetAll();
    @g_afkTimer = g_Scheduler.SetInterval("AfkTick", AFK_TICK_INTERVAL, g_Scheduler.REPEAT_INFINITE_TIMES);
}

HookReturnCode OnJoin(CBasePlayer@ p)
{
    if (p !is null)
        InitSlot(p, g_Engine.time);
    return HOOK_CONTINUE;
}

HookReturnCode OnLeave(CBasePlayer@ p)
{
    if (p !is null)
    {
        WriteAfkKeys(p, 0, 0);
        ClearSlot(p.entindex());
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnSpawn(CBasePlayer@ p)
{
    if (p is null) return HOOK_CONTINUE;
    int idx = p.entindex();
    if (idx < 1 || idx >= int(g_afkStates.length())) return HOOK_CONTINUE;
    float now = g_Engine.time;
    AfkPlayerState@ st = g_afkStates[idx];
    if (!st.active)
    {
        InitSlot(p, now);
        return HOOK_CONTINUE;
    }
    // 仅同步基准朝向/坐标并刷新短暂保护期，不重置 lastActiveTime，防止被怪打死反复复活刷活跃
    st.lastAngles      = p.pev.v_angle;
    st.lastOrigin      = p.pev.origin;
    st.spawnGraceUntil = now + AFK_SPAWN_GRACE;
    return HOOK_CONTINUE;
}

HookReturnCode OnKilled(CBasePlayer@ p, CBaseEntity@ attacker, int gib)
{
    if (p is null) return HOOK_CONTINUE;
    int idx = p.entindex();
    if (idx < 1 || idx >= int(g_afkStates.length())) return HOOK_CONTINUE;
    float now = g_Engine.time;
    AfkPlayerState@ st = g_afkStates[idx];
    if (!st.active) return HOOK_CONTINUE;
    st.lastAngles      = p.pev.v_angle;
    st.lastOrigin      = p.pev.origin;
    st.spawnGraceUntil = now + AFK_SPAWN_GRACE;
    return HOOK_CONTINUE;
}

HookReturnCode OnPreThink(CBasePlayer@ p, uint& out uiFlags)
{
    if (p is null || !p.IsConnected()) return HOOK_CONTINUE;
    int idx = p.entindex();
    if (idx < 1 || idx >= int(g_afkStates.length())) return HOOK_CONTINUE;

    float now = g_Engine.time;
    AfkPlayerState@ st = g_afkStates[idx];
    if (!st.active)
    {
        InitSlot(p, now);
        return HOOK_CONTINUE;
    }

    bool moved = false;

    // 主动操作按键（死亡/观察者态也认主动按键）
    if ((p.pev.button & AFK_ACTIVE_BUTTONS) != 0)
        moved = true;

    // 仅在存活且非观察者且过出生/死亡保护期后，检测主动视角转动（忽略怪潮击退/炸飞导致的坐标位移）
    if (p.IsAlive() && !p.GetObserver().IsObserver())
    {
        if (now >= st.spawnGraceUntil)
        {
            if (AngleDelta(p.pev.v_angle.x, st.lastAngles.x) > AFK_ANGLE_THRESHOLD ||
                AngleDelta(p.pev.v_angle.y, st.lastAngles.y) > AFK_ANGLE_THRESHOLD)
            {
                moved = true;
            }
        }
        st.lastAngles = p.pev.v_angle;
        st.lastOrigin = p.pev.origin;
    }

    if (moved)
        ExitAfk(p, st, now);

    return HOOK_CONTINUE;
}

void ShowAfkStatus(CBasePlayer@ caller)
{
    if (caller is null || !caller.IsConnected()) return;
    float now = g_Engine.time;
    int timeout = GetAfkTimeout();
    int total = 0;
    int afkCount = 0;
    string afkList = "";

    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p is null || !p.IsConnected()) continue;
        total++;
        AfkPlayerState@ st = g_afkStates[i];
        if (st.active && st.isAfk)
        {
            afkCount++;
            int idleSec = int(now - st.lastActiveTime);
            if (!afkList.IsEmpty()) afkList += ", ";
            afkList += string(p.pev.netname) + "(" + FormatIdleDuration(idleSec) + ")";
        }
    }

    int activeCount = total - afkCount;
    g_PlayerFuncs.ClientPrint(
        caller,
        HUD_PRINTTALK,
        "[AFK] 在线 " + total + " 人 | 活跃 " + activeCount + " 人 | 挂机 " + afkCount + " 人 (判定阈值: " + FormatIdleDuration(timeout) + ")\n"
    );
    if (afkCount > 0)
        g_PlayerFuncs.ClientPrint(caller, HUD_PRINTTALK, "[AFK] 当前挂机: " + afkList + "\n");
    else
        g_PlayerFuncs.ClientPrint(caller, HUD_PRINTTALK, "[AFK] 当前没有挂机玩家。\n");
}

HookReturnCode OnClientSay(SayParameters@ pParams)
{
    CBasePlayer@ p = pParams.GetPlayer();
    if (p is null || !p.IsConnected()) return HOOK_CONTINUE;

    const CCommand@ args = pParams.GetArguments();
    if (args.ArgC() < 1) return HOOK_CONTINUE;

    string cmd = args.Arg(0).ToLowercase();
    if (cmd == "!afk" || cmd == "/afk" || cmd == ".afk")
    {
        pParams.ShouldHide = true;
        ShowAfkStatus(p);
        return HOOK_CONTINUE;
    }

    // 挂机玩家直接发起或参与 RTV/提名时，立刻解除挂机状态，确保同帧 RockTheVote 计入有效票
    if (cmd == "rtv" || cmd == "unrtv" || cmd == "nom" || cmd == "nominate" || cmd == ".nom" || cmd == ".nominate")
    {
        int idx = p.entindex();
        if (idx >= 1 && idx < int(g_afkStates.length()))
        {
            AfkPlayerState@ st = g_afkStates[idx];
            if (st.active && st.isAfk)
                ExitAfk(p, st, g_Engine.time);
        }
    }

    return HOOK_CONTINUE;
}

void AfkTick()
{
    float now = g_Engine.time;
    int timeout = GetAfkTimeout();

    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p is null || !p.IsConnected())
        {
            if (g_afkStates[i].active)
                ClearSlot(i);
            continue;
        }

        AfkPlayerState@ st = g_afkStates[i];
        if (!st.active)
        {
            InitSlot(p, now);
            continue;
        }

        int idleSec = int(now - st.lastActiveTime);
        if (idleSec < 0)
        {
            st.lastActiveTime = now;
            idleSec = 0;
        }

        if (idleSec >= timeout)
        {
            if (!st.isAfk)
            {
                st.isAfk = true;
                WriteAfkKeys(p, 1, idleSec);
                g_PlayerFuncs.ClientPrintAll(
                    HUD_PRINTTALK,
                    "[AFK] " + p.pev.netname + " 已超过 " + FormatIdleDuration(timeout) + " 无移动，判定为挂机（暂不计入 RTV 投票统计）。\n"
                );
            }
            else
            {
                WriteAfkKeys(p, 1, idleSec);
            }
        }
        else if (!st.isAfk)
        {
            WriteAfkKeys(p, 0, 0);
        }
    }
}
