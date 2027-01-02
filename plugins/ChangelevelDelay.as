// ChangelevelDelay 1.1 | Sven Co-op 5.26 | 多人换图延迟保护与到点播报插件
// 规则：
//   1. 单人在线时零延迟直接换图。
//   2. 多人在线时（即使只有 1 人到达）立即开启默认 50 秒缓冲倒计时，防止先跑者直接拉图。
//   3. 每名玩家到达换图点均在聊天框播报；倒计时期间普通玩家可输入 !go / !skip 主动确认就绪，
//      活跃（非挂机）玩家全部到达或确认就绪后自动缩至 3 秒切图（单人无法强行跳过）。
//   4. 联动 AfkDetector ($i_afk_status) 自动排除挂机玩家，不占用 HUD 1~4 通道。
//   5. 默认仅接管 trigger_changelevel（触碰型/机关触发型）；地图原生 game_end（直接通关无下一张图）
//      默认直接放行原生通关结算，如需拦截可由管理员开启 !cd gameend on。
//   6. 控制台命名空间: cld。
//
// 建议加载顺序（default_plugins.txt）：注册在 AfkDetector 之后。
// 玩家指令:
//   !go / !skip（亦支持 /go .go /skip .skip） 倒计时期间确认就绪
// 管理员指令:
//   !cd / !cd status / !cd help  查看状态与帮助
//   !cd now                      立即执行当前倒计时换图
//   !cd cancel                   取消本次换图倒计时（5 秒保护期防立刻重触发）
//   !cd add [秒]                 延长倒计时（默认 +30 秒）
//   !cd delay <秒>               修改默认延迟秒数（5~300）
//   !cd gameend <on/off>         开启 / 关闭通关结局(game_end)延迟拦截（默认关闭直通）
//   !cd on / !cd off             开启 / 本图关闭延迟换图
// 管理员控制台参数: as_command cld.delay <秒> | as_command cld.enabled <1/0> | as_command cld.delay_game_end <1/0>

const int   CLD_DEFAULT_DELAY   = 50;
const int   CLD_MIN_DELAY       = 5;
const int   CLD_MAX_DELAY       = 300;
const int   CLD_ALL_READY_DELAY = 3;
const int   CLD_DEFAULT_ADD_SEC = 30;
const float CLD_POLL_INTERVAL   = 0.25f;
const float CLD_CANCEL_GRACE    = 5.0f;
const float CLD_ARRIVE_PAD_XY   = 24.0f;
const float CLD_ARRIVE_PAD_Z    = 16.0f;
const float CLD_SPOT_RADIUS     = 192.0f;
const int   CLD_RING_EVERY_TICK = 8;
const int   SF_CLD_USEONLY      = 2;
const string CLD_PROXY_CLASS    = "info_cld_proxy";
const string CLD_ORIG_PREFIX    = "__cld_orig_";
const string CLD_ORIG_GE_PREFIX = "__cld_orig_ge_";
const string CLD_BLIP_SOUND     = "buttons/blip1.wav";
const string CLD_BEAM_SPRITE    = "sprites/laserbeam.spr";

class CldTarget
{
    int     id = 0;
    bool    isGameEnd = false;
    bool    isTouch = false;
    EHandle origEnt;
    EHandle proxyEnt;
    string  origTargetName = "";
    string  internalTargetName = "";
    int     origSpawnflags = 0;
    int     origSolid = SOLID_NOT;
    Vector  absmin = Vector(0, 0, 0);
    Vector  absmax = Vector(0, 0, 0);
    Vector  center = Vector(0, 0, 0);
}

array<CldTarget@>   g_targets;
array<bool>         g_arrived(33, false);
CCVar@              g_cvarDelay       = null;
CCVar@              g_cvarEnabled     = null;
CCVar@              g_cvarDelayGameEnd = null;
CScheduledFunction@ g_pollTimer       = null;
CScheduledFunction@ g_countdownTimer  = null;
CScheduledFunction@ g_scanTimerFast   = null;
CScheduledFunction@ g_scanTimerSlow   = null;

int     g_nextTargetId     = 0;
int     g_activeTargetId   = -1;
bool    g_countdownActive  = false;
bool    g_executing        = false;
bool    g_accelerated      = false;
bool    g_gameEndScanned   = false;
int     g_remainingSec     = 0;
float   g_cancelGraceUntil = 0.0f;
bool    g_hasTriggerSpot   = false;
Vector  g_triggerSpot      = Vector(0, 0, 0);
int     g_ringTickCounter  = 0;
EHandle g_activatorEnt;
EHandle g_callerEnt;
int     g_beamSpr          = 0;

class CldProxy : ScriptBaseEntity
{
    void Spawn()
    {
        pev.movetype = MOVETYPE_NONE;
        pev.solid    = SOLID_NOT;
        pev.effects |= EF_NODRAW;
    }

    void Use(CBaseEntity@ pActivator, CBaseEntity@ pCaller, USE_TYPE useType, float flValue)
    {
        OnProxyUsed(pev.iuser1, pActivator, pCaller, useType, flValue);
    }
}

int ClampInt(int v, int lo, int hi)
{
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

int GetDelaySeconds()
{
    if (g_cvarDelay is null) return CLD_DEFAULT_DELAY;
    return ClampInt(g_cvarDelay.GetInt(), CLD_MIN_DELAY, CLD_MAX_DELAY);
}

bool IsEnabled()
{
    if (g_cvarEnabled is null) return true;
    return g_cvarEnabled.GetInt() != 0;
}

bool IsGameEndDelayed()
{
    if (g_cvarDelayGameEnd is null) return false;
    return g_cvarDelayGameEnd.GetInt() != 0;
}

bool IsPlayerAfk(CBasePlayer@ p)
{
    if (p is null) return false;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return false;
    if (!kv.HasKeyvalue("$i_afk_status")) return false;
    return kv.GetKeyvalue("$i_afk_status").GetInteger() == 1;
}

CldTarget@ FindTargetById(int id)
{
    for (uint i = 0; i < g_targets.length(); ++i)
    {
        if (g_targets[i] !is null && g_targets[i].id == id)
            return g_targets[i];
    }
    return null;
}

bool IsEntityWrapped(CBaseEntity@ ent)
{
    if (ent is null) return false;
    int eidx = ent.entindex();
    for (uint i = 0; i < g_targets.length(); ++i)
    {
        CldTarget@ t = g_targets[i];
        if (t is null) continue;
        CBaseEntity@ orig = t.origEnt.GetEntity();
        if (orig !is null && orig.entindex() == eidx)
            return true;
    }
    return false;
}

void ClearArrivals()
{
    for (uint i = 0; i < g_arrived.length(); ++i)
        g_arrived[i] = false;
}

void CountPlayers(int& out connectedCount, int& out activeCount, int& out arrivedActive)
{
    connectedCount = 0;
    activeCount    = 0;
    arrivedActive  = 0;

    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p is null || !p.IsConnected()) continue;
        connectedCount++;
        if (IsPlayerAfk(p)) continue;
        activeCount++;
        if (g_arrived[i]) arrivedActive++;
    }
}

bool BoxesOverlap(const Vector& in aMin, const Vector& in aMax, const Vector& in bMin, const Vector& in bMax)
{
    if (aMax.x < bMin.x || aMin.x > bMax.x) return false;
    if (aMax.y < bMin.y || aMin.y > bMax.y) return false;
    if (aMax.z < bMin.z || aMin.z > bMax.z) return false;
    return true;
}

void PlayAlertSound()
{
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p is null || !p.IsConnected()) continue;
        g_SoundSystem.PlaySound(p.edict(), CHAN_STATIC, CLD_BLIP_SOUND, 0.6f, ATTN_NONE, 0, PITCH_NORM, p.entindex());
    }
}

void DrawExitRing(const Vector& in center)
{
    if (g_beamSpr <= 0) return;
    NetworkMessage m(MSG_PVS, NetworkMessages::SVC_TEMPENTITY, center);
    m.WriteByte(TE_BEAMCYLINDER);
    m.WriteCoord(center.x);
    m.WriteCoord(center.y);
    m.WriteCoord(center.z);
    m.WriteCoord(center.x);
    m.WriteCoord(center.y);
    m.WriteCoord(center.z + 128.0f);
    m.WriteShort(g_beamSpr);
    m.WriteByte(0);
    m.WriteByte(0);
    m.WriteByte(6);
    m.WriteByte(10);
    m.WriteByte(0);
    m.WriteByte(64);
    m.WriteByte(200);
    m.WriteByte(255);
    m.WriteByte(180);
    m.WriteByte(0);
    m.End();
}

void StopCountdownTimer()
{
    if (g_countdownTimer !is null)
    {
        if (!g_countdownTimer.HasBeenRemoved())
            g_Scheduler.RemoveTimer(g_countdownTimer);
        @g_countdownTimer = null;
    }
}

void StopAllTimers()
{
    if (g_pollTimer !is null)
    {
        if (!g_pollTimer.HasBeenRemoved())
            g_Scheduler.RemoveTimer(g_pollTimer);
        @g_pollTimer = null;
    }
    StopCountdownTimer();
    if (g_scanTimerFast !is null)
    {
        if (!g_scanTimerFast.HasBeenRemoved())
            g_Scheduler.RemoveTimer(g_scanTimerFast);
        @g_scanTimerFast = null;
    }
    if (g_scanTimerSlow !is null)
    {
        if (!g_scanTimerSlow.HasBeenRemoved())
            g_Scheduler.RemoveTimer(g_scanTimerSlow);
        @g_scanTimerSlow = null;
    }
}

void ResetCountdownState()
{
    StopCountdownTimer();
    ClearArrivals();
    g_activeTargetId  = -1;
    g_countdownActive = false;
    g_accelerated     = false;
    g_remainingSec    = 0;
    g_hasTriggerSpot  = false;
    g_triggerSpot     = Vector(0, 0, 0);
    g_ringTickCounter = 0;
    g_activatorEnt    = EHandle();
    g_callerEnt       = EHandle();
}

void ResetAll()
{
    ResetCountdownState();
    g_targets.resize(0);
    g_nextTargetId     = 0;
    g_executing        = false;
    g_gameEndScanned   = false;
    g_cancelGraceUntil = 0.0f;
}

void CreateProxyForTarget(CldTarget@ t, CBaseEntity@ orig, const string& in prefix, const Vector& in origin)
{
    if (t is null || orig is null) return;
    if (t.origTargetName.IsEmpty()) return;
    if (!g_CustomEntityFuncs.IsCustomEntity(CLD_PROXY_CLASS)) return;

    string internalName = prefix + t.id;
    orig.pev.targetname = internalName;
    t.internalTargetName = internalName;

    CBaseEntity@ proxy = g_EntityFuncs.CreateEntity(CLD_PROXY_CLASS);
    if (proxy is null)
    {
        orig.pev.targetname = t.origTargetName;
        t.internalTargetName = "";
        return;
    }

    proxy.pev.targetname = t.origTargetName;
    proxy.pev.origin     = origin;
    proxy.pev.iuser1     = t.id;
    g_EntityFuncs.DispatchSpawn(proxy.edict());
    t.proxyEnt = proxy;
}

void ScanLevelEntities()
{
    if (g_executing) return;

    // 1. 接管 trigger_changelevel（触碰型与机关触发型）
    CBaseEntity@ ent = null;
    while ((@ent = g_EntityFuncs.FindEntityByClassname(ent, "trigger_changelevel")) !is null)
    {
        string tname = string(ent.pev.targetname);
        if (tname.Find(CLD_ORIG_PREFIX) == 0) continue;
        if (IsEntityWrapped(ent)) continue;

        CldTarget@ t = CldTarget();
        t.id             = ++g_nextTargetId;
        t.isGameEnd      = false;
        t.origEnt        = ent;
        t.origTargetName = tname;
        t.origSpawnflags = ent.pev.spawnflags;
        t.origSolid      = ent.pev.solid;
        t.absmin         = ent.pev.absmin;
        t.absmax         = ent.pev.absmax;
        t.center         = (ent.pev.absmin + ent.pev.absmax) * 0.5f;

        Vector size = t.absmax - t.absmin;
        t.isTouch = ((t.origSpawnflags & SF_CLD_USEONLY) == 0)
                 && (t.origSolid == SOLID_TRIGGER)
                 && (size.Length() > 1.0f);

        if (t.isTouch)
        {
            ent.pev.spawnflags |= SF_CLD_USEONLY;
            ent.pev.solid = SOLID_NOT;
        }

        if (!t.origTargetName.IsEmpty())
            CreateProxyForTarget(t, ent, CLD_ORIG_PREFIX, t.center);

        if (t.isTouch || t.proxyEnt.IsValid())
            g_targets.insertLast(t);
    }

    // 2. 接管地图原生 game_end（默认关闭，直通原生通关结算；仅在管理员开启 cld.delay_game_end 时接管静态实体，不影响 RockTheVote 动态创建的 game_end）
    if (IsGameEndDelayed())
    {
        @ent = null;
        while ((@ent = g_EntityFuncs.FindEntityByClassname(ent, "game_end")) !is null)
        {
            string tname = string(ent.pev.targetname);
            if (tname.IsEmpty()) continue;
            if (tname.Find(CLD_ORIG_GE_PREFIX) == 0 || tname.Find(CLD_ORIG_PREFIX) == 0) continue;
            if (IsEntityWrapped(ent)) continue;

            CldTarget@ t = CldTarget();
            t.id             = ++g_nextTargetId;
            t.isGameEnd      = true;
            t.isTouch        = false;
            t.origEnt        = ent;
            t.origTargetName = tname;
            t.origSpawnflags = ent.pev.spawnflags;
            t.origSolid      = ent.pev.solid;
            t.absmin         = ent.pev.origin;
            t.absmax         = ent.pev.origin;
            t.center         = ent.pev.origin;

            CreateProxyForTarget(t, ent, CLD_ORIG_GE_PREFIX, t.center);
            if (t.proxyEnt.IsValid())
                g_targets.insertLast(t);
        }
        g_gameEndScanned = true;
    }
}

void PrintCenterStatus(int rem, int arrivedActive, int activeCount)
{
    g_PlayerFuncs.ClientPrintAll(
        HUD_PRINTCENTER,
        "[Changelevel] Next map in " + rem + "s (" + arrivedActive + "/" + activeCount + " ready, !go to skip)\n"
    );
}

void BroadcastCountdownMilestone(int rem, int arrivedActive, int activeCount)
{
    if (rem == 30 || rem == 15 || rem == 10 || rem == 5 || rem == 3 || rem == 2 || rem == 1)
    {
        g_PlayerFuncs.ClientPrintAll(
            HUD_PRINTTALK,
            "[换图] 距离切换地图还有 " + rem + " 秒（已就绪 " + arrivedActive + "/" + activeCount + "，可输入 !go 确认就绪）。\n"
        );
    }
}

void AccelerateIfAllArrived(int activeCount, int arrivedActive)
{
    if (!g_countdownActive || g_executing || g_accelerated) return;
    if (activeCount > 0 && arrivedActive >= activeCount && g_remainingSec > CLD_ALL_READY_DELAY)
    {
        g_remainingSec = CLD_ALL_READY_DELAY;
        g_accelerated  = true;
        g_PlayerFuncs.ClientPrintAll(
            HUD_PRINTTALK,
            "[换图] 活跃玩家已全员就绪（" + arrivedActive + "/" + activeCount + "），将在 " + CLD_ALL_READY_DELAY + " 秒后切换地图！\n"
        );
        PrintCenterStatus(g_remainingSec, arrivedActive, activeCount);
        PlayAlertSound();
    }
}

void RecordPlayerArrival(CBasePlayer@ p)
{
    if (!g_countdownActive || g_executing || p is null || !p.IsConnected()) return;
    int idx = p.entindex();
    if (idx < 1 || idx >= int(g_arrived.length())) return;
    if (g_arrived[idx]) return;

    g_arrived[idx] = true;
    int connectedCount = 0, activeCount = 0, arrivedActive = 0;
    CountPlayers(connectedCount, activeCount, arrivedActive);

    g_PlayerFuncs.ClientPrintAll(
        HUD_PRINTTALK,
        "[换图] " + p.pev.netname + " 已到达换图点！（已就绪 " + arrivedActive + "/" + activeCount + "，剩余 " + g_remainingSec + " 秒）\n"
    );

    AccelerateIfAllArrived(activeCount, arrivedActive);
    if (!g_accelerated)
        PrintCenterStatus(g_remainingSec, arrivedActive, activeCount);
}

void RecordPlayerReady(CBasePlayer@ p)
{
    if (p is null || !p.IsConnected()) return;
    if (!g_countdownActive || g_executing)
    {
        g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[换图] 当前没有进行中的换图倒计时。\n");
        return;
    }

    int idx = p.entindex();
    if (idx < 1 || idx >= int(g_arrived.length())) return;

    int connectedCount = 0, activeCount = 0, arrivedActive = 0;
    if (g_arrived[idx])
    {
        CountPlayers(connectedCount, activeCount, arrivedActive);
        g_PlayerFuncs.ClientPrint(
            p,
            HUD_PRINTTALK,
            "[换图] 你已确认就绪，正在等待其余活跃玩家（已就绪 " + arrivedActive + "/" + activeCount + "，剩余 " + g_remainingSec + " 秒）。\n"
        );
        return;
    }

    g_arrived[idx] = true;
    CountPlayers(connectedCount, activeCount, arrivedActive);

    if (IsPlayerAfk(p))
    {
        g_PlayerFuncs.ClientPrint(
            p,
            HUD_PRINTTALK,
            "[换图] 已记录就绪（你当前处于挂机状态，不计入等待人数；活跃就绪 " + arrivedActive + "/" + activeCount + "，剩余 " + g_remainingSec + " 秒）。\n"
        );
        return;
    }

    g_PlayerFuncs.ClientPrintAll(
        HUD_PRINTTALK,
        "[换图] " + p.pev.netname + " 已确认就绪！（已就绪 " + arrivedActive + "/" + activeCount + "，剩余 " + g_remainingSec + " 秒）\n"
    );

    AccelerateIfAllArrived(activeCount, arrivedActive);
    if (!g_accelerated)
        PrintCenterStatus(g_remainingSec, arrivedActive, activeCount);
}

void ExecuteChangelevel(int targetId, CBaseEntity@ pActivator, CBaseEntity@ pCaller)
{
    CldTarget@ t = FindTargetById(targetId);
    g_executing = true;
    ResetCountdownState();

    if (t is null)
    {
        g_executing = false;
        return;
    }

    CBaseEntity@ orig = t.origEnt.GetEntity();
    if (orig is null)
    {
        g_executing = false;
        return;
    }

    if (pActivator is null)
    {
        for (int i = 1; i <= g_Engine.maxClients; ++i)
        {
            CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
            if (p !is null && p.IsConnected())
            {
                @pActivator = p;
                break;
            }
        }
    }
    if (pActivator is null) @pActivator = orig;
    if (pCaller is null) @pCaller = orig;

    if (!t.isGameEnd)
    {
        orig.pev.solid      = t.origSolid;
        orig.pev.spawnflags = t.origSpawnflags;
    }

    orig.Use(pActivator, pCaller, USE_TOGGLE, 0.0f);
}

void OnProxyUsed(int targetId, CBaseEntity@ pActivator, CBaseEntity@ pCaller, USE_TYPE useType, float flValue)
{
    TriggerTarget(targetId, pActivator, pCaller);
}

void TriggerTarget(int targetId, CBaseEntity@ pActivator, CBaseEntity@ pCaller)
{
    if (g_executing) return;
    CldTarget@ t = FindTargetById(targetId);
    if (t is null) return;

    CBasePlayer@ actPlr = null;
    if (pActivator !is null && pActivator.IsPlayer())
        @actPlr = cast<CBasePlayer@>(pActivator);

    if (g_countdownActive)
    {
        if (targetId == g_activeTargetId && actPlr !is null && actPlr.IsConnected())
            RecordPlayerArrival(actPlr);
        return;
    }

    int connectedCount = 0, activeCount = 0, arrivedActive = 0;
    CountPlayers(connectedCount, activeCount, arrivedActive);

    if (!IsEnabled() || connectedCount <= 1 || (t.isGameEnd && !IsGameEndDelayed()))
    {
        ExecuteChangelevel(targetId, pActivator, pCaller);
        return;
    }

    ResetCountdownState();
    g_countdownActive = true;
    g_activeTargetId  = targetId;
    if (pActivator !is null) g_activatorEnt = pActivator;
    if (pCaller !is null) g_callerEnt = pCaller;

    if (t.isTouch)
    {
        g_hasTriggerSpot = true;
        g_triggerSpot    = t.center;
    }
    else if (actPlr !is null && actPlr.IsConnected())
    {
        g_hasTriggerSpot = true;
        g_triggerSpot    = actPlr.pev.origin;
    }

    if (actPlr !is null && actPlr.IsConnected())
    {
        int idx = actPlr.entindex();
        if (idx >= 1 && idx < int(g_arrived.length()))
            g_arrived[idx] = true;
    }

    CountPlayers(connectedCount, activeCount, arrivedActive);

    string actionText = t.isGameEnd ? "已触发关卡结束点" : "已到达换图点";
    string actorLabel = (actPlr !is null && actPlr.IsConnected()) ? string(actPlr.pev.netname) : "地图机关";

    if (activeCount <= 1)
    {
        g_remainingSec = CLD_ALL_READY_DELAY;
        g_accelerated  = true;
        g_PlayerFuncs.ClientPrintAll(
            HUD_PRINTTALK,
            "[换图] " + actorLabel + " " + actionText + "！其余在线玩家均处于挂机状态，将在 " + CLD_ALL_READY_DELAY + " 秒后切换地图。\n"
        );
    }
    else
    {
        g_remainingSec = GetDelaySeconds();
        g_accelerated  = false;
        if (g_hasTriggerSpot)
        {
            g_PlayerFuncs.ClientPrintAll(
                HUD_PRINTTALK,
                "[换图] " + actorLabel + " " + actionText + "！将在 " + g_remainingSec + " 秒后切换地图（当前 " + arrivedActive + "/" + activeCount + " 名活跃玩家已就绪；可输入 !goto 跟进，或输入 !go / !skip 确认就绪）。\n"
            );
        }
        else
        {
            g_PlayerFuncs.ClientPrintAll(
                HUD_PRINTTALK,
                "[换图] " + actorLabel + " " + actionText + "！将在 " + g_remainingSec + " 秒后切换地图（当前 " + arrivedActive + "/" + activeCount + " 名活跃玩家已就绪；输入 !go 或 !skip 确认就绪，全员确认后自动缩至 " + CLD_ALL_READY_DELAY + " 秒）。\n"
            );
        }
    }

    PrintCenterStatus(g_remainingSec, arrivedActive, activeCount);
    PlayAlertSound();
    @g_countdownTimer = g_Scheduler.SetInterval("CountdownTick", 1.0f, g_Scheduler.REPEAT_INFINITE_TIMES);
}

void CountdownTick()
{
    if (!g_countdownActive || g_executing)
    {
        StopCountdownTimer();
        return;
    }

    int connectedCount = 0, activeCount = 0, arrivedActive = 0;
    CountPlayers(connectedCount, activeCount, arrivedActive);

    if (connectedCount == 0)
    {
        ResetCountdownState();
        return;
    }

    AccelerateIfAllArrived(activeCount, arrivedActive);

    g_remainingSec--;
    if (g_remainingSec <= 0)
    {
        int tid = g_activeTargetId;
        CBaseEntity@ act = g_activatorEnt.GetEntity();
        CBaseEntity@ cal = g_callerEnt.GetEntity();
        ExecuteChangelevel(tid, act, cal);
        return;
    }

    BroadcastCountdownMilestone(g_remainingSec, arrivedActive, activeCount);
    PrintCenterStatus(g_remainingSec, arrivedActive, activeCount);
    if (g_remainingSec <= 5)
        PlayAlertSound();
}

void PollTick()
{
    if (g_executing) return;

    // 防止 RockTheVote::enable_level_changes() 将触碰型 trigger_changelevel 误恢复为 SOLID_TRIGGER
    for (uint i = 0; i < g_targets.length(); ++i)
    {
        CldTarget@ t = g_targets[i];
        if (t is null || !t.isTouch) continue;
        CBaseEntity@ orig = t.origEnt.GetEntity();
        if (orig is null) continue;
        if (orig.pev.solid != SOLID_NOT)
            orig.pev.solid = SOLID_NOT;
        if ((orig.pev.spawnflags & SF_CLD_USEONLY) == 0)
            orig.pev.spawnflags |= SF_CLD_USEONLY;
    }

    if (!g_countdownActive && IsGameEndDelayed() && !g_gameEndScanned)
        ScanLevelEntities();

    if (!g_countdownActive)
    {
        if (g_Engine.time < g_cancelGraceUntil) return;
        for (uint i = 0; i < g_targets.length(); ++i)
        {
            CldTarget@ t = g_targets[i];
            if (t is null || !t.isTouch) continue;
            CBaseEntity@ orig = t.origEnt.GetEntity();
            if (orig is null) continue;

            for (int pi = 1; pi <= g_Engine.maxClients; ++pi)
            {
                CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(pi);
                if (p is null || !p.IsConnected() || !p.IsAlive() || p.GetObserver().IsObserver()) continue;
                if (BoxesOverlap(p.pev.absmin, p.pev.absmax, t.absmin, t.absmax))
                {
                    TriggerTarget(t.id, p, null);
                    return;
                }
            }
        }
        return;
    }

    CldTarget@ activeTarget = FindTargetById(g_activeTargetId);
    if (activeTarget is null) return;

    for (int pi = 1; pi <= g_Engine.maxClients; ++pi)
    {
        if (g_arrived[pi]) continue;
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(pi);
        if (p is null || !p.IsConnected() || !p.IsAlive() || p.GetObserver().IsObserver()) continue;

        bool arrived = false;
        if (activeTarget.isTouch)
        {
            Vector padMin(activeTarget.absmin.x - CLD_ARRIVE_PAD_XY,
                          activeTarget.absmin.y - CLD_ARRIVE_PAD_XY,
                          activeTarget.absmin.z - CLD_ARRIVE_PAD_Z);
            Vector padMax(activeTarget.absmax.x + CLD_ARRIVE_PAD_XY,
                          activeTarget.absmax.y + CLD_ARRIVE_PAD_XY,
                          activeTarget.absmax.z + CLD_ARRIVE_PAD_Z);
            arrived = BoxesOverlap(p.pev.absmin, p.pev.absmax, padMin, padMax);
        }
        else if (g_hasTriggerSpot)
        {
            arrived = (p.pev.origin - g_triggerSpot).Length() <= CLD_SPOT_RADIUS;
        }

        if (arrived)
            RecordPlayerArrival(p);
    }

    g_ringTickCounter++;
    if (g_ringTickCounter >= CLD_RING_EVERY_TICK)
    {
        g_ringTickCounter = 0;
        if (activeTarget.isTouch)
            DrawExitRing(activeTarget.center);
        else if (g_hasTriggerSpot)
            DrawExitRing(g_triggerSpot);
    }
}

void ShowAdminStatus(CBasePlayer@ p)
{
    int touchCount = 0, useCount = 0, geCount = 0;
    for (uint i = 0; i < g_targets.length(); ++i)
    {
        CldTarget@ t = g_targets[i];
        if (t is null) continue;
        if (t.isGameEnd) geCount++;
        else if (t.isTouch) touchCount++;
        else useCount++;
    }

    string stateText = IsEnabled() ? "开启" : "关闭";
    string geStateText = IsGameEndDelayed() ? "开启" : "关闭(直通)";
    g_PlayerFuncs.ClientPrint(
        p,
        HUD_PRINTTALK,
        "[换图] 状态: " + stateText + " | 结局拦截: " + geStateText + " | 默认延迟: " + GetDelaySeconds() + " 秒 | 已接管: 触碰 " + touchCount + " / 机关 " + useCount + " / 结局 " + geCount + "\n"
    );

    if (g_countdownActive)
    {
        int connectedCount = 0, activeCount = 0, arrivedActive = 0;
        CountPlayers(connectedCount, activeCount, arrivedActive);
        g_PlayerFuncs.ClientPrint(
            p,
            HUD_PRINTTALK,
            "[换图] 当前倒计时: 剩余 " + g_remainingSec + " 秒（活跃就绪 " + arrivedActive + "/" + activeCount + "）。\n"
        );
    }
    else
    {
        g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[换图] 当前无进行中的倒计时。\n");
    }

    g_PlayerFuncs.ClientPrint(
        p,
        HUD_PRINTTALK,
        "[换图] 管理指令: !cd now | !cd cancel | !cd add [秒] | !cd delay <秒> | !cd gameend <on/off> | !cd on/off\n"
    );
}

void HandleAdminCommand(CBasePlayer@ p, const CCommand@ args)
{
    string sub = (args.ArgC() >= 2) ? args.Arg(1).ToLowercase() : "status";

    if (sub == "status" || sub == "help")
    {
        ShowAdminStatus(p);
        return;
    }

    if (sub == "now")
    {
        if (!g_countdownActive)
        {
            g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[换图] 当前没有进行中的换图倒计时。\n");
            return;
        }
        g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[换图] 管理员 " + p.pev.netname + " 执行立即换图！\n");
        int tid = g_activeTargetId;
        CBaseEntity@ act = g_activatorEnt.GetEntity();
        CBaseEntity@ cal = g_callerEnt.GetEntity();
        ExecuteChangelevel(tid, act, cal);
        return;
    }

    if (sub == "cancel")
    {
        if (!g_countdownActive)
        {
            g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[换图] 当前没有进行中的换图倒计时。\n");
            return;
        }
        ResetCountdownState();
        g_cancelGraceUntil = g_Engine.time + CLD_CANCEL_GRACE;
        g_PlayerFuncs.ClientPrintAll(
            HUD_PRINTTALK,
            "[换图] 管理员 " + p.pev.netname + " 已取消本次换图倒计时。\n"
        );
        return;
    }

    if (sub == "add")
    {
        if (!g_countdownActive)
        {
            g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[换图] 当前没有进行中的换图倒计时。\n");
            return;
        }
        int extra = CLD_DEFAULT_ADD_SEC;
        if (args.ArgC() >= 3)
            extra = atoi(args.Arg(2));
        extra = ClampInt(extra, 1, CLD_MAX_DELAY);
        g_remainingSec += extra;
        g_accelerated   = false;
        g_PlayerFuncs.ClientPrintAll(
            HUD_PRINTTALK,
            "[换图] 管理员 " + p.pev.netname + " 将换图倒计时延长 " + extra + " 秒（剩余 " + g_remainingSec + " 秒）。\n"
        );
        int connectedCount = 0, activeCount = 0, arrivedActive = 0;
        CountPlayers(connectedCount, activeCount, arrivedActive);
        PrintCenterStatus(g_remainingSec, arrivedActive, activeCount);
        return;
    }

    if (sub == "delay")
    {
        if (args.ArgC() < 3)
        {
            g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[换图] 用法: !cd delay <秒>（范围 " + CLD_MIN_DELAY + "~" + CLD_MAX_DELAY + "）。\n");
            return;
        }
        int newDelay = ClampInt(atoi(args.Arg(2)), CLD_MIN_DELAY, CLD_MAX_DELAY);
        if (g_cvarDelay !is null)
            g_cvarDelay.SetInt(newDelay);
        g_PlayerFuncs.ClientPrintAll(
            HUD_PRINTTALK,
            "[换图] 管理员 " + p.pev.netname + " 已将默认换图延迟设为 " + newDelay + " 秒。\n"
        );
        return;
    }

    if (sub == "gameend")
    {
        if (args.ArgC() < 3)
        {
            string curGe = IsGameEndDelayed() ? "开启" : "关闭(默认直通)";
            g_PlayerFuncs.ClientPrint(
                p,
                HUD_PRINTTALK,
                "[换图] 当前通关结局(game_end)延迟: " + curGe + "。用法: !cd gameend on|off\n"
            );
            return;
        }
        string mode = args.Arg(2).ToLowercase();
        if (mode == "on" || mode == "1")
        {
            if (g_cvarDelayGameEnd !is null)
                g_cvarDelayGameEnd.SetInt(1);
            ScanLevelEntities();
            g_PlayerFuncs.ClientPrintAll(
                HUD_PRINTTALK,
                "[换图] 管理员 " + p.pev.netname + " 已开启通关结局(game_end)延迟保护。\n"
            );
            return;
        }
        if (mode == "off" || mode == "0")
        {
            if (g_cvarDelayGameEnd !is null)
                g_cvarDelayGameEnd.SetInt(0);
            if (g_countdownActive)
            {
                CldTarget@ activeTarget = FindTargetById(g_activeTargetId);
                if (activeTarget !is null && activeTarget.isGameEnd)
                {
                    g_PlayerFuncs.ClientPrintAll(
                        HUD_PRINTTALK,
                        "[换图] 管理员 " + p.pev.netname + " 已关闭通关结局(game_end)延迟保护，立即放行原生通关结算！\n"
                    );
                    int tid = g_activeTargetId;
                    CBaseEntity@ act = g_activatorEnt.GetEntity();
                    CBaseEntity@ cal = g_callerEnt.GetEntity();
                    ExecuteChangelevel(tid, act, cal);
                    return;
                }
            }
            g_PlayerFuncs.ClientPrintAll(
                HUD_PRINTTALK,
                "[换图] 管理员 " + p.pev.netname + " 已关闭通关结局(game_end)延迟保护（直接放行原生通关结算）。\n"
            );
            return;
        }
        g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[换图] 用法: !cd gameend on|off\n");
        return;
    }

    if (sub == "on")
    {
        if (g_cvarEnabled !is null)
            g_cvarEnabled.SetInt(1);
        g_PlayerFuncs.ClientPrintAll(
            HUD_PRINTTALK,
            "[换图] 管理员 " + p.pev.netname + " 已开启延迟换图保护。\n"
        );
        return;
    }

    if (sub == "off")
    {
        if (g_cvarEnabled !is null)
            g_cvarEnabled.SetInt(0);
        bool hadCd = g_countdownActive;
        if (hadCd)
        {
            ResetCountdownState();
            g_cancelGraceUntil = g_Engine.time + CLD_CANCEL_GRACE;
        }
        g_PlayerFuncs.ClientPrintAll(
            HUD_PRINTTALK,
            "[换图] 管理员 " + p.pev.netname + " 已关闭延迟换图保护" + (hadCd ? "并取消当前倒计时。" : "。") + "\n"
        );
        return;
    }

    g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[换图] 未知子指令。输入 !cd help 查看用法。\n");
}

HookReturnCode OnClientSay(SayParameters@ pParams)
{
    CBasePlayer@ p = pParams.GetPlayer();
    if (p is null || !p.IsConnected()) return HOOK_CONTINUE;

    const CCommand@ args = pParams.GetArguments();
    if (args.ArgC() < 1) return HOOK_CONTINUE;

    string cmd = args.Arg(0).ToLowercase();
    if (cmd == "!go" || cmd == "/go" || cmd == ".go" || cmd == "!skip" || cmd == "/skip" || cmd == ".skip")
    {
        pParams.ShouldHide = true;
        RecordPlayerReady(p);
        return HOOK_CONTINUE;
    }

    if (cmd != "!cd" && cmd != "/cd" && cmd != ".cd")
        return HOOK_CONTINUE;

    pParams.ShouldHide = true;
    if (g_PlayerFuncs.AdminLevel(p) < ADMIN_YES)
    {
        g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[换图] 仅管理员可使用 !cd 指令。\n");
        return HOOK_CONTINUE;
    }

    HandleAdminCommand(p, args);
    return HOOK_CONTINUE;
}

HookReturnCode OnLeave(CBasePlayer@ p)
{
    if (p !is null)
    {
        int idx = p.entindex();
        if (idx >= 1 && idx < int(g_arrived.length()))
            g_arrived[idx] = false;
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnMapChange(const string& in nextMap)
{
    StopAllTimers();
    ResetAll();
    return HOOK_CONTINUE;
}

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("ChangelevelDelay 1.1 - Delayed changelevel with AFK exclusion and player ready skip");

    @g_cvarDelay        = CCVar("delay", CLD_DEFAULT_DELAY, "Changelevel delay in seconds", ConCommandFlag::AdminOnly);
    @g_cvarEnabled      = CCVar("enabled", 1, "Enable changelevel delay (1/0)", ConCommandFlag::AdminOnly);
    @g_cvarDelayGameEnd = CCVar("delay_game_end", 0, "Also delay map-native game_end entities (1/0)", ConCommandFlag::AdminOnly);

    g_Hooks.RegisterHook(Hooks::Player::ClientSay,        @OnClientSay);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect, @OnLeave);
    g_Hooks.RegisterHook(Hooks::Game::MapChange,          @OnMapChange);

    ResetAll();
}

void PluginExit()
{
    StopAllTimers();
    ResetAll();
}

void MapInit()
{
    StopAllTimers();
    ResetAll();

    if (!g_CustomEntityFuncs.IsCustomEntity(CLD_PROXY_CLASS))
        g_CustomEntityFuncs.RegisterCustomEntity("CldProxy", CLD_PROXY_CLASS);

    g_SoundSystem.PrecacheSound(CLD_BLIP_SOUND);
    g_beamSpr = g_Game.PrecacheModel(CLD_BEAM_SPRITE);
}

void MapStart()
{
    StopAllTimers();
    ResetAll();

    @g_pollTimer     = g_Scheduler.SetInterval("PollTick", CLD_POLL_INTERVAL, g_Scheduler.REPEAT_INFINITE_TIMES);
    @g_scanTimerFast = g_Scheduler.SetTimeout("ScanLevelEntities", 0.25f);
    @g_scanTimerSlow = g_Scheduler.SetTimeout("ScanLevelEntities", 2.0f);
}
