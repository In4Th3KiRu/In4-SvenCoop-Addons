// MonsterHealthBar v2.0 - 全境封锁风 6 等分常显头顶血条 (半透明黑底 + 半透明白框)

const string SPRITE_PATH    = "sprites/div_hpbar2.spr";
const float  TICK_INTERVAL  = 0.05f;   // 20Hz 平滑跟随怪物移动
const int    SCAN_EVERY     = 4;       // 每 0.20s 扫描新刷出的怪物
const int    MAX_BARS       = 80;      // 同图最大常显血条数，防止实体溢出
const int    STEPS          = 18;      // 6 格 × 3 细分
const int    BAR_ALPHA      = 200;     // 透明度 (0~255，200 ≈ 78% 不透明，黑底白框清晰通透)
const float  SCALE_NORMAL   = 0.32f;   // 普通怪血条宽度 (~41 单位)
const float  SCALE_ELITE    = 0.44f;   // 精英/Boss 血条宽度 (~56 单位)

class BarEntry
{
    EHandle hMonster;
    EHandle hSprite;
    string  entKey;
    float   maxHp;
    bool    isElite;
    bool    isBarnacle;
    int     lastFrame;
}

array<BarEntry@> g_bars;
dictionary       g_tracked;
CScheduledFunction@ g_pTimer = null;
CScheduledFunction@ g_hpWebTimer = null;
const string WEB_HPBAR_ADMIN_FILE = "scripts/plugins/store/web_hpbar_admin.txt";
string g_lastHpBarAdminId = "";
bool g_enabled = true;
int  g_tickCount = 0;

void StopHpWebTimer()
{
    if (g_hpWebTimer !is null && !g_hpWebTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_hpWebTimer);
    @g_hpWebTimer = null;
}

void PollWebHpBarAdmin()
{
    File@ f = g_FileSystem.OpenFile(WEB_HPBAR_ADMIN_FILE, OpenFile::READ);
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

    File@ cf = g_FileSystem.OpenFile(WEB_HPBAR_ADMIN_FILE, OpenFile::WRITE);
    if (cf !is null && cf.IsOpen()) cf.Close();

    for (uint i = 0; i < lines.length(); ++i)
    {
        array<string>@ parts = lines[i].Split("|");
        if (parts.length() < 3 || parts[0] != "SET") continue;
        string rid = parts[1];
        if (rid.IsEmpty() || rid == g_lastHpBarAdminId) continue;
        g_lastHpBarAdminId = rid;
        bool want = (parts[2] == "1");
        if (want == g_enabled) continue;
        g_enabled = want;
        if (g_enabled)
        {
            StartTimer();
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[HPBar] [管理台] 管理员已开启怪物头顶 6 等分常显血条。\n");
        }
        else
        {
            StopTimer();
            ClearAllBars(true);
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[HPBar] [管理台] 管理员已关闭怪物头顶血条。\n");
        }
    }
}

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("Division-style 6-segment persistent monster HP bars");

    g_Hooks.RegisterHook(Hooks::Player::ClientSay, @OnClientSay);
    g_Hooks.RegisterHook(Hooks::Game::MapChange, @OnMapChange);
}

void MapInit()
{
    StopTimer();
    StopHpWebTimer();
    ClearAllBars(false);
    g_Game.PrecacheModel(SPRITE_PATH);
    g_Game.PrecacheGeneric(SPRITE_PATH);
    if (g_enabled)
        StartTimer();
    @g_hpWebTimer = g_Scheduler.SetInterval("PollWebHpBarAdmin", 0.5f, g_Scheduler.REPEAT_INFINITE_TIMES);
}

void PluginExit()
{
    StopTimer();
    StopHpWebTimer();
    ClearAllBars(true);
}

HookReturnCode OnMapChange(const string& in szNextMap)
{
    StopTimer();
    StopHpWebTimer();
    ClearAllBars(false);
    return HOOK_CONTINUE;
}

void StartTimer()
{
    StopTimer();
    g_tickCount = 0;
    @g_pTimer = g_Scheduler.SetInterval("TickUpdate", TICK_INTERVAL, g_Scheduler.REPEAT_INFINITE_TIMES);
}

void StopTimer()
{
    if (g_pTimer !is null)
    {
        g_Scheduler.RemoveTimer(g_pTimer);
        @g_pTimer = null;
    }
}

void ClearAllBars(bool removeEntities)
{
    if (removeEntities)
    {
        for (uint i = 0; i < g_bars.length(); i++)
        {
            if (g_bars[i] !is null && g_bars[i].hSprite.IsValid())
            {
                CBaseEntity@ pSpr = g_bars[i].hSprite.GetEntity();
                if (pSpr !is null)
                    g_EntityFuncs.Remove(pSpr);
            }
        }
    }
    g_bars.resize(0);
    g_tracked.deleteAll();
}

bool IsIgnoredMonsterClass(const string& in cls)
{
    return cls == "monster_cockroach"
        || cls == "monster_rat"
        || cls == "monster_leech"
        || cls == "monster_generic"
        || cls == "monster_furniture"
        || cls == "monster_scientist"
        || cls == "monster_sitting_scientist"
        || cls == "monster_cleansuit_scientist"
        || cls == "monster_barney"
        || cls == "monster_otis"
        || cls == "monster_gman"
        || cls == "monster_hevsuit_dead"
        || cls == "monster_hgrunt_dead"
        || cls == "monster_scientist_dead"
        || cls == "monster_barney_dead";
}

bool IsValidHostileMonster(CBaseEntity@ pEnt)
{
    if (pEnt is null) return false;
    if (!pEnt.IsMonster() || pEnt.IsPlayer()) return false;
    if (!pEnt.IsAlive()) return false;
    if (pEnt.pev.health <= 0.0f) return false;
    if (pEnt.pev.takedamage == DAMAGE_NO) return false;
    if ((pEnt.pev.effects & EF_NODRAW) != 0) return false;
    if (pEnt.IsPlayerAlly()) return false;

    string cls = pEnt.GetClassname();
    if (IsIgnoredMonsterClass(cls)) return false;

    return true;
}

Vector ComputeBarPos(CBaseEntity@ pMon, bool isBarnacle)
{
    if (isBarnacle)
    {
        float botZ = (pMon.pev.absmin.z < pMon.pev.origin.z) ? pMon.pev.absmin.z : (pMon.pev.origin.z + pMon.pev.mins.z);
        return Vector(pMon.pev.origin.x, pMon.pev.origin.y, botZ - 10.0f);
    }

    float topZ = pMon.pev.absmax.z;
    if (topZ <= pMon.pev.origin.z + 4.0f)
        topZ = pMon.pev.origin.z + pMon.pev.maxs.z;
    if (topZ <= pMon.pev.origin.z + 4.0f)
        topZ = pMon.pev.origin.z + 64.0f;

    return Vector(pMon.pev.origin.x, pMon.pev.origin.y, topZ + 12.0f);
}

int ComputeFrame(float hp, float maxHp, bool isElite)
{
    if (maxHp <= 0.0f) maxHp = (hp > 0.0f) ? hp : 1.0f;
    float ratio = hp / maxHp;
    if (ratio < 0.0f) ratio = 0.0f;
    if (ratio > 1.0f) ratio = 1.0f;

    int step = 0;
    if (hp > 0.0f)
    {
        step = int(ratio * float(STEPS) + 0.5f);
        if (step < 1) step = 1;
        if (step > STEPS) step = STEPS;
        // 只要掉过血立刻从满格降一档，增强命中反馈
        if (hp < maxHp - 0.5f && step == STEPS)
            step = STEPS - 1;
    }

    return isElite ? (STEPS + 1 + step) : step;
}

void AttachBarToMonster(CBaseEntity@ pMon)
{
    if (int(g_bars.length()) >= MAX_BARS) return;
    if (g_EngineFuncs.NumberOfEntities() >= int(float(g_Engine.maxEntities) * 0.85f)) return;

    string key = string(pMon.entindex());
    if (g_tracked.exists(key)) return;

    float maxHp = (pMon.pev.max_health > pMon.pev.health) ? pMon.pev.max_health : pMon.pev.health;
    if (maxHp <= 0.0f) maxHp = 100.0f;

    bool isElite = (maxHp >= 500.0f) || (pMon.pev.renderfx == kRenderFxGlowShell);
    bool isBarnacle = (pMon.GetClassname() == "monster_barnacle");
    bool isLarge = isElite || ((pMon.pev.maxs.x - pMon.pev.mins.x) >= 60.0f);

    Vector pos = ComputeBarPos(pMon, isBarnacle);
    CSprite@ pSpr = g_EntityFuncs.CreateSprite(SPRITE_PATH, pos, false);
    if (pSpr is null) return;

    int frame = ComputeFrame(pMon.pev.health, maxHp, isElite);
    pSpr.pev.rendermode = kRenderTransTexture;
    pSpr.pev.rendercolor = Vector(255, 255, 255);
    pSpr.pev.renderamt = float(BAR_ALPHA);
    pSpr.pev.renderfx = kRenderFxNone;
    pSpr.pev.scale = isLarge ? SCALE_ELITE : SCALE_NORMAL;
    pSpr.pev.framerate = 0.0f;
    pSpr.pev.frame = float(frame);
    pSpr.pev.movetype = MOVETYPE_NOCLIP;
    pSpr.pev.solid = SOLID_NOT;
    pSpr.pev.effects &= ~EF_NODRAW;
    g_EntityFuncs.SetOrigin(pSpr, pos);

    BarEntry@ entry = BarEntry();
    entry.hMonster = EHandle(pMon);
    entry.hSprite = EHandle(pSpr);
    entry.entKey = key;
    entry.maxHp = maxHp;
    entry.isElite = isElite;
    entry.isBarnacle = isBarnacle;
    entry.lastFrame = frame;

    g_bars.insertLast(entry);
    g_tracked[key] = true;
}

void TickUpdate()
{
    if (!g_enabled) return;

    // 1. 更新已有血条，清理已死亡/消失的怪物血条
    for (int i = int(g_bars.length()) - 1; i >= 0; i--)
    {
        BarEntry@ entry = g_bars[i];
        CBaseEntity@ pMon = (entry !is null && entry.hMonster.IsValid()) ? entry.hMonster.GetEntity() : null;
        CBaseEntity@ pSpr = (entry !is null && entry.hSprite.IsValid()) ? entry.hSprite.GetEntity() : null;

        if (entry is null || !IsValidHostileMonster(pMon) || pSpr is null)
        {
            if (pSpr !is null)
                g_EntityFuncs.Remove(pSpr);
            if (entry !is null)
                g_tracked.delete(entry.entKey);
            g_bars.removeAt(i);
            continue;
        }

        if (pMon.pev.health > entry.maxHp)
            entry.maxHp = pMon.pev.health;

        if (!entry.isElite && (entry.maxHp >= 500.0f || pMon.pev.renderfx == kRenderFxGlowShell))
        {
            entry.isElite = true;
            pSpr.pev.scale = SCALE_ELITE;
        }

        int frame = ComputeFrame(pMon.pev.health, entry.maxHp, entry.isElite);
        if (frame != entry.lastFrame)
        {
            pSpr.pev.frame = float(frame);
            entry.lastFrame = frame;
        }

        Vector pos = ComputeBarPos(pMon, entry.isBarnacle);
        if ((pos - pSpr.pev.origin).Length() > 1.0f)
            g_EntityFuncs.SetOrigin(pSpr, pos);
    }

    // 2. 每 0.2s 扫描新生成的敌对怪物并挂上血条
    g_tickCount++;
    if (g_tickCount >= SCAN_EVERY)
    {
        g_tickCount = 0;
        if (int(g_bars.length()) < MAX_BARS)
        {
            for (int idx = g_Engine.maxClients + 1; idx < g_Engine.maxEntities; idx++)
            {
                CBaseEntity@ pEnt = g_EntityFuncs.Instance(idx);
                if (IsValidHostileMonster(pEnt))
                {
                    AttachBarToMonster(pEnt);
                    if (int(g_bars.length()) >= MAX_BARS)
                        break;
                }
            }
        }
    }
}

HookReturnCode OnClientSay(SayParameters@ pParams)
{
    CBasePlayer@ pPlayer = pParams.GetPlayer();
    if (pPlayer is null) return HOOK_CONTINUE;

    string msg = pParams.GetCommand();
    msg.Trim();
    string lower = msg;
    lower.ToLowercase();

    if (lower == "!hpbar" || lower == "/hpbar")
    {
        if (g_PlayerFuncs.AdminLevel(pPlayer) >= ADMIN_YES)
        {
            g_enabled = !g_enabled;
            if (g_enabled)
            {
                StartTimer();
                g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[HPBar] 管理员已开启怪物头顶 6 等分常显血条。\n");
            }
            else
            {
                StopTimer();
                ClearAllBars(true);
                g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[HPBar] 管理员已暂时关闭怪物头顶血条。\n");
            }
        }
        else
        {
            string st = g_enabled ? "已开启" : "已关闭";
            g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[HPBar] 怪物头顶 6 等分常显血条当前：" + st + "（由管理员用 !hpbar 切换）。\n");
        }
        return HOOK_HANDLED;
    }

    return HOOK_CONTINUE;
}
