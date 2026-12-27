#include "SdivEmit"

// ServerFunEvents 1.0 | Sven Co-op 5.x | 精英/Boss 输出排行榜 & MVP 赏金 + 全图随机导演事件
// 文件路径: /path/to/svends/svencoop/scripts/plugins/ServerFunEvents.as
// default_plugins.txt: "plugin" { "name" "ServerFunEvents" "script" "ServerFunEvents" "adminlevel" "ADMIN_NO" }
// 玩家指令: !event 查看当前导演事件与下次倒计时
// 管理员指令: !event trigger [1-4] 立即触发事件 | !event on / off 开关自动事件
// 跨插件联动 (CustomKeyvalues):
//   worldspawn: $f_sfe_gold_mult (黄金狂潮倍率), $f_sfe_xp_mult (双倍经验倍率)
//   player:     $i_sfe_gold (MVP 待入账金币), $i_sfe_xp (MVP 待入账经验), $i_pxp_lowgrav (读取玩家低重力状态)

const float EVENT_MIN_INTERVAL = 300.0f; // 随机事件最小间隔 5 分钟
const float EVENT_MAX_INTERVAL = 420.0f; // 随机事件最大间隔 7 分钟
const float EVENT_DURATION     = 45.0f;  // 持续型事件时长 45 秒
const float BOSS_MIN_HP        = 500.0f; // 血量 >= 500 的非精英敌怪也纳入输出榜
const int   HUD_CH_BOARD       = 2;      // 独占文字 HUD 通道 2（PlayerXP 已将经验条与击杀明细合并至通道 1）
const float HUD_X_BOARD        = 0.68f;  // 屏幕右侧
const float HUD_Y_BOARD        = 0.14f;  // 与左侧 PlayerXP 经验条平齐

const int EV_NONE       = 0;
const int EV_GOLD_RUSH  = 1; // 黄金狂潮: 全场杀怪金币 ×3
const int EV_OVERCHARGE = 2; // 闪电充能: 全员低重力 + 每秒回血回甲 (+8/s)
const int EV_AIRDROP    = 3; // 黑山空投: 每位存活玩家前方安全落点空投补给
const int EV_DOUBLE_XP  = 4; // 双倍经验狂欢: 全场杀怪经验 ×2

class BossDamageEntry
{
    string  key;
    string  name;
    float   dmg = 0.0f;
    EHandle player;
}

class BossDamageTrack
{
    EHandle victim;
    string  displayName;
    string  displayNameAscii;
    int     tier = 0; // 1=普通Boss/高血怪, 2=紫史诗精英, 3=橙传说精英, 4=神话, 5=世界BOSS
    float   maxHp = 0.0f;
    float   totalDmg = 0.0f;
    float   sdivNextPushAt = 0.0f;
    array<BossDamageEntry@> entries;
}

array<BossDamageTrack@> g_tracks;
array<EHandle>          g_countedKills(32);
uint                    g_killCursor = 0;

CScheduledFunction@ g_tickTimer = null;
int   g_beamSpr      = 0;
bool  g_autoEnabled  = true;
int   g_activeEvent  = EV_NONE;
float g_eventEndAt   = 0.0f;
float g_nextEventAt  = 0.0f;

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("ServerFunEvents 1.0 - Boss DPS Leaderboard & Director Events");

    g_Hooks.RegisterHook(Hooks::Monster::MonsterTakeDamage, @OnMonsterDamage);
    g_Hooks.RegisterHook(Hooks::Monster::MonsterKilled,     @OnMonsterKilled);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay,          @OnChat);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect,   @OnLeave);
    g_Hooks.RegisterHook(Hooks::Game::MapChange,            @OnMapChange);
}

void PluginExit()
{
    Cleanup();
}

void Cleanup()
{
    if (g_tickTimer !is null && !g_tickTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_tickTimer);
    @g_tickTimer = null;

    EndActiveEvent(true);
    g_tracks.resize(0);
    for (uint i = 0; i < g_countedKills.length(); ++i)
        g_countedKills[i] = EHandle();
}

HookReturnCode OnMapChange(const string& in nextMap)
{
    Cleanup();
    return HOOK_CONTINUE;
}

void MapInit()
{
    Cleanup();
    g_tracks.resize(g_Engine.maxEntities);
    g_killCursor = 0;

    g_beamSpr = g_Game.PrecacheModel("sprites/laserbeam.spr");
    g_SoundSystem.PrecacheSound("buttons/bell1.wav");
    g_SoundSystem.PrecacheSound("buttons/blip2.wav");
    g_SoundSystem.PrecacheSound("items/suitchargeok1.wav");

    SetWorldFloat("$f_sfe_gold_mult", 1.0f);
    SetWorldFloat("$f_sfe_xp_mult",   1.0f);

    g_activeEvent = EV_NONE;
    g_eventEndAt  = 0.0f;
    g_nextEventAt = g_Engine.time + Math.RandomFloat(180.0f, 260.0f);

    @g_tickTimer = g_Scheduler.SetInterval("DirectorTick", 1.0f, g_Scheduler.REPEAT_INFINITE_TIMES);
}

// ==================== 工具与跨插件 IPC ====================

void SetWorldFloat(const string& in key, float val)
{
    CBaseEntity@ w = g_EntityFuncs.FindEntityByClassname(null, "worldspawn");
    if (w is null) return;
    CustomKeyvalues@ kv = w.GetCustomKeyvalues();
    if (kv !is null) kv.SetKeyvalue(key, val);
}

void AddPlayerBonus(CBasePlayer@ p, const string& in key, int add)
{
    if (p is null || add <= 0) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int prev = kv.HasKeyvalue(key) ? kv.GetKeyvalue(key).GetInteger() : 0;
    kv.SetKeyvalue(key, prev + add);
}

bool HasPlayerLowGrav(CBasePlayer@ p)
{
    if (p is null) return false;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null || !kv.HasKeyvalue("$i_pxp_lowgrav")) return false;
    return kv.GetKeyvalue("$i_pxp_lowgrav").GetInteger() != 0;
}

void Tell(CBasePlayer@ p, const string& in s)
{
    g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[事件] " + s + "\n");
}

void Broadcast(const string& in s)
{
    g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, s + "\n");
}

void DrawBeamRing(const Vector& in center, int r, int g, int b, float radius)
{
    if (g_beamSpr <= 0) return;
    NetworkMessage m(MSG_PVS, NetworkMessages::SVC_TEMPENTITY, center);
    m.WriteByte(TE_BEAMCYLINDER);
    m.WriteCoord(center.x); m.WriteCoord(center.y); m.WriteCoord(center.z);
    m.WriteCoord(center.x); m.WriteCoord(center.y); m.WriteCoord(center.z + radius);
    m.WriteShort(g_beamSpr);
    m.WriteByte(0);
    m.WriteByte(0);
    m.WriteByte(6);
    m.WriteByte(12);
    m.WriteByte(0);
    m.WriteByte(r); m.WriteByte(g); m.WriteByte(b);
    m.WriteByte(210);
    m.WriteByte(0);
    m.End();
}

void DrawSkyBeacon(const Vector& in pos, int r, int g, int b)
{
    if (g_beamSpr <= 0) return;
    NetworkMessage m(MSG_PVS, NetworkMessages::SVC_TEMPENTITY, pos);
    m.WriteByte(TE_BEAMPOINTS);
    m.WriteCoord(pos.x); m.WriteCoord(pos.y); m.WriteCoord(pos.z);
    m.WriteCoord(pos.x); m.WriteCoord(pos.y); m.WriteCoord(pos.z + 220.0f);
    m.WriteShort(g_beamSpr);
    m.WriteByte(0);
    m.WriteByte(0);
    m.WriteByte(30); // 3 秒光柱
    m.WriteByte(24);
    m.WriteByte(0);
    m.WriteByte(r); m.WriteByte(g); m.WriteByte(b);
    m.WriteByte(200);
    m.WriteByte(0);
    m.End();
}

// ==================== #5 精英 / Boss 输出排行榜 & MVP 赏金 ====================

string GetStableAuthId(CBasePlayer@ p)
{
    if (p is null) return "";
    string id = g_EngineFuncs.GetPlayerAuthId(p.edict());
    if (id.IsEmpty() || id == "STEAM_ID_PENDING" || id == "UNKNOWN"
        || id == "BOT" || id == "STEAM_ID_LAN" || id == "VALVE_ID_LAN")
        return "";
    return id;
}

CBasePlayer@ FindOnlineOwner(BossDamageEntry@ e)
{
    if (e is null) return null;
    CBasePlayer@ cached = cast<CBasePlayer@>(e.player.GetEntity());
    if (!e.key.IsEmpty())
    {
        if (cached !is null && cached.IsConnected() && GetStableAuthId(cached) == e.key)
            return cached;
        for (int i = 1; i <= g_Engine.maxClients; ++i)
        {
            CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(i);
            if (q !is null && q.IsConnected() && GetStableAuthId(q) == e.key)
                return q;
        }
        return null;
    }
    if (cached !is null && cached.IsConnected())
        return cached;
    return null;
}

HookReturnCode OnLeave(CBasePlayer@ p)
{
    if (p is null) return HOOK_CONTINUE;
    // 清空离场玩家的实体句柄，防止新玩家复用同一槽位继承旧伤害或 MVP 奖励
    for (uint i = 0; i < g_tracks.length(); ++i)
    {
        BossDamageTrack@ tr = g_tracks[i];
        if (tr is null) continue;
        for (uint j = 0; j < tr.entries.length(); ++j)
        {
            BossDamageEntry@ e = tr.entries[j];
            if (e !is null && e.player.GetEntity() is p)
                e.player = EHandle();
        }
    }
    return HOOK_CONTINUE;
}

// 优先读取 LightFarm 写入的真实品质 $i_lf_rank (1~6)，缺失时回退识别发光色
int DetectLightFarmRank(CBaseEntity@ m)
{
    if (m is null) return 0;
    CustomKeyvalues@ kv = m.GetCustomKeyvalues();
    if (kv !is null && kv.HasKeyvalue("$i_lf_rank"))
    {
        const int rank = kv.GetKeyvalue("$i_lf_rank").GetInteger();
        if (rank >= 1 && rank <= 6) return rank;
    }
    if (m.pev.renderfx != kRenderFxGlowShell) return 0;
    const float r = m.pev.rendercolor.x;
    const float g = m.pev.rendercolor.y;
    const float b = m.pev.rendercolor.z;
    if (r >= 240.0f && g <= 10.0f && b <= 10.0f) return 6;               // 世界BOSS
    if (r >= 240.0f && g <= 70.0f && b >= 90.0f && b <= 140.0f) return 5; // 神话
    if (r >= 240.0f && g >= 120.0f && g <= 170.0f && b <= 60.0f) return 4; // 传说
    if (r >= 170.0f && b >= 220.0f && g <= 100.0f) return 3;               // 史诗
    if (b >= 220.0f && r <= 100.0f && g >= 110.0f && g <= 180.0f) return 2;// 稀有
    if (g >= 200.0f && r <= 100.0f) return 1;                              // 精英
    return 1;
}

bool IsOfficialBossClass(const string& in cls)
{
    return cls == "monster_gargantua" || cls == "monster_babygarg"
        || cls == "monster_apache" || cls == "monster_osprey"
        || cls == "monster_bigmomma" || cls == "monster_nihilanth"
        || cls == "monster_tentacle" || cls == "monster_kingpin"
        || cls == "monster_pitworm" || cls == "monster_pitworm_up"
        || cls == "monster_geneworm" || cls == "monster_voltigore";
}

string MobShortName(const string& in cls)
{
    if (cls == "monster_gargantua") return "巨兽";
    if (cls == "monster_babygarg") return "幼年巨兽";
    if (cls == "monster_apache") return "武装直升机";
    if (cls == "monster_osprey") return "鱼鹰运输机";
    if (cls == "monster_bigmomma") return "蟹母";
    if (cls == "monster_nihilanth") return "尼赫伦斯";
    if (cls == "monster_tentacle") return "触手怪";
    if (cls == "monster_kingpin") return "异形领主";
    if (cls == "monster_pitworm" || cls == "monster_pitworm_up") return "深渊蠕虫";
    if (cls == "monster_geneworm") return "基因蠕虫";
    if (cls == "monster_voltigore") return "电弧兽";
    if (cls == "monster_hwgrunt") return "重装机枪兵";
    if (cls == "monster_human_grunt") return "陆战队员";
    if (cls == "monster_alien_grunt") return "异形步兵";
    if (cls == "monster_gonome") return "变异僵尸";
    if (cls == "monster_shocktrooper") return "电击兵";
    if (cls == "monster_zombie") return "僵尸";
    if (cls == "monster_zombie_soldier") return "士兵僵尸";
    if (cls == "monster_zombie_barney") return "保安僵尸";
    if (cls == "monster_bullchicken") return "牛鱿";
    if (cls == "monster_alien_slave") return "弗地冈人";
    if (cls == "monster_alien_controller") return "异形控制者";
    if (cls == "monster_human_assassin") return "女刺客";
    if (cls == "monster_male_assassin") return "男刺客";
    if (cls == "monster_pitdrone") return "坑道兽";
    if (cls == "monster_robogrunt") return "机械陆战队";
    if (cls.Length() > 8 && cls.SubString(0, 8) == "monster_") return cls.SubString(8);
    return cls;
}

string MobShortNameEn(const string& in cls)
{
    if (cls == "monster_gargantua") return "Gargantua";
    if (cls == "monster_babygarg") return "BabyGarg";
    if (cls == "monster_apache") return "Apache";
    if (cls == "monster_osprey") return "Osprey";
    if (cls == "monster_bigmomma") return "Gonarch";
    if (cls == "monster_nihilanth") return "Nihilanth";
    if (cls == "monster_tentacle") return "Tentacle";
    if (cls == "monster_kingpin") return "Kingpin";
    if (cls == "monster_pitworm" || cls == "monster_pitworm_up") return "PitWorm";
    if (cls == "monster_geneworm") return "GeneWorm";
    if (cls == "monster_voltigore") return "Voltigore";
    if (cls == "monster_hwgrunt") return "HWGrunt";
    if (cls == "monster_human_grunt") return "Grunt";
    if (cls == "monster_alien_grunt") return "AlienGrunt";
    if (cls == "monster_gonome") return "Gonome";
    if (cls == "monster_shocktrooper") return "ShockTrooper";
    if (cls == "monster_zombie") return "Zombie";
    if (cls == "monster_zombie_soldier") return "SoldierZombie";
    if (cls == "monster_zombie_barney") return "BarneyZombie";
    if (cls == "monster_bullchicken") return "Bullsquid";
    if (cls == "monster_alien_slave") return "Vortigaunt";
    if (cls == "monster_alien_controller") return "Controller";
    if (cls == "monster_human_assassin") return "Assassin";
    if (cls == "monster_male_assassin") return "MaleAssassin";
    if (cls == "monster_pitdrone") return "PitDrone";
    if (cls == "monster_robogrunt") return "RoboGrunt";
    if (cls.Length() > 8 && cls.SubString(0, 8) == "monster_") return cls.SubString(8);
    return cls;
}

string AsciiOnlySFE(const string& in s, const string& in fallback = "")
{
    string o = "";
    for (uint i = 0; i < s.Length(); ++i)
    {
        uint8 c = s[i];
        if (c >= 32 && c <= 126) o += s.SubString(i, 1);
    }
    while (o.Length() > 0 && o[0] == 32) o = o.SubString(1);
    while (o.Length() > 0 && o[o.Length() - 1] == 32) o = o.SubString(0, o.Length() - 1);
    return o.IsEmpty() ? fallback : o;
}

int EvaluateTrackTier(CBaseEntity@ m, string& out label, string& out labelAscii)
{
    const int rank = DetectLightFarmRank(m);
    const string cls = m.GetClassname();
    const float mh = (m.pev.max_health > m.pev.health) ? m.pev.max_health : m.pev.health;
    const string baseName = MobShortName(cls);
    const string baseEn = AsciiOnlySFE(MobShortNameEn(cls), "Boss");

    if (rank == 6) { label = "世界BOSS·" + baseName; labelAscii = "[WORLD] " + baseEn; return 5; }
    if (rank == 5) { label = "神话·" + baseName; labelAscii = "[MYTHIC] " + baseEn; return 4; }
    if (rank == 4) { label = "传说·" + baseName; labelAscii = "[LEGEND] " + baseEn; return 3; }
    if (rank == 3) { label = "史诗·" + baseName; labelAscii = "[EPIC] " + baseEn; return 2; }
    if (IsOfficialBossClass(cls) || mh >= BOSS_MIN_HP)
    {
        if (rank == 2) { label = "稀有Boss·" + baseName; labelAscii = "[RARE] " + baseEn; }
        else if (rank == 1) { label = "精英Boss·" + baseName; labelAscii = "[ELITE] " + baseEn; }
        else { label = "Boss·" + baseName; labelAscii = "[BOSS] " + baseEn; }
        return 1;
    }
    return 0;
}

HookReturnCode OnMonsterDamage(DamageInfo@ hit)
{
    CBaseEntity@ m = hit.pVictim;
    if (m is null || m.IsPlayer() || !m.IsAlive() || hit.flDamage <= 0.0f) return HOOK_CONTINUE;

    CBasePlayer@ p = cast<CBasePlayer@>(hit.pAttacker);
    if (p is null || !p.IsConnected() || m.IsPlayerAlly() || m.IRelationship(p, true) <= 0)
        return HOOK_CONTINUE;

    const int idx = m.entindex();
    if (idx < 1 || idx >= int(g_tracks.length()))
        return HOOK_CONTINUE;

    BossDamageTrack@ tr = g_tracks[idx];
    if (tr is null || tr.victim.GetEntity() !is m)
    {
        string label, labelAscii;
        int tier = EvaluateTrackTier(m, label, labelAscii);
        if (tier == 0) return HOOK_CONTINUE;

        @tr = BossDamageTrack();
        tr.victim = EHandle(m);
        tr.displayName = label;
        tr.displayNameAscii = labelAscii;
        tr.tier = tier;
        tr.maxHp = (m.pev.max_health > m.pev.health) ? m.pev.max_health : m.pev.health;
        @g_tracks[idx] = tr;
    }

    // 钳制单次溢出伤害（避免一枪秒杀打出 999999 破坏百分比统计）
    float effective = hit.flDamage;
    float cap = (m.pev.health > 0.0f) ? (m.pev.health + 150.0f) : 300.0f;
    if (effective > cap) effective = cap;

    string auth = GetStableAuthId(p);
    BossDamageEntry@ entry = null;
    for (uint i = 0; i < tr.entries.length(); ++i)
    {
        BossDamageEntry@ cur = tr.entries[i];
        if (cur is null) continue;
        if (!auth.IsEmpty())
        {
            if (cur.key == auth) { @entry = cur; break; }
        }
        else if (cur.key.IsEmpty() && cur.player.GetEntity() is p)
        {
            @entry = cur;
            break;
        }
    }
    if (entry is null)
    {
        @entry = BossDamageEntry();
        entry.key = auth;
        tr.entries.insertLast(entry);
    }
    entry.player = EHandle(p);
    entry.name = string(p.pev.netname);
    entry.dmg += effective;
    tr.totalDmg += effective;

    // 桥接：限频 0.35s 向所有已激活 SvenDivision.dll 的在线玩家推送顶部 Boss 血条与 Top 3 伤害榜
    const float now = g_Engine.time;
    if (now >= tr.sdivNextPushAt)
    {
        tr.sdivNextPushAt = now + 0.35f;
        int curHp = int((m.pev.health > 0.0f) ? m.pev.health : 0.0f);
        int mxHp = int((tr.maxHp > 0.0f) ? tr.maxHp : 1.0f);
        array<BossDamageEntry@> top;
        string packed = "";
        for (int i = 1; i <= g_Engine.maxClients; ++i)
        {
            CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(i);
            if (!SdivEmit::IsActive(q)) continue;
            if (packed.IsEmpty())
            {
                for (uint k = 0; k < tr.entries.length(); ++k)
                    if (tr.entries[k] !is null && tr.entries[k].dmg > 0.5f) top.insertLast(tr.entries[k]);
                for (uint k = 0; k < top.length(); ++k)
                    for (uint j = k + 1; j < top.length(); ++j)
                        if (top[j].dmg > top[k].dmg) { BossDamageEntry@ t = top[k]; @top[k] = top[j]; @top[j] = t; }
                uint lim = (top.length() < 3) ? top.length() : 3;
                for (uint k = 0; k < lim; ++k)
                {
                    if (k > 0) packed += ";";
                    string nm = top[k].name;
                    nm.Replace(":", " ");
                    nm.Replace(";", " ");
                    packed += nm + ":" + int(top[k].dmg + 0.5f);
                }
            }
            SdivEmit::SendBoss(q, 0, 1, "", tr.displayName, curHp, mxHp);
            if (!packed.IsEmpty()) SdivEmit::SendBossRank(q, packed);
        }
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnMonsterKilled(CBaseMonster@ m, CBaseEntity@ attacker, int gib)
{
    if (m is null || m.IsPlayer()) return HOOK_CONTINUE;
    const int idx = m.entindex();
    if (idx < 1 || idx >= int(g_tracks.length())) return HOOK_CONTINUE;

    CBaseEntity@ victim = m;
    for (uint i = 0; i < g_countedKills.length(); ++i)
        if (g_countedKills[i].GetEntity() is victim) return HOOK_CONTINUE;
    g_countedKills[g_killCursor % g_countedKills.length()] = EHandle(m);
    ++g_killCursor;

    BossDamageTrack@ tr = g_tracks[idx];
    @g_tracks[idx] = null;
    if (tr is null || tr.victim.GetEntity() !is victim || tr.totalDmg <= 1.0f)
        return HOOK_CONTINUE;

    array<BossDamageEntry@> ranked;
    for (uint i = 0; i < tr.entries.length(); ++i)
    {
        if (tr.entries[i] !is null && tr.entries[i].dmg > 0.5f)
            ranked.insertLast(tr.entries[i]);
    }
    if (ranked.length() == 0) return HOOK_CONTINUE;

    // 降序排序
    for (uint i = 0; i < ranked.length(); ++i)
    {
        for (uint j = i + 1; j < ranked.length(); ++j)
        {
            if (ranked[j].dmg > ranked[i].dmg)
            {
                BossDamageEntry@ tmp = ranked[i];
                @ranked[i] = ranked[j];
                @ranked[j] = tmp;
            }
        }
    }

    // 按目标档位发放 MVP 赏金 & 经验（校验 SteamID；若高伤玩家已离场则顺延给在线最高者）
    int mvpGold = (tr.tier == 5) ? 10000 : ((tr.tier == 4) ? 5000 : ((tr.tier == 3) ? 2500 : ((tr.tier == 2) ? 1200 : 800)));
    int mvpXP   = (tr.tier == 5) ? 20000 : ((tr.tier == 4) ? 10000 : ((tr.tier == 3) ? 5000 : ((tr.tier == 2) ? 2500 : 1500)));

    int mvpRank = -1;
    CBasePlayer@ mvp = null;
    for (uint k = 0; k < ranked.length(); ++k)
    {
        @mvp = FindOnlineOwner(ranked[k]);
        if (mvp !is null)
        {
            mvpRank = int(k);
            AddPlayerBonus(mvp, "$i_sfe_gold", mvpGold);
            AddPlayerBonus(mvp, "$i_sfe_xp",   mvpXP);
            g_SoundSystem.EmitSoundDyn(mvp.edict(), CHAN_STATIC, "buttons/bell1.wav", 0.75f, ATTN_NORM, 0, 120);
            break;
        }
    }

    // 输出榜走右侧 HUD 通道 2（纯 ASCII 避免原版客户端问号；SdivEmit 分支仍用中文 tr.displayName）
    string boardMsg = "[DPS] " + tr.displayNameAscii + "\nTotal " + int(tr.totalDmg + 0.5f);
    uint showCount = (ranked.length() < 3) ? ranked.length() : 3;
    for (uint k = 0; k < showCount; ++k)
    {
        BossDamageEntry@ e = ranked[k];
        float dmg = e.dmg;
        int pct10 = int((dmg * 1000.0f / tr.totalDmg) + 0.5f);
        string pctStr = "" + (pct10 / 10) + "." + (pct10 % 10) + "%";
        string pName = AsciiOnlySFE(e.name, "Player");
        string line;
        if (int(k) == mvpRank)
            line = "\n#" + (k + 1) + " [MVP] " + pName + "\n  " + int(dmg + 0.5f) + " (" + pctStr + ") +$" + mvpGold + "/+" + mvpXP + "XP";
        else if (mvpRank < 0 || int(k) < mvpRank)
            line = "\n#" + (k + 1) + " " + pName + "(Off) " + int(dmg + 0.5f) + " (" + pctStr + ")";
        else
            line = "\n#" + (k + 1) + " " + pName + " " + int(dmg + 0.5f) + " (" + pctStr + ")";
        if (boardMsg.Length() + line.Length() > 450) break;
        boardMsg += line;
    }
    if (mvpRank >= 3 && mvp !is null)
    {
        string passName = AsciiOnlySFE(string(mvp.pev.netname), "Player");
        string extra = "\n[MVP->] " + passName + " +$" + mvpGold + "/+" + mvpXP + "XP";
        if (boardMsg.Length() + extra.Length() <= 450) boardMsg += extra;
    }

    HUDTextParams bh;
    bh.channel = HUD_CH_BOARD;
    bh.x = HUD_X_BOARD;
    bh.y = HUD_Y_BOARD;
    bh.effect = 0;
    if (tr.tier == 5)      { bh.r1 = 255; bh.g1 = 60;  bh.b1 = 60;  } // 世界BOSS 红
    else if (tr.tier == 4) { bh.r1 = 255; bh.g1 = 60;  bh.b1 = 145; } // 神话 粉
    else if (tr.tier == 3) { bh.r1 = 255; bh.g1 = 145; bh.b1 = 20;  } // 传说 橙
    else if (tr.tier == 2) { bh.r1 = 205; bh.g1 = 100; bh.b1 = 255; } // 史诗 紫
    else                   { bh.r1 = 255; bh.g1 = 215; bh.b1 = 70;  } // 普通Boss 金
    bh.fadeinTime  = 0.08f;
    bh.holdTime    = 8.0f;
    bh.fadeoutTime = 0.80f;
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(i);
        if (q is null || !q.IsConnected()) continue;
        if (SdivEmit::IsActive(q))
        {
            string mvpNote = (mvp !is null) ? ("MVP " + string(mvp.pev.netname) + " +$" + mvpGold + "/+" + mvpXP + "XP") : "击杀";
            SdivEmit::SendAction(q, "bonus", tr.displayName + " " + mvpNote);
            SdivEmit::ClearBoss(q);
        }
        else
        {
            g_PlayerFuncs.HudMessage(q, bh, boardMsg);
        }
    }
    return HOOK_CONTINUE;
}

// ==================== #7 全图随机「导演事件」 ====================

string EventName(int ev)
{
    if (ev == EV_GOLD_RUSH)  return "[黄金狂潮] 全场杀怪金币 x3！";
    if (ev == EV_OVERCHARGE) return "[闪电充能] 全员低重力机动 + 每秒自动回血回甲！";
    if (ev == EV_AIRDROP)    return "[黑山空投] 补给箱已精准空投至每位存活玩家前方！";
    if (ev == EV_DOUBLE_XP)  return "[双倍经验] 全场杀怪经验获取 x2！";
    return "无";
}

void SpawnSafeAirdropForPlayer(CBasePlayer@ p)
{
    if (p is null || !p.IsConnected() || !p.IsAlive()) return;
    Math.MakeVectors(p.pev.v_angle);
    Vector fwd = g_Engine.v_forward;
    fwd.z = 0.0f;
    float len = fwd.Length();
    if (len > 0.01f) fwd = fwd * (1.0f / len);
    else fwd = Vector(1, 0, 0);

    // 探测玩家前方 90 单位内视线无阻挡的安全落点，绝不卡墙
    Vector eye = p.EyePosition();
    Vector probe = eye + fwd * 90.0f;
    TraceResult tr;
    g_Utility.TraceLine(eye, probe, ignore_monsters, p.edict(), tr);
    Vector dropPos = (tr.flFraction < 1.0f)
        ? (eye + (probe - eye) * (tr.flFraction * 0.65f))
        : probe;
    dropPos.z = p.pev.origin.z + 18.0f;

    array<string> drops = { "item_healthkit", "item_battery", "ammo_buckshot", "ammo_556" };
    array<Vector> offsets = { Vector(0,0,0), Vector(18,0,0), Vector(-18,0,0), Vector(0,18,0) };
    for (uint i = 0; i < drops.length(); ++i)
    {
        Vector sp = dropPos + offsets[i];
        TraceResult tr2;
        g_Utility.TraceLine(dropPos, sp, ignore_monsters, p.edict(), tr2);
        if (tr2.flFraction < 0.95f) sp = dropPos;

        CBaseEntity@ item = g_EntityFuncs.Create(drops[i], sp, Vector(0, 0, 0), false);
        if (item !is null)
        {
            // 标记为一次性掉落补给（不刷新）
            item.pev.spawnflags |= 1024;
        }
    }
    DrawSkyBeacon(dropPos, 255, 215, 65);
    g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_STATIC, "items/suitchargeok1.wav", 0.80f, ATTN_NORM, 0, 110);
}

void StartDirectorEvent(int forcedEv)
{
    int ev = (forcedEv >= 1 && forcedEv <= 4) ? forcedEv : Math.RandomLong(1, 4);
    EndActiveEvent(true);

    if (ev == EV_AIRDROP)
    {
        int dropped = 0;
        for (int i = 1; i <= g_Engine.maxClients; ++i)
        {
            CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
            if (p !is null && p.IsConnected() && p.IsAlive())
            {
                SpawnSafeAirdropForPlayer(p);
                ++dropped;
            }
        }
        Broadcast("[导演事件] " + EventName(EV_AIRDROP) + "（共空投 " + dropped + " 份）");
        g_nextEventAt = g_Engine.time + Math.RandomFloat(EVENT_MIN_INTERVAL, EVENT_MAX_INTERVAL);
        return;
    }

    g_activeEvent = ev;
    g_eventEndAt  = g_Engine.time + EVENT_DURATION;

    if (ev == EV_GOLD_RUSH)
        SetWorldFloat("$f_sfe_gold_mult", 3.0f);
    else if (ev == EV_DOUBLE_XP)
        SetWorldFloat("$f_sfe_xp_mult", 2.0f);

    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p is null || !p.IsConnected()) continue;
        g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_STATIC, "buttons/bell1.wav", 0.80f, ATTN_NORM, 0, 105);
        if (ev == EV_OVERCHARGE && p.IsAlive())
        {
            if (p.pev.gravity <= 0.0f || p.pev.gravity > 0.78f)
                p.pev.gravity = 0.78f;
            DrawBeamRing(p.pev.origin, 70, 210, 255, 90.0f);
        }
    }

    Broadcast("[导演事件] " + EventName(ev) + "（持续 " + int(EVENT_DURATION) + " 秒）");
}

void EndActiveEvent(bool silent)
{
    if (g_activeEvent == EV_NONE) return;
    int ended = g_activeEvent;
    g_activeEvent = EV_NONE;
    g_eventEndAt  = 0.0f;

    SetWorldFloat("$f_sfe_gold_mult", 1.0f);
    SetWorldFloat("$f_sfe_xp_mult",   1.0f);

    if (ended == EV_OVERCHARGE)
    {
        for (int i = 1; i <= g_Engine.maxClients; ++i)
        {
            CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
            if (p is null || !p.IsConnected()) continue;
            p.pev.gravity = HasPlayerLowGrav(p) ? 0.72f : 1.0f;
        }
    }

    if (!silent)
        Broadcast("[导演事件] 本轮随机事件已结束，一切恢复常规状态。");
}

int CountAlivePlayers()
{
    int n = 0;
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p !is null && p.IsConnected() && p.IsAlive()) ++n;
    }
    return n;
}

void WriteWebWorldState()
{
    File@ wf = g_FileSystem.OpenFile("scripts/plugins/store/bot_events.txt", OpenFile::WRITE);
    if (wf is null || !wf.IsOpen()) return;

    if (g_activeEvent != EV_NONE)
    {
        int left = int(g_eventEndAt - g_Engine.time);
        if (left < 0) left = 0;
        string evNm = EventName(g_activeEvent);
        evNm.Replace("|", "/"); evNm.Replace("\r", ""); evNm.Replace("\n", "");
        wf.Write("EVENT|" + g_activeEvent + "|" + left + "|" + evNm + "\n");
    }

    int written = 0;
    for (uint i = 0; i < g_tracks.length() && written < 4; ++i)
    {
        BossDamageTrack@ tr = g_tracks[i];
        if (tr is null) continue;
        CBaseEntity@ v = tr.victim.GetEntity();
        if (v is null || !v.IsAlive() || v.pev.health <= 0.0f) continue;

        string mvpName = "";
        int mvpDmg = 0;
        for (uint j = 0; j < tr.entries.length(); ++j)
        {
            BossDamageEntry@ e = tr.entries[j];
            if (e !is null && int(e.dmg) > mvpDmg)
            {
                mvpDmg = int(e.dmg);
                mvpName = e.name;
            }
        }
        mvpName.Replace("|", "/"); mvpName.Replace("\r", ""); mvpName.Replace("\n", "");
        string bName = tr.displayName;
        bName.Replace("|", "/"); bName.Replace("\r", ""); bName.Replace("\n", "");
        int curHp = int(v.pev.health);
        int maxHp = (int(tr.maxHp) > curHp) ? int(tr.maxHp) : curHp;
        wf.Write("BOSS|" + tr.tier + "|" + curHp + "|" + maxHp + "|" + mvpName + "|" + mvpDmg + "|" + bName + "\n");
        ++written;
    }
    wf.Close();
}

void DirectorTick()
{
    const float now = g_Engine.time;
    WriteWebWorldState();

    if (g_activeEvent != EV_NONE)
    {
        if (now >= g_eventEndAt)
        {
            EndActiveEvent(false);
            g_nextEventAt = now + Math.RandomFloat(EVENT_MIN_INTERVAL, EVENT_MAX_INTERVAL);
            return;
        }
        if (g_activeEvent == EV_OVERCHARGE)
        {
            for (int i = 1; i <= g_Engine.maxClients; ++i)
            {
                CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
                if (p is null || !p.IsConnected() || !p.IsAlive()) continue;
                if (p.pev.gravity <= 0.0f || p.pev.gravity > 0.78f)
                    p.pev.gravity = 0.78f;
                float maxH = (p.pev.max_health > 0.0f) ? p.pev.max_health : 100.0f;
                if (p.pev.health < maxH)
                    p.pev.health = (p.pev.health + 8.0f > maxH) ? maxH : (p.pev.health + 8.0f);
                float maxAp = 100.0f;
                CustomKeyvalues@ pkv = p.GetCustomKeyvalues();
                if (pkv !is null && pkv.HasKeyvalue("$f_pxp_max_ap"))
                {
                    float mAp = pkv.GetKeyvalue("$f_pxp_max_ap").GetFloat();
                    if (mAp > 100.0f) maxAp = mAp;
                }
                if (p.pev.armorvalue < maxAp)
                    p.pev.armorvalue = (p.pev.armorvalue + 8.0f > maxAp) ? maxAp : (p.pev.armorvalue + 8.0f);
            }
        }
        return;
    }

    if (g_autoEnabled && now >= g_nextEventAt)
    {
        if (CountAlivePlayers() > 0)
            StartDirectorEvent(0);
        else
            g_nextEventAt = now + 60.0f;
    }
}

// ==================== !event 聊天指令 ====================

HookReturnCode OnChat(SayParameters@ args)
{
    const CCommand@ cmd = args.GetArguments();
    if (cmd.ArgC() < 1) return HOOK_CONTINUE;

    string head = cmd[0];
    head.ToLowercase();
    if (head != "!event" && head != "/event") return HOOK_CONTINUE;

    args.ShouldHide = true;
    CBasePlayer@ p = args.GetPlayer();
    if (p is null || !p.IsConnected()) return HOOK_HANDLED;

    if (cmd.ArgC() >= 2)
    {
        string sub = cmd[1];
        sub.ToLowercase();
        if (sub == "trigger" || sub == "on" || sub == "off")
        {
            if (g_PlayerFuncs.AdminLevel(p) < ADMIN_YES)
            {
                Tell(p, "仅管理员可使用 !event trigger / on / off。");
                return HOOK_HANDLED;
            }
            if (sub == "on")
            {
                g_autoEnabled = true;
                g_nextEventAt = g_Engine.time + 120.0f;
                Tell(p, "自动导演事件已开启。");
                return HOOK_HANDLED;
            }
            if (sub == "off")
            {
                g_autoEnabled = false;
                EndActiveEvent(false);
                Tell(p, "自动导演事件已关闭。");
                return HOOK_HANDLED;
            }
            int pick = (cmd.ArgC() >= 3) ? atoi(cmd[2]) : 0;
            StartDirectorEvent(pick);
            return HOOK_HANDLED;
        }
    }

    if (g_activeEvent != EV_NONE)
    {
        int left = int(g_eventEndAt - g_Engine.time);
        if (left < 0) left = 0;
        Tell(p, "当前事件: " + EventName(g_activeEvent) + "（剩余 " + left + " 秒）");
    }
    else if (g_autoEnabled)
    {
        int wait = int(g_nextEventAt - g_Engine.time);
        if (wait < 0) wait = 0;
        Tell(p, "当前无进行中的导演事件，预计约 " + wait + " 秒后随机触发（管理员可 !event trigger [1-4] 立即触发）。");
    }
    else
    {
        Tell(p, "自动导演事件当前已暂停（管理员输入 !event on 重新开启）。");
    }
    return HOOK_HANDLED;
}
