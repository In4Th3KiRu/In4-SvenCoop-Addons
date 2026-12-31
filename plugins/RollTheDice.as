#include "FarmRecovery"
// RollTheDice 1.0 | Sven Co-op 5.x | 免费幸运骰子 (!rtd) · 20种效果 · 45秒冷却 · 21种自定义附近可闻音效
// 文件路径: /path/to/svends/svencoop/scripts/plugins/RollTheDice.as
// default_plugins.txt: "plugin" { "name" "RollTheDice" "script" "RollTheDice" "adminlevel" "ADMIN_NO" }
// 音频目录: /path/to/svends/svencoop_addon/sound/rtdfx1/*.wav (21个 22050Hz 16-bit 单声道 PCM)
// 玩家指令: !rtd / /rtd (完全免费，默认 45 秒冷却，附近队友均可听到触发音效)
// 管理员指令: !rtd force <1-20> 强制触发指定效果 | !rtd cd <秒> 改冷却 | !rtd reset 重置冷却 | !rtd on / off

const string SFX_DIR       = "rtdfx1/";
const float  DEFAULT_CD    = 45.0f;  // 默认冷却 45 秒
const float  FAST_SPEED    = 324.0f; // 与 FastMove 默认 20% 移速一致，效果结束后精准还原
const float  ATTN_NEARBY   = 0.50f;  // 较大听距，保证附近队友清晰听到触发音效
const float  ATTN_BIG      = 0.25f;  // 大奖/红包/爆炸/天雷更大听距
const string BOT_RTD_REQ_FILE = "scripts/plugins/store/bot_rtd_req.txt";
const string BOT_RTD_RES_FILE = "scripts/plugins/store/bot_rtd_res.txt";
const string WEB_SUPPLY_REQ_FILE = "scripts/plugins/store/web_supply_req.txt";
const string WEB_RTD_STATE_FILE = "scripts/plugins/store/web_rtd_state.json";
const int    BOT_RTD_CHECK_TICKS = 2; // 每 0.4s 轮询一次 QQ 机器人强制骰子请求

// 20 个效果 ID
const int RTD_NONE       = 0;
const int RTD_GOD        = 1;  // 绝对无敌 (15s)            -> bf2
const int RTD_GHOST      = 2;  // 幽灵隐身 (20s)            -> deep2
const int RTD_THORNS     = 3;  // 高压反伤盾 (20s)          -> bihua
const int RTD_MOON       = 4;  // 登月弹簧腿 (20s)          -> feiqilai
const int RTD_INFCLIP    = 5;  // 无限弹匣 (15s)            -> fire
const int RTD_BLACKHOLE  = 6;  // 准星黑洞 (15s)            -> eww
const int RTD_VAMP       = 7;  // 狂暴嗜血 (20s)            -> ohyeah
const int RTD_GOLD       = 8;  // 天降横财 (+1000~5000金币) -> caramel
const int RTD_XP         = 9;  // 顿悟时刻 (+1500~4000 XP)  -> yuanshen
const int RTD_FULLKIT    = 10; // 满状态补给                -> woo
const int RTD_REDPACKET  = 11; // 欧皇发红包 (全队沾光)     -> van
const int RTD_HEADCRABS  = 12; // 猎头蟹大礼包 (刷4只)      -> surprise
const int RTD_TIMEBOMB   = 13; // 人体定时炸弹 (10s)        -> aa2 (roll) + aa3 (爆炸)
const int RTD_DRUNK      = 14; // 醉酒模式 (15s)            -> faggot
const int RTD_FIREBUTT   = 15; // 火烧屁股 (10s)            -> fuck
const int RTD_FLASHBANG  = 16; // 吃自己闪光弹 (3s)         -> ea
const int RTD_HEAVY      = 17; // 铅球绑腿 (12s)            -> jiba2
const int RTD_SWAP       = 18; // 随机换位恶作剧            -> spawn_tfc
const int RTD_JACKPOT    = 19; // 超级大满贯 (2% 稀有)      -> horny2
const int RTD_THUNDER    = 20; // 晴天霹雳 (3% 稀有)        -> wasted

const array<string> ALL_SOUNDS = {
    "bf2.wav", "deep2.wav", "bihua.wav", "feiqilai.wav", "fire.wav",
    "eww.wav", "ohyeah.wav", "caramel.wav", "yuanshen.wav", "woo.wav",
    "van.wav", "surprise.wav", "aa2.wav", "aa3.wav", "faggot.wav",
    "fuck.wav", "ea.wav", "jiba2.wav", "spawn_tfc.wav", "horny2.wav",
    "wasted.wav"
};

class RTDState
{
    int   effect = RTD_NONE;
    float endAt = 0.0f;
    float nextRollAt = 0.0f;
    float nextSubTick = 0.0f;
    int   bombSecLeft = 0;

    // 保存效果前的外观，结束后完美还原（不破坏 PlayerXP 转生光环）
    bool   savedVis = false;
    int    oldRenderMode = kRenderNormal;
    int    oldRenderFx = kRenderFxNone;
    float  oldRenderAmt = 255.0f;
    Vector oldRenderColor = Vector(255, 255, 255);
}

array<RTDState@>    g_rtd(33);
CScheduledFunction@ g_tickTimer = null;
int   g_beamSpr      = 0;
int   g_expSpr       = 0;
float g_cooldown      = DEFAULT_CD;
bool  g_rtdEnabled    = true;
bool  g_rtdSfxEnabled = true;
int   g_rtdWeightPreset = 0; // 0=平衡(60.5/34.5/2/3), 1=欧皇(80/15/4/1), 2=地狱(35/55/2/8)
array<bool> g_rtdFxEnabled(21, true);
bool  g_internalHit   = false;
int   g_botRtdTickCount = 0;
int   g_webRtdStateTick = 0;
string g_lastBotRtdId = "";
string g_lastSupplyId = "";
string g_lastEffectDetail = "";

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("RollTheDice 1.1 - Free 20-Effect RTD with Hot Config & Live Sync");

    g_Hooks.RegisterHook(Hooks::Player::ClientPutInServer,     @OnJoin);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect,      @OnLeave);
    g_Hooks.RegisterHook(Hooks::Player::PlayerKilled,          @OnDeath);
    g_Hooks.RegisterHook(Hooks::Player::PlayerSpawn,           @OnSpawn);
    g_Hooks.RegisterHook(Hooks::Player::PlayerEnteredObserver, @OnObserver);
    g_Hooks.RegisterHook(Hooks::Player::PlayerTakeDamage,      @OnPlayerTakeDamage);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay,             @OnChat);
    g_Hooks.RegisterHook(Hooks::Monster::MonsterTakeDamage,    @OnMonsterDamage);
    g_Hooks.RegisterHook(Hooks::Game::MapChange,               @OnMapChange);
}

void PluginExit()
{
    CleanupAll();
}

void CleanupAll()
{
    if (g_tickTimer !is null && !g_tickTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_tickTimer);
    @g_tickTimer = null;

    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p !is null && p.IsConnected())
            ClearEffect(p, true);
    }
    for (uint i = 0; i < g_rtd.length(); ++i)
        @g_rtd[i] = null;
}

HookReturnCode OnMapChange(const string& in nextMap)
{
    CleanupAll();
    return HOOK_CONTINUE;
}

void MapInit()
{
    CleanupAll();
    g_beamSpr = g_Game.PrecacheModel("sprites/laserbeam.spr");
    g_expSpr  = g_Game.PrecacheModel("sprites/zerogxplode.spr");

    g_SoundSystem.PrecacheSound("buttons/blip1.wav");
    g_SoundSystem.PrecacheSound("weapons/electro4.wav");

    // 预缓存 12 号「猎头蟹大礼包」实体，防止第三方战役图触发 PF_precache_model 崩服
    g_Game.PrecacheOther("monster_headcrab");

    for (uint i = 0; i < ALL_SOUNDS.length(); ++i)
    {
        string rel = SFX_DIR + ALL_SOUNDS[i];
        g_SoundSystem.PrecacheSound(rel);
        g_Game.PrecacheGeneric("sound/" + rel);
    }

    @g_tickTimer = g_Scheduler.SetInterval("RTDTick", 0.20f, g_Scheduler.REPEAT_INFINITE_TIMES);
    WriteWebRtdState();
}

// ==================== 工具函数与跨插件联动 ====================

RTDState@ GetState(CBasePlayer@ p)
{
    if (p is null) return null;
    int id = p.entindex();
    if (id < 1 || id >= int(g_rtd.length())) return null;
    if (g_rtd[id] is null) @g_rtd[id] = RTDState();
    return g_rtd[id];
}

void Tell(CBasePlayer@ p, const string& in s)
{
    g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[幸运骰子] " + s + "\n");
}

void Broadcast(const string& in s)
{
    g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[幸运骰子] " + s + "\n");
}

void PlayNearbySFX(CBasePlayer@ p, const string& in file, float attn = ATTN_NEARBY, SOUND_CHANNEL ch = CHAN_VOICE)
{
    if (!g_rtdSfxEnabled || p is null || !p.IsConnected()) return;
    g_SoundSystem.EmitSoundDyn(p.edict(), ch, SFX_DIR + file, 1.0f, attn, 0, PITCH_NORM);
}

void RemoveSfxAnchor(EHandle hEnt)
{
    if (hEnt.IsValid())
        g_EntityFuncs.Remove(hEnt.GetEntity());
}

// 独立实体发声：避免与玩家实体上的 KillSoundFX / PlayerXP / 受伤 / 死亡音效通道互相覆盖截断
void PlayDetachedSFX(CBasePlayer@ p, const Vector& in pos, const string& in file, float attn = ATTN_BIG, float lifeSec = 4.0f)
{
    if (!g_rtdSfxEnabled) return;
    Vector sfxPos = pos + Vector(0, 0, 24.0f);
    CBaseEntity@ anchor = g_EntityFuncs.Create("info_target", sfxPos, Vector(0, 0, 0), false);
    if (anchor !is null)
    {
        anchor.pev.solid = SOLID_NOT;
        anchor.pev.movetype = MOVETYPE_NONE;
        g_SoundSystem.EmitSoundDyn(anchor.edict(), CHAN_BODY, SFX_DIR + file, 1.0f, attn, 0, PITCH_NORM);
        g_Scheduler.SetTimeout("RemoveSfxAnchor", lifeSec, EHandle(anchor));
    }
    else if (p !is null && p.IsConnected())
    {
        g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_AUTO, SFX_DIR + file, 1.0f, attn, 0, PITCH_NORM);
    }
}

void AddPlayerBonus(CBasePlayer@ p, const string& in key, int add)
{
    if (p is null || add <= 0) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int prev = kv.HasKeyvalue(key) ? kv.GetKeyvalue(key).GetInteger() : 0;
    kv.SetKeyvalue(key, prev + add);
}

float GetPlayerMaxAP(CBasePlayer@ p)
{
    if (p is null) return 100.0f;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv !is null && kv.HasKeyvalue("$f_pxp_max_ap"))
    {
        float v = kv.GetKeyvalue("$f_pxp_max_ap").GetFloat();
        if (v > 100.0f) return v;
    }
    return 100.0f;
}

float GetPlayerBaseGravity(CBasePlayer@ p)
{
    if (p is null) return 1.0f;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv !is null && kv.HasKeyvalue("$i_pxp_lowgrav") && kv.GetKeyvalue("$i_pxp_lowgrav").GetInteger() != 0)
        return 0.72f;
    return 1.0f;
}

void SaveVisual(CBasePlayer@ p, RTDState@ st)
{
    if (p is null || st is null || st.savedVis) return;
    st.oldRenderMode  = p.pev.rendermode;
    st.oldRenderFx    = p.pev.renderfx;
    st.oldRenderAmt   = p.pev.renderamt;
    st.oldRenderColor = p.pev.rendercolor;
    st.savedVis       = true;
}

void RestoreVisual(CBasePlayer@ p, RTDState@ st)
{
    if (p is null || st is null || !st.savedVis) return;
    p.pev.rendermode  = st.oldRenderMode;
    p.pev.renderfx    = st.oldRenderFx;
    p.pev.renderamt   = st.oldRenderAmt;
    p.pev.rendercolor = st.oldRenderColor;
    st.savedVis       = false;
}

void DrawBeam(const Vector& in a, const Vector& in b, int r, int g, int bl, int width, int lifeTenths, int noise)
{
    if (g_beamSpr <= 0) return;
    NetworkMessage m(MSG_PVS, NetworkMessages::SVC_TEMPENTITY, a);
    m.WriteByte(TE_BEAMPOINTS);
    m.WriteCoord(a.x); m.WriteCoord(a.y); m.WriteCoord(a.z);
    m.WriteCoord(b.x); m.WriteCoord(b.y); m.WriteCoord(b.z);
    m.WriteShort(g_beamSpr);
    m.WriteByte(0);
    m.WriteByte(0);
    m.WriteByte(lifeTenths);
    m.WriteByte(width);
    m.WriteByte(noise);
    m.WriteByte(r); m.WriteByte(g); m.WriteByte(bl);
    m.WriteByte(230);
    m.WriteByte(0);
    m.End();
}

void DrawRing(const Vector& in center, int r, int g, int bl, float radius)
{
    if (g_beamSpr <= 0) return;
    NetworkMessage m(MSG_PVS, NetworkMessages::SVC_TEMPENTITY, center);
    m.WriteByte(TE_BEAMCYLINDER);
    m.WriteCoord(center.x); m.WriteCoord(center.y); m.WriteCoord(center.z);
    m.WriteCoord(center.x); m.WriteCoord(center.y); m.WriteCoord(center.z + radius);
    m.WriteShort(g_beamSpr);
    m.WriteByte(0);
    m.WriteByte(0);
    m.WriteByte(5);
    m.WriteByte(12);
    m.WriteByte(0);
    m.WriteByte(r); m.WriteByte(g); m.WriteByte(bl);
    m.WriteByte(220);
    m.WriteByte(0);
    m.End();
}

void DrawExplosion(const Vector& in pos)
{
    if (g_expSpr <= 0) return;
    NetworkMessage m(MSG_PVS, NetworkMessages::SVC_TEMPENTITY, pos);
    m.WriteByte(TE_EXPLOSION);
    m.WriteCoord(pos.x); m.WriteCoord(pos.y); m.WriteCoord(pos.z + 24.0f);
    m.WriteShort(g_expSpr);
    m.WriteByte(35);
    m.WriteByte(15);
    m.WriteByte(0);
    m.End();
}

void RefillAllAmmo(CBasePlayer@ p)
{
    array<string> ammos = {
        "9mm", "357", "buckshot", "556", "m40a1", "bolts",
        "rockets", "uranium", "ARgrenades", "sporeclip", "Snarks",
        "Hand Grenade", "Satchel Charge", "Trip Mine", "Hornets"
    };
    for (uint i = 0; i < ammos.length(); ++i)
    {
        int idx = g_PlayerFuncs.GetAmmoIndex(ammos[i]);
        if (idx >= 0)
        {
            int mx = p.GetMaxAmmo(idx);
            if (mx > 0) p.m_rgAmmo(idx, mx);
        }
    }
}

void ClearEffect(CBasePlayer@ p, bool silent)
{
    if (p is null) return;
    int id = p.entindex();
    if (id < 1 || id >= int(g_rtd.length()) || g_rtd[id] is null) return;
    RTDState@ st = g_rtd[id];
    int prev = st.effect;
    if (prev == RTD_NONE) return;

    st.effect = RTD_NONE;
    st.endAt = 0.0f;
    st.bombSecLeft = 0;

    RestoreVisual(p, st);
    p.pev.flags &= ~FL_NOTARGET;
    p.pev.gravity = GetPlayerBaseGravity(p);
    if (prev == RTD_FIREBUTT || prev == RTD_HEAVY)
        p.pev.maxspeed = FAST_SPEED;
    if (prev == RTD_DRUNK)
        p.pev.punchangle = Vector(0, 0, 0);

    if (!silent && p.IsConnected())
        Tell(p, "你的幸运骰子效果已结束，状态已恢复正常。");
}

// ==================== 生命周期钩子 ====================

HookReturnCode OnJoin(CBasePlayer@ p)
{
    if (p !is null)
    {
        int id = p.entindex();
        if (id >= 1 && id < int(g_rtd.length()))
            @g_rtd[id] = RTDState();
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnLeave(CBasePlayer@ p)
{
    if (p !is null)
    {
        ClearEffect(p, true);
        int id = p.entindex();
        if (id >= 1 && id < int(g_rtd.length()))
            @g_rtd[id] = null;
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnDeath(CBasePlayer@ p, CBaseEntity@ attacker, int gib)
{
    ClearEffect(p, true);
    return HOOK_CONTINUE;
}

HookReturnCode OnSpawn(CBasePlayer@ p)
{
    ClearEffect(p, true);
    return HOOK_CONTINUE;
}

HookReturnCode OnObserver(CBasePlayer@ p)
{
    ClearEffect(p, true);
    return HOOK_CONTINUE;
}

// ==================== 战斗联动钩子（无敌 / 反伤盾 / 嗜血） ====================

HookReturnCode OnPlayerTakeDamage(DamageInfo@ info)
{
    CBasePlayer@ p = cast<CBasePlayer@>(info.pVictim);
    if (p is null || !p.IsConnected() || !p.IsAlive() || info.flDamage <= 0.0f)
        return HOOK_CONTINUE;

    RTDState@ st = GetState(p);
    if (st is null || st.effect == RTD_NONE) return HOOK_CONTINUE;

    // 1) 绝对无敌 / 19) 超级大满贯：免疫一切伤害
    if (st.effect == RTD_GOD || st.effect == RTD_JACKPOT)
    {
        info.flDamage = 0.0f;
        return HOOK_CONTINUE;
    }

    // 3) 高压反伤盾：攻击者立刻遭 3 倍电击反伤 + 震退
    if (st.effect == RTD_THORNS && !g_internalHit && info.pAttacker !is null)
    {
        CBaseEntity@ att = info.pAttacker;
        if (att !is p && att.IsMonster() && !att.IsPlayer() && att.IsAlive() && !att.IsPlayerAlly())
        {
            g_internalHit = true;
            p.GetCustomKeyvalues().SetKeyvalue("$f_sfe_proc", g_Engine.time); // 反伤不归属到手持武器
            float refl = info.flDamage * 3.0f;
            if (refl < 45.0f) refl = 45.0f;
            if (refl > 350.0f) refl = 350.0f;
            DrawBeam(p.Center(), att.Center(), 100, 210, 255, 18, 3, 30);
            att.TakeDamage(p.pev, p.pev, refl, DMG_SHOCK);

            Vector push = att.pev.origin - p.pev.origin;
            push.z = 0.0f;
            float len = push.Length();
            if (len > 1.0f) push = push * (380.0f / len);
            push.z = 180.0f;
            att.pev.velocity = att.pev.velocity + push;
            g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_BODY, "weapons/electro4.wav", 0.65f, ATTN_NORM, 0, 125);
            g_internalHit = false;
            p.GetCustomKeyvalues().SetKeyvalue("$f_sfe_proc", 0.0f);
        }
    }

    return HOOK_CONTINUE;
}

HookReturnCode OnMonsterDamage(DamageInfo@ hit)
{
    if (g_internalHit || hit.flDamage <= 0.0f) return HOOK_CONTINUE;
    CBaseEntity@ m = hit.pVictim;
    if (m is null || m.IsPlayer() || !m.IsAlive()) return HOOK_CONTINUE;

    CBasePlayer@ p = cast<CBasePlayer@>(hit.pAttacker);
    if (p is null || !p.IsConnected() || !p.IsAlive() || m.IsPlayerAlly() || m.IRelationship(p, true) <= 0)
        return HOOK_CONTINUE;

    RTDState@ st = GetState(p);
    if (st is null || st.effect != RTD_VAMP) return HOOK_CONTINUE;

    // 7) 狂暴嗜血：伤害的 25% 吸为生命与护甲（单次封顶 60 防一枪秒杀瞬间溢出）
    float leach = hit.flDamage * 0.25f;
    if (leach > 60.0f) leach = 60.0f;
    leach *= FarmRecovery(p);
    float maxH = (p.pev.max_health > 0.0f) ? p.pev.max_health : 100.0f;
    float maxA = GetPlayerMaxAP(p);
    if (p.pev.health < maxH)
        p.pev.health = (p.pev.health + leach > maxH) ? maxH : (p.pev.health + leach);
    else if (p.pev.armorvalue < maxA)
        p.pev.armorvalue = (p.pev.armorvalue + leach > maxA) ? maxA : (p.pev.armorvalue + leach);

    return HOOK_CONTINUE;
}

// ==================== 持续效果定时驱动 (5Hz) ====================

void DetonateTimebomb(CBasePlayer@ p, RTDState@ st)
{
    Vector pos = p.Center();
    // 爆炸时在独立实体上播放 aa3.wav（不与玩家身上的不屈/殉道者/升级/连杀音效争抢通道，死亡也不截断）
    PlayDetachedSFX(p, pos, "aa3.wav", ATTN_BIG, 2.5f);
    DrawExplosion(pos);
    DrawRing(pos, 255, 80, 30, 450.0f);
    g_PlayerFuncs.ScreenShake(pos, 18.0f, 120.0f, 2.0f, 640.0f);

    // 改用全实体槽位扫描（与 LightFarm / MonsterHealthBar 一致），避免 FindEntityInSphere 漏检贴脸怪物
    array<EHandle> victims;
    for (int i = g_Engine.maxClients + 1; i < g_Engine.maxEntities; ++i)
    {
        CBaseEntity@ mob = g_EntityFuncs.Instance(i);
        if (mob is null || mob is p || mob.IsPlayer() || !mob.IsMonster())
            continue;
        if ((mob.Center() - pos).Length() > 450.0f)
            continue;
        if (!mob.IsAlive() || mob.IsPlayerAlly() || mob.pev.takedamage == DAMAGE_NO || mob.GetClassname() == "wm_snark")
            continue;
        victims.insertLast(EHandle(mob));
    }

    g_internalHit = true;
    CustomKeyvalues@ pkv = p.GetCustomKeyvalues();
    if (pkv !is null) pkv.SetKeyvalue("$f_sfe_proc", g_Engine.time); // 人体炸弹不归属到手持武器
    int blasted = 0;
    int killed = 0;
    for (uint i = 0; i < victims.length(); ++i)
    {
        CBaseEntity@ t = victims[i].GetEntity();
        if (t is null || !t.IsAlive()) continue;

        Vector push = t.pev.origin - pos;
        push.z = 0.0f;
        float len = push.Length();
        if (len > 1.0f) push = push * (520.0f / len);
        push.z = 320.0f;
        t.pev.velocity = t.pev.velocity + push;
        // 必死自爆的高威爆炸伤害（2000 DMG_BLAST），可稳定炸死普通怪堆并重创精英怪（仍尊重 LightFarm 防爆/不屈等词条）
        t.TakeDamage(p.pev, p.pev, 2000.0f, DMG_BLAST | DMG_ALWAYSGIB);
        ++blasted;

        CBaseEntity@ after = victims[i].GetEntity();
        if (after is null || !after.IsAlive())
            ++killed;
    }
    g_internalHit = false;
    if (pkv !is null) pkv.SetKeyvalue("$f_sfe_proc", 0.0f);

    Broadcast(string(p.pev.netname) + " 的【人体定时炸弹】轰然引爆！（命中 " + blasted + " 只敌怪，击杀 " + killed + " 只）");
    ClearEffect(p, true);
    if (p.IsAlive())
    {
        // 强制必死：通过 $i_sfe_true_kill 跳过玩家不屈（免死/无敌窗口）、异常抗性、新手保护与 WeaponMastery 护盾
        CustomKeyvalues@ kv = p.GetCustomKeyvalues();
        if (kv !is null) kv.SetKeyvalue("$i_sfe_true_kill", 1);
        p.pev.takedamage = DAMAGE_AIM;
        p.pev.flags &= ~FL_GODMODE;
        p.TakeDamage(p.pev, p.pev, 99999.0f, DMG_BLAST | DMG_ALWAYSGIB);
        if (p.IsAlive())
        {
            p.pev.health = 0.0f;
            p.Killed(p.pev, GIB_ALWAYS);
        }
        if (kv !is null) kv.SetKeyvalue("$i_sfe_true_kill", 0);
    }
}

void RunBlackHolePulse(CBasePlayer@ p)
{
    Math.MakeVectors(p.pev.v_angle);
    Vector eye = p.EyePosition();
    Vector aimEnd = eye + g_Engine.v_forward * 900.0f;
    TraceResult tr;
    g_Utility.TraceLine(eye, aimEnd, ignore_monsters, p.edict(), tr);
    Vector center = tr.vecEndPos;

    DrawRing(center, 170, 70, 255, 160.0f);
    int pulled = 0;
    CBaseEntity@ mob = null;
    while ((@mob = g_EntityFuncs.FindEntityInSphere(mob, center, 300.0f)) !is null)
    {
        if (mob.IsMonster() && !mob.IsPlayer() && mob.IsAlive() && !mob.IsPlayerAlly())
        {
            Vector pull = center - mob.pev.origin;
            float dist = pull.Length();
            if (dist > 32.0f)
            {
                pull = pull * (360.0f / dist);
                pull.z += 120.0f;
                mob.pev.velocity = pull;
            }
            ++pulled;
        }
    }
    if (pulled > 0)
        DrawBeam(p.Center(), center, 170, 70, 255, 10, 2, 18);
}

void RTDTick()
{
    ++g_botRtdTickCount;
    if (g_botRtdTickCount >= BOT_RTD_CHECK_TICKS)
    {
        g_botRtdTickCount = 0;
        CheckBotRtdQueue();
        CheckWebSupplyQueue();
    }
    if (++g_webRtdStateTick >= 5)
    {
        g_webRtdStateTick = 0;
        WriteWebRtdState();
    }

    const float now = g_Engine.time;
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p is null || !p.IsConnected()) continue;

        // 响应 !buy 菜单里的免费幸运骰子请求（共享 45s 冷却与全部检查）
        CustomKeyvalues@ kv = p.GetCustomKeyvalues();
        if (kv !is null && kv.HasKeyvalue("$i_sfe_rtd_req") && kv.GetKeyvalue("$i_sfe_rtd_req").GetInteger() != 0)
        {
            kv.SetKeyvalue("$i_sfe_rtd_req", 0);
            RTDState@ reqSt = GetState(p);
            if (reqSt !is null) TryRollDice(p, reqSt);
        }

        if (!p.IsAlive()) continue;
        RTDState@ st = g_rtd[i];
        if (st is null || st.effect == RTD_NONE) continue;

        if (st.effect == RTD_TIMEBOMB)
        {
            if (now >= st.endAt)
            {
                DetonateTimebomb(p, st);
                continue;
            }
            int secLeft = int(st.endAt - now) + 1;
            if (secLeft != st.bombSecLeft)
            {
                st.bombSecLeft = secLeft;
                int pitch = 100 + (10 - secLeft) * 14;
                g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_BODY, "buttons/blip1.wav", 0.85f, ATTN_NORM, 0, pitch);
                DrawRing(p.pev.origin, 255, 45, 45, 95.0f);
                if (secLeft <= 5)
                    Tell(p, "自爆倒计时: " + secLeft + " 秒！快冲进怪堆！");
            }
            continue;
        }

        if (now >= st.endAt)
        {
            ClearEffect(p, false);
            continue;
        }

        // 5) 无限弹匣 / 19) 超级大满贯：实时锁满当前手持武器弹匣
        if (st.effect == RTD_INFCLIP || st.effect == RTD_JACKPOT)
        {
            CBasePlayerWeapon@ wep = cast<CBasePlayerWeapon@>(p.m_hActiveItem.GetEntity());
            if (wep !is null && wep.iMaxClip() > 0 && wep.m_iClip < wep.iMaxClip())
                wep.m_iClip = wep.iMaxClip();
        }
        else if (st.effect == RTD_MOON)
        {
            p.pev.gravity = 0.38f;
        }
        else if (st.effect == RTD_HEAVY)
        {
            p.pev.gravity = 2.20f;
            p.pev.maxspeed = 210.0f;
        }
        else if (st.effect == RTD_BLACKHOLE && now >= st.nextSubTick)
        {
            st.nextSubTick = now + 2.0f;
            RunBlackHolePulse(p);
        }
        else if (st.effect == RTD_DRUNK && now >= st.nextSubTick)
        {
            st.nextSubTick = now + 0.40f;
            p.pev.punchangle = Vector(
                Math.RandomFloat(-6.0f, 6.0f),
                Math.RandomFloat(-6.0f, 6.0f),
                Math.RandomFloat(-18.0f, 18.0f)
            );
        }
        else if (st.effect == RTD_FIREBUTT)
        {
            p.pev.maxspeed = 440.0f;
            if (now >= st.nextSubTick)
            {
                st.nextSubTick = now + 1.0f;
                if (p.pev.health > 5.0f)
                {
                    float nh = p.pev.health - 4.0f;
                    p.pev.health = (nh < 5.0f) ? 5.0f : nh;
                }
                DrawRing(p.pev.origin, 255, 110, 20, 65.0f);
            }
        }
    }
}

// ==================== 20 种骰子效果执行 ====================

string RtdEffectShortName(int id)
{
    if (id == 1)  return "绝对无敌";
    if (id == 2)  return "幽灵隐身";
    if (id == 3)  return "高压反伤盾";
    if (id == 4)  return "登月弹簧腿";
    if (id == 5)  return "无限弹匣";
    if (id == 6)  return "准星黑洞";
    if (id == 7)  return "狂暴嗜血";
    if (id == 8)  return "天降横财";
    if (id == 9)  return "顿悟时刻";
    if (id == 10) return "满状态补给";
    if (id == 11) return "欧皇发红包";
    if (id == 12) return "猎头蟹大礼包";
    if (id == 13) return "人体定时炸弹";
    if (id == 14) return "醉酒模式";
    if (id == 15) return "火烧屁股";
    if (id == 16) return "吃自己闪光弹";
    if (id == 17) return "铅球绑腿";
    if (id == 18) return "随机换位恶作剧";
    if (id == 19) return "超级大满贯";
    if (id == 20) return "晴天霹雳";
    return "";
}

string SafeRtdJsonStr(const string& in raw)
{
    string o = "";
    for (uint i = 0; i < raw.Length() && i < 64; ++i)
    {
        uint8 c = raw[i];
        if (c == '\\' || c == '"' || c == '\r' || c == '\n' || c == '\t' || c < 32) continue;
        o += raw.SubString(i, 1);
    }
    return o;
}

string SafeRtdMapName(const string& in raw)
{
    string o = "";
    for (uint i = 0; i < raw.Length() && i < 64; ++i)
    {
        uint8 c = raw[i];
        bool ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')
               || (c >= '0' && c <= '9') || c == '_' || c == '-';
        if (ok) o += raw.SubString(i, 1);
    }
    return o;
}

void WriteWebRtdState()
{
    const float now = g_Engine.time;
    int fxMask = 0;
    for (int i = 1; i <= 20; ++i)
        if (g_rtdFxEnabled[i]) fxMask |= (1 << (i - 1));

    string playersJs = "[";
    bool first = true;
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p is null || !p.IsConnected()) continue;
        string sid = g_EngineFuncs.GetPlayerAuthId(p.edict());
        if (sid.IsEmpty()) continue;
        RTDState@ st = g_rtd[i];
        int efId = (st !is null) ? st.effect : 0;
        int efLeft = (st !is null && efId != RTD_NONE && st.endAt > now) ? int(st.endAt - now + 0.99f) : 0;
        int cdLeft = (st !is null && st.nextRollAt > now) ? int(st.nextRollAt - now + 0.99f) : 0;
        if (!first) playersJs += ",";
        playersJs += "{\"steamid\":\"" + SafeRtdJsonStr(sid)
            + "\",\"name\":\"" + SafeRtdJsonStr(string(p.pev.netname))
            + "\",\"alive\":" + (p.IsAlive() ? "true" : "false")
            + ",\"effect_id\":" + efId
            + ",\"effect_name\":\"" + SafeRtdJsonStr(RtdEffectShortName(efId))
            + "\",\"effect_left\":" + efLeft
            + ",\"cd_left\":" + cdLeft + "}";
        first = false;
    }
    playersJs += "]";

    string js = "{\"enabled\":" + (g_rtdEnabled ? "true" : "false")
        + ",\"cd\":" + int(g_cooldown)
        + ",\"sfx\":" + (g_rtdSfxEnabled ? "true" : "false")
        + ",\"preset\":" + g_rtdWeightPreset
        + ",\"fx_mask\":" + fxMask
        + ",\"map\":\"" + SafeRtdMapName(string(g_Engine.mapname)) + "\""
        + ",\"players\":" + playersJs + "}\n";

    File@ wf = g_FileSystem.OpenFile(WEB_RTD_STATE_FILE, OpenFile::WRITE);
    if (wf !is null && wf.IsOpen())
    {
        wf.Write(js);
        wf.Close();
    }
}

void ResetRtdConfig()
{
    g_rtdEnabled = true;
    g_cooldown = DEFAULT_CD;
    g_rtdSfxEnabled = true;
    g_rtdWeightPreset = 0;
    for (int i = 1; i <= 20; ++i) g_rtdFxEnabled[i] = true;
}

int PickWeightedEffect()
{
    array<int> goodPool;
    array<int> badPool;
    array<int> allPool;
    for (int i = 1; i <= 11; ++i)
        if (g_rtdFxEnabled[i]) { goodPool.insertLast(i); allPool.insertLast(i); }
    for (int i = 12; i <= 18; ++i)
        if (g_rtdFxEnabled[i]) { badPool.insertLast(i); allPool.insertLast(i); }
    if (g_rtdFxEnabled[RTD_JACKPOT]) allPool.insertLast(RTD_JACKPOT);
    if (g_rtdFxEnabled[RTD_THUNDER]) allPool.insertLast(RTD_THUNDER);
    if (allPool.length() == 0) return RTD_NONE;

    int jackCut = 20, thunCut = 50, goodCut = 655;
    if (g_rtdWeightPreset == 1)      { jackCut = 40; thunCut = 50;  goodCut = 850; } // 纯爽欧皇: 4/1/80/15
    else if (g_rtdWeightPreset == 2) { jackCut = 20; thunCut = 100; goodCut = 450; } // 地狱整活: 2/8/35/55

    int r = Math.RandomLong(1, 1000);
    if (r <= jackCut && g_rtdFxEnabled[RTD_JACKPOT]) return RTD_JACKPOT;
    if (r <= thunCut && g_rtdFxEnabled[RTD_THUNDER]) return RTD_THUNDER;
    if (r <= goodCut && goodPool.length() > 0) return goodPool[Math.RandomLong(0, int(goodPool.length()) - 1)];
    if (badPool.length() > 0) return badPool[Math.RandomLong(0, int(badPool.length()) - 1)];
    return allPool[Math.RandomLong(0, int(allPool.length()) - 1)];
}

void SpawnSafeHeadcrabs(CBasePlayer@ p)
{
    array<Vector> offsets = { Vector(48, 0, 12), Vector(-48, 0, 12), Vector(0, 48, 12), Vector(0, -48, 12) };
    Vector base = p.pev.origin;
    for (uint i = 0; i < offsets.length(); ++i)
    {
        Vector target = base + offsets[i];
        TraceResult tr;
        g_Utility.TraceLine(base + Vector(0, 0, 16), target + Vector(0, 0, 16), ignore_monsters, p.edict(), tr);
        Vector pos = (tr.flFraction < 0.95f) ? (base + Vector(0, 0, 24)) : target;
        g_EntityFuncs.Create("monster_headcrab", pos, Vector(0, Math.RandomFloat(0, 360), 0), false);
    }
}

string GetEffectName(int ev)
{
    switch (ev)
    {
        case RTD_GOD:       return "绝对无敌";
        case RTD_GHOST:     return "幽灵隐身";
        case RTD_THORNS:    return "高压反伤盾";
        case RTD_MOON:      return "登月弹簧腿";
        case RTD_INFCLIP:   return "无限弹匣";
        case RTD_BLACKHOLE: return "准星黑洞";
        case RTD_VAMP:      return "狂暴嗜血";
        case RTD_GOLD:      return "天降横财";
        case RTD_XP:        return "顿悟时刻";
        case RTD_FULLKIT:   return "满状态补给";
        case RTD_REDPACKET: return "欧皇发红包";
        case RTD_HEADCRABS: return "猎头蟹大礼包";
        case RTD_TIMEBOMB:  return "人体定时炸弹";
        case RTD_DRUNK:     return "醉酒模式";
        case RTD_FIREBUTT:  return "火烧屁股";
        case RTD_FLASHBANG: return "吃自己闪光弹";
        case RTD_HEAVY:     return "铅球绑腿";
        case RTD_SWAP:      return "随机换位恶作剧";
        case RTD_JACKPOT:   return "超级大满贯";
        case RTD_THUNDER:   return "晴天霹雳";
    }
    return "未知效果";
}

string CleanBotField(const string& in s)
{
    string outStr = s;
    outStr.Replace("\r", "");
    outStr.Replace("\n", "");
    outStr.Replace("|", "/");
    return outStr;
}

void WriteBotRtdResult(const string& in reqId, const string& in status, int ev, const string& in effectName, const string& in playerName, const string& in detail)
{
    File@ wf = g_FileSystem.OpenFile(BOT_RTD_RES_FILE, OpenFile::WRITE);
    if (wf is null || !wf.IsOpen()) return;
    wf.Write("RES|" + CleanBotField(reqId) + "|" + CleanBotField(status) + "|" + ev + "|"
        + CleanBotField(effectName) + "|" + CleanBotField(playerName) + "|" + CleanBotField(detail) + "\n");
    wf.Close();
}

CBasePlayer@ FindPlayerBySteamId(const string& in targetSteamId)
{
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p is null || !p.IsConnected()) continue;
        if (g_EngineFuncs.GetPlayerAuthId(p.edict()) == targetSteamId)
            return p;
    }
    return null;
}

void CheckWebSupplyQueue()
{
    File@ f = g_FileSystem.OpenFile(WEB_SUPPLY_REQ_FILE, OpenFile::READ);
    if (f is null || !f.IsOpen()) return;

    array<string> lines;
    while (!f.EOFReached())
    {
        string line;
        f.ReadLine(line);
        line.Trim();
        if (!line.IsEmpty())
            lines.insertLast(line);
    }
    f.Close();
    if (lines.length() == 0) return;

    File@ cf = g_FileSystem.OpenFile(WEB_SUPPLY_REQ_FILE, OpenFile::WRITE);
    if (cf !is null && cf.IsOpen()) cf.Close();

    for (uint i = 0; i < lines.length(); ++i)
    {
        array<string>@ parts = lines[i].Split("|");
        if (parts.length() >= 4 && parts[0] == "RTD_CFG")
        {
            string cId = parts[1];
            string op = parts[2];
            string val = parts[3];
            if (cId.IsEmpty() || cId == g_lastSupplyId) continue;
            g_lastSupplyId = cId;
            if (op == "enabled")
            {
                g_rtdEnabled = (val == "1");
                Broadcast("[系统] 管理员已" + (g_rtdEnabled ? "开启" : "暂停") + "幸运骰子 (!rtd) 功能。");
            }
            else if (op == "cd")
            {
                int sec = atoi(val);
                if (sec >= 0 && sec <= 300)
                {
                    g_cooldown = float(sec);
                    Broadcast("[系统] 管理员已将游戏内 !rtd 冷却调整为 " + sec + " 秒。");
                }
            }
            else if (op == "sfx")
            {
                g_rtdSfxEnabled = (val == "1");
                Broadcast("[系统] 管理员已" + (g_rtdSfxEnabled ? "开启" : "静音") + "幸运骰子音效。");
            }
            else if (op == "preset")
            {
                int pr = atoi(val);
                if (pr >= 0 && pr <= 2)
                {
                    g_rtdWeightPreset = pr;
                    string pNm = (pr == 1) ? "纯爽欧皇" : ((pr == 2) ? "地狱整活" : "默认平衡");
                    Broadcast("[系统] 管理员已将 !rtd 概率档位设为「" + pNm + "」。");
                }
            }
            else if (op == "fx_opt")
            {
                array<string>@ kvp = val.Split(":");
                if (kvp.length() >= 2)
                {
                    int eid = atoi(kvp[0]);
                    bool en = (kvp[1] == "1");
                    if (eid >= 1 && eid <= 20)
                    {
                        g_rtdFxEnabled[eid] = en;
                        Broadcast("[系统] 幸运骰子效果「" + RtdEffectShortName(eid) + "」已" + (en ? "启用" : "禁用") + "。");
                    }
                }
            }
            else if (op == "reset_cfg")
            {
                ResetRtdConfig();
                Broadcast("[系统] 管理员已将 !rtd 恢复为默认配置（45 秒冷却 / 平衡权重 / 全部 20 效果）。");
            }
            WriteWebRtdState();
            continue;
        }
        if (parts.length() >= 3 && parts[0] == "RTD_RESET")
        {
            string rId = parts[1];
            string targetSid = parts[2];
            if (rId.IsEmpty() || targetSid.IsEmpty() || rId == g_lastSupplyId) continue;
            g_lastSupplyId = rId;
            if (targetSid == "ALL")
            {
                for (int j = 1; j <= g_Engine.maxClients; ++j)
                {
                    CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
                    if (q is null || !q.IsConnected()) continue;
                    RTDState@ qs = GetState(q);
                    if (qs is null) continue;
                    qs.nextRollAt = 0.0f;
                    ClearEffect(q, true);
                }
                Broadcast("[管理台] 管理员已重置全服玩家的 !rtd 冷却并清除当前状态。");
            }
            else
            {
                CBasePlayer@ q = FindPlayerBySteamId(targetSid);
                if (q !is null && q.IsConnected())
                {
                    RTDState@ qs = GetState(q);
                    if (qs !is null)
                    {
                        qs.nextRollAt = 0.0f;
                        ClearEffect(q, true);
                        Tell(q, "[管理台] 管理员已重置你的 !rtd 冷却并清除当前状态。");
                    }
                }
            }
            WriteWebRtdState();
            continue;
        }
        if (parts.length() >= 4 && parts[0] == "FORCE_FX")
        {
            string fId = parts[1];
            string targetSid = parts[2];
            int fxId = atoi(parts[3]);
            if (fId.IsEmpty() || targetSid.IsEmpty() || fId == g_lastSupplyId) continue;
            g_lastSupplyId = fId;
            if (targetSid == "ALL")
            {
                for (int j = 1; j <= g_Engine.maxClients; ++j)
                {
                    CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
                    if (q is null || !q.IsConnected() || !q.IsAlive()) continue;
                    RTDState@ qs = GetState(q);
                    if (qs is null) continue;
                    ClearEffect(q, true);
                    int ev = (fxId >= 1 && fxId <= 20) ? fxId : PickWeightedEffect();
                    ExecuteEffect(q, qs, ev);
                }
                Broadcast("[管理台] 管理员已为全服玩家触发幸运骰子！");
            }
            else
            {
                CBasePlayer@ q = FindPlayerBySteamId(targetSid);
                if (q !is null && q.IsConnected() && q.IsAlive())
                {
                    RTDState@ qs = GetState(q);
                    if (qs !is null)
                    {
                        ClearEffect(q, true);
                        int ev = (fxId >= 1 && fxId <= 20) ? fxId : PickWeightedEffect();
                        Broadcast("[管理台] 管理员已为 " + string(q.pev.netname) + " 触发指定骰子效果！");
                        ExecuteEffect(q, qs, ev);
                    }
                }
            }
            continue;
        }
        if (parts.length() < 3 || parts[0] != "SUPPLY") continue;
        string reqId = parts[1];
        string sender = CleanBotField(parts[2]);
        if (reqId.IsEmpty() || reqId == g_lastSupplyId) continue;
        g_lastSupplyId = reqId;
        if (sender.IsEmpty()) sender = "神秘访客";

        int count = 0;
        CBaseEntity@ sfxHost = null;
        for (int j = 1; j <= g_Engine.maxClients; ++j)
        {
            CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
            if (q is null || !q.IsConnected()) continue;
            AddPlayerBonus(q, "$i_sfe_gold", 500);
            if (q.IsAlive())
            {
                float qMaxH = (q.pev.max_health > 0.0f) ? q.pev.max_health : 100.0f;
                if (q.pev.health < qMaxH) q.pev.health = qMaxH;
                DrawRing(q.pev.origin, 255, 215, 65, 110.0f);
                if (sfxHost is null) @sfxHost = q;
            }
            ++count;
        }
        if (sfxHost !is null)
            PlayNearbySFX(cast<CBasePlayer@>(sfxHost), "van.wav", ATTN_BIG);
        Broadcast("[网页补给] " + sender + " 为全服 " + count + " 位玩家投喂了暖心补给（回满血 + $500 金币）！");
    }
}

void CheckBotRtdQueue()
{
    File@ f = g_FileSystem.OpenFile(BOT_RTD_REQ_FILE, OpenFile::READ);
    if (f is null || !f.IsOpen()) return;

    array<string> lines;
    while (!f.EOFReached())
    {
        string line;
        f.ReadLine(line);
        line.Trim();
        if (!line.IsEmpty())
            lines.insertLast(line);
    }
    f.Close();

    if (lines.length() == 0) return;

    // 立即清空队列文件，防止重入或崩溃后重复触发
    File@ cf = g_FileSystem.OpenFile(BOT_RTD_REQ_FILE, OpenFile::WRITE);
    if (cf !is null && cf.IsOpen())
        cf.Close();

    for (uint i = 0; i < lines.length(); ++i)
    {
        array<string>@ parts = lines[i].Split("|");
        if (parts.length() < 3 || parts[0] != "REQ") continue;
        string reqId = parts[1];
        string steamId = parts[2];
        string reqSrc = (parts.length() >= 4) ? parts[3] : "qq";
        string reqVoter = (parts.length() >= 5) ? CleanBotField(parts[4]) : "";
        if (reqId.IsEmpty() || steamId.IsEmpty() || reqId == g_lastBotRtdId) continue;
        g_lastBotRtdId = reqId;

        if (!g_rtdEnabled)
        {
            WriteBotRtdResult(reqId, "disabled", 0, "", "", "");
            continue;
        }

        CBasePlayer@ target = FindPlayerBySteamId(steamId);
        if (target is null || !target.IsConnected())
        {
            WriteBotRtdResult(reqId, "offline", 0, "", "", "");
            continue;
        }

        string pName = string(target.pev.netname);
        if (!target.IsAlive())
        {
            WriteBotRtdResult(reqId, "dead", 0, "", pName, "");
            continue;
        }

        RTDState@ st = GetState(target);
        if (st is null)
        {
            WriteBotRtdResult(reqId, "offline", 0, "", pName, "");
            continue;
        }

        // 远程投票强制触发：无视个人冷却，不修改其原冷却计时，先清除旧效果
        ClearEffect(target, true);
        int rolled = PickWeightedEffect();
        if (reqSrc == "web")
        {
            if (!reqVoter.IsEmpty())
                Broadcast("[网页投票] " + reqVoter + " 给 " + pName + " 强制掷了一次幸运骰子！");
            else
                Broadcast("[网页投票] " + pName + " 被网页访客强制掷了一次幸运骰子！");
        }
        else
        {
            Broadcast("[QQ群投票] " + pName + " 被群友强制掷了一次幸运骰子！");
        }
        ExecuteEffect(target, st, rolled);
        WriteBotRtdResult(reqId, "ok", rolled, GetEffectName(rolled), pName, g_lastEffectDetail);
    }
}

void ExecuteEffect(CBasePlayer@ p, RTDState@ st, int ev)
{
    g_lastEffectDetail = "";
    const float now = g_Engine.time;
    const string name = string(p.pev.netname);

    if (ev == RTD_GOD)
    {
        st.effect = RTD_GOD; st.endAt = now + 15.0f;
        SaveVisual(p, st);
        p.pev.renderfx = kRenderFxGlowShell; p.pev.renderamt = 12; p.pev.rendercolor = Vector(255, 220, 70);
        PlayNearbySFX(p, "bf2.wav");
        g_PlayerFuncs.ScreenFade(p, Vector(255, 215, 60), 0.6f, 0.3f, 80, FFADE_IN);
        Broadcast(name + " 摇出了【1. 绝对无敌】！15 秒内免疫一切伤害！");
    }
    else if (ev == RTD_GHOST)
    {
        st.effect = RTD_GHOST; st.endAt = now + 20.0f;
        SaveVisual(p, st);
        p.pev.rendermode = kRenderTransTexture; p.pev.renderfx = kRenderFxNone; p.pev.renderamt = 55;
        p.pev.flags |= FL_NOTARGET;
        PlayNearbySFX(p, "deep2.wav");
        g_PlayerFuncs.ScreenFade(p, Vector(150, 220, 255), 0.6f, 0.3f, 70, FFADE_IN);
        Broadcast(name + " 摇出了【2. 幽灵隐身】！20 秒内怪物彻底看不见他！");
    }
    else if (ev == RTD_THORNS)
    {
        st.effect = RTD_THORNS; st.endAt = now + 20.0f;
        SaveVisual(p, st);
        p.pev.renderfx = kRenderFxGlowShell; p.pev.renderamt = 10; p.pev.rendercolor = Vector(80, 195, 255);
        PlayNearbySFX(p, "bihua.wav");
        DrawRing(p.pev.origin, 80, 195, 255, 110.0f);
        Broadcast(name + " 摇出了【3. 高压反伤盾】！20 秒内谁打他谁遭 3 倍天雷反噬！");
    }
    else if (ev == RTD_MOON)
    {
        st.effect = RTD_MOON; st.endAt = now + 20.0f;
        p.pev.gravity = 0.38f;
        PlayNearbySFX(p, "feiqilai.wav");
        DrawRing(p.pev.origin, 200, 240, 255, 90.0f);
        Broadcast(name + " 摇出了【4. 登月弹簧腿】！20 秒超低重力起飞！");
    }
    else if (ev == RTD_INFCLIP)
    {
        st.effect = RTD_INFCLIP; st.endAt = now + 15.0f;
        PlayNearbySFX(p, "fire.wav");
        g_PlayerFuncs.ScreenFade(p, Vector(255, 140, 40), 0.5f, 0.2f, 70, FFADE_IN);
        Broadcast(name + " 摇出了【5. 无限弹匣】！15 秒免换弹疯狂倾泻火力！");
    }
    else if (ev == RTD_BLACKHOLE)
    {
        st.effect = RTD_BLACKHOLE; st.endAt = now + 15.0f; st.nextSubTick = now;
        PlayNearbySFX(p, "eww.wav");
        Broadcast(name + " 摇出了【6. 准星黑洞】！15 秒内每 2 秒将准星附近敌怪聚成一团！");
    }
    else if (ev == RTD_VAMP)
    {
        st.effect = RTD_VAMP; st.endAt = now + 20.0f;
        SaveVisual(p, st);
        p.pev.renderfx = kRenderFxGlowShell; p.pev.renderamt = 10; p.pev.rendercolor = Vector(255, 50, 70);
        PlayNearbySFX(p, "ohyeah.wav");
        g_PlayerFuncs.ScreenFade(p, Vector(220, 30, 50), 0.5f, 0.2f, 75, FFADE_IN);
        Broadcast(name + " 摇出了【7. 狂暴嗜血】！20 秒内造成伤害的 25% 吸为血甲！");
    }
    else if (ev == RTD_GOLD)
    {
        int gold = Math.RandomLong(10, 50) * 100;
        AddPlayerBonus(p, "$i_sfe_gold", gold);
        g_lastEffectDetail = "+$" + gold + " 金币";
        PlayNearbySFX(p, "caramel.wav");
        DrawRing(p.pev.origin, 255, 215, 50, 100.0f);
        Broadcast(name + " 摇出了【8. 天降横财】！瞬间进账 +$" + gold + " 金币！");
    }
    else if (ev == RTD_XP)
    {
        int xp = Math.RandomLong(15, 40) * 100;
        AddPlayerBonus(p, "$i_sfe_xp", xp);
        g_lastEffectDetail = "+" + xp + " 经验值";
        PlayNearbySFX(p, "yuanshen.wav");
        DrawRing(p.pev.origin, 110, 230, 255, 100.0f);
        Broadcast(name + " 摇出了【9. 顿悟时刻】！瞬间暴涨 +" + xp + " 经验值！");
    }
    else if (ev == RTD_FULLKIT)
    {
        float maxH = (p.pev.max_health > 0.0f) ? p.pev.max_health : 100.0f;
        float maxA = GetPlayerMaxAP(p);
        p.pev.health = maxH;
        p.pev.armorvalue = maxA;
        RefillAllAmmo(p);
        PlayNearbySFX(p, "woo.wav");
        DrawRing(p.pev.origin, 80, 255, 130, 100.0f);
        Broadcast(name + " 摇出了【10. 满状态补给】！瞬间满血(" + int(maxH) + ")、满甲(" + int(maxA) + ")、全弹药补满！");
    }
    else if (ev == RTD_REDPACKET)
    {
        int count = 0;
        for (int i = 1; i <= g_Engine.maxClients; ++i)
        {
            CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(i);
            if (q is null || !q.IsConnected()) continue;
            AddPlayerBonus(q, "$i_sfe_gold", 1000);
            if (q.IsAlive())
            {
                float qMaxH = (q.pev.max_health > 0.0f) ? q.pev.max_health : 100.0f;
                if (q.pev.health < qMaxH) q.pev.health = qMaxH;
            }
            ++count;
        }
        PlayNearbySFX(p, "van.wav", ATTN_BIG);
        g_lastEffectDetail = "全服 " + count + " 人各得 +$1000";
        Broadcast(name + " 摇出了【11. 欧皇发红包】！全服 " + count + " 位玩家每人喜提 +$1000 金币并回满血！");
    }
    else if (ev == RTD_HEADCRABS)
    {
        SpawnSafeHeadcrabs(p);
        PlayNearbySFX(p, "surprise.wav");
        Broadcast(name + " 摇出了【12. 猎头蟹大礼包】！脚下瞬间刷出 4 只猎头蟹围攻他！");
    }
    else if (ev == RTD_TIMEBOMB)
    {
        st.effect = RTD_TIMEBOMB; st.endAt = now + 10.0f; st.bombSecLeft = 11;
        SaveVisual(p, st);
        p.pev.renderfx = kRenderFxGlowShell; p.pev.renderamt = 14; p.pev.rendercolor = Vector(255, 35, 35);
        PlayDetachedSFX(p, p.pev.origin, "aa2.wav", ATTN_BIG, 3.5f);
        Broadcast(name + " 摇出了【13. 人体定时炸弹】！10 秒后原地自爆，队友快跑、敌怪受死！");
    }
    else if (ev == RTD_DRUNK)
    {
        st.effect = RTD_DRUNK; st.endAt = now + 15.0f; st.nextSubTick = now;
        PlayNearbySFX(p, "faggot.wav");
        g_PlayerFuncs.ScreenFade(p, Vector(210, 80, 255), 2.0f, 13.0f, 75, FFADE_IN);
        Broadcast(name + " 摇出了【14. 醉酒模式】！15 秒天旋地转喝高了！");
    }
    else if (ev == RTD_FIREBUTT)
    {
        st.effect = RTD_FIREBUTT; st.endAt = now + 10.0f; st.nextSubTick = now + 1.0f;
        SaveVisual(p, st);
        p.pev.renderfx = kRenderFxGlowShell; p.pev.renderamt = 12; p.pev.rendercolor = Vector(255, 110, 20);
        p.pev.maxspeed = 440.0f;
        PlayNearbySFX(p, "fuck.wav");
        Broadcast(name + " 摇出了【15. 火烧屁股】！屁股着火狂奔 10 秒停不下来！");
    }
    else if (ev == RTD_FLASHBANG)
    {
        PlayNearbySFX(p, "ea.wav");
        g_PlayerFuncs.ScreenFade(p, Vector(255, 255, 255), 1.0f, 2.5f, 255, FFADE_IN);
        Broadcast(name + " 摇出了【16. 吃自己闪光弹】！瞬间白屏 3 秒瞎了！");
    }
    else if (ev == RTD_HEAVY)
    {
        st.effect = RTD_HEAVY; st.endAt = now + 12.0f;
        p.pev.gravity = 2.20f;
        p.pev.maxspeed = 210.0f;
        PlayNearbySFX(p, "jiba2.wav");
        Broadcast(name + " 摇出了【17. 铅球绑腿】！12 秒超重跳不起来了！");
    }
    else if (ev == RTD_SWAP)
    {
        array<CBasePlayer@> mates;
        for (int i = 1; i <= g_Engine.maxClients; ++i)
        {
            CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(i);
            if (q !is null && q !is p && q.IsConnected() && q.IsAlive())
                mates.insertLast(q);
        }
        if (mates.length() > 0)
        {
            CBasePlayer@ t = mates[Math.RandomLong(0, int(mates.length()) - 1)];
            Vector posP = p.pev.origin;
            Vector posT = t.pev.origin;
            p.SetOrigin(posT);
            t.SetOrigin(posP);
            p.pev.velocity = Vector(0, 0, 0);
            t.pev.velocity = Vector(0, 0, 0);
            DrawRing(posP, 120, 255, 220, 90.0f);
            DrawRing(posT, 120, 255, 220, 90.0f);
            PlayNearbySFX(p, "spawn_tfc.wav");
            PlayNearbySFX(t, "spawn_tfc.wav");
            g_lastEffectDetail = "与 " + string(t.pev.netname) + " 互换位置";
            Broadcast(name + " 摇出了【18. 随机换位恶作剧】！瞬间和队友 " + string(t.pev.netname) + " 互换了位置！");
        }
        else
        {
            p.pev.velocity.z = 520.0f;
            PlayNearbySFX(p, "spawn_tfc.wav");
            DrawRing(p.pev.origin, 120, 255, 220, 90.0f);
            g_lastEffectDetail = "无其他队友，原地起飞";
            Broadcast(name + " 摇出了【18. 随机换位恶作剧】！场上没其他队友，直接原地起飞！");
        }
    }
    else if (ev == RTD_JACKPOT)
    {
        st.effect = RTD_JACKPOT; st.endAt = now + 15.0f;
        SaveVisual(p, st);
        p.pev.renderfx = kRenderFxGlowShell; p.pev.renderamt = 14; p.pev.rendercolor = Vector(255, 215, 40);
        AddPlayerBonus(p, "$i_sfe_gold", 8888);
        AddPlayerBonus(p, "$i_sfe_xp",   5000);
        PlayNearbySFX(p, "horny2.wav", ATTN_BIG);
        DrawRing(p.pev.origin, 255, 215, 40, 180.0f);
        g_PlayerFuncs.ScreenFade(p, Vector(255, 220, 60), 0.8f, 0.5f, 110, FFADE_IN);
        Broadcast("【2%超级大奖】" + name + " 摇出【19. 超级大满贯】！获得 15秒无敌 + 无限弹匣 + $8888 金币 + 5000 XP！");
    }
    else if (ev == RTD_THUNDER)
    {
        Vector pos = p.pev.origin;
        Vector sky = pos + Vector(0, 0, 520.0f);
        DrawBeam(sky, pos, 140, 220, 255, 40, 6, 45);
        DrawRing(pos, 140, 220, 255, 160.0f);
        g_PlayerFuncs.ScreenShake(pos, 20.0f, 120.0f, 1.8f, 450.0f);
        g_PlayerFuncs.ScreenFade(p, Vector(200, 235, 255), 0.6f, 0.3f, 180, FFADE_IN);
        PlayNearbySFX(p, "wasted.wav", ATTN_BIG);

        float keep = p.pev.health * 0.25f;
        if (keep < 10.0f) keep = (p.pev.health < 10.0f) ? p.pev.health : 10.0f;
        p.pev.health = keep;
        Broadcast("【3%天降厄运】" + name + " 摇出【20. 晴天霹雳】！遭一道巨型天雷劈掉 75% 血量，全服围观！");
    }
}

void TryRollDice(CBasePlayer@ p, RTDState@ st)
{
    if (p is null || st is null || !p.IsConnected()) return;
    if (!g_rtdEnabled)
    {
        Tell(p, "管理员当前已暂停幸运骰子功能。");
        return;
    }
    if (!p.IsAlive())
    {
        Tell(p, "死亡状态下不能摇骰子，请复活后再输入 !rtd！");
        return;
    }
    if (st.effect != RTD_NONE)
    {
        int left = int(st.endAt - g_Engine.time) + 1;
        if (left < 1) left = 1;
        Tell(p, "你当前已有骰子效果生效中（剩余 " + left + " 秒），结束后再摇！");
        return;
    }

    const float now = g_Engine.time;
    if (now < st.nextRollAt)
    {
        int wait = int(st.nextRollAt - now) + 1;
        Tell(p, "幸运骰子冷却中，还需等待 " + wait + " 秒。");
        return;
    }

    st.nextRollAt = now + g_cooldown;
    int rolled = PickWeightedEffect();
    if (rolled == RTD_NONE)
    {
        st.nextRollAt = 0.0f;
        Tell(p, "管理员当前禁用了全部骰子效果。");
        return;
    }
    ExecuteEffect(p, st, rolled);
    WriteWebRtdState();
}

// ==================== !rtd 聊天指令 ====================

HookReturnCode OnChat(SayParameters@ args)
{
    const CCommand@ cmd = args.GetArguments();
    if (cmd.ArgC() < 1) return HOOK_CONTINUE;

    string head = cmd[0];
    head.ToLowercase();
    if (head != "!rtd" && head != "/rtd") return HOOK_CONTINUE;

    args.ShouldHide = true;
    CBasePlayer@ p = args.GetPlayer();
    if (p is null || !p.IsConnected()) return HOOK_HANDLED;

    RTDState@ st = GetState(p);
    if (st is null) return HOOK_HANDLED;

    // 管理员子指令: !rtd force <1-20> | !rtd cd <秒> | !rtd reset | !rtd on | !rtd off
    if (cmd.ArgC() >= 2)
    {
        string sub = cmd[1];
        sub.ToLowercase();
        if (sub == "force" || sub == "cd" || sub == "reset" || sub == "on" || sub == "off")
        {
            if (g_PlayerFuncs.AdminLevel(p) < ADMIN_YES)
            {
                Tell(p, "仅管理员可使用 !rtd force / cd / reset / on / off。");
                return HOOK_HANDLED;
            }
            if (sub == "on")
            {
                g_rtdEnabled = true;
                WriteWebRtdState();
                Tell(p, "幸运骰子 (!rtd) 已全局开启。");
                return HOOK_HANDLED;
            }
            if (sub == "off")
            {
                g_rtdEnabled = false;
                WriteWebRtdState();
                Tell(p, "幸运骰子 (!rtd) 已全局关闭。");
                return HOOK_HANDLED;
            }
            if (sub == "reset")
            {
                st.nextRollAt = 0.0f;
                ClearEffect(p, true);
                WriteWebRtdState();
                Tell(p, "已重置你的 !rtd 冷却并清除当前状态。");
                return HOOK_HANDLED;
            }
            if (sub == "cd" && cmd.ArgC() >= 3)
            {
                int sec = atoi(cmd[2]);
                if (sec < 0 || sec > 300) { Tell(p, "冷却时间范围 0~300 秒。"); return HOOK_HANDLED; }
                g_cooldown = float(sec);
                WriteWebRtdState();
                Tell(p, "!rtd 冷却时间已调整为 " + sec + " 秒。");
                return HOOK_HANDLED;
            }
            if (sub == "force" && cmd.ArgC() >= 3)
            {
                if (!p.IsAlive()) { Tell(p, "请先复活再测试效果！"); return HOOK_HANDLED; }
                int ev = atoi(cmd[2]);
                if (ev < 1 || ev > 20) { Tell(p, "用法: !rtd force <1~20>"); return HOOK_HANDLED; }
                ClearEffect(p, true);
                ExecuteEffect(p, st, ev);
                return HOOK_HANDLED;
            }
        }
    }

    TryRollDice(p, st);
    return HOOK_HANDLED;
}
