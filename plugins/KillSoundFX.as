// KillSoundFX 1.0 | Sven Co-op 5.x | 命中/爆头/击杀/连杀音效插件
// 文件路径: /path/to/svends/svencoop/scripts/plugins/KillSoundFX.as
// default_plugins.txt: "plugin" { "name" "KillSoundFX" "script" "KillSoundFX" "adminlevel" "ADMIN_NO" }
// 音效目录: /path/to/svends/svencoop_addon/sound/killsfx/*.wav (22050Hz 16-bit Mono PCM)
// 玩家指令: !sfx 总开关 | !sfx hit 开关命中音 | !sfx kill 开关击杀音 | !sfx streak 开关连杀音
// 连杀窗口: 10秒（与 WeaponMastery 2.2 / PlayerXP 完全同步）
// 规则: 10连杀->streak1 | 50连杀->streak2 | 100连杀->streak3 | 100连杀后每+30杀->streak2 (全局10秒冷却)
//       爆头击杀->head | 普通击杀->随机finisher1/finisher2 | 命中敌人->hitmarker

const float CHAIN_TIME          = 10.0f;  // 与 WeaponMastery 3.2 / PlayerXP 同步的 10 秒连杀窗口
const float STREAK_SFX_COOLDOWN = 10.0f;  // 连杀音效每 10 秒最多触发一次
const float HIT_SFX_THROTTLE    = 0.045f; // 命中音效防连发叠音 (喷子多弹丸/高射速武器)
const float KILL_SFX_THROTTLE   = 0.060f; // 击杀音效防同帧爆炸多杀叠音

const string SFX_HIT       = "killsfx3/hitmarker.wav";
const string SFX_HEAD      = "killsfx3/head.wav";
const string SFX_FINISHER1 = "killsfx3/finisher1.wav";
const string SFX_FINISHER2 = "killsfx3/finisher2.wav";
const string SFX_STREAK1   = "killsfx3/streak1.wav";
const string SFX_STREAK2   = "killsfx3/streak2.wav";
const string SFX_STREAK3   = "killsfx3/streak3.wav";

const float VOL_HIT    = 1.0f;
const float VOL_KILL   = 1.0f;
const float VOL_STREAK = 1.0f;

class SFXState
{
    bool enableAll    = true;
    bool enableHit    = true;
    bool enableKill   = true;
    bool enableStreak = true;

    int   chain            = 0;
    float lastKillTime     = -100.0f;
    float nextStreakSfxAt  = 0.0f;
    float nextHitSfxAt     = 0.0f;
    float nextKillSfxAt    = 0.0f;
}

class LastHitInfo
{
    EHandle victim;
    EHandle attacker;
    float   time;
    bool    headshot;
    bool    counted = false;
}

array<SFXState@>    g_states(33);
array<LastHitInfo@> g_hits;
array<EHandle>      g_recentKilled(32);
uint                g_recentCursor = 0;

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("KillSoundFX - Hitmarker, Headshot, Finisher & Streak Audio");

    g_Hooks.RegisterHook(Hooks::Player::ClientPutInServer,     @OnJoin);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect,      @OnLeave);
    g_Hooks.RegisterHook(Hooks::Player::PlayerKilled,          @OnPlayerDeath);
    g_Hooks.RegisterHook(Hooks::Player::PlayerSpawn,           @OnPlayerResetChain);
    g_Hooks.RegisterHook(Hooks::Player::PlayerEnteredObserver, @OnPlayerResetChain);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay,             @OnChat);
    g_Hooks.RegisterHook(Hooks::Monster::MonsterTakeDamage,    @OnMonsterDamage);
    g_Hooks.RegisterHook(Hooks::Monster::MonsterKilled,        @OnMonsterKilled);
    g_Hooks.RegisterHook(Hooks::Game::MapChange,               @OnMapChange);
}

void PrecacheOne(const string& in relPath)
{
    g_SoundSystem.PrecacheSound(relPath);
    g_Game.PrecacheGeneric("sound/" + relPath);
}

void ResetMapData()
{
    g_hits.resize(0);
    for (uint i = 0; i < g_recentKilled.length(); ++i)
        g_recentKilled[i] = EHandle();
    g_recentCursor = 0;
    for (uint i = 1; i < g_states.length(); ++i)
    {
        if (g_states[i] !is null)
        {
            g_states[i].chain = 0;
            g_states[i].lastKillTime = -100.0f;
            g_states[i].nextStreakSfxAt = 0.0f;
            g_states[i].nextHitSfxAt = 0.0f;
            g_states[i].nextKillSfxAt = 0.0f;
        }
    }
}

HookReturnCode OnMapChange(const string& in nextMap)
{
    ResetMapData();
    return HOOK_CONTINUE;
}

void MapInit()
{
    ResetMapData();
    g_hits.resize(g_Engine.maxEntities);

    PrecacheOne(SFX_HIT);
    PrecacheOne(SFX_HEAD);
    PrecacheOne(SFX_FINISHER1);
    PrecacheOne(SFX_FINISHER2);
    PrecacheOne(SFX_STREAK1);
    PrecacheOne(SFX_STREAK2);
    PrecacheOne(SFX_STREAK3);
}

SFXState@ GetState(CBasePlayer@ p)
{
    if (p is null) return null;
    const int id = p.entindex();
    if (id < 1 || id >= int(g_states.length())) return null;
    if (g_states[id] is null) @g_states[id] = SFXState();
    return g_states[id];
}

void PlayPersonal(CBasePlayer@ p, SOUND_CHANNEL ch, const string& in sample, float vol)
{
    if (p is null || !p.IsConnected()) return;
    g_SoundSystem.PlaySound(p.edict(), ch, sample, vol, ATTN_NONE, 0, PITCH_NORM, p.entindex(), true, p.pev.origin);
}

void Tell(CBasePlayer@ p, const string& in msg)
{
    g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[音效] " + msg + "\n");
}

HookReturnCode OnJoin(CBasePlayer@ p)
{
    if (p !is null)
    {
        const int id = p.entindex();
        if (id >= 1 && id < int(g_states.length()))
        {
            @g_states[id] = SFXState();
            p.GetCustomKeyvalues().SetKeyvalue("$i_sfx_mute",0);
        }
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnLeave(CBasePlayer@ p)
{
    if (p !is null)
    {
        const int id = p.entindex();
        if (id >= 1 && id < int(g_states.length()))
            @g_states[id] = null;
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnPlayerResetChain(CBasePlayer@ p)
{
    if (p is null) return HOOK_CONTINUE;
    const int id = p.entindex();
    if (id >= 1 && id < int(g_states.length()) && g_states[id] !is null)
        g_states[id].chain = 0;
    return HOOK_CONTINUE;
}

HookReturnCode OnPlayerDeath(CBasePlayer@ p, CBaseEntity@ attacker, int gib)
{
    return OnPlayerResetChain(p);
}

HookReturnCode OnMonsterDamage(DamageInfo@ hit)
{
    CBaseEntity@ m = hit.pVictim;
    if (m is null || m.IsPlayer() || !m.IsAlive() || hit.flDamage <= 0.0f) return HOOK_CONTINUE;
    const int idx = m.entindex();
    if (idx < 1 || idx >= int(g_hits.length())) return HOOK_CONTINUE;

    CBasePlayer@ p = cast<CBasePlayer@>(hit.pAttacker);
    if (p is null || !p.IsConnected() || m.IsPlayerAlly() || m.IRelationship(p, true) <= 0)
        return HOOK_CONTINUE;

    CBaseMonster@ mon = cast<CBaseMonster@>(m);
    const bool isHead = (mon !is null && mon.m_LastHitGroup == 1 && (hit.bitsDamageType & DMG_BULLET) != 0);

    LastHitInfo@ rec = LastHitInfo();
    rec.victim   = EHandle(m);
    rec.attacker = EHandle(p);
    rec.time     = g_Engine.time;
    rec.headshot = isHead;
    @g_hits[idx] = rec;

    // 命中敌人播放 hitmarker（独立通道 CHAN_ITEM + 短节流防多弹丸爆音）
    SFXState@ st = GetState(p);
    if (st !is null && st.enableAll && st.enableHit && g_Engine.time >= st.nextHitSfxAt)
    {
        st.nextHitSfxAt = g_Engine.time + HIT_SFX_THROTTLE;
        PlayPersonal(p, CHAN_ITEM, SFX_HIT, VOL_HIT);
    }

    return HOOK_CONTINUE;
}

HookReturnCode OnMonsterKilled(CBaseMonster@ m, CBaseEntity@ attacker, int gib)
{
    if (m is null || m.IsPlayer()) return HOOK_CONTINUE;
    CBasePlayer@ p = cast<CBasePlayer@>(attacker);
    if (p is null || !p.IsConnected() || m.IsPlayerAlly() || m.IRelationship(p, true) <= 0)
        return HOOK_CONTINUE;

    CBaseEntity@ victim = m;
    // 防碎尸多次回调重复计数/播音
    for (uint i = 0; i < g_recentKilled.length(); ++i)
        if (g_recentKilled[i].GetEntity() is victim) return HOOK_CONTINUE;
    g_recentKilled[g_recentCursor % g_recentKilled.length()] = EHandle(m);
    ++g_recentCursor;

    SFXState@ st = GetState(p);
    if (st is null) return HOOK_CONTINUE;

    // 判定是否爆头击杀
    bool isHeadshot = false;
    const int idx = m.entindex();
    if (idx >= 1 && idx < int(g_hits.length()))
    {
        LastHitInfo@ rec = g_hits[idx];
        if (rec !is null && !rec.counted && rec.victim.GetEntity() is victim
            && rec.attacker.GetEntity() is attacker && g_Engine.time - rec.time <= 0.5f)
        {
            isHeadshot = rec.headshot;
            rec.counted = true;
        }
    }

    const float now = g_Engine.time;

    // 1. 击杀音效（独立通道 CHAN_VOICE）：爆头播 head，普通随机播 finisher1 / finisher2
    if (st.enableAll && st.enableKill && now >= st.nextKillSfxAt)
    {
        st.nextKillSfxAt = now + KILL_SFX_THROTTLE;
        if (isHeadshot)
            PlayPersonal(p, CHAN_VOICE, SFX_HEAD, VOL_KILL);
        else
            PlayPersonal(p, CHAN_VOICE, (Math.RandomLong(0, 1) == 0 ? SFX_FINISHER1 : SFX_FINISHER2), VOL_KILL);
    }

    // 2. 连杀计数与连杀音效（独立通道 CHAN_STATIC，永不被命中/击杀音打断，15秒全局冷却）
    if (p.IsAlive())
    {
        if (now - st.lastKillTime >= CHAIN_TIME) st.chain = 0;
        st.lastKillTime = now;
        ++st.chain;

        string streakSample = "";
        if (st.chain == 10) streakSample = SFX_STREAK1;
        else if (st.chain == 50) streakSample = SFX_STREAK2;
        else if (st.chain == 100) streakSample = SFX_STREAK3;
        else if (st.chain > 100 && ((st.chain - 100) % 30 == 0)) streakSample = SFX_STREAK2;

        if (!streakSample.IsEmpty() && st.enableAll && st.enableStreak && now >= st.nextStreakSfxAt)
        {
            st.nextStreakSfxAt = now + STREAK_SFX_COOLDOWN;
            PlayPersonal(p, CHAN_STATIC, streakSample, VOL_STREAK);
        }
    }

    return HOOK_CONTINUE;
}

void PlayDelayedTest(EHandle hPlr, string sample, int chInt, string label)
{
    if (!hPlr.IsValid()) return;
    CBasePlayer@ p = cast<CBasePlayer@>(hPlr.GetEntity());
    if (p is null || !p.IsConnected()) return;
    SOUND_CHANNEL ch = (chInt == 1) ? CHAN_ITEM : ((chInt == 2) ? CHAN_VOICE : CHAN_STATIC);
    PlayPersonal(p, ch, sample, 1.0f);
    Tell(p, "正在试播: " + label);
}

HookReturnCode OnChat(SayParameters@ args)
{
    const CCommand@ cmd = args.GetArguments();
    if (cmd.ArgC() < 1) return HOOK_CONTINUE;

    string head = cmd[0];
    head.ToLowercase();
    if (head != "!sfx" && head != "/sfx") return HOOK_CONTINUE;

    args.ShouldHide = true;
    CBasePlayer@ p = args.GetPlayer();
    if (p is null || !p.IsConnected()) return HOOK_HANDLED;

    SFXState@ st = GetState(p);
    if (st is null) return HOOK_HANDLED;

    if (cmd.ArgC() == 1)
    {
        st.enableAll = !st.enableAll;
        p.GetCustomKeyvalues().SetKeyvalue("$i_sfx_mute",st.enableAll?0:1);
        Tell(p, "个人击杀/命中/连杀音效已" + (st.enableAll ? "开启" : "关闭") + "。（支持 !sfx hit / kill / streak 单独开关）");
        return HOOK_HANDLED;
    }

    string sub = cmd[1];
    sub.ToLowercase();
    if (sub == "hit")
    {
        st.enableHit = !st.enableHit;
        Tell(p, "命中音效 (hitmarker) 已" + (st.enableHit ? "开启" : "关闭") + "。");
    }
    else if (sub == "kill")
    {
        st.enableKill = !st.enableKill;
        Tell(p, "爆头/普通击杀音效已" + (st.enableKill ? "开启" : "关闭") + "。");
    }
    else if (sub == "streak")
    {
        st.enableStreak = !st.enableStreak;
        Tell(p, "连杀音效已" + (st.enableStreak ? "开启" : "关闭") + "。");
    }
    else if (sub == "test")
    {
        EHandle hp(p);
        Tell(p, "开始依次试听全部 5 类音效（每 1.2 秒播一个）：");
        g_Scheduler.SetTimeout("PlayDelayedTest", 0.05f, hp, SFX_HIT,       1, "命中 (hitmarker)");
        g_Scheduler.SetTimeout("PlayDelayedTest", 1.25f, hp, SFX_HEAD,      2, "爆头击杀 (head)");
        g_Scheduler.SetTimeout("PlayDelayedTest", 2.45f, hp, SFX_FINISHER1, 2, "普通击杀1 (finisher1)");
        g_Scheduler.SetTimeout("PlayDelayedTest", 3.65f, hp, SFX_FINISHER2, 2, "普通击杀2 (finisher2)");
        g_Scheduler.SetTimeout("PlayDelayedTest", 4.85f, hp, SFX_STREAK1,   3, "10连杀 (streak1)");
    }
    else
    {
        Tell(p, "用法: !sfx 总开关 | !sfx hit 命中音 | !sfx kill 击杀音 | !sfx streak 连杀音 | !sfx test 试听");
    }
    return HOOK_HANDLED;
}
