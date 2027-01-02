#include "FarmRecovery"
// Sven Co-op 5.x / Linux — /path/to/svends/svencoop/scripts/plugins/LightFarm.as
// Add inside the existing "plugins" block in svencoop/default_plugins.txt:
// "plugin" { "name" "LightFarm" "script" "LightFarm" "adminlevel" "ADMIN_NO" }
// LightFarm 4.2 beta | !farm traits 查看精英词条 | 连杀奖励由 WeaponMastery 统一处理 | !farm | 管理员 !farm low / normal / frenzy / off
// 每6只常规补怪出现1只精英，分裂不参与抽取。请在 HeadshotBoost / WeaponMastery 后加载。
// 仅补出白名单敌怪，不复制地图实体键值，不使用地图的刷怪器或触发器。
// 以 ubuntu 上传本文件并登记插件，按原手册重启，再用 as_listplugins 检查。
// 直接替换旧版，不要同时启用其他倍怪插件。!farm off 停刷并清理本插件剩余怪物。
// 在线存活人数 1~2 / 3~5 / 6~8。默认狂潮档 12/18/24，标准档 8/14/18。
// 低负载档最多 5 只。下调上限只暂停补怪，已有怪会自然死亡或按时回收。
// 有限波次配额制：每只原图普通敌怪仅计一次配额（低2/标3/狂5，单点封顶6/12/18），打空停刷并进入区域冷却。
// 击杀补怪不延长原点寿命；「分裂」每次2只且子怪免疫再次分裂，杜绝指数拉人头。
// 每 5 连杀奖励 10 HP 和 5 护甲，精英另奖 15 HP 和 10 护甲。
// 不适合以全图怪物数量判定过关的地图。可在插件块内加 "excluded_maps" "map1;map2"。

const float TICK = 0.25f;
const float NORMAL_SECONDS = 0.50f;
const float LOW_SECONDS = 1.50f;
const uint MAX_SITES = 12;
const uint MAX_TRACKED = 56;        // 额外活怪和待清理尸体共用
const float SITE_SECONDS = 35.0f;   // 单点兜底最长寿命，击杀补怪不再刷新
const float SITE_MERGE_RADIUS = 320.0f;
const float SITE_COOLDOWN_RADIUS = 320.0f;
const float SITE_COOLDOWN_SECONDS = 45.0f;
const uint MAX_COOLDOWNS = 24;
const uint MAX_SPLITS = 6;
const int SPLIT_CHILDREN = 2;
const int BLOOD_MAX_ELITES = 15;
const float MIN_RANGE = 96.0f;
const float MAX_RANGE = 1280.0f;
const float CORPSE_SECONDS = 1.5f;
const float AWAY_SECONDS = 6.0f;
const float LIFE_SECONDS = 60.0f;
const int ELITE_EVERY = 6;
const array<string> TYPES = {
    "monster_zombie", "monster_zombie_barney", "monster_zombie_soldier",
    "monster_headcrab", "monster_houndeye", "monster_alien_slave",
    "monster_human_grunt", "monster_human_assassin", "monster_male_assassin",
    "monster_alien_grunt", "monster_shocktrooper", "monster_pitdrone",
    "monster_bullchicken", "monster_gonome"
};
// Only use a stock class already active with its standard model on this map.
// Do not force every campaign's resources into the precache of every map.
const array<string> MODELS = {
    "zombie", "zombie_barney", "zombie_soldier", "headcrab", "houndeye", "islave",
    "hgrunt", "hassassin", "massn", "agrunt", "strooper", "pit_drone", "bullsquid", "gonome"
};
const array<Vector> OFFSETS = {
    Vector(80,0,0), Vector(-80,0,0), Vector(0,80,0), Vector(0,-80,0),
    Vector(96,96,0), Vector(-96,-96,0), Vector(96,-96,0), Vector(-96,96,0),
    Vector(0,0,0), Vector(160,0,0), Vector(-160,0,0), Vector(0,160,0), Vector(0,-160,0)
};

// Trait ids occupy bits 0..49. MOB_NAMES follows TYPES.
const int HARD = 1;
const int REFLECT = 2;
const int BOMB = 3;
const int HASTE = 4;
const float HARD_TAKEN = 0.25f;
const float REFLECT_SHARE = 0.20f;
const float BOMB_RADIUS = 197.0f;  // about 5 m assuming 1 unit = 1 inch
const float BOMB_CENTER = 100.0f;
const float BOMB_EDGE = 25.0f;
const float HASTE_FACTOR = 4.0f;   // +300%
const float ELITE_STEP = 0.05f;
const int LEECH = 5;
const int REGEN = 6;
const int DEFY = 7;
const int FROST = 8;
const int SPLIT = 9;
const int RAGE = 10;
const int TOXIC = 11;
const int WARP = 12;
const int LEADER = 13;
const int REVENGE = 14;
const int TRAIT_COUNT = 50;
const float AURA_RADIUS = 512.0f;
const float WARP_RANGE = 1024.0f;
const float SPLIT_TTL = 8.0f;
const array<string> TRAIT_NAMES = { "", "坚硬", "反射", "自爆", "急速", "吸血", "再生", "不屈", "冰霜", "分裂", "狂暴", "剧毒", "虚空", "领袖", "复仇", "绝对防御", "幽灵", "磁暴", "斩杀", "炽热", "狙击手", "生命虹吸", "冰封", "适应性进化", "防弹", "防爆", "决斗者", "弱点暴露", "伤害上限", "能量吸收", "弹药黑洞", "凤凰", "核爆", "黑洞", "遗馈", "瘟疫", "王位继承", "无限进化", "帝王领域", "众生平等", "第二形态", "永夜", "末日审判", "命运骰子", "血肉吞噬", "死神契约", "升天", "胆小鬼", "赌徒", "偷袭专家", "小丑" };
const array<string> QUALITY = { "普通", "精英", "稀有", "史诗", "传说", "神话", "世界BOSS" };

const array<string> MOB_NAMES = {
    "僵尸", "保安僵尸", "士兵僵尸", "猎头蟹", "猎犬", "弗地冈人",
    "陆战队员", "女刺客", "男刺客", "异形步兵", "电击兵", "坑道兽", "牛鱿", "变异僵尸"
};

int QualityFor(int roll)
{
    if (roll <= 50) return 1;
    if (roll <= 65) return 2;
    if (roll <= 90) return 3;
    return opt[12] && roll>98 ? 5 : 4;
}

float HealthScale(int rank)
{
    if(rank==6) return 80.0f;
    if(rank==5) return 50.0f;
    if (rank == 4) return 10.0f;
    if (rank == 3) return 5.0f;
    if (rank == 2) return 3.0f;
    return rank == 1 ? 1.5f : 1.0f;
}

uint64 Bit(int trait) { return uint64(1) << (trait - 1); }

bool Has(Extra@ x, int trait)
{
    return x !is null && (x.traits & Bit(trait)) != 0;
}

Vector QualityColor(int rank)
{
    if(rank==6) return Vector(255,0,0);
    if(rank==5) return Vector(255,45,115);
    if (rank == 4) return Vector(255, 145, 20);
    if (rank == 3) return Vector(195, 65, 255);
    if (rank == 2) return Vector(45, 145, 255);
    return Vector(45, 230, 125);
}

string EliteName(int rank, uint64 mask, const string& in kind)
{
    string label = "[" + QUALITY[rank];
    int shown=0;
    for (int i = 1; i <= TRAIT_COUNT; ++i)
        if ((mask & Bit(i)) != 0)
        {
            if(shown>=6){label+="+"+(CountBits(mask)-shown);break;}
            label += "·" + TRAIT_NAMES[i]; ++shown;
        }
    const int index = TYPES.find(kind);
    return label + "] " + (index < 0 ? kind : MOB_NAMES[index]);
}

class Site
{
    Vector pos;
    string kind;
    float expires;
    int budget = 0;
    int granted = 0;
    uint offset = 0;
}

class SiteCooldown
{
    Vector pos;
    float expires;
}

class Extra
{
    EHandle mob;
    Site@ site;
    string kind;
    float born;
    float nearTime;
    float deadAt = -1.0f;
    bool elite;
    bool isSplit = false;
    int index = -1;
    int rank = 0;
    uint64 traits = 0;
    int fallen = 0;
    float lockUntil = 0;
    float nextRegen = 0;
    float nextWarp = 0;
    float lastGate = -1.0f;
    float rebirth=0, oldRate=1, evolve=0, consume=0, nextPulse=0, judge=0, deadline=0, auraUntil=0;
    bool marked=false, warning=false, grown=false, second=false, phase=false, phoenix=false;
    bool treasure=false, inherited=false, fused=false;
    int resist=0;
    string tag, lastGun;
    EHandle hunter, mark;
}

array<Site@> sites;
array<SiteCooldown@> siteCooldowns;
array<Extra@> extras;
array<EHandle> recent(32);
array<int> kills(33, 0);
uint cursor = 0, seen = 0;
int mode = 3; // 0 off, 1 low, 2 normal, 3 frenzy
int produced = 0, slowFrames = 0;
float nextTry = 0, pauseUntil = 0, nextClean = 0, nextHit = 0;
bool ready = false;
CScheduledFunction@ farmTimer = null;

// A reference alone never authorizes damage. Validate the EHandle as well,
// since GoldSrc can recycle the same slot during one encounter.
array<Extra@> byIndex;
CScheduledFunction@ eliteTimer = null;
int explosionSprite = 0;
bool applying = false;

class ReturnHit
{
    EHandle source;
    EHandle player;
    int slot;
    int type;
    float amount;
}
array<ReturnHit@> pending;

Extra@ Tracked(CBaseEntity@ e)
{
    if (e is null) return null;
    const int n = e.entindex();
    if (n <= 0 || n >= int(byIndex.length())) return null;
    Extra@ x = byIndex[n];
    if (x is null || x.mob.GetEntity() !is e) return null;
    return x;
}

void Forget(Extra@ x)
{
    const int n = x.index;
    if (n > 0 && n < int(byIndex.length()) && byIndex[n] is x) @byIndex[n] = null;
}

class SplitJob
{
    Site@ anchor;
    Site@ parent;
    int left = SPLIT_CHILDREN;
}

array<SplitJob@> splits;
int children = 0;
int warpBudget = 0;

// BEGIN farm difficulty
// All rates apply to one victim. Index 0..6 follows the Farm quality table.
const array<float> farmQuality={1,1.10f,1.20f,1.35f,1.50f,1.75f,2};
const array<float> farmCeiling={2.5f,3,3.5f,4,5,6,7};
const array<float> farmShare={0.15f,0.18f,0.20f,0.25f,0.30f,0.35f,0.40f};
const array<int> farmPierce={0,0,5,8,12,15,20};
array<bool> tuning={true,true,true,true,true,false,true};
int farmPercent=100;
bool tuned=true;
const string WEB_COMBAT_CFG_FILE = "scripts/plugins/store/web_combat_cfg.txt";
float g_combatDmgMult = 1.0f;
bool  g_combatNewbieExempt = true;
bool  g_combatRelaxCaps = false;
bool  g_combatArmorPierce = false;

string FormatMultX100(float m)
{
    int x100 = int(m * 100.0f + 0.5f);
    if (x100 < 50) x100 = 50;
    if (x100 > 1000) x100 = 1000;
    int frac = x100 % 100;
    return string(x100 / 100) + "." + (frac < 10 ? "0" : "") + string(frac);
}

void SaveCombatConfig()
{
    File@ wf = g_FileSystem.OpenFile(WEB_COMBAT_CFG_FILE, OpenFile::WRITE);
    if (wf is null || !wf.IsOpen()) return;
    wf.Write("COMBAT1|" + FormatMultX100(g_combatDmgMult)
        + "|" + (g_combatNewbieExempt ? "1" : "0")
        + "|" + (g_combatRelaxCaps ? "1" : "0")
        + "|" + (g_combatArmorPierce ? "1" : "0") + "\n");
    wf.Close();
}

void LoadCombatConfig()
{
    File@ rf = g_FileSystem.OpenFile(WEB_COMBAT_CFG_FILE, OpenFile::READ);
    if (rf is null || !rf.IsOpen()) return;
    if (!rf.EOFReached())
    {
        string line;
        rf.ReadLine(line);
        line.Trim();
        array<string>@ parts = line.Split("|");
        if (parts.length() >= 5 && parts[0] == "COMBAT1")
        {
            float m = atof(parts[1]);
            if (m < 0.5f) m = 0.5f;
            if (m > 10.0f) m = 10.0f;
            g_combatDmgMult = m;
            g_combatNewbieExempt = (parts[2] == "1");
            g_combatRelaxCaps = (parts[3] == "1");
            g_combatArmorPierce = (parts[4] == "1");
            tuning[5] = g_combatArmorPierce;
        }
    }
    rf.Close();
}

float CombatTierMult(float power)
{
    if (g_combatDmgMult > 0.999f && g_combatDmgMult < 1.001f) return 1.0f;
    if (!g_combatNewbieExempt) return g_combatDmgMult;
    if (power <= 250.0f) return 1.0f;
    if (power >= 650.0f) return g_combatDmgMult;
    return 1.0f + (g_combatDmgMult - 1.0f) * ((power - 250.0f) / 400.0f);
}
class Threat
{
    float start=-10,last=-10,base=0,result=0,stamp=-10;
    int rank=0,stage=0,tick=-100;
    float limitUsed=0;
    array<float> spent(11,0);
}
array<Threat@> threat(33);

float FarmPower(CBasePlayer@ p)
{
    float armor=100;
    CustomKeyvalues@ kv=p.GetCustomKeyvalues();
    if(kv !is null && kv.HasKeyvalue("$f_pxp_max_ap"))
    {
        float cap=kv.GetKeyvalue("$f_pxp_max_ap").GetFloat();
        if(cap>0) armor=cap;
    }
    return p.pev.max_health+armor;
}
float FarmGrowth(float power)
{
    if(power<=250) return 0;
    if(power<=450) return (power-250)*0.0015f;
    if(power<650) return 0.30f+(power-450)*0.002f;
    return 0.90f;
}
// Keep current and preceding ten 100 ms slices. No burst at an integer second.
float AllowBonus(Threat@ t,float now,float budget,float extra)
{
    int tick=int(now*10);
    if(tick-t.tick>=11 || tick<t.tick)
    {
        for(int i=0;i<11;++i) t.spent[i]=0;
        t.limitUsed=0;
    }
    else for(int i=t.tick+1;i<=tick;++i)
    {
        t.limitUsed-=t.spent[i%11];
        t.spent[i%11]=0;
    }
    t.tick=tick;
    if(t.limitUsed<0) t.limitUsed=0;
    float left=budget-t.limitUsed;
    if(left<=0) return 0;
    float add=extra<left?extra:left;
    t.spent[tick%11]+=add;
    t.limitUsed+=add;
    return add;
}
float FarmDamage(Threat@ t,float now,float hp,float power,int q,float raw,float modified)
{
    if(raw<=0 || modified<=0 || hp<=0 || q<0 || q>6) return modified;
    const float tierMult=CombatTierMult(power);
    if(!tuned) return modified*tierMult;
    float growth=FarmGrowth(power);
    float n=modified;
    if(growth>0)
    {
        if(tuning[0]) n*=1+growth;
        if(tuning[1]) n*=1+(farmQuality[q]-1)*growth/0.9f;
        n*=float(farmPercent)/100;
    }
    n*=tierMult;
    const bool applyCaps = !(g_combatRelaxCaps && (power>250.0f || !g_combatNewbieExempt));
    if(applyCaps && tuning[2] && n>raw)
    {
        float cap=raw*farmCeiling[q];
        if(hp*farmShare[q]<cap) cap=hp*farmShare[q];
        if(n>cap) n=cap<raw?raw:cap;
    }
    if(applyCaps && tuning[3] && n>raw && growth>0)
    {
        float share=power<=350?0.20f:(power<=450?0.25f:(power<=550?0.30f:(power<=650?0.35f:0.40f)));
        n=raw+AllowBonus(t,now,hp*share,n-raw);
    }
    return n;
}
void FarmPressure(CBasePlayer@ p,Threat@ t,float now)
{
    if(now-t.last>=3 || now<t.last) t.start=now;
    t.last=now;
    float span=now-t.start;
    int n=span>=10?3:(span>=6?2:(span>=3?1:0));
    if(n>0 || t.stage>0)
        p.GetCustomKeyvalues().SetKeyvalue("$i_lf_pressure",n>0?(int(now*10)+30)*10+n:0);
    t.stage=n;
}
// Convert only confirmed AP loss. Never deal a second hit or kill outside the engine.
void FarmPiercing(CBasePlayer@ p,float beforeAP,float maxLoss,int percent)
{
    float moved=beforeAP-p.pev.armorvalue;
    if(moved>maxLoss) moved=maxLoss;
    moved*=percent*0.01f;
    if(moved>p.pev.health-1) moved=p.pev.health-1;
    if(moved<=0) return;
    p.pev.health-=moved;
    p.pev.armorvalue+=moved;
}
// END farm difficulty

class Effect
{
    float beforeAP=0, hitTime=0;
    int pierce=0;
    bool pressure=false;
    EHandle player;
    EHandle poisoner;
    int ticks = 0;
    float nextPoison = 0;
    float thaw = 0;
    float frozenUntil=0;
    float slow = 0;
    // Snapshot a normal monster hit until the engine has applied armor.
    EHandle attacker;
    bool waiting = false;
    float before = 0;
    float maximum = 0;
    uint64 traits = 0;
}
array<Effect@> effects(33);

// 15..22 combat, 23..30 counters, 31..36 death, 37..45 mythic, 46..50 entertainment.
const array<string> features={"精英刷出","击杀奖励","受击开点","击杀开点","血月","复仇者","世界BOSS","怪物进化","宝藏怪","连杀悬赏","元素灾变","混沌怪潮","神话品质","怪物融合","娱乐词条"};
array<bool> opt(15,true);
uint64 disabled=0;
int previousMode=3, chaos=0, world=0, bosses=0, element=0, bloodLeft=0;
float bloodAt=0, bloodEnd=0, changeAt=0, pulseAt=0, fusionAt=0;
array<int> hunts(33,0);
int attempts=0, updates=0, damageCalls=0, perProbe=0, perUpdate=0, perHit=0, perSpawn=0, prevSpawn=0;
float sampleAt=0, framePeak=0, lastPeak=0;
const array<int> elements={3,6,11,19,21,32,33,35};
bool Allowed(int n)
{
    return (disabled & Bit(n))==0 && (n<46 || opt[14]);
}
int CountBits(uint64 mask)
{
    int count=0;
    for(int j=1;j<=50;++j) if((mask & Bit(j))!=0) ++count;
    return count;
}
uint64 Grow(uint64 mask,int count,bool myth)
{
    array<int> pool;
    for(int j=1;j<=50;++j)
        if(Allowed(j) && (mask & Bit(j))==0 && (myth || j<37 || j>45)) pool.insertLast(j);
    for(int i=0;i<count && pool.length()>0;++i)
    {
        int pick=Math.RandomLong(0,int(pool.length())-1);
        mask |= Bit(pool[pick]);
        pool.removeAt(pick);
    }
    return mask;
}
int Slots(int rank){ return rank==6 ? 8 : (rank==5 ? 6 : rank); }
void Broadcast(const string& in s)
{
    for(int i=1;i<=g_Engine.maxClients;++i)
    {
        CBasePlayer@ p=g_PlayerFuncs.FindPlayerByIndex(i);
        if(p !is null && p.IsConnected()) Tell(p,s);
    }
}
// Read-only presentation bridge. The timer starts on becoming mythic,
// not on the first hit and not on a later relabel.
void PublishFarmFX(Extra@ x,CBaseEntity@ e)
{
    if(x is null || x.rank!=5 || x.site is null || e is null) return;
    CustomKeyvalues@ kv=e.GetCustomKeyvalues();
    if(kv is null) return;
    if(!kv.HasKeyvalue("$i_lf_rank") || kv.GetKeyvalue("$i_lf_rank").GetInteger()!=5)
        kv.SetKeyvalue("$i_lf_fxspawn",int(g_Engine.time*1000));
}
void Relabel(Extra@ x,CBaseEntity@ e)
{
    if(e is null || x.site is null) return;
    e.pev.renderfx=19; e.pev.renderamt=6;
    e.pev.rendercolor=x.treasure ? Vector(255,240,30) : QualityColor(x.rank);
    PublishFarmFX(x,e);
    e.GetCustomKeyvalues().SetKeyvalue("$i_lf_rank",x.rank); // real quality 1~6 for PlayerXP/BuyMenu/ServerFunEvents/WeaponMastery
    g_EntityFuncs.DispatchKeyValue(e.edict(),"displayname",x.tag+EliteName(x.rank,x.traits,x.kind));
}
void AddRank(Extra@ x,CBaseEntity@ e,int rank)
{
    const float ratio=HealthScale(rank)/HealthScale(x.rank);
    e.pev.max_health*=ratio;
    e.pev.health*=ratio;
    x.rank=rank; x.elite=true;
    uint64 ban=x.isSplit ? (Bit(SPLIT)|Bit(50)) : 0;
    x.traits=Grow(x.traits|ban,Slots(rank)-CountBits(x.traits),rank>=5) & ~ban;
    Relabel(x,e);
}
void Promote(CBaseEntity@ enemy)
{
    if(!ready || mode==0 || !opt[0] || !opt[5] || enemy is null) return;
    Extra@ x=Tracked(enemy);
    if(x is null && enemy.pev.owner !is null)
    {
        @enemy=g_EntityFuncs.Instance(enemy.pev.owner);
        @x=Tracked(enemy);
    }
    if(x is null || !enemy.IsAlive() || x.deadAt>=0 || x.rank>=(opt[12]?5:4)) return;
    AddRank(x,enemy,x.rank+1);
    Broadcast("复仇者晋升为"+QUALITY[x.rank]);
}
class Field
{
    Vector pos;
    int kind;
    float end, next;
}
array<Field@> fields;
void Hazard(int kind,const Vector& in pos)
{
    if(fields.length()>=32) return;
    Field@ a=Field(); a.kind=kind; a.pos=pos;
    a.end=g_Engine.time+(kind==32?3.0f:(kind==33?5.0f:8.0f));
    a.next=g_Engine.time+1;
    fields.insertLast(a);
    if(kind==32) Broadcast("核爆倒计时3秒，远离死亡位置！");
}
bool Visible(CBaseEntity@ e,const Vector& in start,const Vector& in end)
{
    TraceResult tr;
    g_Utility.TraceLine(start,end,ignore_monsters,e.edict(),tr);
    return tr.fStartSolid==0 && tr.fAllSolid==0 && tr.flFraction>=0.999f;
}
void Zone(CBaseEntity@ src,const Vector& in pos,float radius,float amount,float pull)
{
    if(src is null) @src=g_EntityFuncs.Instance(0);
    if(src is null) return;
    for(int i=1;i<=g_Engine.maxClients;++i)
    {
        CBasePlayer@ p=g_PlayerFuncs.FindPlayerByIndex(i);
        if(!CanHurt(p)) continue;
        const Vector delta=pos-p.Center();
        if(delta.Length()>radius || !Visible(p,pos,p.Center())) continue;
        if(pull>0 && delta.Length()>8) p.pev.velocity=p.pev.velocity+delta.Normalize()*pull;
        if(amount>0) QueueHit(src,p,amount,DMG_GENERIC);
    }
}
void FieldTick(float now)
{
    for(int i=int(fields.length())-1;i>=0;--i)
    {
        Field@ a=fields[i];
        const float scale=element==a.kind?2.0f:1.0f;
        if(a.kind==32 && now>=a.end) Zone(null,a.pos,480*scale,200,0);
        if(a.kind==33) Zone(null,a.pos,360*scale,0,110);
        if(a.kind==35 && now>=a.next){ Zone(null,a.pos,220*scale,12,0); a.next+=1; }
        if(now>=a.end) fields.removeAt(i);
    }
}
void DeathEvent(Extra@ x,CBaseEntity@ e)
{
    int bonus=0;
    if(Has(x,50))
    {
        array<int> choices={3,9,32,33,34,35,36};
        array<int> valid;
        for(uint k=0;k<choices.length();++k)
            if(Allowed(choices[k]) && !Has(x,choices[k])) valid.insertLast(choices[k]);
        if(valid.length()>0) bonus=valid[Math.RandomLong(0,int(valid.length())-1)];
    }
    if(Has(x,3)||bonus==3) Detonate(e);
    if(!x.isSplit && (Has(x,9)||bonus==9)) AddSplit(x,e);
    for(int n=32;n<=35;++n) if(n!=34 && (Has(x,n)||bonus==n)) Hazard(n,e.Center());
    const bool heal=Has(x,34)||bonus==34;
    const bool inherit=(Has(x,36)||bonus==36) && !x.inherited;
    if(!heal && !inherit) return;
    array<Extra@> nearby;
    for(uint j=0;j<extras.length();++j)
    {
        Extra@ y=extras[j]; CBaseEntity@ m=y.mob.GetEntity();
        if(y.deadAt>=0 || m is null || !m.IsAlive() || (m.pev.origin-e.pev.origin).Length()>512) continue;
        if(heal) HealMob(m,m.pev.max_health*0.5f);
        if(inherit && !y.elite && !y.isSplit) nearby.insertLast(y);
    }
    if(nearby.length()>0)
    {
        Extra@ y=nearby[Math.RandomLong(0,int(nearby.length())-1)];
        y.traits=x.traits; y.inherited=true; y.tag="继承 ";
        AddRank(y,y.mob.GetEntity(),x.rank==6?5:x.rank);
    }
}
// Increment only on confirmed blocks. The observer compares the marker
// before/after the same damage call, including repeated pellets in one frame.
void MarkDefense(CBaseEntity@ m,int reason)
{
    CustomKeyvalues@ kv=m.GetCustomKeyvalues();
    if(kv is null) return;
    int old=kv.HasKeyvalue("$i_lf_block")?kv.GetKeyvalue("$i_lf_block").GetInteger():0;
    kv.SetKeyvalue("$i_lf_block",((old/10+1)%1000000)*10+reason);
}
void Defense(Extra@ x,CBaseEntity@ m,DamageInfo@ info,bool luke)
{
    const float now=g_Engine.time;
    if(x.rebirth>0){info.flDamage=0; return;}
    if(luke) return;
    if(Has(x,15) && now-x.born>=5 && int(now-x.born)%5<2){MarkDefense(m,1);info.flDamage=0;return;}
    CBasePlayer@ p=cast<CBasePlayer@>(info.pAttacker);
    if(p is null) return;
    CBaseEntity@ gun=p.m_hActiveItem.GetEntity();
    string name=gun is null?"":gun.GetClassname();
    if(info.pInflictor !is null && info.pInflictor !is info.pAttacker && info.pInflictor !is gun)
        name=info.pInflictor.GetClassname();
    const bool blast=(info.bitsDamageType & DMG_BLAST)!=0;
    const bool bullet=(info.bitsDamageType & DMG_BULLET)!=0 || name=="weapon_shotgun";
    const bool energy=(info.bitsDamageType & DMG_ENERGYBEAM)!=0 || name=="weapon_gauss" || name=="weapon_egon" || name=="shock_beam";
    if(Has(x,23))
    {
        if(x.lastGun!=name){ x.lastGun=name; x.resist=0; }
        info.flDamage*=1.0f-0.1f*float(x.resist);
        if(x.resist<9) ++x.resist;
    }
    if((Has(x,24) && bullet && !blast) || (Has(x,25) && blast)) MarkDefense(m,3);
    if(Has(x,24)) info.flDamage*=blast?2.0f:(bullet?0.1f:1.0f);
    if(Has(x,25)) info.flDamage*=blast?0.05f:((info.bitsDamageType&DMG_CLUB)!=0?3.0f:1.0f);
    if(Has(x,26) && (info.bitsDamageType&DMG_CLUB)==0) info.flDamage*=0.1f;
    CBaseMonster@ mon=cast<CBaseMonster@>(m);
    if(Has(x,27)) info.flDamage*=bullet && mon !is null && mon.m_LastHitGroup==1?6.0f:0.05f;
    if(Has(x,29) && energy){MarkDefense(m,2);HealMob(m,info.flDamage);info.flDamage=0;}
    if(Has(x,28) && info.flDamage>m.pev.max_health*0.1f) info.flDamage=m.pev.max_health*0.1f;
}
void LastLife(Extra@ x,CBaseEntity@ m,DamageInfo@ info)
{
    if(info.flDamage<m.pev.health || info.flDamage<=0) return;
    if(Has(x,40) && !x.phase)
    {
        x.phase=true; x.rebirth=g_Engine.time+0.3f; x.second=true;
    }
    else if(Has(x,31) && !x.phoenix)
    {
        x.phoenix=true; x.rebirth=g_Engine.time+3.0f; x.second=false;
    }
    else return;
    info.flDamage=0; m.pev.health=1;
    x.oldRate=m.pev.framerate;
    m.pev.framerate=0;
    m.pev.velocity=g_vecZero;
}
void AttackMods(Extra@ x,CBaseEntity@ e,CBasePlayer@ p,DamageInfo@ info)
{
    if(x.rebirth>0){info.flDamage=0;return;}
    if(Has(x,20))
    {
        float d=(p.pev.origin-e.pev.origin).Length()/256.0f;
        info.flDamage*=1.0f+(d>5?5.0f:d);
    }
    if(Has(x,48)) info.flDamage*=Math.RandomFloat(0,10);
    if(Has(x,49))
    {
        Vector f,r,u;
        g_EngineFuncs.AngleVectors(Vector(0,p.pev.v_angle.y,0),f,r,u);
        if(DotProduct(f,e.pev.origin-p.pev.origin)<0) info.flDamage*=5;
    }
    if(Has(x,39)) info.flDamage=p.pev.max_health*0.25f;
    if(Has(x,18) && p.pev.health<p.pev.max_health*0.2f) info.flDamage=p.pev.health*10+100;
}
void AfterBite(CBasePlayer@ p,Effect@ st)
{
    if((st.traits&Bit(46))!=0) p.pev.velocity=p.pev.velocity+Vector(0,0,480);
    if((st.traits&Bit(30))!=0)
    {
        CBasePlayerWeapon@ w=cast<CBasePlayerWeapon@>(p.m_hActiveItem.GetEntity());
        if(w !is null && w.m_iClip>0) w.m_iClip=w.m_iClip*7/10;
    }
    if((st.traits&Bit(22))!=0 && ++iceHits[p.entindex()]>=5)
    {
        iceHits[p.entindex()]=0;
        Thaw(st);
        st.slow=p.m_flEffectSpeed;
        p.m_flEffectSpeed=0;
        st.thaw=g_Engine.time+1;
        st.frozenUntil=st.thaw;
        p.pev.velocity=g_vecZero;
    }
}


array<int> iceHits(33,0);
int ReadNum(CBaseEntity@ p,const string& in key)
{
    CustomKeyvalues@ kv=p.GetCustomKeyvalues();
    return kv.HasKeyvalue(key)?kv.GetKeyvalue(key).GetInteger():0;
}
void ResetEvents()
{
    fields.resize(0); world=0; bosses=0; chaos=0; element=0; bloodLeft=0;
    bloodAt=g_Engine.time+300; bloodEnd=0; changeAt=g_Engine.time+60;
    pulseAt=0; fusionAt=0; sampleAt=g_Engine.time; framePeak=0;lastPeak=0;
    attempts=0; updates=0; damageCalls=0; prevSpawn=produced+children;
    perProbe=0; perUpdate=0; perHit=0; perSpawn=0;
    for(int i=1;i<=g_Engine.maxClients;++i)
    {
        hunts[i]=0; iceHits[i]=0;
        CBasePlayer@ p=g_PlayerFuncs.FindPlayerByIndex(i);
        if(p !is null && p.IsConnected()) p.GetCustomKeyvalues().SetKeyvalue("$i_lf_hunt",0);
    }
}
void Events(float now)
{
    if(g_Engine.frametime>framePeak) framePeak=g_Engine.frametime;
    if(now-sampleAt>=1)
    {
        float dt=now-sampleAt;
        perProbe=int(attempts/dt+0.5f); perUpdate=int(updates/dt+0.5f);
        perHit=int(damageCalls/dt+0.5f); perSpawn=int((produced+children-prevSpawn)/dt+0.5f);
        prevSpawn=produced+children; lastPeak=framePeak; framePeak=0;
        sampleAt=now; attempts=0; updates=0; damageCalls=0;
    }
    if(opt[4] && now>=bloodAt)
    {
        bloodAt=now+300; bloodEnd=now+30; bloodLeft=BLOOD_MAX_ELITES;
        Broadcast("血月降临！30秒内最多"+BLOOD_MAX_ELITES+"只常规补怪至少稀有。");
    }
    if(now>=changeAt)
    {
        changeAt=now+60; element=0;
        if(opt[10])
        {
            array<int> list;
            for(uint j=0;j<elements.length();++j) if(Allowed(elements[j])) list.insertLast(elements[j]);
            if(list.length()>0)
            {
                element=list[Math.RandomLong(0,int(list.length())-1)];
                Broadcast("元素灾变 · "+TRAIT_NAMES[element]+" 强化60秒");
            }
        }
    }
    for(int i=1;i<=g_Engine.maxClients;++i)
    {
        CBasePlayer@ p=g_PlayerFuncs.FindPlayerByIndex(i);
        if(!CanHurt(p)){hunts[i]=0;continue;}
        int n=ReadNum(p,"$i_lf_hunt");
        if(n>0)
        {
            p.GetCustomKeyvalues().SetKeyvalue("$i_lf_hunt",0);
            if(opt[9]) { hunts[i]+=n; Tell(p,"50连杀悬赏！传说猎手即将到来。"); }
        }
    }
}
int HunterFor(const Vector& in pos)
{
    if(opt[9]) for(int i=1;i<=g_Engine.maxClients;++i)
    {
        if(hunts[i]<=0) continue;
        CBasePlayer@ p=g_PlayerFuncs.FindPlayerByIndex(i);
        if(CanHurt(p) && (p.pev.origin-pos).Length()<=MAX_RANGE) return i;
    }
    return 0;
}
void Retire(Extra@ x,CBaseEntity@ e)
{
    x.deadAt=g_Engine.time;
    Forget(x);
    x.mob=EHandle();
    g_EntityFuncs.Remove(e);
}
void Fuse(float now)
{
    if(!opt[13] || now<fusionAt) return;
    fusionAt=now+1;
    for(uint i=0;i<extras.length();++i)
    {
        Extra@ a=extras[i];
        CBaseEntity@ e=a.mob.GetEntity();
        if(!Fusible(a,e)) continue;
        for(uint j=i+1;j<extras.length();++j)
        {
            Extra@ b=extras[j];
            CBaseEntity@ m=b.mob.GetEntity();
            if(!Fusible(b,m) || (m.pev.origin-e.pev.origin).Length()>256 || !Visible(e,e.Center(),m.Center())) continue;
            a.traits|=b.traits;
            a.tag="融合 "; a.fused=true;
            if(b.rank>a.rank) AddRank(a,e,b.rank);
            e.pev.health=e.pev.max_health;
            a.inherited=a.inherited||b.inherited;
            Retire(b,m); Relabel(a,e);
            fusionAt=now+4;
            Broadcast("两只残血精英已融合！");
            return;
        }
    }
}
bool Fusible(Extra@ x,CBaseEntity@ e)
{
    return x.elite && x.rank<6 && !x.fused && !x.treasure && !x.hunter.IsValid()
        && x.deadAt<0 && x.rebirth==0 && x.lockUntil<=g_Engine.time
        && e !is null && e.IsAlive() && e.pev.health<=e.pev.max_health*0.3f;
}
void Pulse(Extra@ x,CBaseEntity@ e,float now)
{
    ++updates;
    if(x.rebirth>0)
    {
        if(now<x.rebirth) return;
        x.rebirth=0; e.pev.health=e.pev.max_health; e.pev.framerate=x.oldRate;
        x.traits=x.second?Grow(0,8,true):Grow(x.traits,2,x.rank>=5);
        Relabel(x,e);
        Broadcast(x.second?"第二形态 · 重新抽取8词条":"凤凰复活 · 增加2词条");
    }
    CBaseMonster@ mon=cast<CBaseMonster@>(e);
    CBasePlayer@ quarry=cast<CBasePlayer@>(x.hunter.GetEntity());
    if(mon !is null && CanHurt(quarry))
    {
        mon.m_hEnemy=EHandle(quarry);
        mon.m_vecEnemyLKP=quarry.pev.origin;
    }
    if(Has(x,16))
    {
        e.pev.rendermode=int(now-x.born)%6>=4?kRenderTransAlpha:kRenderNormal;
        e.pev.renderamt=e.pev.rendermode==kRenderNormal?6:0;
        e.pev.renderfx=e.pev.rendermode==kRenderNormal?19:0;
    }
    else if(e.pev.rendermode==kRenderTransAlpha)
    { e.pev.rendermode=kRenderNormal; e.pev.renderamt=6; e.pev.renderfx=19; }
    if(Has(x,47)) e.pev.framerate=10.0f-9.0f*e.pev.health/e.pev.max_health;
    if(Has(x,17)) Zone(e,e.Center(),360,0,80);
    if(x.treasure || Has(x,41) || Has(x,45))
    {
        CBasePlayer@ near=null;
        float best=1024;
        for(int i=1;i<=g_Engine.maxClients;++i)
        {
            CBasePlayer@ p=g_PlayerFuncs.FindPlayerByIndex(i);
            if(!CanHurt(p)) continue;
            float dist=(p.pev.origin-e.pev.origin).Length();
            if(dist<best){best=dist;@near=p;}
            if(Has(x,41) && dist<480 && ReadNum(p,"$i_lf_nv")==0)
                g_PlayerFuncs.ScreenFade(p,g_vecZero,0.35f,0.22f,int(190-0.32f*dist),0);
        }
        if(x.treasure && near !is null)
        {
            Vector away=e.pev.origin-near.pev.origin; away.z=0;
            if(away.Length()>1)
            {
                Vector speed=away.Normalize()*380; speed.z=e.pev.velocity.z;
                e.pev.velocity=speed;
            }
        }
        if(Has(x,45) && !x.marked && near !is null)
        {
            x.marked=true; x.mark=EHandle(near); x.deadline=now+20;
            Tell(near,"死神契约！20秒内消灭标记你的怪物。");
        }
        if(x.deadline>0 && now>=x.deadline)
        {
            x.deadline=0;
            CBasePlayer@ p=cast<CBasePlayer@>(x.mark.GetEntity());
            if(Has(x,45) && CanHurt(p)) QueueHit(e,p,150,DMG_GENERIC);
        }
    }
    if(now<x.nextPulse) return;
    x.nextPulse=now+1;
    if(Has(x,19)) Zone(e,e.Center(),192,element==19?20:10,0);
    if(Has(x,21)) for(int i=1;i<=g_Engine.maxClients;++i)
    {
        CBasePlayer@ p=g_PlayerFuncs.FindPlayerByIndex(i);
        if(!CanHurt(p) || (p.pev.origin-e.pev.origin).Length()>256 || !Visible(e,e.Center(),p.Center())) continue;
        float n=p.pev.max_health*(element==21?0.06f:0.03f);
        QueueHit(e,p,n,DMG_GENERIC); HealMob(e,n);
    }
    if(Has(x,42) && now>=x.judge)
    {
        if(!x.warning){x.warning=true;x.judge=now+3;Broadcast("末日审判！3秒内远离神话怪。");}
        else {x.warning=false;x.judge=now+12;Zone(e,e.Center(),480,120,0);}
    }
    if(x.elite && now>=x.evolve)
    {
        x.evolve=now+10;
        if(Has(x,43))
        {
            if(Has(x,HASTE) || Has(x,47)) e.pev.framerate=1;
            x.traits=Bit(43)|Grow(Bit(43),CountBits(x.traits)-1,true);
            Relabel(x,e);
        }
        int add=Has(x,37)?1:0;
        if(opt[7] && !x.grown && now-x.born>=20){x.grown=true;++add;}
        if(add>0){x.traits=Grow(x.traits,add,x.rank>=5);Relabel(x,e);}
    }
    if(Has(x,38) || Has(x,44))
    {
        for(uint i=0;i<extras.length();++i)
        {
            Extra@ y=extras[i]; CBaseEntity@ m=y.mob.GetEntity();
            if(y.elite || y.deadAt>=0 || m is null || !m.IsAlive()) continue;
            float distance=(m.pev.origin-e.pev.origin).Length();
            if(Has(x,44) && now>=x.consume && distance<220)
            {
                Retire(y,m); x.consume=now+5;
                e.pev.max_health*=1.1f; e.pev.health*=1.1f; ++x.fallen;
                continue;
            }
            if(Has(x,38) && distance<512)
            {
                if(y.auraUntil<now && y.rebirth==0)
                {
                    uint64 ban=y.isSplit ? (Bit(SPLIT)|Bit(50)) : 0;
                    y.traits=Grow(ban,1,false) & ~ban;
                }
                y.auraUntil=now+1.3f;
            }
        }
    }
}


void Thaw(Effect@ status)
{
    if (status is null || status.thaw <= 0) return;
    CBasePlayer@ p = cast<CBasePlayer@>(status.player.GetEntity());
    if (p !is null && p.IsConnected()) p.m_flEffectSpeed += status.slow;
    status.thaw = 0;
    status.slow = 0;
}

void ClearEffect(int id)
{
    if (id < 1 || id >= int(effects.length())) return;
    Thaw(effects[id]);
    @effects[id] = null;
}

void ClearAllEffects()
{
    for (int i = 1; i < int(effects.length()); ++i) ClearEffect(i);
    splits.resize(0);
    pending.resize(0);
}

void HealMob(CBaseEntity@ e, float amount)
{
    Extra@ x = Tracked(e);
    if (x is null || x.deadAt >= 0 || x.rebirth>0 || x.lockUntil > g_Engine.time || !e.IsAlive()
        || amount <= 0 || e.pev.health >= e.pev.max_health) return;
    const float sum = e.pev.health + amount;
    e.pev.health = sum > e.pev.max_health ? e.pev.max_health : sum;
}

void FreezeFor(Effect@ st, CBasePlayer@ p, float now)
{
    if(st.frozenUntil>now) return;
    if (st.thaw <= 0)
    {
        // Separate from WeaponMastery's SetMaxSpeedOverride.
        st.slow = p.m_flEffectSpeed > 0 ? p.m_flEffectSpeed * 0.5f : 0.5f;
        p.m_flEffectSpeed -= st.slow;
        Tell(p, "冰霜：减速50%，持续3秒。");
    }
    st.thaw = now + 3.0f;
}

void ResolveHit(CBasePlayer@ p, Effect@ st)
{
    if (st is null || !st.waiting) return;
    st.waiting = false;
    const float after = p.pev.health < 0 ? 0.0f : p.pev.health;
    float loss = st.before - after;
    if (loss > st.maximum) loss = st.maximum;
    if(loss>0 && CanHurt(p) && tuned && st.hitTime<=g_Engine.time && g_Engine.time-st.hitTime<1)
    {
        Threat@ t=threat[p.entindex()];
        if(st.pressure && tuning[4] && t !is null) FarmPressure(p,t,st.hitTime);
        if(st.pierce>0 && tuning[5]) FarmPiercing(p,st.beforeAP,st.maximum,st.pierce);
    }
    if (loss <= 0 || st.traits==0) return;
    if ((st.traits & Bit(LEECH)) != 0) HealMob(st.attacker.GetEntity(), loss);
    if (!CanHurt(p)) return;
    const float now = g_Engine.time;
    if ((st.traits & Bit(FROST)) != 0) FreezeFor(st, p, now);
    AfterBite(p,st);
    if ((st.traits & Bit(TOXIC)) != 0)
    {
        if (st.ticks == 0)
        {
            st.nextPoison = now + 1.0f;
            Tell(p, "剧毒：每秒5点伤害，共5次。");
        }
        st.ticks = 5;
        st.poisoner = st.attacker;
    }
}

HookReturnCode PlayerDied(CBasePlayer@ p, CBaseEntity@ attacker, int gib)
{
    if (p !is null)
    {
        const int id = p.entindex();
        if (id > 0 && id < int(effects.length())) ResolveHit(p, effects[id]);
    }
    Promote(attacker);
    return FreshLife(p);
}

void PlayerEffects(float now)
{
    for (int i = 1; i <= g_Engine.maxClients && i < int(effects.length()); ++i)
    {
        Effect@ st = effects[i];
        if (st is null) continue;
        CBasePlayer@ p = cast<CBasePlayer@>(st.player.GetEntity());
        if (p is null || p.entindex() != i || !p.IsConnected()) { ClearEffect(i); continue; }
        ResolveHit(p, st);
        if (!CanHurt(p)) { ClearEffect(i); continue; }
        if (st.thaw > 0 && now >= st.thaw) Thaw(st);
        if(st.frozenUntil>now) { p.pev.velocity=g_vecZero; p.pev.button &= ~(IN_FORWARD|IN_BACK|IN_MOVELEFT|IN_MOVERIGHT|IN_JUMP); }
        if (st.ticks > 0 && now >= st.nextPoison)
        {
            CBaseEntity@ src = st.poisoner.GetEntity();
            if (src is null) @src = g_EntityFuncs.Instance(0);
            if (src !is null) QueueHit(src, p, element==11?10.0f:5.0f, DMG_GENERIC);
            --st.ticks;
            st.nextPoison = now + 1.0f;
        }
        if (st.thaw <= 0 && st.ticks == 0 && !st.waiting && now-st.hitTime>=3) @effects[i] = null;
    }
}

// Only normal hostile monsters benefit from leaders or feed vengeance.
bool Ordinary(CBaseEntity@ e, Extra@ x)
{
    if (e is null || e.IsPlayer() || !e.IsMonster() || e.IsPlayerAlly()) return false;
    if (x !is null) return !x.elite;
    return Eligible(e);
}

bool Aura(const Vector& in where, bool death)
{
    for (uint i = 0; i < extras.length(); ++i)
    {
        Extra@ x = extras[i];
        if (x.deadAt >= 0 || !Has(x, death ? REVENGE : LEADER)) continue;
        CBaseEntity@ e = x.mob.GetEntity();
        if (e is null || !e.IsAlive() || (e.pev.origin - where).Length() > AURA_RADIUS) continue;
        if (death) ++x.fallen;
        else return true;
    }
    return false;
}

float Outgoing(Extra@ x, CBaseEntity@ e)
{
    if (!x.elite && x.auraUntil==0) return 1.0f;
    float factor = 1.0f + float(x.fallen) * 0.10f;
    if (Has(x, RAGE) && e.pev.health < e.pev.max_health * 0.30f) factor *= 4.0f;
    return factor;
}

HookReturnCode PlayerHit(DamageInfo@ info)
{
    if (!ready || mode == 0) return HOOK_CONTINUE;
    ++damageCalls;
    CBasePlayer@ p = cast<CBasePlayer@>(info.pVictim);
    if (p is null) return HOOK_CONTINUE;
    const int id = p.entindex();
    if (id <= 0 || id >= int(effects.length())) return HOOK_CONTINUE;
    CustomKeyvalues@ bridge=p.GetCustomKeyvalues();
    if(bridge !is null && bridge.HasKeyvalue("$i_lf_rookie") && bridge.GetKeyvalue("$i_lf_rookie").GetInteger()!=0)
        bridge.SetKeyvalue("$i_lf_rookie",0);
    ResolveHit(p, effects[id]);
    if (applying || info.flDamage <= 0 || !CanHurt(p)) return HOOK_CONTINUE;
    CBaseEntity@ source = info.pAttacker;
    if (source is null || source.IsPlayer()) return HOOK_CONTINUE;
    if (Tracked(source) is null && source.pev.owner !is null && !source.IsMonster())
        @source = g_EntityFuncs.Instance(source.pev.owner);
    if (source is null || source.IsPlayer() || source.IsPlayerAlly() || source.IRelationship(p, true) <= 0)
        return HOOK_CONTINUE;
    Extra@ x = Tracked(source);
    bool elite=x !is null && (x.elite || x.auraUntil!=0);
    float raw=info.flDamage;
    int q=0;
    bool special=false, traits=false;
    if(!elite)
    {
        if(!Ordinary(source,x)) return HOOK_CONTINUE;
        if(Aura(source.pev.origin,false)) info.flDamage*=2.0f;
    }
    else
    {
        if(x.deadAt>=0 || !source.IsAlive()) return HOOK_CONTINUE;
        q=x.rank>=1 && x.rank<=6?x.rank:0;
        info.flDamage*=Outgoing(x,source);
        AttackMods(x,source,p,info);
        special=Has(x,39) || (Has(x,18) && p.pev.health<p.pev.max_health*0.2f);
        traits=Has(x,LEECH) || Has(x,FROST) || Has(x,TOXIC) || Has(x,22) || Has(x,30) || Has(x,46);
    }
    bool pressure=false;
    int pierce=0;
    if((tuned || g_combatDmgMult!=1.0f) && !special && info.flDamage>0)
    {
        float power=FarmPower(p);
        if(threat[id] is null) @threat[id]=Threat();
        Threat@ t=threat[id];
        t.base=raw; t.rank=q; t.stamp=g_Engine.time;
        info.flDamage=FarmDamage(t,t.stamp,p.pev.max_health,power,q,raw,info.flDamage);
        t.result=info.flDamage;
        if(power<=250 && tuning[6] && bridge !is null && info.pAttacker !is null)
            bridge.SetKeyvalue("$i_lf_rookie",info.pAttacker.entindex());
        pressure=power>250 && tuning[4];
        if((power>250 || !g_combatNewbieExempt) && tuning[5] && p.pev.armorvalue>0) pierce=farmPierce[q];
    }
    if(!traits && !pressure && pierce==0) return HOOK_CONTINUE;
    if (effects[id] is null) @effects[id] = Effect();
    Effect@ st = effects[id];
    st.player = EHandle(p);
    st.attacker = EHandle(source);
    st.before = p.pev.health;
    st.maximum = info.flDamage;
    st.beforeAP=p.pev.armorvalue;
    st.hitTime=g_Engine.time;
    st.pressure=pressure; st.pierce=pierce;
    st.traits=0;
    if(traits) st.traits=x.traits;
    st.waiting = true;
    return HOOK_CONTINUE;
}

void DropPending(int slot)
{
    for (int j = int(pending.length()) - 1; j >= 0; --j)
        if (pending[j].slot == slot) pending.removeAt(j);
}

HookReturnCode FreshLife(CBasePlayer@ p)
{
    if (p !is null)
    {
        int slot=p.entindex();
        if(slot<1 || slot>32) return HOOK_CONTINUE;
        ClearThreat(slot,p);
        iceHits[slot]=0; hunts[slot]=0;
        InvalidateMenu(slot);
        p.GetCustomKeyvalues().SetKeyvalue("$i_lf_hunt",0);
        for(uint i=0;i<extras.length();++i)
        {
            if(extras[i].mark.GetEntity() is p) extras[i].deadline=0;
            if(extras[i].hunter.GetEntity() is p) extras[i].hunter=EHandle();
        }
        DropPending(p.entindex());
        ClearEffect(p.entindex());
    }
    return HOOK_CONTINUE;
}

bool CanHurt(CBasePlayer@ p)
{
    return p !is null && p.IsConnected() && p.IsAlive() && !p.GetObserver().IsObserver();
}

// Defer player damage until after the engine's current monster damage call.
// Coalesce pellets from one source, but never combine different attackers.
void QueueHit(CBaseEntity@ source, CBasePlayer@ p, float amount, int type)
{
    if (applying || amount <= 0 || !CanHurt(p)) return;
    CBaseEntity@ recipient = p;
    for (uint j = 0; j < pending.length(); ++j)
    {
        ReturnHit@ hit = pending[j];
        if (hit.type == type && hit.player.GetEntity() is recipient && hit.source.GetEntity() is source)
        {
            hit.amount += amount;
            return;
        }
    }
    ReturnHit@ queued = ReturnHit();
    queued.source = EHandle(source);
    queued.player = EHandle(p);
    queued.slot = p.entindex();
    queued.type = type;
    queued.amount = amount;
    pending.insertLast(queued);
}

void DeliverHits()
{
    if (pending.length() == 0 || applying) return;
    applying = true;
    while (pending.length() > 0)
    {
        const uint j = pending.length() - 1;
        ReturnHit@ hit = pending[j];
        pending.removeAt(j);
        CBasePlayer@ p = cast<CBasePlayer@>(hit.player.GetEntity());
        if (!CanHurt(p) || p.entindex() != hit.slot) continue;
        CBaseEntity@ source = hit.source.GetEntity();
        if (source is null) @source = g_EntityFuncs.Instance(0);
        if (source !is null) p.TakeDamage(source.pev, source.pev, hit.amount, hit.type);
    }
    applying = false;
}

float BlastAmount(float distance)
{
    if(element==3) distance*=0.5f;
    if (distance > BOMB_RADIUS) return 0.0f;
    return BOMB_CENTER - (BOMB_CENTER - BOMB_EDGE) * distance / BOMB_RADIUS;
}

void Detonate(CBaseEntity@ victim)
{
    const Vector centre = victim.Center();
    NetworkMessage fx(MSG_PVS, NetworkMessages::SVC_TEMPENTITY, centre);
    fx.WriteByte(TE_EXPLOSION);
    fx.WriteCoord(centre.x);
    fx.WriteCoord(centre.y);
    fx.WriteCoord(centre.z);
    fx.WriteShort(explosionSprite);
    fx.WriteByte(15);
    fx.WriteByte(20);
    fx.WriteByte(2 | 8); // additive sprite, no dynamic light or particles
    fx.End();
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (!CanHurt(p)) continue;
        const Vector end = p.Center();
        const float damage = BlastAmount((end - centre).Length());
        if (damage <= 0) continue;
        TraceResult wall;
        g_Utility.TraceLine(centre, end, ignore_monsters, victim.edict(), wall);
        if (wall.fStartSolid != 0 || wall.fAllSolid != 0 || wall.flFraction < 0.9999f) continue;
        QueueHit(victim, p, damage, DMG_BLAST);
    }
}

void MaintainHaste(Extra@ x, CBaseEntity@ e, float now)
{
    if (x.deadAt >= 0 || e is null || !e.IsAlive() || e.pev.framerate <= 0
        || (e.pev.flags & FL_FROZEN) != 0) return;
    CBaseMonster@ m = cast<CBaseMonster@>(e);
    if (m is null) return;
    // MoveExecute uses the animation playback rate for ground movement too.
    // Restore after a sequence change, never compound the movement multiplier.
    if (e.pev.framerate != HASTE_FACTOR) e.pev.framerate = HASTE_FACTOR;
    // Some NPCs also set an absolute gate in addition to animation events.
    const float gate = m.m_flNextAttack;
    if (gate > now && gate - now <= 30.0f && gate != x.lastGate)
    {
        m.m_flNextAttack = now + (gate - now) / HASTE_FACTOR;
        x.lastGate = m.m_flNextAttack;
    }
}

// Teleport uses the prey's horizontal facing. Reject walls, voids,
// occupied hulls, deep water and tall drops; never force a displacement.
bool WarpBehind(CBaseEntity@ e)
{
    CBasePlayer@ prey = null;
    float nearest = WARP_RANGE;
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (!CanHurt(p) || e.IRelationship(p, true) <= 0) continue;
        const float dist = (p.pev.origin - e.pev.origin).Length();
        if (dist > nearest) continue;
        TraceResult sight;
        g_Utility.TraceLine(e.Center(), p.Center(), ignore_monsters, e.edict(), sight);
        if (sight.fStartSolid != 0 || sight.fAllSolid != 0 || sight.flFraction < 1) continue;
        nearest = dist;
        @prey = p;
    }
    if (prey is null) return false;
    Vector f, r, u;
    g_EngineFuncs.AngleVectors(Vector(0,prey.pev.v_angle.y,0), f,r,u);
    const Vector start = prey.Center();
    const bool wide = e.pev.size.x > 32 || e.pev.size.y > 32;
    const HULL_NUMBER hull = wide ? large_hull : human_hull;
    for (int side = 0; side < 3; ++side)
    {
        const float offset = side == 0 ? 0.0f : (side == 1 ? 52.0f : -52.0f);
        const Vector back = start - f * 112.0f + r * offset;
        TraceResult tr;
        g_Utility.TraceLine(start, back, ignore_monsters, prey.edict(), tr);
        if (tr.fStartSolid != 0 || tr.fAllSolid != 0 || tr.flFraction < 1) continue;
        g_Utility.TraceLine(back, back - Vector(0,0,96), ignore_monsters, e.edict(), tr);
        if (tr.fStartSolid != 0 || tr.fAllSolid != 0 || tr.flFraction >= 1 || tr.vecPlaneNormal.z < 0.8f) continue;
        if (tr.pHit !is null)
        {
            CBaseEntity@ floor = g_EntityFuncs.Instance(tr.pHit);
            if (floor is null || floor.entindex() != 0) continue;
        }
        const Vector feet = tr.vecEndPos + Vector(0,0,2);
        const Vector pos = feet - Vector(0,0,e.pev.mins.z);
        const Vector centre = feet + Vector(0,0,wide ? 32 : 36);
        if (Nearest(pos) < 76.0f || g_EngineFuncs.PointContents(feet) != CONTENTS_EMPTY
            || g_EngineFuncs.PointContents(centre) != CONTENTS_EMPTY) continue;
        g_Utility.TraceHull(centre, centre, dont_ignore_monsters, hull, e.edict(), tr);
        if (tr.fStartSolid != 0 || tr.fAllSolid != 0 || tr.flFraction < 1) continue;
        e.pev.velocity = Vector(0,0,0);
        g_EntityFuncs.SetOrigin(e, pos);
        e.pev.angles.y = prey.pev.v_angle.y;
        return true;
    }
    return false;
}

void MaintainElite(Extra@ x, float now)
{
    if(x.auraUntil>0 && !x.elite && x.auraUntil<now && x.rebirth==0)
    {
        CBaseEntity@ prev=x.mob.GetEntity();
        if(prev !is null && prev.IsAlive())
        {prev.pev.framerate=1;prev.pev.rendermode=kRenderNormal;prev.pev.renderfx=0;}
        x.traits=0; x.auraUntil=0; x.lockUntil=0;
    }
    if ((!x.elite && x.auraUntil==0) || x.deadAt >= 0) return;
    CBaseEntity@ e = x.mob.GetEntity();
    if (e is null || !e.IsAlive()) return;
    if(now>=pulseAt) Pulse(x,e,now);
    if(x.rebirth>0) return;
    if (Has(x,HASTE) && !Has(x,47)) MaintainHaste(x, e, now);
    if (Has(x,REGEN) && now >= x.nextRegen)
    {
        HealMob(e, e.pev.max_health * (element==6?0.2f:0.1f));
        x.nextRegen = now + 1.0f;
    }
    if (Has(x,WARP) && now >= x.nextWarp && warpBudget > 0 && now >= pauseUntil)
    {
        --warpBudget;
        x.nextWarp = now + 5.0f;
        WarpBehind(e);
    }
}

void EliteTick()
{
    if (!ready || mode == 0) return;
    const float now = g_Engine.time;
    if(now>=pulseAt) FieldTick(now);
    PlayerEffects(now);
    DeliverHits();
    warpBudget = 1;
    for (uint j = 0; j < extras.length(); ++j) MaintainElite(extras[j], now);
    if(now>=pulseAt) pulseAt=now+0.25f;
}

void Describe(CBasePlayer@ p)
{
    Tell(p,"精英50% ×1.5 | 稀有15% ×3 | 史诗25% ×5");
    Tell(p,opt[12]?"传说8% ×10 | 神话2% ×50 | BOSS ×80":"传说10% ×10 | 神话关闭");
    Tell(p,"品质依次抽1/2/3/4/6/8条。娱乐默认关闭，词条菜单可逐项控制。");
}

void ListElites(CBasePlayer@ p)
{
    int count = 0;
    for (uint j = 0; j < extras.length(); ++j)
    {
        Extra@ x = extras[j];
        if (!x.elite || x.deadAt >= 0) continue;
        CBaseEntity@ e = x.mob.GetEntity();
        if (e is null || !e.IsAlive()) continue;
        ++count;
        string text = x.tag+EliteName(x.rank, x.traits, x.kind) + " HP " + int(e.pev.health) + "/" + int(e.pev.max_health);
        if (x.lockUntil > g_Engine.time) text += "  不屈中";
        if (x.fallen > 0) text += "  复仇+" + x.fallen * 10 + "%";
        if (count <= 5)
        {
            Tell(p,text);
            if(CountBits(x.traits)>6)
            {
                string rest="";
                int seenTraits=0;
                for(int t=1;t<=50;++t)
                {
                    if(!Has(x,t)) continue;
                    ++seenTraits;
                    if(seenTraits>6) rest+=" "+TRAIT_NAMES[t];
                    if(rest.Length()>99){Tell(p,rest);rest="";}
                }
                if(!rest.IsEmpty()) Tell(p,rest);
            }
        }
    }
    Tell(p, "存活精英 " + count + "，最多显示5只。输入 !farm traits 查看词条。");
}


void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("OpenAI Codex");
    g_Module.ScriptInfo.SetContactInfo("In4_Server / LightFarm");
    g_Hooks.RegisterHook(Hooks::Game::MapChange, @OnMapChange);
    g_Hooks.RegisterHook(Hooks::Monster::MonsterTakeDamage, @OnHit);
    g_Hooks.RegisterHook(Hooks::Monster::MonsterKilled, @OnKill);
    g_Hooks.RegisterHook(Hooks::Player::PlayerTakeDamage, @PlayerHit);
    g_Hooks.RegisterHook(Hooks::Player::PlayerKilled, @PlayerDied);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay, @OnChat);
    g_Hooks.RegisterHook(Hooks::Player::ClientPutInServer, @OnJoin);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect, @FreshLife);
    g_Hooks.RegisterHook(Hooks::Player::PlayerSpawn, @FreshLife);
    g_Hooks.RegisterHook(Hooks::Player::PlayerEnteredObserver, @FreshLife);
}

void StopFarmTimer()
{
    StopMenus();
    ready = false;
    if (farmTimer !is null && !farmTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(farmTimer);
    @farmTimer = null;
    if (eliteTimer !is null && !eliteTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(eliteTimer);
    @eliteTimer = null;
    if (g_in4FarmTimer !is null && !g_in4FarmTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_in4FarmTimer);
    @g_in4FarmTimer = null;
    ClearAllEffects();
    byIndex.resize(0);
    applying = false;
}

HookReturnCode OnMapChange(const string& in nextMap)
{
    StopFarmTimer();
    return HOOK_CONTINUE;
}

void ResetStats(int i)
{
    @threat[i]=null;
    kills[i] = 0;
}

void MapInit()
{
    StopFarmTimer(); // also covers repeated MapInit without a preceding MapChange
    LoadCombatConfig();
    sites.resize(0);
    siteCooldowns.resize(0);
    extras.resize(0);
    for (uint j = 0; j < recent.length(); ++j) recent[j] = EHandle();
    for (int i = 0; i <= 32; ++i) ResetStats(i);
    cursor = 0;
    seen = 0;
    produced = 0;
    if(mode==0) mode=previousMode;
    menuReady=true;
    opt[14]=false;
    ++revision;
    children = 0;
    ResetEvents();
    nextTry = 0;
    nextClean = 0;
    nextHit = 0;
    slowFrames = 0;
    pauseUntil = 0;
    const string map = string(g_Engine.mapname);
    if (map == "_server_start" || map == "-sp_campaign_portal") return;

    byIndex.resize(g_Engine.maxEntities);
    explosionSprite = g_Game.PrecacheModel("sprites/zerogxplode.spr");
    @eliteTimer = g_Scheduler.SetInterval("EliteTick", ELITE_STEP, g_Scheduler.REPEAT_INFINITE_TIMES);
    @farmTimer = g_Scheduler.SetInterval("FarmTick", TICK, g_Scheduler.REPEAT_INFINITE_TIMES);
    for (int i = 1; i <= 32; ++i) g_in4FarmReqSeq[i] = 0;
    g_lastExportedLfRev = -1;
    g_lastExportedBloodActive = false;
    g_lastExportedBloodLeft = -1;
    @g_in4FarmTimer = g_Scheduler.SetInterval("In4FarmPollAll", 0.25f, g_Scheduler.REPEAT_INFINITE_TIMES);
    ready = farmTimer !is null && eliteTimer !is null;
}

HookReturnCode OnJoin(CBasePlayer@ p)
{
    if(p is null || p.entindex()<1 || p.entindex()>32) return HOOK_CONTINUE;
    DropPending(p.entindex());
    ClearEffect(p.entindex());
    ResetStats(p.entindex());
    ClearThreat(p.entindex(),p);
    InvalidateMenu(p.entindex());
    return HOOK_CONTINUE;
}


void Tell(CBasePlayer@ p, const string& in text)
{
    g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[LightFarm] " + text + "\n");
}

int Living()
{
    int count = 0;
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p !is null && p.IsConnected() && p.IsAlive()) ++count;
    }
    return count;
}

int Limit(int players)
{
    if (players == 0 || mode == 0 || !ready) return 0;
    if (mode == 1) return 5;
    if (mode == 3) return players <= 2 ? 12 : (players <= 5 ? 18 : 24);
    return players <= 2 ? 8 : (players <= 5 ? 14 : 18);
}

int SiteMobQuota()
{
    return mode == 3 ? 5 : (mode == 2 ? 3 : 2);
}

int SiteQuotaCap()
{
    return mode == 3 ? 18 : (mode == 2 ? 12 : 6);
}

int SiteAliveLimit()
{
    return mode == 3 ? 9 : (mode == 2 ? 6 : 3);
}

bool HasOpenedSite(CBaseEntity@ m)
{
    if (m is null) return true;
    CustomKeyvalues@ kv = m.GetCustomKeyvalues();
    return kv !is null && kv.HasKeyvalue("$i_lf_seeded") && kv.GetKeyvalue("$i_lf_seeded").GetInteger() != 0;
}

void MarkOpenedSite(CBaseEntity@ m)
{
    if (m is null) return;
    CustomKeyvalues@ kv = m.GetCustomKeyvalues();
    if (kv !is null) kv.SetKeyvalue("$i_lf_seeded", 1);
}

bool InSiteCooldown(const Vector& in pos, float now)
{
    for (int i = int(siteCooldowns.length()) - 1; i >= 0; --i)
    {
        if (siteCooldowns[i].expires <= now)
        {
            siteCooldowns.removeAt(i);
            continue;
        }
        if ((siteCooldowns[i].pos - pos).Length() < SITE_COOLDOWN_RADIUS) return true;
    }
    return false;
}

void AddSiteCooldown(const Vector& in pos, float now)
{
    for (uint i = 0; i < siteCooldowns.length(); ++i)
    {
        if ((siteCooldowns[i].pos - pos).Length() < SITE_COOLDOWN_RADIUS)
        {
            siteCooldowns[i].expires = now + SITE_COOLDOWN_SECONDS;
            return;
        }
    }
    SiteCooldown@ cd = SiteCooldown();
    cd.pos = pos;
    cd.expires = now + SITE_COOLDOWN_SECONDS;
    if (siteCooldowns.length() >= MAX_COOLDOWNS)
    {
        uint oldest = 0;
        for (uint i = 1; i < siteCooldowns.length(); ++i)
            if (siteCooldowns[i].expires < siteCooldowns[oldest].expires) oldest = i;
        siteCooldowns.removeAt(oldest);
    }
    siteCooldowns.insertLast(cd);
}

int Active()
{
    int n = 0;
    for (uint i = 0; i < extras.length(); ++i)
    {
        CBaseEntity@ e = extras[i].mob.GetEntity();
        if (e !is null && e.IsAlive() && extras[i].deadAt < 0) ++n;
    }
    return n;
}

bool Eligible(CBaseEntity@ m)
{
    const int typeIndex = TYPES.find(m.GetClassname());
    if (typeIndex < 0 || string(m.pev.targetname) != "" || string(m.pev.target) != ""
        || (m.pev.spawnflags & (16 | 128 | 256)) != 0) return false;
    return string(m.pev.model) == "models/" + MODELS[typeIndex] + ".mdl";
}

void RecordSite(CBaseEntity@ m)
{
    if (HasOpenedSite(m)) return;
    MarkOpenedSite(m);
    const float now = g_Engine.time;
    const Vector pos = m.pev.origin;
    if (InSiteCooldown(pos, now)) return;
    const int perMob = SiteMobQuota();
    const int cap = SiteQuotaCap();
    for (uint i = 0; i < sites.length(); ++i)
    {
        if ((sites[i].pos - pos).Length() < SITE_MERGE_RADIUS)
        {
            const int room = cap - sites[i].granted;
            if (room <= 0) return;
            const int add = perMob < room ? perMob : room;
            sites[i].budget += add;
            sites[i].granted += add;
            sites[i].kind = m.GetClassname();
            sites[i].expires = now + SITE_SECONDS;
            return;
        }
    }
    Site@ s = Site();
    s.pos = pos;
    s.kind = m.GetClassname();
    s.expires = now + SITE_SECONDS;
    s.budget = perMob < cap ? perMob : cap;
    s.granted = s.budget;
    if (sites.length() >= MAX_SITES)
    {
        uint drop = 0;
        for (uint i = 1; i < sites.length(); ++i)
        {
            const bool aEmpty = sites[drop].budget <= 0;
            const bool bEmpty = sites[i].budget <= 0;
            if ((bEmpty && !aEmpty) || (aEmpty == bEmpty && sites[i].expires < sites[drop].expires))
                drop = i;
        }
        sites.removeAt(drop);
    }
    sites.insertLast(s);
    cursor = sites.length() - 1; // newly reached fights get first choice
}

// Only map-site observation is throttled. Every hit on a tracked elite
// must get its trait, including shotgun pellets and rapid multi-kills.
HookReturnCode OnHit(DamageInfo@ info)
{
    if (!ready || mode == 0 || info.flDamage <= 0) return HOOK_CONTINUE;
    ++damageCalls;
    CBaseEntity@ m = info.pVictim;
    if (m is null || m.IsPlayer() || !m.IsAlive()) return HOOK_CONTINUE;
    Extra@ x = Tracked(m);
    if (x !is null)
    {
        if (x.deadAt >= 0 || (!x.elite && x.auraUntil==0)) return HOOK_CONTINUE;
        const bool luke = info.pAttacker !is null && info.pAttacker.IsPlayer()
            && info.pInflictor !is null && info.pInflictor.GetClassname() == "weapon_357"
            && info.flDamage >= m.pev.health;
        if (!luke && x.lockUntil > g_Engine.time)
        {
            MarkDefense(m,4);
            info.flDamage = 0;
            return HOOK_CONTINUE;
        }
        Defense(x,m,info,luke);
        if (!luke && Has(x,HARD)) info.flDamage *= HARD_TAKEN;
        if (!luke && Has(x,DEFY) && x.lockUntil == 0 && info.flDamage >= m.pev.health)
        {
            x.lockUntil = g_Engine.time + 3.0f;
            info.flDamage = m.pev.health > 1.0f ? m.pev.health - 1.0f : 0.0f;
            CBasePlayer@ shooter = cast<CBasePlayer@>(info.pAttacker);
            if (CanHurt(shooter)) Tell(shooter, "不屈触发！精英锁血3秒。");
        }
        if(!luke) LastLife(x,m,info);
        if (Has(x,REFLECT) && !applying)
        {
            CBasePlayer@ shooter = cast<CBasePlayer@>(info.pAttacker);
            if (CanHurt(shooter) && !m.IsPlayerAlly() && m.IRelationship(shooter, true) > 0)
                QueueHit(m, shooter, info.flDamage * REFLECT_SHARE, DMG_GENERIC);
        }
        return HOOK_CONTINUE;
    }
    if (!opt[2] || g_Engine.time < nextHit) return HOOK_CONTINUE;
    CBaseEntity@ p = info.pAttacker;
    if (p is null || !p.IsPlayer() || !Eligible(m) || m.IsPlayerAlly() || m.IRelationship(p, true) <= 0)
        return HOOK_CONTINUE;
    if (HasOpenedSite(m)) return HOOK_CONTINUE;
    nextHit = g_Engine.time + 0.10f;
    RecordSite(m);
    return HOOK_CONTINUE;
}

void Reward(CBasePlayer@ p, bool elite)
{
    const int id = p.entindex();
    ++kills[id];
    if (!opt[1] || !p.IsAlive() || !elite) return;
    float rate=FarmRecovery(p);
    const float hp = 15.0f*rate;
    const float ap = 10.0f*rate;
    const float beforeHP = p.pev.health, beforeAP = p.pev.armorvalue;
    if (beforeHP < p.pev.max_health)
        p.pev.health = beforeHP + hp > p.pev.max_health ? p.pev.max_health : beforeHP + hp;
    if (beforeAP < 100.0f)
        p.pev.armorvalue = beforeAP + ap > 100.0f ? 100.0f : beforeAP + ap;
    Tell(p, "精英击杀  HP+" + int(p.pev.health - beforeHP)
            + "  AP+" + int(p.pev.armorvalue - beforeAP));
}

void WorldKill()
{
    if(opt[6] && ++world>=300){world=0;++bosses;Broadcast("300杀达成！下一只常规补怪为世界BOSS。");}
}

HookReturnCode OnKill(CBaseMonster@ m, CBaseEntity@ attacker, int gib)
{
    if (!ready || mode == 0 || m is null || m.IsPlayer()) return HOOK_CONTINUE;
    CBaseEntity@ victim = m;
    Extra@ own = Tracked(victim);
    if(own is null && !Ordinary(m,null))
    {
        CBasePlayer@ killer=cast<CBasePlayer@>(attacker);
        if(killer !is null && killer.IsConnected() && !m.IsPlayerAlly() && m.IRelationship(killer,true)>0
            && m.GetClassname()!="wm_snark") WorldKill();
        return HOOK_CONTINUE;
    }
    if (own !is null)
    {
        if (own.deadAt >= 0) return HOOK_CONTINUE;
        own.deadAt = g_Engine.time;
        DeathEvent(own,victim);
        if (!own.elite && !m.IsPlayerAlly()) Aura(m.pev.origin, true);
    }
    else
    {
        if (!Ordinary(m, null)) return HOOK_CONTINUE;
        for (uint i = 0; i < recent.length(); ++i)
            if (recent[i].GetEntity() is victim) return HOOK_CONTINUE;
        recent[seen % recent.length()] = EHandle(m);
        ++seen;
        Aura(m.pev.origin, true);
    }
    CBasePlayer@ p = cast<CBasePlayer@>(attacker);
    if (p is null || !p.IsConnected() || m.IsPlayerAlly() || m.IRelationship(p, true) <= 0)
        return HOOK_CONTINUE;
    WorldKill();
    if (own !is null)
    {
        // Finite wave: killing LightFarm spawns never extends site lifetime or quota.
        Reward(p, own.elite);
        return HOOK_CONTINUE;
    }
    if(opt[3]) RecordSite(m);
    Reward(p, false);
    return HOOK_CONTINUE;
}

float Nearest(const Vector& in pos)
{
    float dist = 1000000.0f;
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p is null || !p.IsConnected() || !p.IsAlive()) continue;
        const float d = (p.pev.origin - pos).Length();
        if (d < dist) dist = d;
    }
    return dist;
}

void Clean(bool all)
{
    if (all) {ClearAllEffects();fields.resize(0);}
    const float now = g_Engine.time;
    for (int i = int(extras.length()) - 1; i >= 0; --i)
    {
        Extra@ x = extras[i];
        CBaseEntity@ e = x.mob.GetEntity();
        if (e is null)
        {
            Forget(x);
            extras.removeAt(i);
            continue;
        }
        if (!e.IsAlive() && x.deadAt < 0) x.deadAt = now;
        if (!all && x.deadAt < 0 && Nearest(e.pev.origin) <= MAX_RANGE)
            x.nearTime = now;
        const bool expired = x.deadAt >= 0 ? now - x.deadAt >= CORPSE_SECONDS
            : (now - x.nearTime >= AWAY_SECONDS || now - x.born >= (x.rank>=5?180.0f:LIFE_SECONDS));
        if (!all && !expired) continue;
        // Only remove entities created and tracked by this plugin. Never call Killed().
        extras.removeAt(i);
        Retire(x,e);
    }
}

bool SpawnAt(Site@ s, Site@ parent = null)
{
    ++attempts;
    const Vector probe = s.pos + OFFSETS[s.offset];
    s.offset = (s.offset + 1) % OFFSETS.length();
    const Vector lift(0, 0, 24);
    TraceResult path;
    g_Utility.TraceLine(s.pos + lift, probe + lift, ignore_monsters, null, path);
    if (path.fStartSolid != 0 || path.fAllSolid != 0 || path.flFraction < 1) return false;

    // Require a static world floor, no water, and full standing clearance.
    TraceResult floorHit;
    g_Utility.TraceLine(probe + lift, probe - Vector(0,0,40),
                        ignore_monsters, null, floorHit);
    if (floorHit.fStartSolid != 0 || floorHit.fAllSolid != 0 || floorHit.flFraction >= 1
        || floorHit.vecPlaneNormal.z < 0.8f) return false;
    if (floorHit.pHit !is null)
    {
        CBaseEntity@ ground = g_EntityFuncs.Instance(floorHit.pHit);
        if (ground is null || ground.entindex() != 0) return false;
    }
    const Vector pos = floorHit.vecEndPos + Vector(0,0,2);
    if (g_EngineFuncs.PointContents(pos) != CONTENTS_EMPTY) return false;
    const float range = Nearest(pos);
    if (range < MIN_RANGE || range > MAX_RANGE) return false;
    const bool wide = s.kind == "monster_alien_grunt" || s.kind == "monster_bullchicken"
        || s.kind == "monster_shocktrooper" || s.kind == "monster_pitdrone";
    const Vector centre = pos + Vector(0,0,wide ? 32 : 36);
    const HULL_NUMBER hull = wide ? large_hull : human_hull;
    TraceResult box;
    g_Utility.TraceHull(centre, centre, dont_ignore_monsters, hull, null, box);
    if (box.fStartSolid != 0 || box.fAllSolid != 0 || box.flFraction < 1) return false;

    dictionary kv = {
        { "origin", "" + pos.x + " " + pos.y + " " + pos.z },
        { "is_not_revivable", "1" }
    };
    if (s.kind == "monster_shocktrooper") kv.set("spawnflags", "1024"); // no shockroach
    if (s.kind == "monster_alien_grunt") kv.set("weapons", "1"); // no snarks
    if (s.kind == "monster_human_grunt" || s.kind == "monster_male_assassin")
        kv.set("weapons", "1"); // MP5, no grenades
    const bool normal=parent is null && opt[0];
    const bool boss=normal && opt[6] && bosses>0;
    const int hunt=normal && !boss ? HunterFor(pos):0;
    const bool wave=normal && !boss && hunt==0 && opt[11] && chaos>0;
    const bool blood=normal && opt[4] && g_Engine.time<bloodEnd && bloodLeft>0;
    const bool gold=normal && !boss && hunt==0 && !wave && opt[8] && Math.RandomLong(1,100)<=3;
    const bool selected=normal && (boss || hunt>0 || wave || blood || gold || (ELITE_EVERY>0 && (produced+1)%ELITE_EVERY==0));
    int rank=selected?QualityFor(Math.RandomLong(1,100)):0;
    if(blood && rank<2) rank=2;
    if(wave) rank=rank>=4?4:3;
    if(hunt>0) rank=4;
    if(boss) rank=6;
    const int count=wave && rank<5 ? Math.RandomLong(3,5):Slots(rank);
    const uint64 mask=Grow(0,count,rank>=5);
    string prefix=boss?"":(hunt>0?"悬赏 ":(gold?"宝藏 ":(wave?"混沌 ":"")));
    if(selected) kv.set("displayname",prefix+EliteName(rank,mask,s.kind));
    CBaseEntity@ e = g_EntityFuncs.CreateEntity(s.kind, kv, true);
    if (e is null) return false;
    if (!e.IsAlive() || e.IsPlayerAlly() || e.entindex() <= 0 || e.entindex() >= int(byIndex.length()))
    {
        g_EntityFuncs.Remove(e);
        return false;
    }
    Extra@ x = Extra();
    x.mob = EHandle(e);
    if (parent is null) @x.site = s;
    else @x.site = parent;
    x.kind = s.kind;
    x.isSplit = parent !is null;
    x.born = g_Engine.time;
    x.nearTime = x.born;
    if (parent is null)
    {
        ++produced;
        if (s.budget > 0) --s.budget;
    }
    else ++children;
    x.elite = selected;
    x.rank = rank;
    x.tag=prefix; x.evolve=x.born+10; x.judge=x.born+12;
    if(boss){--bosses;Broadcast("世界BOSS降临！80倍生命、8个词条。");}
    if(hunt>0){--hunts[hunt];x.hunter=EHandle(g_PlayerFuncs.FindPlayerByIndex(hunt));}
    if(wave) --chaos;
    if(blood && bloodLeft>0) --bloodLeft;
    if(gold)
    {
        x.treasure=true; e.GetCustomKeyvalues().SetKeyvalue("$i_lf_gold",1);
        Broadcast("金色宝藏怪出现，击杀额外获得30点专精经验！");
    }
    if(normal && opt[11] && chaos==0 && !wave && Math.RandomLong(1,200)==1)
    {chaos=10;Broadcast("混沌怪潮！接下来10只常规补怪强化。");}
    x.traits = mask;
    x.nextRegen = x.born + 1.0f;
    x.nextWarp = x.born + 5.0f;
    x.index = e.entindex();
    @byIndex[x.index] = x;
    if (x.elite)
    {
        e.pev.health *= HealthScale(rank);
        e.pev.max_health = e.pev.health;
        e.pev.renderfx = 19; // GoldSrc glow shell
        e.pev.rendercolor = gold?Vector(255,240,30):QualityColor(rank);
        PublishFarmFX(x,e);
        e.GetCustomKeyvalues().SetKeyvalue("$i_lf_rank",rank); // real quality 1~6, readers prefer this over glow color
        if (Has(x,HASTE)) MaintainHaste(x, e, g_Engine.time);
        e.pev.renderamt = 6;
    }
    extras.insertLast(x);
    return true;
}

void AddSplit(Extra@ parent, CBaseEntity@ e)
{
    if (parent is null || parent.isSplit || splits.length() >= MAX_SPLITS) return;
    SplitJob@ job = SplitJob();
    @job.parent = parent.site;
    @job.anchor = Site();
    job.anchor.kind = parent.kind;
    job.anchor.pos = e.pev.origin;
    job.anchor.expires = g_Engine.time + SPLIT_TTL;
    splits.insertLast(job);
}

int AtSite(Site@ site)
{
    int count = 0;
    for (uint i = 0; i < extras.length(); ++i)
        if (extras[i].site is site && extras[i].deadAt < 0) ++count;
    return count;
}

int SplitWave(int budget, int perSite, float now)
{
    int attempts = 0;
    int created = 0;
    // Try up to four positions across all waiting families. Give the
    // surviving children first claim on both slots of a normal wave.
    uint visits = 0;
    const uint maxVisits = splits.length() + 4;
    while (splits.length() > 0 && created < budget && attempts < 4 && visits < maxVisits)
    {
        ++visits;
        SplitJob@ job = splits[0];
        splits.removeAt(0);
        if (job.anchor.expires <= now) continue;
        if (AtSite(job.parent) < perSite && Nearest(job.anchor.pos) <= MAX_RANGE)
        {
            ++attempts;
            if (SpawnAt(job.anchor, job.parent))
            {
                --job.left;
                ++created;
            }
        }
        if (job.left > 0) splits.insertLast(job);
    }
    return created;
}

int BatchSize(int players)
{
    const int room = Limit(players) - Active();
    if (room <= 0 || extras.length() >= MAX_TRACKED) return 0;
    if (mode == 1 || room == 1 || extras.length() + 1 >= MAX_TRACKED) return 1;
    return 2;
}

void FarmTick()
{
    if (!ready || mode == 0) return;
    const float now = g_Engine.time;
    Events(now);
    for (int q = int(splits.length()) - 1; q >= 0; --q)
        if (splits[q].anchor.expires <= now) splits.removeAt(q);
    for (int c = int(siteCooldowns.length()) - 1; c >= 0; --c)
        if (siteCooldowns[c].expires <= now) siteCooldowns.removeAt(c);
    if (sites.length() == 0 && extras.length() == 0 && splits.length() == 0) return;
    const int players = Living();
    if (players == 0)
    {
        Clean(true);
        sites.resize(0);
        siteCooldowns.resize(0);
        return;
    }
    if (now >= nextClean)
    {
        Clean(false);
        nextClean = now + 0.5f;
    }
    const int siteCap = SiteQuotaCap();
    for (int i = int(sites.length()) - 1; i >= 0; --i)
    {
        if (sites[i].budget <= 0 && sites[i].granted >= siteCap)
        {
            AddSiteCooldown(sites[i].pos, now);
            sites.removeAt(i);
        }
        else if (sites[i].expires <= now)
        {
            sites.removeAt(i);
        }
    }

    // Coarse game-frame guard, not an OS CPU or memory monitor.
    if (g_Engine.frametime >= 0.05f) ++slowFrames;
    else slowFrames = 0;
    if (slowFrames >= 4) pauseUntil = now + 5.0f;
    if ((sites.length() == 0 && splits.length() == 0) || now < pauseUntil || now < nextTry) return;
    Fuse(now);
    int budget = BatchSize(players);
    if (budget == 0) return;

    if (g_EngineFuncs.NumberOfEntities() + budget >= g_Engine.maxEntities * 0.80f)
    {
        pauseUntil = now + 5.0f;
        return;
    }
    // One global budget per pass. No accumulated credit after a stall.
    const int perSite = SiteAliveLimit();
    int probes = 8;
    if (splits.length() > 0)
    {
        const int used = SplitWave(budget, perSite, now);
        probes -= 4;
        budget -= used;
        if (used > 0) nextTry = now + (mode == 3 ? TICK : (mode == 1 ? LOW_SECONDS : NORMAL_SECONDS));
    }
    for (uint n = 0; n < sites.length() && budget > 0 && probes > 0; ++n)
    {
        cursor %= sites.length();
        Site@ s = sites[cursor];
        ++cursor;
        if (s.budget <= 0 || Nearest(s.pos) > MAX_RANGE + 180.0f) continue;
        int localCount = 0;
        for (uint j = 0; j < extras.length(); ++j)
            if (extras[j].site is s && extras[j].deadAt < 0) ++localCount;
        for (int k = 0; k < 4 && budget > 0 && probes > 0 && localCount < perSite && s.budget > 0; ++k)
        {
            --probes;
            if (!SpawnAt(s)) continue;
            ++localCount;
            --budget;
            nextTry = now + (mode == 3 ? TICK : (mode == 1 ? LOW_SECONDS : NORMAL_SECONDS));
        }
    }
}

array<CTextMenu@> menus(33);
array<int> pages(33,0), stamps(33,0);
int revision=1;
bool AdminOK(CBasePlayer@ p)
{
    return p !is null && p.IsConnected() && p.entindex()>=1 && p.entindex()<=32 && g_PlayerFuncs.AdminLevel(p)>=ADMIN_YES;
}
void CloseMenu(int i)
{
    if(i<1 || i>32) return;
    CTextMenu@ old=menus[i];
    @menus[i]=null;
    stamps[i]=0;
    if(old !is null && old.IsRegistered()) old.Unregister();
}
// Never unregister or rebuild a native menu on its selection stack.
// At most one pending timer per slot. Only copy values across engine callbacks.
class FarmRequest
{
    EHandle owner;
    int page=0, row=-1, stamp=0;
    string key, value;
}
bool menuReady=false;
array<FarmRequest@> requests(33);
array<CScheduledFunction@> menuJobs(33);
array<int> generation(33,0);

void StopMenus()
{
    menuReady=false;
    for(int id=1;id<=32;++id)
    {
        ++generation[id];
        @requests[id]=null;
        if(menuJobs[id] !is null && !menuJobs[id].HasBeenRemoved())
            g_Scheduler.RemoveTimer(menuJobs[id]);
        @menuJobs[id]=null;
        CloseMenu(id);
    }
}
void ScheduleMenu(int id,FarmRequest@ job)
{
    ++generation[id];
    @requests[id]=job;
    @menuJobs[id]=g_Scheduler.SetTimeout("RunFarmMenu",0.05f,id,generation[id]);
    if(menuJobs[id] is null) @requests[id]=null;
}
void InvalidateMenu(int id)
{
    if(!menuReady || id<1 || id>32) return;
    // Convert any already scheduled action to cleanup only.
    @requests[id]=null;
    if(menus[id] !is null && menuJobs[id] is null) ScheduleMenu(id,null);
}
void RunFarmMenu(int id,int token)
{
    if(!menuReady || id<1 || id>32 || generation[id]!=token || menuJobs[id] is null) return;
    FarmRequest@ job=requests[id];
    @requests[id]=null;
    @menuJobs[id]=null;
    CloseMenu(id);
    if(job is null || generation[id]!=token) return;
    CBasePlayer@ p=cast<CBasePlayer@>(job.owner.GetEntity());
    if(!AdminOK(p) || p.entindex()!=id) return;
    if(job.row<0) RunFarmCommand(p,job.key,job.value);
    else if(job.stamp!=revision)
    {
        Tell(p,"设置已变化，菜单已刷新。");
        Panel(p,0);
    }
    else ApplyChoice(p,job.page,job.row);
}

void ClearThreat(int i,CBasePlayer@ p)
{
    @threat[i]=null;
    if(effects[i] !is null){effects[i].pressure=false; effects[i].pierce=0;}
    if(p is null) return;
    CustomKeyvalues@ kv=p.GetCustomKeyvalues();
    if(kv is null) return;
    kv.SetKeyvalue("$i_lf_pressure",0);
    kv.SetKeyvalue("$i_lf_rookie",0);
}
void ClearDifficulty()
{
    for(int i=1;i<=g_Engine.maxClients && i<=32;++i)
        ClearThreat(i,g_PlayerFuncs.FindPlayerByIndex(i));
}
void ClearFarm()
{
    ClearDifficulty();
    sites.resize(0); siteCooldowns.resize(0); cursor=0; Clean(true); ResetEvents();
    nextTry=0; nextHit=0; nextClean=0; pauseUntil=0; slowFrames=0;
}
void SwitchMode(int n)
{
    if(n==0)
    {
        if(mode!=0) previousMode=mode;
        mode=0; ClearFarm();
        if(farmTimer !is null && !farmTimer.HasBeenRemoved()) g_Scheduler.RemoveTimer(farmTimer);
        if(eliteTimer !is null && !eliteTimer.HasBeenRemoved()) g_Scheduler.RemoveTimer(eliteTimer);
        @farmTimer=null; @eliteTimer=null;
    }
    else
    {
        if(mode==0 && ready)
        {
            ResetEvents();
            @farmTimer=g_Scheduler.SetInterval("FarmTick",TICK,g_Scheduler.REPEAT_INFINITE_TIMES);
            @eliteTimer=g_Scheduler.SetInterval("EliteTick",ELITE_STEP,g_Scheduler.REPEAT_INFINITE_TIMES);
        }
        mode=n; previousMode=n;
        const int cap=SiteQuotaCap();
        for(uint i=0;i<sites.length();++i)
        {
            int spawned=sites[i].granted-sites[i].budget;
            int maxRem=cap-spawned;
            if(maxRem<0) maxRem=0;
            if(sites[i].budget>maxRem) sites[i].budget=maxRem;
        }
    }
}
int Sweep(CBasePlayer@ p)
{
    int n=Active();
    // Snapshot only non-Farm enemies before retiring tracked entities.
    array<EHandle> victims;
    for(int i=g_Engine.maxClients+1;i<g_Engine.maxEntities;++i)
    {
        CBaseEntity@ e=g_EntityFuncs.Instance(i);
        if(e is null || Tracked(e) !is null || e.IsPlayer() || !e.IsMonster() || !e.IsAlive() || e.IsPlayerAlly()
            || e.GetClassname()=="wm_snark" || e.IRelationship(p,true)<=0) continue;
        victims.insertLast(EHandle(e));
    }
    SwitchMode(0);
    for(uint j=0;j<victims.length();++j)
    {
        CBaseEntity@ victim=victims[j].GetEntity();
        if(victim is null || !victim.IsAlive() || victim.IsPlayerAlly()) continue;
        g_EntityFuncs.Remove(victim); ++n;
    }
    return n;
}
string Flag(bool yes)
{
    return yes?"\\y[开] \\w":"\\r[关] \\w";
}
string ModeName()
{
    if(!ready) return "本图禁用";
    if(mode==0) return "暂停";
    return mode==1?"低负载":(mode==2?"标准":"狂潮");
}
void Panel(CBasePlayer@ p,int page)
{
    if(!AdminOK(p)) return;
    const int id=p.entindex();
    CTextMenu@ m=CTextMenu(@SelectFarm);
    if(m is null){Tell(p,"创建菜单失败。");return;}
    @menus[id]=m; pages[id]=page; stamps[id]=revision;
    string title="Farm 管理 · "+ModeName();
    if(page==0)
    {
        m.AddItem(Flag(mode!=0 && ready)+"总开关 (关停清场)");
        m.AddItem("刷怪模式 / 难度 >");
        m.AddItem("玩法开关 >");
        m.AddItem("新怪词条 >");
        m.AddItem("负载与状态 >");
        m.AddItem("\\y一键清除 Farm 怪");
        m.AddItem("\\r清全图敌怪并暂停 >");
    }
    else if(page==1)
    {
        title="刷怪模式";
        m.AddItem(Flag(mode==1)+"低负载");
        m.AddItem(Flag(mode==2)+"标准");
        m.AddItem(Flag(mode==3)+"狂潮");
        m.AddItem("查看存活精英");
        m.AddItem("查看品质与词条");
        m.AddItem(Flag(tuned)+"怪物难度 >");
        m.AddItem("返回管理");
    }
    else if(page>=2 && page<=4)
    {
        title="玩法开关 "+(page-1)+"/3 · "+ModeName();
        for(int j=0;j<5;++j)
        {
            int n=(page-2)*5+j;
            m.AddItem(Flag(opt[n])+features[n]);
        }
        m.AddItem(page==4?"第一页 >":"下一页 >");
        m.AddItem("返回管理");
    }
    else if(page>=5 && page<=14)
    {
        title="新怪词条 "+(page-4)+"/10";
        for(int j=1;j<=5;++j)
        {
            int n=(page-5)*5+j;
            string prefix=n>=46 && !opt[14]?"\\d[娱乐关] ":Flag(Allowed(n));
            m.AddItem(prefix+TRAIT_NAMES[n]);
        }
        m.AddItem(page==14?"第一页 >":"下一页 >");
        m.AddItem("返回分类");
    }
    else if(page==17)
    {
        title="新怪词条 · 分类";
        m.AddItem("基础 1-14");
        m.AddItem("战斗 15-22");
        m.AddItem("武器克制 23-30");
        m.AddItem("死亡 31-36");
        m.AddItem("神话 37-45");
        m.AddItem(Flag(opt[14])+"娱乐 46-50");
        m.AddItem("返回管理");
    }
    else if(page==18)
    {
        title="难度 1/2 "+(tuned && mode!=0?"生效":"暂停");
        array<string> labels={"动态伤害","品质成长","倍率与单击上限","集火保护","战斗压力","精英破甲"};
        for(int i=0;i<6;++i) m.AddItem(Flag(tuning[i])+labels[i]);
        m.AddItem("下一页 >");
    }
    else if(page==19)
    {
        title="难度 2/2 "+(tuned && mode!=0?"生效":"暂停");
        m.AddItem(Flag(tuning[6])+"新手保护");
        m.AddItem("全局系数 "+farmPercent+"%");
        m.AddItem("查看玩家难度 >");
        m.AddItem("最近伤害 >");
        m.AddItem("恢复推荐设置并开启");
        m.AddItem(tuned?"还原旧版伤害":"重新启用调整");
        m.AddItem("返回管理");
    }
    else if(page>=20 && page<=33)
    {
        bool recentHits=page>=27;
        int part=(page-20)%7;
        title=(recentHits?"最近30秒 原值>调整":"血甲 / 动态倍率")+" "+(part+1)+"/7";
        for(int i=part*5+1;i<=part*5+5 && i<=32;++i)
        {
            CBasePlayer@ q=i<=g_Engine.maxClients?g_PlayerFuncs.FindPlayerByIndex(i):null;
            string line="#"+i+" ";
            if(q is null || !q.IsConnected()) line+="-";
            else if(recentHits)
            {
                Threat@ t=threat[i];
                if(t is null || g_Engine.time-t.stamp>30 || t.stamp<0) line+="暂无";
                else line+=QUALITY[t.rank]+" "+int(t.base)+">"+int(t.result)+" "+int(g_Engine.time-t.stamp)+"秒前";
            }
            else
            {
                float power=FarmPower(q);
                int rate=tuned && mode!=0 && tuning[0]?int(100.5f+100*FarmGrowth(power)):100;
                line+=""+int(power)+" / "+rate+"% 回复"+int(100*FarmRecovery(q)+0.5f)+"%";
            }
            m.AddItem(line);
        }
        if(part==6){m.AddItem("-");m.AddItem("-");m.AddItem("-");}
        m.AddItem(part==6?"第一页 >":"下一页 >");
        m.AddItem("返回难度");
    }
    else if(page==15)
    {
        title="实时负载 · "+ModeName();
        int total=g_EngineFuncs.NumberOfEntities();
        int tracked=int(extras.length());
        int live=Active();
        m.AddItem("活怪 "+live+"/"+Limit(Living())+"  跟踪 "+tracked+"/"+MAX_TRACKED);
        m.AddItem("实体 "+total+"/"+g_Engine.maxEntities+"  Farm占 "+(total>0?tracked*1000/total:0)+"‰");
        m.AddItem("每秒补 "+perSpawn+"  试点 "+perProbe);
        m.AddItem("每秒巡检 "+perUpdate+"  伤害 "+perHit);
        m.AddItem("全服峰值帧 "+int(lastPeak*1000)+"ms");
        m.AddItem("刷新 / 详细状态");
        m.AddItem("返回管理");
    }
    else
    {
        title="警告 · 可能中断剧情";
        m.AddItem("取消，返回管理");
        m.AddItem("\\r确认清全图敌怪并暂停");
    }
    m.SetTitle("\\y=== "+title+" ===\\w\n");
    if(!m.Register()){CloseMenu(id);Tell(p,"菜单注册失败，请重试。");return;}
    m.Open(45,0,p);
}
void Status(CBasePlayer@ p)
{
    int siteRem=0;
    for(uint i=0;i<sites.length();++i) siteRem+=sites[i].budget;
    Tell(p,ModeName()+" | 刷怪点 "+sites.length()+"(余"+siteRem+") | 冷却区 "+siteCooldowns.length()+" | 待分裂 "+splits.length()+" | 区域 "+fields.length()+" | 待伤害 "+pending.length());
    Tell(p,"BOSS进度 "+world+"/300 | 待刷 "+bosses+" | 混沌剩余 "+chaos+" | 灾变 "+(element>0?TRAIT_NAMES[element]:"无"));
    Tell(p,"血月 "+(bloodEnd>g_Engine.time && bloodLeft>0?"进行中(余"+bloodLeft+")":"未触发")+" | 保护 "+(pauseUntil>g_Engine.time?"暂停补怪":"正常")+" | CPU、内存需在主机查看");
}
void SelectFarm(CTextMenu@ m,CBasePlayer@ p,int pg,const CTextMenuItem@ item)
{
    if(!AdminOK(p) || m is null || item is null) return;
    int id=p.entindex();
    if(!menuReady || menus[id] !is m || menuJobs[id] !is null) return;
    int page=pages[id], row=-1;
    for(uint i=0;i<m.GetItemCount();++i) if(m.GetItem(i) is item) row=int(i);
    if(row<0 || row>6 || page<0 || page>33) return;
    FarmRequest@ job=FarmRequest();
    job.owner=EHandle(p);
    job.page=page; job.row=row; job.stamp=stamps[id];
    ScheduleMenu(id,job);
}
void ApplyChoice(CBasePlayer@ p,int page,int row)
{
    if(page==0)
    {
        if(row==0){SwitchMode(mode==0?previousMode:0);++revision;}
        if(row==1) page=1;
        if(row==2) page=2;
        if(row==3) page=17;
        if(row==4) page=15;
        if(row==5){ClearFarm();++revision;Tell(p,"Farm 怪物、刷怪点和待处理效果已清空。");}
        if(row==6) page=16;
    }
    else if(page==1)
    {
        if(row<3){SwitchMode(row+1);++revision;}
        if(row==3) ListElites(p);
        if(row==4) Describe(p);
        if(row==5) page=18;
        if(row==6) page=0;
    }
    else if(page>=2 && page<=14)
    {
        if(row==6) page=page>=5?17:0;
        else if(row==5) page=page==4?2:(page==14?5:page+1);
        else if(page<=4)
        {
            int n=(page-2)*5+row;
            opt[n]=!opt[n]; ++revision;
            if(n==4){bloodEnd=0;bloodLeft=0;bloodAt=g_Engine.time+300;}
            if(n==6){world=0;bosses=0;}
            if(n==9) for(int j=1;j<=32;++j) hunts[j]=0;
            if(n==10){element=0;changeAt=g_Engine.time+60;}
            if(n==11) chaos=0;
            Tell(p,features[n]+(opt[n]?" 已开":" 已关")+"，已生成的怪保留原词条。");
        }
        else
        {
            int n=(page-5)*5+row+1;
            if(n>=46 && !opt[14]) Tell(p,"请先开启娱乐词条。");
            else {disabled^=Bit(n);++revision;}
        }
    }
    else if(page==17)
    {
        array<int> nav={5,7,9,11,12,14,0};
        page=nav[row];
    }
    else if(page==18 || page==19)
    {
        if(page==18 && row==6) page=19;
        else if(page==19 && row==6) page=0;
        else if(page==19 && row==2) page=20;
        else if(page==19 && row==3) page=27;
        else
        {
            if(page==18) tuning[row]=!tuning[row];
            else if(row==0) tuning[6]=!tuning[6];
            else if(row==1) farmPercent=farmPercent>=120?80:farmPercent+10;
            else if(row==4)
            {
                for(int i=0;i<7;++i) tuning[i]=i!=5;
                farmPercent=100; tuned=true;
            }
            else if(row==5) tuned=!tuned;
            ClearDifficulty();
            ++revision;
        }
    }
    else if(page>=20 && page<=33)
    {
        if(row==6) page=19;
        else if(row==5) page=(page==26 || page==33)?page-6:page+1;
    }
    else if(page==15)
    {
        if(row==6) page=0;
        else Status(p);
    }
    else
    {
        if(row==1){int count=Sweep(p);++revision;Tell(p,"已暂停，清理敌怪 "+count);}
        page=0;
    }
    Panel(p,page);
}
// ==================== In4Bridge v6 Admin !farm 纯整型 IPC（零 $s_*，双重 AdminOK 鉴权） ====================
CScheduledFunction@ g_in4FarmTimer = null;
array<int> g_in4FarmReqSeq(33, 0);
array<int> g_in4FarmAckSeq(33, 0);
int g_webLfTick = 0;
const string WEB_LF_ADMIN_FILE = "scripts/plugins/store/web_lf_admin.txt";
const string WEB_LF_STATE_FILE = "scripts/plugins/store/web_lf_state.json";
string g_lastLfAdminId = "";
int g_lastExportedLfRev = -1;
bool g_lastExportedBloodActive = false;
int g_lastExportedBloodLeft = -1;

string SafeJsonMapName(const string &in raw)
{
    string outStr = "";
    for (uint i = 0; i < raw.Length() && i < 64; ++i)
    {
        uint8 c = raw[i];
        bool ok = (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')
               || (c >= '0' && c <= '9') || c == '_' || c == '-';
        if (ok) outStr += raw.SubString(i, 1);
    }
    return outStr;
}

void ExportWebLfState()
{
    const bool bloodActive = (bloodEnd > g_Engine.time && bloodLeft > 0);
    int bLeftSec = 0;
    if (bloodActive)
    {
        float rem = bloodEnd - g_Engine.time;
        bLeftSec = int(rem + 0.99f);
        if (bLeftSec < 0) bLeftSec = 0;
    }
    const int bElites = bloodActive ? bloodLeft : 0;

    int optMask = 0;
    for (int i = 0; i < 15; ++i) if (opt[i]) optMask |= (1 << i);
    int tuneMask = 0;
    for (int i = 0; i < 7; ++i) if (tuning[i]) tuneMask |= (1 << i);

    string disArr = "[";
    bool first = true;
    for (int n = 1; n <= TRAIT_COUNT; ++n)
    {
        if ((disabled & Bit(n)) != 0)
        {
            if (!first) disArr += ",";
            disArr += string(n);
            first = false;
        }
    }
    disArr += "]";

    string js = "{\"mode\":" + mode
        + ",\"ready\":" + (ready ? "true" : "false")
        + ",\"tuned\":" + (tuned ? "true" : "false")
        + ",\"pct\":" + farmPercent
        + ",\"opt_mask\":" + optMask
        + ",\"tune_mask\":" + tuneMask
        + ",\"traits_disabled\":" + disArr
        + ",\"blood_active\":" + (bloodActive ? "true" : "false")
        + ",\"blood_left\":" + bLeftSec
        + ",\"blood_elites\":" + bElites
        + ",\"combat_dmg_mult\":" + FormatMultX100(g_combatDmgMult)
        + ",\"combat_newbie_exempt\":" + (g_combatNewbieExempt ? "true" : "false")
        + ",\"combat_relax_caps\":" + (g_combatRelaxCaps ? "true" : "false")
        + ",\"combat_armor_pierce\":" + (g_combatArmorPierce ? "true" : "false")
        + ",\"revision\":" + revision
        + ",\"map\":\"" + SafeJsonMapName(string(g_Engine.mapname)) + "\"}\n";

    File@ wf = g_FileSystem.OpenFile(WEB_LF_STATE_FILE, OpenFile::WRITE);
    if (wf is null || !wf.IsOpen()) return;
    wf.Write(js);
    wf.Close();

    g_lastExportedLfRev = revision;
    g_lastExportedBloodActive = bloodActive;
    g_lastExportedBloodLeft = bElites;
}

void PollWebLfAdmin()
{
    File@ f = g_FileSystem.OpenFile(WEB_LF_ADMIN_FILE, OpenFile::READ);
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

    File@ cf = g_FileSystem.OpenFile(WEB_LF_ADMIN_FILE, OpenFile::WRITE);
    if (cf !is null && cf.IsOpen()) cf.Close();

    for (uint i = 0; i < lines.length(); ++i)
    {
        array<string>@ parts = lines[i].Split("|");
        if (parts.length() < 2) continue;
        string op = parts[0];
        string rid = parts[1];
        if (rid.IsEmpty() || rid == g_lastLfAdminId) continue;
        g_lastLfAdminId = rid;

        if (op == "MODE" && parts.length() >= 3)
        {
            int m = atoi(parts[2]);
            if (m >= 0 && m <= 3)
            {
                SwitchMode(m); ++revision;
                Broadcast("[管理台] 刷怪模式已切换。");
            }
        }
        else if (op == "OPT" && parts.length() >= 4)
        {
            int idx = atoi(parts[2]);
            bool val = (parts[3] == "1");
            if (idx >= 0 && idx < 15)
            {
                opt[idx] = val; ++revision;
                if (idx == 4 && !val) { bloodEnd = 0; bloodLeft = 0; bloodAt = g_Engine.time + 300; }
                if (idx == 6 && !val) { world = 0; bosses = 0; }
                if (idx == 9 && !val) for (int j = 1; j <= 32; ++j) hunts[j] = 0;
                if (idx == 10 && !val) { element = 0; changeAt = g_Engine.time + 60; }
                if (idx == 11 && !val) chaos = 0;
            }
        }
        else if (op == "BLOOD")
        {
            opt[4] = true;
            bloodAt = g_Engine.time + 300;
            bloodEnd = g_Engine.time + 30;
            bloodLeft = BLOOD_MAX_ELITES;
            ++revision;
            Broadcast("[管理台] 血月降临！30秒内最多" + BLOOD_MAX_ELITES + "只常规补怪至少稀有。");
        }
        else if (op == "CLEAR")
        {
            ClearFarm(); ++revision;
            Broadcast("[管理台] 已清空当前暗黑怪潮与刷怪点。");
        }
        else if (op == "SWEEP")
        {
            CBasePlayer@ refP = null;
            for (int j = 1; j <= g_Engine.maxClients; ++j)
            {
                CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
                if (q !is null && q.IsConnected()) { @refP = q; break; }
            }
            int count = (refP !is null) ? Sweep(refP) : Active();
            if (refP is null) { SwitchMode(0); ClearFarm(); }
            ++revision;
            Broadcast("[管理台] 已暂停刷怪并清理敌怪 " + count + " 只。");
        }
        else if (op == "TUNE" && parts.length() >= 4)
        {
            int idx = atoi(parts[2]);
            bool val = (parts[3] == "1");
            if (idx >= 0 && idx < 7)
            {
                tuning[idx] = val;
                if (idx == 5) { g_combatArmorPierce = val; SaveCombatConfig(); }
                ClearDifficulty(); ++revision;
                Broadcast("[管理台] LightFarm 难度选项 #" + idx + " 已" + (val ? "开启" : "关闭") + "。");
            }
        }
        else if (op == "TUNED" && parts.length() >= 3)
        {
            tuned = (parts[2] == "1"); ClearDifficulty(); ++revision;
            Broadcast("[管理台] LightFarm 动态难度调整已" + (tuned ? "启用" : "还原旧版伤害") + "。");
        }
        else if (op == "PCT" && parts.length() >= 3)
        {
            int pct = atoi(parts[2]);
            if (pct < 80) pct = 80;
            if (pct > 120) pct = 120;
            farmPercent = (pct / 10) * 10;
            ClearDifficulty(); ++revision;
            Broadcast("[管理台] LightFarm 全局系数已设为 " + farmPercent + "%。");
        }
        else if (op == "TUNE_RESET")
        {
            for (int k = 0; k < 7; ++k) tuning[k] = (k != 5);
            g_combatArmorPierce = false; SaveCombatConfig();
            farmPercent = 100; tuned = true; ClearDifficulty(); ++revision;
            Broadcast("[管理台] LightFarm 难度设置已恢复推荐值并开启。");
        }
        else if (op == "TRAIT" && parts.length() >= 4)
        {
            int tid = atoi(parts[2]);
            bool enable = (parts[3] == "1");
            if (tid >= 1 && tid <= TRAIT_COUNT)
            {
                if (enable) disabled &= ~Bit(tid);
                else disabled |= Bit(tid);
                ++revision;
                Broadcast("[管理台] 精英词条 [" + TRAIT_NAMES[tid] + "] 已" + (enable ? "启用" : "禁用") + "。");
            }
        }
        else if (op == "TRAIT_RESET")
        {
            disabled = 0; ++revision;
            Broadcast("[管理台] 已重新启用全部 50 条精英词条。");
        }
        else if (op == "COMBAT" && parts.length() >= 6)
        {
            int mx100 = atoi(parts[2]);
            if (mx100 < 50) mx100 = 50;
            if (mx100 > 1000) mx100 = 1000;
            g_combatDmgMult = float(mx100) / 100.0f;
            g_combatNewbieExempt = (parts[3] == "1");
            g_combatRelaxCaps = (parts[4] == "1");
            g_combatArmorPierce = (parts[5] == "1");
            tuning[5] = g_combatArmorPierce;
            SaveCombatConfig();
            ClearDifficulty(); ++revision;
            Broadcast("[管理台] 怪物伤害倍率已设为 " + FormatMultX100(g_combatDmgMult) + "x（已永久生效" + (g_combatNewbieExempt ? "，新手豁免" : "") + "）。");
        }
        else if (op == "COMBAT_RESET")
        {
            g_combatDmgMult = 1.0f;
            g_combatNewbieExempt = true;
            g_combatRelaxCaps = false;
            g_combatArmorPierce = false;
            tuning[5] = false;
            SaveCombatConfig();
            ClearDifficulty(); ++revision;
            Broadcast("[管理台] 怪物伤害与难度平衡已恢复默认（1.00x）。");
        }
    }
}

void SyncIn4FarmSnapshot(CBasePlayer@ p)
{
    if (!AdminOK(p)) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int optMask = 0;
    for (int i = 0; i < 15; ++i) if (opt[i]) optMask |= (1 << i);
    int tuneMask = 0;
    for (int i = 0; i < 7; ++i) if (tuning[i]) tuneMask |= (1 << i);
    int disLo = 0, disHi = 0;
    for (int n = 1; n <= 25; ++n) if ((disabled & Bit(n)) != 0) disLo |= (1 << (n - 1));
    for (int n = 26; n <= 50; ++n) if ((disabled & Bit(n)) != 0) disHi |= (1 << (n - 26));

    int meta = (mode & 3) | (ready ? 4 : 0) | (tuned ? 8 : 0) | ((farmPercent & 0xFF) << 4);
    int live = (Active() & 0x3FF) | ((Limit(Living()) & 0x3FF) << 10) | ((int(extras.length()) & 0x3FF) << 20);
    int sys  = (world & 0x3FF) | ((bosses & 0xFF) << 10) | ((chaos & 0xFF) << 18)
             | ((bloodEnd > g_Engine.time && bloodLeft > 0 ? 1 : 0) << 26) | ((pauseUntil > g_Engine.time ? 1 : 0) << 27);
    int peakMs = int(lastPeak * 1000.0f); if (peakMs < 0) peakMs = 0; if (peakMs > 255) peakMs = 255;
    int perf = (perSpawn & 0xFF) | ((perProbe & 0xFF) << 8) | ((perUpdate & 0xFF) << 16) | (peakMs << 24);
    int ent  = (g_EngineFuncs.NumberOfEntities() & 0xFFFF) | ((g_Engine.maxEntities & 0xFFFF) << 16);

    kv.SetKeyvalue("$i_lf_meta",      meta);
    kv.SetKeyvalue("$i_lf_opt_mask",  optMask);
    kv.SetKeyvalue("$i_lf_tune_mask", tuneMask);
    kv.SetKeyvalue("$i_lf_dis_lo",    disLo);
    kv.SetKeyvalue("$i_lf_dis_hi",    disHi);
    kv.SetKeyvalue("$i_lf_live",      live);
    kv.SetKeyvalue("$i_lf_sys",       sys);
    kv.SetKeyvalue("$i_lf_perf",      perf);
    kv.SetKeyvalue("$i_lf_ent",       ent);
}

void PushIn4FarmAck(CBasePlayer@ p, int id, int code, int val)
{
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    g_in4FarmAckSeq[id] = (g_in4FarmAckSeq[id] % 255) + 1;
    kv.SetKeyvalue("$i_lf_ack", (g_in4FarmAckSeq[id] & 0xFF) | ((code & 0xFF) << 8) | ((val & 0xFF) << 16));
}

void In4FarmPollAll()
{
    if (++g_webLfTick >= 2)
    {
        g_webLfTick = 0;
        PollWebLfAdmin();
        const bool bAct = (bloodEnd > g_Engine.time && bloodLeft > 0);
        const int bEli = bAct ? bloodLeft : 0;
        if (revision != g_lastExportedLfRev || bAct != g_lastExportedBloodActive || (bAct && bEli != g_lastExportedBloodLeft))
            ExportWebLfState();
    }
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (!AdminOK(p)) continue;
        CustomKeyvalues@ kv = p.GetCustomKeyvalues();
        if (kv is null || !kv.HasKeyvalue("$i_in4_active") || kv.GetKeyvalue("$i_in4_active").GetInteger() == 0)
            continue;
        SyncIn4FarmSnapshot(p);
        if (!kv.HasKeyvalue("$i_in4_farm_seq") || !kv.HasKeyvalue("$i_in4_farm_req")) continue;
        int seq = kv.GetKeyvalue("$i_in4_farm_seq").GetInteger();
        if (seq <= 0 || seq == g_in4FarmReqSeq[i]) continue;
        g_in4FarmReqSeq[i] = seq;
        int req = kv.GetKeyvalue("$i_in4_farm_req").GetInteger();
        kv.SetKeyvalue("$i_in4_farm_req", 0);
        int act = req & 0xF;
        int arg = (req >> 8) & 0xFF;

        if (act == 1 && arg >= 0 && arg <= 3)
        {
            SwitchMode(arg); ++revision;
            SyncIn4FarmSnapshot(p); PushIn4FarmAck(p, i, 0, arg);
        }
        else if (act == 2 && arg >= 0 && arg < 15)
        {
            opt[arg] = !opt[arg]; ++revision;
            if (arg == 4) { bloodEnd = 0; bloodLeft = 0; bloodAt = g_Engine.time + 300; }
            if (arg == 6) { world = 0; bosses = 0; }
            if (arg == 9) for (int j = 1; j <= 32; ++j) hunts[j] = 0;
            if (arg == 10) { element = 0; changeAt = g_Engine.time + 60; }
            if (arg == 11) chaos = 0;
            SyncIn4FarmSnapshot(p); PushIn4FarmAck(p, i, 1, arg);
        }
        else if (act == 3 && arg >= 0 && arg < 7)
        {
            tuning[arg] = !tuning[arg]; ClearDifficulty(); ++revision;
            SyncIn4FarmSnapshot(p); PushIn4FarmAck(p, i, 2, arg);
        }
        else if (act == 4 && arg >= 80 && arg <= 120)
        {
            farmPercent = (arg / 10) * 10;
            if (farmPercent < 80) farmPercent = 80;
            if (farmPercent > 120) farmPercent = 120;
            ClearDifficulty(); ++revision;
            SyncIn4FarmSnapshot(p); PushIn4FarmAck(p, i, 3, farmPercent);
        }
        else if (act == 5)
        {
            tuned = !tuned; ClearDifficulty(); ++revision;
            SyncIn4FarmSnapshot(p); PushIn4FarmAck(p, i, 4, tuned ? 1 : 0);
        }
        else if (act == 6)
        {
            for (int k = 0; k < 7; ++k) tuning[k] = (k != 5);
            farmPercent = 100; tuned = true; ClearDifficulty(); ++revision;
            SyncIn4FarmSnapshot(p); PushIn4FarmAck(p, i, 5, 0);
        }
        else if (act == 7 && arg >= 1 && arg <= 50)
        {
            if (arg >= 46 && !opt[14]) { PushIn4FarmAck(p, i, 8, arg); continue; }
            disabled ^= Bit(arg); ++revision;
            SyncIn4FarmSnapshot(p); PushIn4FarmAck(p, i, 6, arg);
        }
        else if (act == 8)
        {
            ClearFarm(); ++revision;
            SyncIn4FarmSnapshot(p); PushIn4FarmAck(p, i, 7, 0);
        }
        else if (act == 9)
        {
            int count = Sweep(p); ++revision;
            Tell(p, "已暂停，清理敌怪 " + count);
            SyncIn4FarmSnapshot(p); PushIn4FarmAck(p, i, 7, count > 255 ? 255 : count);
        }
        else
        {
            PushIn4FarmAck(p, i, 9, 0);
        }
    }
}

HookReturnCode OnChat(SayParameters@ args)
{
    const CCommand@ cmd=args.GetArguments();
    if(cmd.ArgC()<1 || cmd[0]!="!farm") return HOOK_CONTINUE;
    args.ShouldHide=true;
    CBasePlayer@ p=args.GetPlayer();
    if(!AdminOK(p)){if(p !is null) Tell(p,"仅管理员可用。");return HOOK_HANDLED;}
    if(!menuReady) return HOOK_HANDLED;
    int id=p.entindex();
    if(menuJobs[id] !is null){Tell(p,"上次操作处理中，请稍后重试。");return HOOK_HANDLED;}
    FarmRequest@ job=FarmRequest();
    job.owner=EHandle(p);
    if(cmd.ArgC()>1) job.key=cmd[1];
    if(cmd.ArgC()==3) job.value=cmd[2];
    ScheduleMenu(id,job);
    return HOOK_HANDLED;
}
void RunFarmCommand(CBasePlayer@ p,string key,string value)
{
    if(key=="version"){Tell(p,"LightFarm 4.2 beta");return;}
    if(key=="fun")
    {
        if(value=="on" || value=="off"){opt[14]=value=="on";++revision;}
        Tell(p,opt[14]?"娱乐词条已开":"娱乐词条已关");
    }
    else if(key=="elites") ListElites(p);
    else if(key=="traits") Describe(p);
    else if(key=="difficulty") Panel(p,18);
    else if(key=="stats"){Status(p);Panel(p,15);}
    else if(key=="clear"){ClearFarm();++revision;Tell(p,"Farm 已清场。");}
    else if(key=="off" || key=="on" || key=="normal" || key=="low" || key=="frenzy")
    {
        SwitchMode(key=="off"?0:(key=="on"?previousMode:(key=="low"?1:(key=="normal"?2:3))));
        ++revision;Status(p);
    }
    else Panel(p,0);
}

