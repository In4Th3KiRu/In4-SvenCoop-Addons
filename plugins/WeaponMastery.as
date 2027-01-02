#include "FarmRecovery"
#include "SdivEmit"
#include "CombatFeedback"

// WeaponMastery 5.2 beta | include CombatFeedback.as | FastReload integrated, DISABLE the previous FastReload plugin | Sven Co-op 5.x | standalone server plugin
// /path/to/svends/svencoop/scripts/plugins/WeaponMastery.as
// Add inside the existing "plugins" block in default_plugins.txt:
// "plugin" { "name" "WeaponMastery" "script" "WeaponMastery" "adminlevel" "ADMIN_NO" }
// !wm | !wm all | !wm 5 | !wm help
// !wm stats | !wm hud (weapon panel) | !wm feed (kill confirmations)
// Both displays are personal and enabled by default for each new session/map.
// Admin: !wm who | !wm max | !wm set 25 | !wm max #3 | !wm set 10 all | !wm set 50 #3 5
// Target me (default), #slot or all online. Optional last number = one skill.
// Setting a level replaces progress for the selected skills, including progress within a level.
// Store files: scripts/plugins/store/wm3_<SteamID>_a.txt and _b.txt (rotating snapshots).

const int SKILLS = 18;
const int GUNS = 28;
float lastPulseU=0;
int lagU=0;
const array<string> tags = {"crowbar","pipewrench","glock","eagle","357","mp5","uzi","uziakimbo","m16","shotgun","m249","minigun","sniperrifle","crossbow","rpg","displacer","gauss","egon","shockrifle","hornetgun","snark","grapple","sporelauncher","handgrenade","satchel","tripmine","medkit","flamethrower"};
const array<int> groupOf={0,0,1,1,1,2,2,2,3,4,5,5,6,7,8,8,9,9,9,9,10,11,12,13,14,15,16,17};
const array<int> fullClip={0,0,60,24,18,150,120,200,160,32,500,0,60,30,6,0,0,0,0,0,0,0,20,0,0,0,0,0};
const array<string> crowns={"黑山剑神","一锤定音","双枪完全体","人间大炮","死神之眼","智能杀戮","枪林弹雨","死亡华尔兹","战争机器","众生平等","金属风暴","移动堡垒","死神降临","万箭齐发","末日审判","黑洞发生器","超电磁炮","物质湮灭","雷霆万钧","虫群天灾","宝可梦大师","深渊巨口","生化危机","艺术就是爆炸","合法拆迁","死亡射线","圣光降临","炼狱降临"};
const array<int> gates={0,500,1500,3000,5000,10000};
const array<int> powers={1,11,2,2,2,5,5,5,5,2,7,12,8,3,4,4,13,14,15,16,10,17,18,19,20,21,22,23};
const array<string> addedNames={"雷神降临","重装机兵","超电磁炮","物质湮灭","十万伏特","蜂群天灾","深渊巨口","T病毒泄漏","地毯式轰炸","炸弹已安放","红色警戒","英雄不朽","炼狱降临"};
const array<int> times={18,20,12,15,12,15,12,15,8,15,20,10,12};
const array<int> waits={60,70,50,60,45,55,45,50,60,50,60,90,50};
const float LOCK_RANGE = 3072.0f;
const int MAX_LEVEL = 100;
const int START_BONUS = 35;       // 对敌怪的基础增伤百分比
const int CLIP_PERCENT = 5;      // 常规枪械击杀返还弹匣百分比，向上取整
const float CHAIN_TIME = 10.0f;
const float HUD_INTERVAL = 0.15f;
const int PANEL_CHANNEL = 3;
const int FEED_CHANNEL = 4;
const float SAVE_INTERVAL = 30.0f;
const array<string> NAMES = {
    "近战", "手枪", "冲锋枪", "M16", "霰弹枪",
    "机枪", "狙击枪", "弩", "火箭/传送", "能量武器", "虫群","抓钩","孢子","手雷","炸药","绊雷","医疗","火焰"
};
const array<string> NAMES_EN = {
    "Melee", "Pistol", "SMG", "M16", "Shotgun",
    "MG", "Sniper", "Crossbow", "RPG/Portal", "Energy", "Snark", "Grapple", "Spore", "Grenade", "Satchel", "Tripmine", "Medkit", "Flame"
};
const array<string> QUALITY_EN = { "Normal", "Elite", "Rare", "Epic", "Legend", "Mythic" };
const array<string> FX_TITLES_EN = { "", "Warmup", "Killing Spree", "Unstoppable", "Massacre", "Rampage", "Dominating", "War Machine", "Godlike", "Juggernaut", "Reaper", "Black Mesa Doom", "Living Plague", "God of Mesa" };
const array<string> DETAILS = {
    "撬棍/扳手 每杀血甲各5至50，黑山剑圣 / 雷神降临",
    "Glock 双枪会给你答案 · 沙鹰 手炮 · 左轮 幸运的卢克",
    "MP5/UZI 满级基础伤害300%，与M16共用超级瞄准",
    "M16 左键满级基础伤害500%，右键榴弹独立结算",
    "穿甲子弹 每级伤害+2%，弹丸6至12",
    "子弹风暴 连射逐发加速，M249满级基础伤害500%",
    "连狙 30至60发 300RPM 穿透敌人，远距离额外增伤",
    "弩 爆炸半径160至280，满级30发，满级R连发弩箭",
    "RPG每2杀返60发，传送枪主射速3倍，R传送枪风暴与RPG共用冷却",
    "高斯/胶子每杀回10发，自身半血时额外增伤",
    "Snark 满级基础伤害300%，R宝可梦大师强化投出的虫子","吞噬吸血与聚怪","毒云腐蚀","轰炸目标区域","延时标记爆破","旋转激光阵","团队治疗和救援","持续灼烧"
};

const array<string> uNames={"黑山剑圣", "拔刀斩", "万剑归宗", "雷神降临", "大地震颤", "一拳超人", "子弹时间", "双枪完全体", "永动机",
    "黑洞手炮", "轨道轰炸已授权", "一枪一个小太阳", "最后的六发", "弹射猎杀", "死神之眼", "超级瞄准已部署", "智能追踪弹", "清除协议",
    "超级瞄准已部署", "极速猎杀", "闪电侠", "超级瞄准已部署", "左右开弓", "死亡华尔兹", "超级瞄准已部署", "榴弹齐射", "战争机器",
    "化身张维克", "龙息弹", "众生平等", "钢铁堡垒", "火力全开", "金属风暴", "重装机兵", "战争要塞", "毁灭机甲",
    "致命一击", "鹰眼", "反物质狙击", "连发弩箭", "爆裂箭雨", "万箭齐发", "火箭风暴", "蜂巢导弹", "末日审判",
    "传送枪风暴", "黑洞发生器", "虚空坍缩", "超电磁炮", "电磁轨道炮", "天基离子炮", "物质分解", "等离子网络", "物质湮灭",
    "十万伏特", "雷云风暴", "雷神领域", "蜂群天灾", "蜂后降临", "虫群之心", "宝可梦大师", "大师球", "神兽降临",
    "深渊巨口", "暴食", "克苏鲁降临", "T病毒泄漏", "瘟疫传播", "生化危机", "地毯式轰炸", "集束炸弹", "火力洗地",
    "炸弹已安放", "人体炸弹", "连锁反应", "红色警戒", "自动防御炮台", "激光切割室", "英雄不朽", "纳米激素", "天使降临",
    "炼狱降临", "不灭之火", "太阳神"};
const array<int> uTime={18, 20, 25, 18, 20, 20, 12, 15, 10,
    15, 12, 20, 30, 15, 15, 12, 18, 20,
    12, 18, 25, 12, 18, 25, 12, 15, 25,
    15, 20, 20, 15, 20, 25, 20, 25, 30,
    10, 18, 20, 10, 18, 25, 10, 15, 20,
    10, 18, 25, 12, 18, 25, 15, 20, 25,
    12, 20, 25, 15, 25, 30, 10, 20, 45,
    12, 25, 25, 15, 20, 30, 8, 18, 25,
    15, 20, 25, 20, 30, 35, 10, 25, 30,
    12, 20, 30};
const array<int> uWait={60, 65, 80, 60, 65, 90, 50, 45, 60,
    50, 60, 65, 45, 55, 60, 50, 55, 70,
    50, 55, 75, 50, 55, 80, 50, 60, 85,
    8, 45, 70, 25, 50, 75, 70, 75, 90,
    15, 55, 75, 8, 50, 80, 30, 60, 90,
    30, 60, 90, 50, 60, 90, 60, 65, 90,
    45, 65, 90, 55, 65, 90, 30, 65, 100,
    45, 60, 80, 50, 65, 90, 60, 65, 90,
    50, 65, 85, 60, 75, 100, 90, 90, 120,
    50, 65, 90};
// Concise menu descriptions for all 84 ults (kept short so every !ult page stays < 460 UTF-8 bytes)
const array<string> uBrief={
    "移速x2伤害x2攻速x3", "5次冲刺斩x8 减伤90%", "移速250% 群斩12目标回血甲",
    "范围128重击x6连锁5", "500范围砸地冲击x8", "减伤90% 重击x30+30%折命",
    "自强:速x2射x4锁头减伤75%", "伤x3吸血100% 追5目标延秒", "射x4打8目标 杀叠20%伤",
    "伤x5 400范围聚怪2秒", "轰击450范围 3000+10%折命", "伤x6爆x3射x2.5 每3发+1500",
    "6发特弹:连锁/爆/聚/处决", "射速x4 最多弹射20目标", "每0.2秒锁1600内3目标",
    "锁头主射x2 无扩散后坐", "追加x1.5 周期追击3目标", "周期打10目标 每10杀爆",
    "锁头主射x2 无扩散后坐", "移速300% 移动射击x5", "移速300% 减伤75%追6目标",
    "锁头主射x2 无扩散后坐", "命中追加3次攻击", "移速250% 扫射12目标",
    "锁头主射x2 无扩散后坐", "每0.15s免费榴弹 5发追加", "减伤50%x2.5 5发榴弹轰击",
    "速1.5射2伤3爆弹无限弹", "射速x3 灼烧5次 杀引爆", "24丸双倍模拟 穿5回血甲",
    "伤x2 减伤50% 杀回15甲", "补弹链强化穿透", "扫射附加自动打5目标",
    "移速x2伤x4减伤80%无限弹", "1000内队友减伤50%", "额外x6 周期打10目标",
    "伤x4 击杀补满弹匣", "自动瞄准 间隔0.1秒", "宽贯穿射线 附加5倍攻",
    "间隔0.15s 无限弹爆x2", "箭雨周期打5目标", "箭雨覆盖最多9目标",
    "无限弹 3发连射火箭", "追加5路模拟导弹", "伤x11 10次辐射 10杀爆",
    "连发3枚原生能量球", "600范围聚怪5秒", "1000范围聚怪+4%折命",
    "伤x5 强化宽光束", "强化贯穿+300范围冲击", "伤x11 追加480范围打击",
    "分解5目标+2.5%折命", "连接12目标 死亡引爆", "打20目标+10%折命递增",
    "射速x4 每秒落雷", "雷云周期打5目标", "移速200% 打25目标落雷",
    "蜂群自动追击敌人", "打3目标 每秒回血甲", "15目标传播蜂群攻击",
    "强化投出的精英虫", "召5只传说/神话虫30s", "召1只8词条百血神兽45s",
    "吸引500范围内敌人", "吞噬小怪回血叠伤20%", "触手打800内8目标",
    "范围x2 射速x4", "染毒死亡传播毒素", "1000范围+4%折命毒伤",
    "瞄准区投40次轰炸", "爆炸追加3路集束", "周期轰击最多4目标",
    "标记15目标 3秒/右键爆", "靠近触发感应爆炸", "连锁5目标 杀叠50%直伤",
    "部署旋转扫射激光", "部署定点炮台打2目标", "800范围减速70%激光",
    "救1000内队友+5s保护", "队友血甲+25 伤x2.5减伤60%", "群复血甲+50 伤x3减伤80%",
    "伤x4 射速x2", "追加6次持续灼烧", "750范围持续火焰伤害"
};
class Profile
{
    FxState@ visual=FxState();
    string key;
    array<int> lv(SKILLS, 0);
    array<int> progress(SKILLS, 0);
    int rockets = 0;
    int rpgPool = -1;
    int lastPool = -1, riflePool = -1, snarkPool = -1, portalPool = -1;
    int boltPool = -1, shockPool = -1, hornetPool = -1, sporePool = -1;
    int handPool = -1, satchelPool = -1, minePool = -1;
    bool petHit = false;
    int glockKills = 0;
    float lastGlock = -20.0f;
    float glockCarry = 0;
    int revision = 0;
    bool dirty = false;
    bool warned = false;

    // Session only. Read both WM1 (10 groups) and WM2 (11 groups).
    bool panel = true;
    bool feed = true;
    int shown = -2;
    float refresh = 0;
    int total = 0;
    int credited = 0;
    int chain = 0;
    int best = 0;
    float lastKill = 0;
    int batch = 0;
    int batchCredits = 0;
    int rounds = 0;
    int healing = 0;
    int armor = 0;
    int lastSkill = -1;
    int lastBonus = 0;
    string lastMob;
    float feedUntil = 0;
    float nextFeed = 0;
    string lastLine;
    int shownSeconds = -1;
    int ability = 0;
    float activeUntil = 0;
    array<float> readyAt(52, 0.0f);
    array<int> picks(28,0);
    int lastRevolverU=-1, tier=0, fragU=0, roundsU=0, menuGun=-1, uRev=0;
    bool autoU=false, testU=false, freeU=false, dirtyU=false;
    int in4UltReqSeq=0, in4UltAckSeq=0, in4UltOpenSeq=0;
    float in4UltNextSync=0;
    int in4AwReqSeq=0, in4AwAckSeq=0, in4AwOpenSeq=0;
    int in4WmReqSeq=0, in4WmAckSeq=0, in4WmOpenSeq=0;
    float fortU=0, pulseU=0, procU=0, startU=0, boostU=0, guardU=0, lastStandU=0;
    Vector originU;
    int modeFX=0;
    array<int> ax(GUNS,0);
    array<int> pools(GUNS,-1);
    array<int> shots(GUNS,0);
    int uid=-1;
    int sourceId=-1;
    int form=-1;
    int modeR=2; // default double-tap R so single R always reloads normally
    int collection=0;
    int marks=0;
    int token=0;
    float slowGate=0;
    int carry=0;
    int onHold=0;
    float lastR=-5;
    float holdR=-1;
    float procAt=0;
    float healAt=0;
    float protect=0;
    float blockUntil=0;
    int medPoints=0;
    int storedGlock=0;
    float expireGlock=-1;
    float halfDrain=0;
    int gearRank=-1;
    int oldPower=-1;
    int grenadeCount=0;
    float poisonGate=0;
    float customPctGate=0;
    int lastCmax=-1;
    float lastShotFx=0;
    float focusAt=0;
    float tickAt=0;
    float streakStart=0;
    float extender=0;
    float lastFire=0;
    float runUntil=0;
    float nextTag=0;
    float resetUntil=0;
    float fxAt=0;
    bool fx=true;
    bool castNow=false;
    bool secondaryHit=false;
    bool showAw=true;
    EHandle focus;
    EHandle lock;
    Vector zone;
    float rgbStart = 0.0f;
    int rifleKills = 0;
    int explosiveKills = 0;
    int nadeAmmo = -1;
    int nadeGain = 0;
    bool rifleShot = false;
    bool displacer = false;
    bool checkBlast = false;
    float nextReport = 0;
    int directHits = 0;
    int splashHits = 0;
    float splashDamage = 0;
    bool  sdivWasActive = false;
    float sdivNextPanelAt = 0.0f;
    int scanned = 0;
    int blocked = 0;
    int savedSpeed = -1;
    int appliedSpeed = -1;
    bool reloadHeld = false;
    bool consumeReload = false;
    array<AmmoLimit@> ammo;
    bool internalHit = false;
    array<EHandle> beamDirect;
    float nextBeam = 0.0f;
    float lastHead = -2.0f;
}

class Strike
{
    float before=0;
    int life=0,seq=0,block=0;
    bool head=false, direct=false, full=false, settled=false;
    Vector at;
    EHandle victim;
    EHandle attacker;
    EHandle gun;
    float time;
    int skill;
    bool counted = false;
    int rifleMode = 0;
    int uid=-1;
    int rarity=0;
    bool extra=false;
    string weapon;
    int pool = -1;
    int bonus = 0;
    int rounds = 0;
}

array<Profile@> profiles(33);
array<Strike@> hits;
array<EHandle> stormShots;
array<EHandle> stormShooters;
array<EHandle> portalShots;
CScheduledFunction@ ammoTimer = null;
CScheduledFunction@ webAdminTimer = null;
const string WEB_WM_ADMIN_FILE = "scripts/plugins/store/web_wm_admin.txt";
string g_lastWmAdminId = "";
array<EHandle> launched;
array<EHandle> owners;
CScheduledFunction@ saveTimer = null;
CScheduledFunction@ hudTimer = null;

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("OpenAI Codex");
    g_Module.ScriptInfo.SetContactInfo("In4_Server / WeaponMastery");
    g_Hooks.RegisterHook(Hooks::Player::PlayerPreThink, @BeforeMove);
    g_Hooks.RegisterHook(Hooks::Player::PlayerTakeDamage, @StormDamage);
    g_Hooks.RegisterHook(Hooks::Player::PlayerPostThink, @AfterMove);
    g_Hooks.RegisterHook(Hooks::Player::PlayerSpawn, @NewLife);
    g_Hooks.RegisterHook(Hooks::Player::PlayerEnteredObserver, @NewLife);
    g_Hooks.RegisterHook(Hooks::Player::ClientPutInServer, @OnJoin);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect, @OnLeave);
    g_Hooks.RegisterHook(Hooks::Player::PlayerKilled, @OnDeath);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay, @OnChat);
    g_Hooks.RegisterHook(Hooks::Game::MapChange, @OnChange);
    g_Hooks.RegisterHook(Hooks::Monster::MonsterTakeDamage, @OnDamage);
    g_Hooks.RegisterHook(Hooks::Monster::MonsterKilled, @OnKill);
}

void Tell(CBasePlayer@ p, const string& in s)
{
    g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[专精] " + s + "\n");
}

int Need(int level) { return 3 + (level / 10) * 2; }
int Tier(int level) { return level >= 50 ? 3 : (level >= 25 ? 2 : (level >= 10 ? 1 : 0)); }
int Scale(int t, int a, int b, int c)
{
    return t == 0 ? 0 : (t == 1 ? a : (t == 2 ? b : c));
}

// Do not turn invalid command arguments into level zero.
int Number(const string& in s, int limit)
{
    if (s.Length() == 0 || s.Length() > 9) return -1;
    int n = atoi(s);
    if (n < 0 || n > limit || s != "" + n) return -1;
    return n;
}

string SteamKey(CBasePlayer@ p)
{
    string id = g_EngineFuncs.GetPlayerAuthId(p.edict());
    if (id.Length() < 11 || id.SubString(0, 6) != "STEAM_") return "";
    array<string>@ fields = id.SubString(6).Split(":");
    if (fields.length() != 3) return "";
    for (uint i = 0; i < fields.length(); ++i)
    {
        if (fields[i].Length() == 0 || fields[i].Length() > 10) return "";
        for (uint j = 0; j < fields[i].Length(); ++j)
            if (Number(fields[i].SubString(j, 1), 9) < 0) return "";
    }
    if (fields[1] != "0" && fields[1] != "1") return "";
    return fields[0] + "_" + fields[1] + "_" + fields[2];
}

string PathFor(const string& in key, int bank)
{
    return "scripts/plugins/store/wm3_" + key + (bank == 0 ? "_a.txt" : "_b.txt");
}

string ReadLineFrom(const string& in fileName)
{
    File@ f = g_FileSystem.OpenFile(fileName, OpenFile::READ);
    if (f is null || !f.IsOpen()) return "";
    string row;
    if (!f.EOFReached()) f.ReadLine(row);
    f.Close();
    row.Trim();
    return row;
}

// Each bank is a complete snapshot. Reject partial rows before applying any skill.
void LoadBank(Profile@ data, int bank, bool legacy=false)
{
    string path = legacy ? "scripts/plugins/store/wm1_"+data.key+(bank==0?"_a.txt":"_b.txt") : PathFor(data.key,bank);
    string row = ReadLineFrom(path);
    if (row.IsEmpty()) return;
    array<string>@ fields = row.Split("|");
    if(fields.length()<3) return;
    bool modern=fields[0]=="WM3";
    const int stored=modern?SKILLS:(fields[0]=="WM1"?10:11);
    if(!modern && fields[0]!="WM1" && fields[0]!="WM2") return;
    int n=2+stored*2;
    if(modern) n+=GUNS+3;
    if(int(fields.length())!=n+1 || fields[n]!="END") return;
    int rev=Number(fields[1],999999999);
    if (rev <= data.revision) return;
    array<int> levels(SKILLS), progress(SKILLS);
    for (int i = 0; i < stored; ++i)
    {
        levels[i] = Number(fields[2 + 2*i], MAX_LEVEL);
        if (levels[i] < 0) return;
        const int maxProgress = levels[i] == MAX_LEVEL ? 0 : Need(levels[i]) - 1;
        progress[i] = Number(fields[3 + 2*i], maxProgress);
        if (progress[i] < 0) return;
    }
    // The previous all-max setting also unlocks the new pet ability.
    if (stored == 10)
    {
        bool full = true;
        for (int j = 0; j < stored; ++j) if (levels[j] < MAX_LEVEL) full = false;
        levels[10] = full ? MAX_LEVEL : 0;
    }
    array<int> ax(GUNS,0);
    int rMode=2,show=1,fx=1;
    if(modern)
    {
        for(int j=0;j<GUNS;++j)
        {
            ax[j]=Number(fields[2+2*stored+j],999999999);
            if(ax[j]<0) return;
        }
        rMode=Number(fields[n-3],3);
        show=Number(fields[n-2],1);
        fx=Number(fields[n-1],1);
        if(rMode<1 || show<0 || fx<0) return;
    }
    data.ax=ax;
    data.modeR=rMode;
    data.showAw=show==1;
    data.fx=fx==1;
    data.lv = levels;
    data.progress = progress;
    data.revision = rev;
}

bool Save(Profile@ data)
{
    if(data !is null) FxSave(data);
    if(data !is null && data.dirtyU) WriteUlt(data);
    if (data is null || !data.dirty) return true;
    if (data.key.IsEmpty()) return false;
    const int rev = data.revision + 1;
    string path = PathFor(data.key, rev % 2);
    string row = "WM3|" + rev;
    for (int i = 0; i < SKILLS; ++i)
        row += "|" + data.lv[i] + "|" + data.progress[i];
    for(int j=0;j<GUNS;++j) row+="|"+data.ax[j];
    row+="|"+data.modeR+"|"+(data.showAw?1:0)+"|"+(data.fx?1:0)+"|END";
    File@ f = g_FileSystem.OpenFile(path, OpenFile::WRITE);
    if (f !is null && f.IsOpen())
    {
        f.Write(row + "\n");
        f.Close();
        if (ReadLineFrom(path) == row)
        {
            data.revision = rev;
            data.dirty = false;
            data.warned = false;
            return true;
        }
    }
    if (!data.warned)
        g_Game.AlertMessage(at_console, "[WeaponMastery] Save failed. Check scripts/plugins/store permissions and quota.\n");
    data.warned = true;
    return false;
}

void SaveAll()
{
    for (uint i = 1; i < profiles.length(); ++i) Save(profiles[i]);
}

Profile@ PlayerData(CBasePlayer@ p)
{
    const int id = p.entindex();
    if (id < 1 || id >= int(profiles.length())) return null;
    if (profiles[id] !is null) return profiles[id];
    string key = SteamKey(p);
    if (key.IsEmpty()) return null; // pending Steam login: try again on the next event
    Profile@ data = Profile();
    data.key = key;
    LoadBank(data, 0);
    LoadBank(data, 1);
    // Compare revisions only within a format. A failed bank must not hide its sibling.
    if(data.revision==0)
    {
        LoadBank(data, 0, true);
        LoadBank(data, 1, true);
    }
    ReadUlt(data,0);ReadUlt(data,1);
    FxLoad(data,0); FxLoad(data,1);
    @profiles[id] = data;
    Recount(data);
    return data;
}

void ClearSlot(int id)
{
    if (id < 1 || id >= int(profiles.length())) return;
    CloseAw(id);
    DropPets(id);
    @slots[id] = null;
    Save(profiles[id]);
    @profiles[id] = null;
}

HookReturnCode OnLeave(CBasePlayer@ p)
{
    ClearSlot(p.entindex());
    return HOOK_CONTINUE;
}

HookReturnCode OnJoin(CBasePlayer@ p)
{
    ClearSlot(p.entindex());
    PlayerData(p);
    return HOOK_CONTINUE;
}

void EndMap()
{
    ResetPets();
    if (saveTimer !is null && !saveTimer.HasBeenRemoved()) g_Scheduler.RemoveTimer(saveTimer);
    @saveTimer = null;
    if (ammoTimer !is null && !ammoTimer.HasBeenRemoved()) g_Scheduler.RemoveTimer(ammoTimer);
    @ammoTimer = null;
    if (hudTimer !is null && !hudTimer.HasBeenRemoved()) g_Scheduler.RemoveTimer(hudTimer);
    @hudTimer = null;
    if (webAdminTimer !is null && !webAdminTimer.HasBeenRemoved()) g_Scheduler.RemoveTimer(webAdminTimer);
    @webAdminTimer = null;
    for (int i = 1; i < int(profiles.length()); ++i) ClearSlot(i);
    hits.resize(0);
}

HookReturnCode OnChange(const string& in nextMap)
{
    EndMap();
    return HOOK_CONTINUE;
}

void MapInit()
{
    EndMap();
    fxSecond=-1; fxLag=0; fxRecover=0; fxUsed=0; fxBytes=0; fxDropped=0;
    hits.resize(g_Engine.maxEntities);
    if (!g_CustomEntityFuncs.IsCustomEntity("wm_snark"))
        g_CustomEntityFuncs.RegisterCustomEntity("WMSnark","wm_snark");
    InitWeapons();
    awZones.resize(0);
    belts.resize(0); belts.resize(g_Engine.maxEntities);
    awBeam=g_Game.PrecacheModel("sprites/laserbeam.spr");
    g_SoundSystem.PrecacheSound("buttons/bell1.wav");
    g_SoundSystem.PrecacheSound("weapons/hks1.wav");
    g_SoundSystem.PrecacheSound("weapons/uzi/shoot1.wav");
    @ammoTimer = g_Scheduler.SetInterval("AmmoTick",1.0f,g_Scheduler.REPEAT_INFINITE_TIMES);
    @petTimer = g_Scheduler.SetInterval("PetTick",0.10f,g_Scheduler.REPEAT_INFINITE_TIMES);
    @hudTimer = g_Scheduler.SetInterval("HudTick", HUD_INTERVAL, g_Scheduler.REPEAT_INFINITE_TIMES);
    @saveTimer = g_Scheduler.SetInterval("SaveAll", SAVE_INTERVAL, g_Scheduler.REPEAT_INFINITE_TIMES);
    @webAdminTimer = g_Scheduler.SetInterval("PollWebWmAdmin", 0.5f, g_Scheduler.REPEAT_INFINITE_TIMES);
}

void PollWebWmAdmin()
{
    File@ f = g_FileSystem.OpenFile(WEB_WM_ADMIN_FILE, OpenFile::READ);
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

    File@ cf = g_FileSystem.OpenFile(WEB_WM_ADMIN_FILE, OpenFile::WRITE);
    if (cf !is null && cf.IsOpen()) cf.Close();

    for (uint i = 0; i < lines.length(); ++i)
    {
        array<string>@ parts = lines[i].Split("|");
        if (parts.length() < 2) continue;
        string op = parts[0];
        string rid = parts[1];
        if (rid.IsEmpty() || rid == g_lastWmAdminId) continue;
        g_lastWmAdminId = rid;

        if (op == "FX_QUIET" && parts.length() >= 3)
        {
            fxQuiet = (parts[2] == "1");
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[管理台] 战斗装饰特效已" + (fxQuiet ? "暂停" : "恢复启用") + "。\n");
            continue;
        }
        if (op == "ULT_STOP")
        {
            for (int j = 1; j <= g_Engine.maxClients; ++j)
            {
                CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
                Profile@ a = profiles[j];
                if (q is null || a is null || !q.IsConnected()) continue;
                a.visual.action = ""; a.visual.bannerEnd = 0;
                for (int k = 0; k < 28; ++k) a.visual.armed[k] = false;
                a.visual.queued = -1; a.visual.mythStep = 0; a.visual.rank = 0; a.castNow = false;
                CancelAbility(q, a);
                a.fortU = 0; a.boostU = 0; a.guardU = 0; a.lastStandU = 0; a.testU = false; a.freeU = false;
            }
            awZones.resize(0);
            DropPets(0);
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[管理台] 已紧急停止全服大招并清场召唤物/区域。\n");
            continue;
        }
        if (parts.length() < 3) continue;
        string targetSid = parts[2];
        if (targetSid.IsEmpty()) continue;

        if (op == "ULT_UNLOCK" || op == "ULT_RESETCD" || op == "ULT_TEST")
        {
            bool flagVal = (parts.length() >= 4 && parts[3] == "1");
            for (int j = 1; j <= g_Engine.maxClients; ++j)
            {
                CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
                if (q is null || !q.IsConnected()) continue;
                if (targetSid != "ALL" && g_EngineFuncs.GetPlayerAuthId(q.edict()) != targetSid) continue;
                Profile@ a = profiles[j];
                if (a is null) continue;
                if (op == "ULT_UNLOCK")
                {
                    a.freeU = flagVal;
                    Tell(q, a.freeU ? "管理员已为你临时解锁本图满级武器。" : "管理员已关闭你的临时满级武器解锁。");
                }
                else if (op == "ULT_TEST")
                {
                    a.testU = flagVal;
                    Tell(q, a.testU ? "管理员已为你开启大招免冷却测试。" : "管理员已关闭你的大招免冷却测试。");
                }
                else if (op == "ULT_RESETCD")
                {
                    for (int n = 0; n < 52; ++n) a.readyAt[n] = ClockU(a.form) == n ? a.activeUntil : 0;
                    Tell(q, "管理员已重置你的所有大招冷却。");
                }
                if (targetSid != "ALL") break;
            }
            continue;
        }

        if (op == "AW_SET" && parts.length() >= 5)
        {
            int which = atoi(parts[3]);
            int level = atoi(parts[4]);
            if (which < -1 || which >= GUNS) continue;
            if (level < 0) level = 0;
            if (level > 5) level = 5;
            for (int j = 1; j <= g_Engine.maxClients; ++j)
            {
                CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
                if (q is null || !q.IsConnected()) continue;
                if (targetSid != "ALL" && g_EngineFuncs.GetPlayerAuthId(q.edict()) != targetSid) continue;
                Profile@ data = PlayerData(q);
                if (data !is null)
                {
                    SetAw(q, data, which, level);
                    SyncIn4WmSnapshot(q, data);
                    SyncIn4AwSnapshot(q, data);
                    Tell(q, "管理员已将你的" + (which < 0 ? "全部武器" : tags[which]) + "觉醒设为 " + level + " 觉。");
                }
                if (targetSid != "ALL") break;
            }
            continue;
        }

        if (parts.length() < 4) continue;
        int grp = atoi(parts[3]);
        int skill = (grp >= 1 && grp <= SKILLS) ? (grp - 1) : -1;
        int lv = (op == "MAX") ? MAX_LEVEL : ((op == "SET" && parts.length() >= 5) ? atoi(parts[4]) : 0);
        if (lv < 0) lv = 0;
        if (lv > MAX_LEVEL) lv = MAX_LEVEL;
        string label = (skill == -1) ? "全部武器专精" : ("第 " + (skill + 1) + " 组专精");

        for (int j = 1; j <= g_Engine.maxClients; ++j)
        {
            CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
            if (q is null || !q.IsConnected()) continue;
            if (targetSid != "ALL" && g_EngineFuncs.GetPlayerAuthId(q.edict()) != targetSid) continue;
            Profile@ data = PlayerData(q);
            if (data is null) continue;
            CancelAbility(q, data);
            SetLevels(data, skill, lv);
            Publish(q, data);
            RecheckAmmo(q, data);
            Save(data);
            SyncIn4WmSnapshot(q, data);
            SyncIn4AwSnapshot(q, data);
            Tell(q, "管理员已将你的" + label + "设为 Lv." + lv + (lv == 0 ? "（对应觉醒已清零）" : "") + "。");
            if (targetSid != "ALL") break;
        }
    }
}

int GunId(const string& in n)
{
    if(n=="weapon_9mmAR" || n=="weapon_9mmar") return 5;
    if(n=="weapon_9mmhandgun") return 2;
    if(n=="weapon_saw") return 10;
    if(n=="weapon_snarks") return 20;
    if(n.Length()<=7 || n.SubString(0,7)!="weapon_") return -1;
    string code=n.SubString(7);
    for(int j=0;j<GUNS;++j) if(code==tags[j]) return j;
    return -1;
}
int CustomWeaponSkill(const string& in n)
{
    // Curated 16 CSO weapons + their projectile/effect entities mapped to existing 18 mastery groups
    if(n=="weapon_dualsword" || n=="ef_dualsword" || n=="weapon_thanatos9" || n=="weapon_janus9" || n=="cso_aoetrigger") return 0;
    if(n=="weapon_desperado" || n=="weapon_bloodhunter" || n=="bloodgrenade" || n=="bloodhunter_effect"
        || n=="weapon_gunkata" || n=="ef_gunkata" || n=="ef_gunkatablast" || n=="ef_gunkatashadow" || n=="ef_gunkataweapon") return 1;
    if(n=="weapon_crow3" || n=="weapon_ins2mp5sd") return 2;
    if(n=="weapon_augex" || n=="augex_grenade" || n=="weapon_buffak" || n=="csoproj_buffak") return 3;
    if(n=="weapon_skull11" || n=="skull11_yeetmag" || n=="weapon_volcano" || n=="weapon_ins2saiga12") return 4;
    if(n=="weapon_aeolis" || n=="csoproj_flame" || n=="cso_dotent" || n=="weapon_m134hero") return 5;
    if(n=="weapon_svdex" || n=="svd_rocket") return 6;
    if(n=="weapon_ins2pzschreck" || n=="proj_ins2pzschreck") return 8;
    if(n=="weapon_ethereal" || n=="weapon_plasmagun" || n=="plasmaball") return 9;
    return -1;
}
bool IsCustomWeapon(const string& in n)
{
    return CustomWeaponSkill(n) >= 0;
}
int CustomClipCap(CBasePlayerWeapon@ w, int k, int lv)
{
    if (w is null) return 0;
    int baseCap = w.iMaxClip();
    if (baseCap <= 0 || k <= 0) return baseCap;
    return lv >= MAX_LEVEL ? (baseCap * 2) : baseCap;
}
int WeaponID(const string& in name)
{
    int j=GunId(name);
    if(j>=0) return groupOf[j];
    return CustomWeaponSkill(name);
}
int Rank(Profile@ d,int j)
{
    if(d is null || j<0 || j>=GUNS || d.lv[groupOf[j]]<100) return 0;
    for(int n=5;n>=1;--n) if(d.ax[j]>=gates[n]) return n;
    return 0;
}
int GroupAwakenRank(Profile@ d,int skill)
{
    if(d is null || skill<0 || skill>=SKILLS || d.lv[skill]<100) return 0;
    int best=0;
    for(int j=0;j<GUNS;++j)
    {
        if(groupOf[j]!=skill) continue;
        int r=Rank(d,j);
        if(r>best) best=r;
    }
    return best;
}
int GroupAwakenOverflow(Profile@ d,int skill)
{
    if(d is null || skill<0 || skill>=SKILLS || d.lv[skill]<100) return 0;
    int best=0;
    for(int j=0;j<GUNS;++j)
    {
        if(groupOf[j]!=skill) continue;
        if(Rank(d,j)==5 && d.ax[j]>10000)
        {
            int ov=(d.ax[j]-10000)/1000;
            if(ov>best) best=ov;
        }
    }
    return best;
}
void SyncCustomMaxMask(CBasePlayer@ p, Profile@ d)
{
    if (p is null || d is null) return;
    int mask = 0;
    for (int i = 0; i < SKILLS; ++i)
        if (d.lv[i] >= MAX_LEVEL) mask |= (1 << i);
    if (mask == d.lastCmax) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    kv.SetKeyvalue("$i_wm_cmax", mask);
    d.lastCmax = mask;
}
int EquippedId(CBasePlayer@ p)
{
    CBaseEntity@ gun=p.m_hActiveItem.GetEntity();
    return gun is null?-1:GunId(gun.GetClassname());
}
void Recount(Profile@ d)
{
    d.collection=0;
    for(int j=0;j<GUNS;++j) if(Rank(d,j)==5) ++d.collection;
    d.refresh=0;
}
void Publish(CBasePlayer@ p,Profile@ d)
{
    CustomKeyvalues@ kv=p.GetCustomKeyvalues();
    if(kv is null) return;
    CBaseEntity@ w=p.m_hActiveItem.GetEntity();
    int j=EquippedId(p);
    if(w !is null)
    {
        CustomKeyvalues@ mark=w.GetCustomKeyvalues();
        if(mark !is null) mark.SetKeyvalue("$i_wma_owner",p.entindex());
    }
    kv.SetKeyvalue("$i_wma_rank",Rank(d,j));
    kv.SetKeyvalue("$i_wma_skin",FxSkin(d,j));
    kv.SetKeyvalue("$i_wma_feedback",d.fx && !fxQuiet?1:2);
    kv.SetKeyvalue("$i_wma_streak",FxOn(d,FX_STREAK) && !fxQuiet?1:0);
    kv.SetKeyvalue("$i_wma_entity",w is null?0:w.entindex());
    kv.SetKeyvalue("$i_wma_total",d.collection);
    kv.SetKeyvalue("$i_wma_until",int(g_Engine.time*10)+6);
}
void Award(CBasePlayer@ p,Profile@ d,int j,int points)
{
    if(j<0 || j>=GUNS || d.lv[groupOf[j]]<100 || points<=0) return;
    int prev=Rank(d,j);
    if(d.ax[j]>999999999-points) return;
    d.ax[j]+=points;
    d.dirty=true;
    int level=Rank(d,j);
    if(level<=prev) return;
    Recount(d);
    string msg=tags[j]+" 达成 "+level+" 觉 · "+StageName(j,level);
    Tell(p,msg);
    FxSound(p,d,PITCH_NORM);
    if(level==5) g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK,string(p.pev.netname)+" "+msg+"\n");
}
// Non-weapon skill damage: the caster stamps g_Engine.time before its TakeDamage call and
// resets to 0 after, so a stamp left behind by an aborted call expires on the next frame.
bool SkillProc(CBasePlayer@ p)
{
    CustomKeyvalues@ kv=p.GetCustomKeyvalues();
    if(kv is null) return false;
    const float now=g_Engine.time;
    if(kv.HasKeyvalue("$f_pxp_proc"))
    {
        const float t=kv.GetKeyvalue("$f_pxp_proc").GetFloat();
        if(t>0 && t>=now-0.001f && t<=now+0.001f) return true;
    }
    if(kv.HasKeyvalue("$f_sfe_proc"))
    {
        const float t=kv.GetKeyvalue("$f_sfe_proc").GetFloat();
        if(t>0 && t>=now-0.001f && t<=now+0.001f) return true;
    }
    return false;
}
int ShotId(CBaseEntity@ src,CBaseEntity@ gun,Profile@ d,bool tagged,bool ball)
{
    if(d !is null && d.sourceId>=0) return d.sourceId;
    if(d !is null && d.petHit) return 20;
    if(tagged) return 8;
    if(ball) return 15;
    if(src !is null && !src.IsPlayer() && src !is gun)
    {
        string n=src.GetClassname();
        if(n=="crossbow_bolt") return 13;
        if(n=="rpg_rocket") return 14;
        if(n=="displacer_ball" || n=="displacer_portal") return 15;
        if(n=="shock_beam") return 18;
        if(n=="hornet") return 19;
        if(n=="monster_snark" || n=="wm_snark") return 20;
        if(n=="grapple_tip") return 21;
        if(n=="spore" || n=="sporegrenade") return 22;
        if(n=="grenade") return 23;
        if(n=="monster_satchel") return 24;
        if(n=="monster_tripmine") return 25;
        return GunId(n);
    }
    return gun is null?-1:GunId(gun.GetClassname());
}

// Only credit identified projectiles or a direct player hit. Don't grant
// the currently held gun credit for a delayed grenade, trap or turret kill.
int DamageSkill(DamageInfo@ hit, CBaseEntity@ gun)
{
    CBaseEntity@ source = hit.pInflictor;
    if (source !is null && source !is hit.pAttacker && source !is gun)
    {
        const string name = source.GetClassname();
        if (name == "rpg_rocket" || name == "displacer_ball" || name == "displacer_portal") return 8;
        if (name == "wm_snark" || name == "monster_snark") return 10;
        if (name == "crossbow_bolt") return 7;
        if (name == "shock_beam" || name == "hornet") return 9;
        return WeaponID(name);
    }
    if (gun is null) return -1;
    return WeaponID(gun.GetClassname());
}

int BasePercent(int k, int lv)
{
    if(k==12 || k==17) return 100+lv*3;
    if(k==13) return 100+lv*4;
    if(k==14) return 100+lv*6;
    if(k==15) return 100+lv*5;
    if(k==11) return 100+lv*2;
    if (k == 2 || k == 4 || k == 10) return 100 + lv * 2;
    if (k == 3 || k == 5) return 100 + lv * 4;
    return 100 + START_BONUS + lv;
}

int DamagePercent(int skill, int level, float dist, bool woundedEnemy, bool woundedPlayer)
{
    int percent = BasePercent(skill, level);
    const int t = Tier(level);
    if ((skill == 3 && woundedEnemy) || (skill == 4 && dist <= 192.0f))
        percent += Scale(t, 20, 40, 75);
    if ((skill == 6 && dist >= 512.0f) || (skill == 9 && woundedPlayer))
        percent += Scale(t, 25, 50, 100);
    return percent;
}

HookReturnCode OnDamage(DamageInfo@ hit)
{
    CBaseEntity@ m = hit.pVictim;
    if (m is null || m.IsPlayer() || !m.IsAlive() || hit.flDamage <= 0) return HOOK_CONTINUE;
    const int idx = m.entindex();
    if (idx < 1 || idx >= int(hits.length())) return HOOK_CONTINUE;
    // Invalidate the previous hit even if this one has no matching skill.
    FxSettle(hits[idx]);
    @hits[idx] = null;
    CBasePlayer@ p = cast<CBasePlayer@>(hit.pAttacker);
    if (p is null || !p.IsConnected() || m.IsPlayerAlly() || m.IRelationship(p, true) <= 0)
        return HOOK_CONTINUE;
    CBaseEntity@ gun = p.m_hActiveItem.GetEntity();
    const bool tagged = IsRifleGrenade(hit.pInflictor, p);
    const int projectile = hit.pInflictor is null ? -1 : hit.pInflictor.entindex();
    const bool fromPortal = projectile > 0 && projectile < int(portalShots.length())
        && portalShots[projectile].GetEntity() is hit.pInflictor;
    Profile@ activeData = profiles[p.entindex()];
    // PlayerXP lightning/EMP and RTD thorns/bomb hit with the player as inflictor; never credit the held gun.
    const int uid=SkillProc(p)?-1:ShotId(hit.pInflictor,gun,activeData,tagged,fromPortal);
    int skill=uid<0?-1:groupOf[uid];
    if(skill<0 && !SkillProc(p)) skill=DamageSkill(hit,gun);
    Strike@ s = Strike();
    s.victim = EHandle(m);
    s.attacker = EHandle(p);
    s.skill = skill;
    s.uid=uid;
    s.extra=activeData !is null && activeData.secondaryHit;
    s.rarity=FarmRank(m);
    s.time = g_Engine.time;
    @hits[idx] = s;
    FxObserve(activeData,s,m,hit.bitsDamageType);
    s.pool = KillPool(activeData,hit.pInflictor,gun,skill,tagged,fromPortal);
    // XP bridge v1. Snapshot before any early return for secondary damage.
    CustomKeyvalues@ wmHit=m.GetCustomKeyvalues();
    if(wmHit !is null)
    {
        int snapshot=skill<0?-2:-1;
        if(skill>=0 && activeData !is null) snapshot=skill*101+activeData.lv[skill];
        wmHit.SetKeyvalue("$i_wmx_sample",snapshot);
        wmHit.SetKeyvalue("$i_wmx_owner",p.entindex());
        wmHit.SetKeyvalue("$f_wmx_time",g_Engine.time);
    }
    // Unknown sources can confirm a kill but never borrow the equipped gun's perks.
    if (skill < 0) return HOOK_CONTINUE;
    Profile@ data = PlayerData(p);
    if(s.extra)
    {
        if(gun !is null && uid>=0 && GunId(gun.GetClassname())==uid) s.gun=EHandle(gun);
        return HOOK_CONTINUE;
    }
    const int level = data is null ? 0 : data.lv[skill];
    if (gun !is null && WeaponID(gun.GetClassname()) == skill)
    {
        s.weapon = gun.GetClassname();
        CBasePlayerWeapon@ held = cast<CBasePlayerWeapon@>(gun);
        if (s.pool <= 0 && held !is null && skill > 0 && !tagged && !fromPortal)
            s.pool = held.m_iPrimaryAmmoType;
    }
    if(uid>=0)
    {
        s.weapon="weapon_"+tags[uid];
        if(data !is null && data.pools[uid]>0) s.pool=data.pools[uid];
    }
    if (fromPortal) s.weapon = "weapon_displacer";
    else if (skill == 8 && hit.pInflictor !is null && hit.pInflictor.GetClassname() == "rpg_rocket")
    {
        s.weapon = "weapon_rpg";
        if (data !is null) s.pool = data.rpgPool;
    }
    if (tagged) s.rifleMode = 2;
    else if (skill == 3 && data !is null && data.rifleShot) s.rifleMode = 1;
    const float dist = (p.pev.origin - m.pev.origin).Length();
    const bool woundedEnemy = m.pev.max_health > 0 && m.pev.health <= m.pev.max_health * 0.40f;
    const bool woundedPlayer = p.pev.max_health > 0 && p.pev.health <= p.pev.max_health * 0.50f;
    int percent = DamagePercent(skill, level, dist, woundedEnemy, woundedPlayer);
    const bool fixedCurve = skill == 2 || skill == 4 || skill == 10 || (skill == 3 && !tagged)
        || (skill == 5 && (s.weapon == "weapon_m249" || uid < 0));
    if (fixedCurve) percent = BasePercent(skill, level);
    else if (tagged || skill == 5) percent += 100 + START_BONUS + level - BasePercent(skill, level);
    if (!fixedCurve && data !is null)
    {
        if (level >= 10 && m.pev.max_health > 0 && m.pev.health >= m.pev.max_health) percent += 10;
        if (level >= 30 && dist >= 512.0f) percent += 12;
        if (level >= 50 && woundedPlayer) percent += 15;
        if (level >= 70 && m.pev.max_health > 0 && m.pev.health <= m.pev.max_health * 0.25f) percent += 20;
        if (level >= 80 && LiveChain(data) >= 10) percent += 10;
    }
    s.bonus = percent - (tagged || (skill == 5 && !fixedCurve) ? 100 + START_BONUS + level : BasePercent(skill,level));
    hit.flDamage *= float(percent) * 0.01f;
    if (data !is null)
    {
        if (!data.internalHit && skill == 9 && data.beamDirect.length() < 32)
            data.beamDirect.insertLast(EHandle(m));
        const int power = data.form>=0 && data.form!=s.uid?0:Running(data, skill);
        if (power == 1) hit.flDamage *= 2.0f;
        if (power == 2 && uid==9) hit.flDamage *= 3.0f;
        if (power == 5) hit.flDamage *= 2.0f;
        if (power == 7) hit.flDamage *= 2.0f;
        if (power == 8) hit.flDamage *= 4.0f;
        if (power == 9) hit.flDamage *= 2.5f;
        if (skill == 1 && gun !is null && WeaponID(gun.GetClassname()) == 1
            && ((hit.bitsDamageType & DMG_BULLET) != 0 || (s.weapon == "weapon_357" && hit.pInflictor is gun)))
        {
            CBaseMonster@ target = cast<CBaseMonster@>(m);
            CBasePlayerWeapon@ pistol = cast<CBasePlayerWeapon@>(gun);
            if (target !is null && target.m_LastHitGroup == 1 && pistol !is null && pistol.iMaxClip() > 0)
            {
                pistol.m_iClip = (uid < 0) ? CustomClipCap(pistol, 1, level) : Capacity(pistol,1,level);
                GunState@ st = slots[p.entindex()];
                if (st !is null && st.item.GetEntity() is gun) st.headFill = true;
                if (data.feed && g_Engine.time - data.lastHead >= 0.35f)
                {
                    data.lastHead = g_Engine.time;
                    data.refresh = 0;
                }
            }
        }
    }
    if(data !is null)
    {
        if(uid>=0) AwDamage(p,data,s,hit,m,dist);
        else CustomAwDamage(p,data,s,hit,m,dist);
        if(data.boostU>g_Engine.time) hit.flDamage*=data.guardU>g_Engine.time?3:2.5f;
        if(uid>=0 && LiveU(data,uid)) ImpactU(p,data,hit,m);
    }
    // The revolver uses its own damage source; do not multiply overkill by Wick.
    if (!s.extra && s.weapon == "weapon_357" && hit.pInflictor is gun)
        hit.flDamage = High(1.0f, m.pev.health + 1.0f);
    if (gun !is null && ((uid >= 0 && GunId(gun.GetClassname()) == uid) || (uid < 0 && CustomWeaponSkill(gun.GetClassname()) == skill))) s.gun = EHandle(gun);
    return HOOK_CONTINUE;
}

int ClipReturn(int skill, int tier, int size)
{
    if (size <= 0 || skill == 0) return 0;
    int amount=(size*CLIP_PERCENT+99)/100;
    return amount;
}

void Reward(CBasePlayer@ p, Profile@ data, Strike@ s)
{
    const int skill = s.skill;
    const int t = Tier(data.lv[skill]);
    int hp = 0, ap = 0;
    if (skill == 0) { hp = MeleeHeal(data.lv[0]); ap = hp; }
    if (Running(data, skill) == 2) { hp += 10; ap += 5; }
    if (skill == 5) ap = Scale(t, 3, 6, 10);
    const int power = data.form>=0 && data.form!=s.uid?0:Running(data, skill);
    if (power == 7) ap += 15;
    if (power == 9) { hp += 5; ap += 5; }
    if (data.lv[skill] >= 90 && p.pev.health < p.pev.max_health * 0.3f) hp += 8;
    if (skill == 7)
    {
        hp = Scale(t, 3, 5, 8);
        ap = hp;
    }
    Heal(p, hp, ap);

    if (skill == 1 && Glock(s.weapon)) GlockKill(data,g_Engine.time);
    if (skill == 9 && (s.weapon == "weapon_gauss" || s.weapon == "weapon_egon"))
        s.rounds += Supply(p, s.pool, s.uid==16 && Rank(data,16)>=2?30:10);
    if (skill == 8 && s.weapon == "weapon_rpg")
    {
        ++data.rockets;
        if (data.rockets >= 2)
        {
            data.rockets = 0;
            s.rounds += Supply(p, s.pool, 60);
        }
    }
    CBaseEntity@ gun = s.gun.GetEntity();
    if (gun is null || gun !is p.m_hActiveItem.GetEntity()) return;
    CBasePlayerWeapon@ w = cast<CBasePlayerWeapon@>(gun);
    if (w is null || w.m_iClip < 0 || w.m_fInReload) return;
    const int size = (s.uid==7 && Rank(data,7)>=1)?300:((s.uid<0)?CustomClipCap(w,skill,data.lv[skill]):Capacity(w,skill,data.lv[skill]));
    if (power == 8 && size > 0) { if (w.m_iClip < size) { s.rounds += size - w.m_iClip; w.m_iClip = size; } return; }
    if (size <= 0 || Loaded(w) >= size) return;
    int add = s.uid==10 && Rank(data,10)>=1?(size+9)/10:ClipReturn(skill,t,size);
    if (add > 0)
    {
        const int before=Loaded(w);
        SetLoaded(w,before+add>size?size:before+add);
        s.rounds+=Loaded(w)-before;
    }
}

HookReturnCode OnKill(CBaseMonster@ m, CBaseEntity@ attacker, int gib)
{
    if (m is null || m.IsPlayer() || attacker is null) return HOOK_CONTINUE;
    const int idx = m.entindex();
    if (idx < 1 || idx >= int(hits.length())) return HOOK_CONTINUE;
    Strike@ s = hits[idx];
    CBaseEntity@ victim = m;
    if (s is null || s.counted || s.victim.GetEntity() !is victim
        || s.attacker.GetEntity() !is attacker || s.time != g_Engine.time)
        return HOOK_CONTINUE;
    s.counted = true;
    CBasePlayer@ p = cast<CBasePlayer@>(attacker);
    if (p is null || !p.IsConnected()) return HOOK_CONTINUE;
    Profile@ data = PlayerData(p);
    if (data is null) return HOOK_CONTINUE;
    FxSettle(s,true);
    int hpBefore=int(p.pev.health), apBefore=int(p.pev.armorvalue);
    int axBefore=s.uid>=0?data.ax[s.uid]:0;
    float floorCD=data.form==s.uid?High(g_Engine.time,data.activeUntil):g_Engine.time;
    float cdBefore=High(0,data.readyAt[ClockU(s.uid)]-floorCD);
    const int k = s.skill;
    // OnKill consumes a unique Strike before this point, including late M16 grenades.
    const int power = s.uid<0?0:powers[s.uid];
    if (power == 1 || power == 5 || (s.uid==4 && data.lastRevolverU==2))
    {
        const float floorTime = data.form == s.uid && data.ability!=0 ? High(g_Engine.time,data.activeUntil) : g_Engine.time;
        if (data.readyAt[ClockU(s.uid)] > floorTime)
            data.readyAt[ClockU(s.uid)] = High(floorTime,data.readyAt[ClockU(s.uid)]-1.0f);
    }
    if(s.uid>=0 && LiveU(data,s.uid)) KillU(p,data,s);
    ++data.total;
    if (k >= 0) ++data.credited;
    if(s.uid>=0)
    {
        Award(p,data,s.uid,RankPoints(s.rarity));
        if(p.IsAlive()) HuntBonus(p,data,s);
    }
    if (k >= 0 && data.lv[k] < MAX_LEVEL)
    {
        data.dirty = true;
        CustomKeyvalues@ gold=m.GetCustomKeyvalues();
        bool treasure=gold.HasKeyvalue("$i_lf_gold") && gold.GetKeyvalue("$i_lf_gold").GetInteger()==1;
        data.progress[k]+=treasure?31:1;
        if(treasure) Tell(p,"宝藏怪 · "+NAMES[k]+" 经验额外 +30");
        const int prior=data.lv[k];
        while(data.lv[k]<MAX_LEVEL && data.progress[k]>=Need(data.lv[k]))
        {
            data.progress[k]-=Need(data.lv[k]);
            ++data.lv[k];
        }
        if(data.lv[k]==MAX_LEVEL)
        {
            data.progress[k]=0;
            GroupMilestone(data,k,MAX_LEVEL);
            Recount(data);
            Publish(p,data);
            Tell(p,NAMES[k]+"满级，组内武器至少一觉，高阶进度保留。");
        }
        if(data.lv[k]!=prior)
        {
            RecheckAmmo(p, data);
            const int lv = data.lv[k];
            Tell(p, NAMES[k] + " 升至 Lv." + lv + "，基础伤害 " + BasePercent(k, lv) + "%");
            if (lv/10>prior/10) Tell(p, "解锁 " + Milestone(lv/10*10));
            if (lv == MAX_LEVEL && s.uid>=0) Tell(p, "满级解锁 " + EquippedPower(data,powers[s.uid]) + "，按 R 发动！");
            if (Tier(lv) != Tier(lv - 1)) Tell(p, "专属技能强化！" + DETAILS[k]);
        }
    }
    if (!p.IsAlive()) return HOOK_CONTINUE;
    const int oldHP = int(p.pev.health);
    const int oldAP = int(p.pev.armorvalue);
    // Includes ammo-only weapons and delayed hits. Unknown map entities never borrow the active pool.
    if (s.pool > 0 && (s.uid>=0 || k>=0))
        {
            AmmoLimit@ pool=AmmoEntry(data,s.pool);
            s.rounds+=Supply(p,s.pool,pool is null?1:(pool.limit*3+99)/100);
        }
    if (k >= 0) Reward(p, data, s);
    if (g_Engine.time - data.lastKill >= CHAIN_TIME) data.chain = 0;
    data.lastKill = g_Engine.time;
    ++data.chain;
    if(data.chain%50==0)
    {
        CustomKeyvalues@ notices=p.GetCustomKeyvalues();
        int n=notices.HasKeyvalue("$i_lf_hunt")?notices.GetKeyvalue("$i_lf_hunt").GetInteger():0;
        notices.SetKeyvalue("$i_lf_hunt",n+1);
    }
    if ((data.chain % 5) == 0) Heal(p, 10, 5);
    if (data.chain % 10 == 0) data.rgbStart = g_Engine.time;
    if (k >= 0)
    {
        const int rank = data.lv[k];
        if (rank >= 20 && data.chain % 3 == 0) Heal(p, 3, 0);
        if (rank >= 40 && data.chain % 5 == 0) Heal(p, 0, 5);
        if (rank >= 60 && data.chain % 4 == 0) Heal(p, 4, 4);
        if (rank >= 100 && data.chain % 10 == 0) Heal(p, 15, 10);
        if (s.rifleMode != 0) RifleReward(p, data, s.rifleMode);
    }
    data.feedUntil = g_Engine.time + 1.5f;
    if (data.best < data.chain) data.best = data.chain;
    data.refresh = 0;
    float endCD=data.form==s.uid?High(g_Engine.time,data.activeUntil):g_Engine.time;
    FxKill(p,data,m,s,int(p.pev.health)-hpBefore,int(p.pev.armorvalue)-apBefore,
        s.uid<0?0:data.ax[s.uid]-axBefore,cdBefore-High(0,data.readyAt[ClockU(s.uid)]-endCD));
    if (data.feed)
    {
        ++data.batch;
        if (k >= 0) ++data.batchCredits;
        data.lastSkill = k;
        data.lastBonus = s.bonus;
        data.lastMob = m.GetClassname();
        data.rounds += s.rounds;
        data.healing += int(p.pev.health) - oldHP;
        data.armor += int(p.pev.armorvalue) - oldAP;
    }
    return HOOK_CONTINUE;
}

string Perk(int k, int lv)
{
    const int t = Tier(lv);
    if (k == 0) return "每杀血甲 +" + MeleeHeal(lv) + " 攻速 +" + lv + "%";
    if (k == 7) return "爆炸半径 " + BoltRadius(lv);
    if (k == 4) return "穿甲 " + Pellets(lv) + " 弹丸";
    if (k == 5) return "子弹风暴";
    if (k == 6) return "穿透连狙 30至60发 300RPM";
    if (k == 8) return "RPG每2杀回60 传送枪3倍速";
    if (k == 10) return "宝可梦大师 史诗40% 传说30%";
    if (k == 3) return "左键连射 右键榴弹";
    if (k == 1) return "直线弹道 爆头满弹";
    if(k==2) return "超级瞄准 · 击杀减冷却";
    if(k>=11) return DETAILS[k];
    return "自身血量≤50% 伤害 +" + Scale(t, 25, 50, 100) + "%";
}

string MobName(const string& in name)
{
    if (name == "monster_zombie") return "僵尸";
    if (name == "monster_zombie_barney") return "保安僵尸";
    if (name == "monster_zombie_soldier") return "士兵僵尸";
    if (name == "monster_headcrab") return "猎头蟹";
    if (name == "monster_houndeye") return "猎犬";
    if (name == "monster_alien_slave") return "弗地冈人";
    if (name == "monster_human_grunt") return "陆战队员";
    if (name == "monster_human_assassin") return "女刺客";
    if (name == "monster_male_assassin") return "男刺客";
    if (name == "monster_alien_grunt") return "异形步兵";
    if (name == "monster_shocktrooper") return "电击兵";
    if (name == "monster_pitdrone") return "坑道兽";
    if (name == "monster_bullchicken") return "牛鱿";
    if (name == "monster_gonome") return "变异僵尸";
    return "敌怪";
}

string PerkEn(int k, int lv)
{
    const int t = Tier(lv);
    if (k == 0) return "Heal+" + MeleeHeal(lv) + " Spd+" + lv + "%";
    if (k == 7) return "Blast R=" + BoltRadius(lv);
    if (k == 4) return "AP " + Pellets(lv) + " pellets";
    if (k == 5) return "Bullet Storm";
    if (k == 6) return "Pierce 30-60 300RPM";
    if (k == 8) return "RPG+60/2K Portal x3";
    if (k == 10) return "Pet E40% L30%";
    if (k == 3) return "Auto + GL";
    if (k == 1) return "Zero Spread HS+Mag";
    if (k == 2) return "Aimbot CD-";
    if (k == 11) return "Lifesteal + Pull";
    if (k == 12) return "Poison Cloud";
    if (k == 13) return "Air Strike";
    if (k == 14) return "Mark Blast";
    if (k == 15) return "Laser Array";
    if (k == 16) return "Team Heal/Revive";
    if (k == 17) return "Burn DoT";
    return "LowHP<50% DMG+" + Scale(t, 25, 50, 100) + "%";
}

string MobNameEn(const string& in name)
{
    if (name == "monster_zombie") return "Zombie";
    if (name == "monster_zombie_barney") return "BarneyZombie";
    if (name == "monster_zombie_soldier") return "SoldierZombie";
    if (name == "monster_headcrab") return "Headcrab";
    if (name == "monster_houndeye") return "Houndeye";
    if (name == "monster_alien_slave") return "Vortigaunt";
    if (name == "monster_human_grunt") return "Grunt";
    if (name == "monster_human_assassin") return "Assassin";
    if (name == "monster_male_assassin") return "MaleAssassin";
    if (name == "monster_alien_grunt") return "AlienGrunt";
    if (name == "monster_shocktrooper") return "ShockTrooper";
    if (name == "monster_pitdrone") return "PitDrone";
    if (name == "monster_bullchicken") return "Bullsquid";
    if (name == "monster_gonome") return "Gonome";
    return "Enemy";
}

string AsciiOnlyWM(const string& in s)
{
    string o = "";
    for (uint i = 0; i < s.Length(); ++i)
    {
        uint8 c = s[i];
        if (c >= 32 && c <= 126) o += s.SubString(i, 1);
    }
    return o;
}

string NumbersToEn(const string& in s)
{
    string o = s;
    o.Replace("实扣 ", "DMG ");
    o.Replace("主目标 ", "Main ");
    return AsciiOnlyWM(o);
}

string AbilityLineEn(Profile@ d, int k)
{
    const int power = Specific(d, k);
    if (power == 0 || d.uid < 0 || d.lv[k] < MAX_LEVEL) return "";
    string label = "ULT";
    if (d.uid >= 0 && d.uid < int(tags.length()))
    {
        int slot = (LiveU(d, d.uid) ? d.tier : PickU(d, d.uid)) + 1;
        label = tags[d.uid] + " U" + slot;
    }
    if (Running(d, k) != 0) return label + "  " + TimeLeft(d.activeUntil) + "s  K:" + d.fragU;
    if (g_Engine.time < d.readyAt[ClockU(d.uid)])
        return label + "  CD " + TimeLeft(d.readyAt[ClockU(d.uid)]) + "s";
    if (d.activeUntil > g_Engine.time && d.form >= 0 && d.form != d.uid)
        return "Other ULT " + TimeLeft(d.activeUntil) + "s";
    string rHint = d.modeR == 2 ? "[2xR] " : (d.modeR == 3 ? "[HoldR] " : "[R] ");
    return rHint + label + "  READY";
}

string FxHintEn(CBasePlayer@ p, Profile@ d, int j)
{
    if (j < 0 || !FxOn(d, FX_PASSIVE) || fxQuiet) return "";
    float now = g_Engine.time;
    int rank = Rank(d, j);
    FxState@ x = d.visual;
    bool live = LiveU(d, j);
    if (live && d.activeUntil - now <= 3) return "Ending " + TimeLeft(d.activeUntil) + "s";
    if (j == 0 && live && d.tier == 1) return "Draw " + (5 - d.roundsU) + "/5";
    if (j == 0 && rank >= 2) return rank == 5 ? "Wave " + (live ? 9 : 5) : "Wave " + (d.shots[0] % 3) + "/3";
    if (j == 1 && rank == 5) return (p.pev.button & IN_ATTACK2) != 0 ? "Heavy ON" : "RMB Heavy";
    if (j == 2) return "Stack " + GlockStacks(d, now) + " +" + (FxStacks(d, now) * 3) + "% LS" + (live && d.tier == 1 ? 100 : (rank >= 2 ? 40 : 20)) + "%";
    if (j == 3 && rank == 5) return "Boost " + (d.shots[j] % 5) + "/5";
    if (j == 4 && live && d.tier == 0)
    {
        int next = d.roundsU + 1;
        return "Left " + (7 - next) + " Next:" + (next == 6 ? "Exec" : (next == 5 ? "Pull" : (next == 3 ? "Blast" : (next == 1 ? "Pierce" : "Bounce"))));
    }
    if (j == 4 && rank >= 4) return "6th " + (d.shots[j] % 6) + "/6";
    if ((j == 5 || (j == 7 && rank >= 4) || j == 17) && now - d.focusAt <= 1 && d.focus.IsValid())
    {
        float duration = High(0, d.focusAt - d.streakStart);
        float bonus = j == 5 ? Low(rank >= 3 ? 5 : 3, duration * 2) : Low(j == 7 ? 3 : (rank >= 4 ? 10 : 5), duration);
        return "Ramp " + int(100 + bonus * 100) + "%";
    }
    if (j == 6 && rank >= 2) return (p.pev.velocity.Length() > 40 ? "Moving " : "Still ") +
        string(rank >= 3 && (p.pev.flags & FL_ONGROUND) == 0 ? "Air+" : "");
    if (j == 8)
    {
        int n = rank >= 2 ? 2 : 3;
        string s = "GL " + d.rifleKills + "/" + n + " R:" + d.explosiveKills + "/" + n;
        if (live && (d.tier > 0 || rank == 5))
        { int gate = d.tier == 0 ? 8 : 5; s += " Auto " + (d.shots[8] % gate) + "/" + gate; }
        return s;
    }
    if (j == 9) return "AP " + (rank == 5 ? 24 : (rank >= 1 ? 16 : Pellets(d.lv[4]))) + "p" + (live && d.tier == 2 ? " x2" : "");
    GunState@ st = slots[p.entindex()];
    if (j == 10 && st !is null) return "Spin " + st.burst + "/80 ROF " + (100 + 5 * st.burst) + "%" + (rank == 5 && st.burst >= 80 ? " x3" : "");
    if (j == 11) return live && d.tier == 0 ? "DR 80%" : (rank == 5 ? "DR 70%" : "Spinup");
    if (j == 12) return x.pierce > 0 ? "Pierce " + x.pierce + " Dist " + x.range : "";
    if (j == 13) return "R=" + int(BoltRadius(d.lv[7]) * ReachScale(d, j)) + " Splash " + x.splash;
    if (j == 14 && rank == 5) return "Nuke " + (d.shots[j] % 5) + "/5";
    if (j == 15 && rank == 5) return "Hole " + (d.shots[j] % 3) + "/3";
    if (j == 16) return (p.pev.button & IN_ATTACK2) != 0 ? "Charging" : "Beam+ " + x.beam;
    if (j == 18 && rank == 5) return "Volt " + (d.shots[j] % 10) + "/10";
    if (j == 20) return x.petRank > 0 && x.petRank < int(QUALITY_EN.length()) ? "TopPet " + QUALITY_EN[x.petRank] : "Pet";
    if (j == 21 && live && d.tier == 1) return "Devour " + int(Low(20, d.fragU)) + "/20";
    if (j == 23) return "Nade " + (d.shots[j] % 3) + "/3";
    if (j == 24 && live && d.tier == 0) return "Marks " + d.marks + "/15 " + (x.nextMark > now ? ("" + TimeLeft(x.nextMark) + "s") : "");
    if (j == 25) return "Fields " + x.fields;
    if (j == 27 && x.burn > 0) return "Burn " + x.burn;
    if (j == 22 && x.clouds > 0) return "Cloud " + x.clouds;
    if (j == 26) return "Heal " + x.care + " Rev " + x.revives;
    if ((j == 19 || j == 22 || j == 27) && x.tag == j && now < x.tagUntil)
        return (j == 19 ? "Chase " : (j == 22 ? "Infect " : "Burn ")) + x.tagCount;
    return "";
}

void ClearBatch(Profile@ data)
{
    data.batch = 0;
    data.batchCredits = 0;
    data.rounds = 0;
    data.healing = 0;
    data.armor = 0;
    data.nadeGain = 0;
}

HookReturnCode OnDeath(CBasePlayer@ p, CBaseEntity@ attacker, int gib)
{
    if (p is null) return HOOK_CONTINUE;
    return NewLife(p);
}

int LiveChain(Profile@ data)
{
    return g_Engine.time - data.lastKill >= CHAIN_TIME ? 0 : data.chain;
}

void DrawPanel(CBasePlayer@ p, Profile@ data, int k)
{
    HUDTextParams h;
    h.channel = PANEL_CHANNEL;
    h.x = 0.68f;
    h.y = 0.38f;
    h.effect = 0;
    h.r1 = 115;
    h.g1 = 225;
    h.b1 = 255;
    h.fadeinTime = 0.0f;
    h.holdTime = 1.4f;
    h.fadeoutTime = 0.15f;
    const bool sdivOn = SdivEmit::IsActive(p);
    if (sdivOn)
    {
        string line = "当前武器无专精  !wm all";
        if (k >= 0)
        {
            const int lv = data.lv[k];
            string xp = "已满级";
            if (lv < MAX_LEVEL) xp = "" + data.progress[k] + "/" + Need(lv) + " 击杀";
            line = NAMES[k] + " Lv." + lv + "  " + xp
                + "\n基础伤害 " + BasePercent(k, lv) + "%  " + Perk(k, lv);
            if(k==8) line+="  已攒"+data.rockets;
        }
        CBasePlayerWeapon@ equipped = cast<CBasePlayerWeapon@>(p.m_hActiveItem.GetEntity());
        if (equipped !is null && k>=0)
        {
            AmmoLimit@ reserve = AmmoEntry(data,equipped.m_iPrimaryAmmoType);
            if (reserve !is null)
            {
                line+="\n";
                int cap=(data.uid==7 && Rank(data,7)>=1)?300:((data.uid<0 && IsCustomWeapon(equipped.GetClassname()))?CustomClipCap(equipped,k,data.lv[k]):Capacity(equipped,k,data.lv[k]));
                if(cap>0) line+="弹匣 "+Loaded(equipped)+"/"+cap+" ";
                line+="备弹 "+Backpack(p,reserve)+"/"+reserve.limit;
            }
        }
        string status = AbilityLine(data, k);
        if (Running(data,k) == 2 && data.uid==9) line += "  爆炸弹";
        if (k == 1 && data.feed && g_Engine.time - data.lastHead < 0.85f) line += "  爆头满弹";
        if(k==10)
        {
            int own=0;
            data.visual.petRank=0;
            for(uint z=0;z<pets.length();++z) if(pets[z].owner.GetEntity() is p)
            { ++own; if(pets[z].rank>data.visual.petRank && pets[z].rank<=5) data.visual.petRank=pets[z].rank; }
            line+="\n召唤 "+own+"/10  全服 "+pets.length()+"/30";
        }
        if (!status.IsEmpty()) line += "\n" + status;
        int j=EquippedId(p);
        string hint=FxHint(p,data,j);
        if(!hint.IsEmpty()) line+="\n"+hint;
        if(data.showAw && j>=0 && data.lv[groupOf[j]]==100)
        {
            int rank=Rank(data,j);
            string aw=rank==5?crowns[j]+" +"+((data.ax[j]-10000)/1000):(""+data.ax[j]+"/"+gates[rank+1]);
            line=tags[j]+" "+rank+"觉 "+aw+"\n"+line;
            int phase=int(g_Engine.time*240)%1080;
            if(rank==1){h.r1=65;h.g1=245;h.b1=120;}
            if(rank==2){h.r1=80;h.g1=170;h.b1=255;}
            if(rank==3 && data.fx && !FxOn(data,FX_STILL)){h.r1=210;h.g1=uint8(Rainbow(phase)/2);h.b1=255;}
            if(rank==4 && data.fx && !FxOn(data,FX_STILL)){h.r1=255;h.g1=225;h.b1=uint8(Rainbow(phase));}
            if(rank==5 && data.fx && !FxOn(data,FX_STILL)){h.r1=uint8(Rainbow(phase));h.g1=uint8(Rainbow((phase+720)%1080));h.b1=uint8(Rainbow((phase+360)%1080));}
        }
        else if(data.showAw && j<0 && k>=0 && data.lv[k]==100 && equipped !is null && IsCustomWeapon(equipped.GetClassname()))
        {
            int rank=GroupAwakenRank(data,k);
            int ov=GroupAwakenOverflow(data,k);
            string aw=(rank==5 && ov>0)?(" +"+ov):"";
            line="觉醒共鸣 "+rank+"觉"+aw+"\n"+line;
            int phase=int(g_Engine.time*240)%1080;
            if(rank==1){h.r1=65;h.g1=245;h.b1=120;}
            if(rank==2){h.r1=80;h.g1=170;h.b1=255;}
            if(rank==3 && data.fx && !FxOn(data,FX_STILL)){h.r1=210;h.g1=uint8(Rainbow(phase)/2);h.b1=255;}
            if(rank==4 && data.fx && !FxOn(data,FX_STILL)){h.r1=255;h.g1=225;h.b1=uint8(Rainbow(phase));}
            if(rank==5 && data.fx && !FxOn(data,FX_STILL)){h.r1=uint8(Rainbow(phase));h.g1=uint8(Rainbow((phase+720)%1080));h.b1=uint8(Rainbow((phase+360)%1080));}
        }
        if(line.Length()>440) line=SdivEmit::TruncateUtf8(line,440);
        if (!data.sdivWasActive)
        {
            g_PlayerFuncs.HudMessage(p, h, " ");
            data.sdivWasActive = true;
            data.sdivNextPanelAt = 0.0f;
        }
        const float now = g_Engine.time;
        if (now >= data.sdivNextPanelAt)
        {
            data.sdivNextPanelAt = now + 0.50f;
            SdivEmit::SendPanel(p, "wm_panel", 1, 2.5f, int(h.r1), int(h.g1), int(h.b1), line);
        }
        return;
    }
    if (data.sdivWasActive)
    {
        SdivEmit::ClearPanel(p, "wm_panel");
        data.sdivWasActive = false;
    }
    // 原版 HudMessage 通道 3：纯 ASCII 英文输出，避免未安装 MetaHookSv/CaptionMod 时显示问号
    string line = "No Mastery  !wm all";
    if (k >= 0)
    {
        const int lv = data.lv[k];
        string xp = "MAX";
        if (lv < MAX_LEVEL) xp = "" + data.progress[k] + "/" + Need(lv) + " kills";
        line = NAMES_EN[k] + " Lv." + lv + "  " + xp
            + "\nDMG " + BasePercent(k, lv) + "%  " + PerkEn(k, lv);
        if (k == 8) line += "  Saved " + data.rockets;
    }
    CBasePlayerWeapon@ equipped = cast<CBasePlayerWeapon@>(p.m_hActiveItem.GetEntity());
    if (equipped !is null && k >= 0)
    {
        AmmoLimit@ reserve = AmmoEntry(data, equipped.m_iPrimaryAmmoType);
        if (reserve !is null)
        {
            line += "\n";
            int cap = (data.uid == 7 && Rank(data, 7) >= 1) ? 300 : ((data.uid < 0 && IsCustomWeapon(equipped.GetClassname())) ? CustomClipCap(equipped, k, data.lv[k]) : Capacity(equipped, k, data.lv[k]));
            if (cap > 0) line += "Mag " + Loaded(equipped) + "/" + cap + " ";
            line += "Ammo " + Backpack(p, reserve) + "/" + reserve.limit;
        }
    }
    string status = AbilityLineEn(data, k);
    if (Running(data, k) == 2 && data.uid == 9) line += "  Explosive";
    if (k == 1 && data.feed && g_Engine.time - data.lastHead < 0.85f) line += "  HS Refill";
    if (k == 10)
    {
        int own = 0;
        data.visual.petRank = 0;
        for (uint z = 0; z < pets.length(); ++z) if (pets[z].owner.GetEntity() is p)
        { ++own; if (pets[z].rank > data.visual.petRank && pets[z].rank <= 5) data.visual.petRank = pets[z].rank; }
        line += "\nPets " + own + "/10  Srv " + pets.length() + "/30";
    }
    if (!status.IsEmpty()) line += "\n" + status;
    int j = EquippedId(p);
    string hint = FxHintEn(p, data, j);
    if (data.fx && !fxQuiet && data.visual.digitEnd > g_Engine.time && FxOn(data, FX_DIGITS))
        hint += (hint.IsEmpty() ? "" : "  ") + NumbersToEn(data.visual.numbers);
    if (!hint.IsEmpty()) line += "\n" + hint;
    if (data.showAw && j >= 0 && data.lv[groupOf[j]] == 100)
    {
        int rank = Rank(data, j);
        string aw = rank == 5 ? ("MAX +" + ((data.ax[j] - 10000) / 1000)) : ("" + data.ax[j] + "/" + gates[rank + 1]);
        line = tags[j] + " AW" + rank + " " + aw + "\n" + line;
        int phase = int(g_Engine.time * 240) % 1080;
        if (rank == 1) { h.r1 = 65; h.g1 = 245; h.b1 = 120; }
        if (rank == 2) { h.r1 = 80; h.g1 = 170; h.b1 = 255; }
        if (rank == 3 && data.fx && !FxOn(data, FX_STILL)) { h.r1 = 210; h.g1 = uint8(Rainbow(phase) / 2); h.b1 = 255; }
        if (rank == 4 && data.fx && !FxOn(data, FX_STILL)) { h.r1 = 255; h.g1 = 225; h.b1 = uint8(Rainbow(phase)); }
        if (rank == 5 && data.fx && !FxOn(data, FX_STILL)) { h.r1 = uint8(Rainbow(phase)); h.g1 = uint8(Rainbow((phase + 720) % 1080)); h.b1 = uint8(Rainbow((phase + 360) % 1080)); }
    }
    else if (data.showAw && j < 0 && k >= 0 && data.lv[k] == 100 && equipped !is null && IsCustomWeapon(equipped.GetClassname()))
    {
        int rank = GroupAwakenRank(data, k);
        int ov = GroupAwakenOverflow(data, k);
        string aw = (rank == 5 && ov > 0) ? (" +" + ov) : "";
        line = "Resonance AW" + rank + aw + "\n" + line;
        int phase = int(g_Engine.time * 240) % 1080;
        if (rank == 1) { h.r1 = 65; h.g1 = 245; h.b1 = 120; }
        if (rank == 2) { h.r1 = 80; h.g1 = 170; h.b1 = 255; }
        if (rank == 3 && data.fx && !FxOn(data, FX_STILL)) { h.r1 = 210; h.g1 = uint8(Rainbow(phase) / 2); h.b1 = 255; }
        if (rank == 4 && data.fx && !FxOn(data, FX_STILL)) { h.r1 = 255; h.g1 = 225; h.b1 = uint8(Rainbow(phase)); }
        if (rank == 5 && data.fx && !FxOn(data, FX_STILL)) { h.r1 = uint8(Rainbow(phase)); h.g1 = uint8(Rainbow((phase + 720) % 1080)); h.b1 = uint8(Rainbow((phase + 360) % 1080)); }
    }
    if (line.Length() > 440) line = line.SubString(0, 440);
    g_PlayerFuncs.HudMessage(p, h, line);
}

// Rate-limit only the display. OnKill has already applied every valid reward.
void DrawFeed(CBasePlayer@ p, Profile@ data)
{
    HUDTextParams h;
    h.channel = FEED_CHANNEL;
    h.x = -1.0f;
    h.y = 0.70f;
    h.effect = 0;
    h.r1 = 240;
    h.g1 = 245;
    h.b1 = 225;
    if (data.chain >= 3) { h.r1 = 255; h.g1 = 205; h.b1 = 65; }
    if (data.chain >= 10 && data.fx && !fxQuiet && !FxOn(data,FX_STILL))
    {
        const int phase = (int((g_Engine.time - data.rgbStart) * 240.0f) + 90 * (data.chain / 10)) % 1080;
        h.r1 = uint8(Rainbow(phase));
        h.g1 = uint8(Rainbow((phase + 720) % 1080));
        h.b1 = uint8(Rainbow((phase + 360) % 1080));
    }
    h.fadeinTime = 0.0f;
    const int left = TimeLeft(data.lastKill + CHAIN_TIME);
    data.shownSeconds = left;
    data.nextFeed = g_Engine.time + (data.chain >= 10 ? 0.10f : 0.45f);
    h.holdTime = 0.80f;
    h.fadeoutTime = 0.08f;
    if (left == 0)
    {
        g_PlayerFuncs.HudMessage(p, h, " ");
        ClearBatch(data);
        return;
    }
    if (left <= 3 && data.chain < 10) { h.r1 = 255; h.g1 = 100; h.b1 = 70; }
    string bar = "";
    for (int i = 0; i < 10; ++i) bar += i < left ? "|" : ".";
    string msg = "" + data.chain + " Chain  [" + bar + "] " + left + "s";
    FxState@ x = data.visual;
    if (left <= 3) msg += "  EXPIRING";
    else if (FxOn(data, FX_STREAK))
    {
        string tEn = FX_TITLES_EN[SdivEmit::FxTier(data.chain)];
        if (!tEn.IsEmpty()) msg += "  " + tEn;
    }
    if (!fxQuiet && FxOn(data, FX_SCORE)) msg += "  " + FxGrade(x.fight);
    if (data.batch > 0)
    {
        if (SdivEmit::IsActive(p))
        {
            string details = "击杀 " + MobName(data.lastMob);
            if (data.batch > 1) details = "击杀 ×" + data.batch + "  专精击杀 " + data.batchCredits;
            else if (data.lastSkill < 0) details += "  未计入专精";
            else
            {
                details += "  " + NAMES[data.lastSkill];
                if (data.lastBonus > 0) details += " 技能 +" + data.lastBonus + "%";
            }
            if (data.nadeGain > 0) details += " 榴弹 +" + data.nadeGain;
            if (data.rounds > 0) details += " 子弹 +" + data.rounds;
            if (data.healing > 0) details += " 生命 +" + data.healing;
            if (data.armor > 0) details += " 护甲 +" + data.armor;
            if (x.bonusCD > 0 && FxOn(data, FX_PASSIVE)) details += " 冷却-" + (x.bonusCD / 10) + "." + (x.bonusCD % 10) + "秒";
            x.bonusCD = 0;
            if (details.Length() > 114) details = "击杀 x" + data.batch + " 回弹+" + data.rounds + " 血+" + data.healing + " 甲+" + data.armor;
            data.lastLine = details;
            SdivEmit::SendAction(p, "bonus", details);
            ClearBatch(data);
            return;
        }
        string detailsEn = "Kill " + MobNameEn(data.lastMob);
        if (data.batch > 1) detailsEn = "Kills x" + data.batch + "  WM " + data.batchCredits;
        else if (data.lastSkill < 0) detailsEn += "  No WM";
        else
        {
            detailsEn += "  " + NAMES_EN[data.lastSkill];
            if (data.lastBonus > 0) detailsEn += " +" + data.lastBonus + "%";
        }
        if (data.nadeGain > 0) detailsEn += " GL+" + data.nadeGain;
        if (data.rounds > 0) detailsEn += " Ammo+" + data.rounds;
        if (data.healing > 0) detailsEn += " HP+" + data.healing;
        if (data.armor > 0) detailsEn += " AP+" + data.armor;
        if (x.bonusCD > 0 && FxOn(data, FX_PASSIVE)) detailsEn += " CD-" + (x.bonusCD / 10) + "." + (x.bonusCD % 10) + "s";
        x.bonusCD = 0;
        if (detailsEn.Length() > 114) detailsEn = "Kills x" + data.batch + " Ammo+" + data.rounds + " HP+" + data.healing + " AP+" + data.armor;
        data.lastLine = detailsEn;
        ClearBatch(data);
    }
    if (SdivEmit::IsActive(p)) return;
    if (g_Engine.time < data.feedUntil && !data.lastLine.IsEmpty())
        msg += "\n" + AsciiOnlyWM(data.lastLine);
    g_PlayerFuncs.HudMessage(p, h, msg);
}

void HudTick()
{
    In4UltPollAll();
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p is null || !p.IsConnected() || !p.IsAlive()) continue;
        Profile@ data = PlayerData(p);
        if (data is null) continue;
        const int remaining = TimeLeft(data.lastKill + CHAIN_TIME);
        FxFrame(p,data,g_Engine.time);
        if (data.feed && data.chain > 0 && (data.batch > 0 || remaining == 0
            || remaining != data.shownSeconds || g_Engine.time >= data.nextFeed))
            DrawFeed(p, data);
        if (remaining == 0) {data.chain=0; if(data.visual.fight.count>0) FxEndFight(p,data,true);}
        if (data.glockKills > 0 && g_Engine.time - data.lastGlock >= CHAIN_TIME)
        {
            if(Rank(data,2)>=4 && data.glockKills>1)
            { data.storedGlock=(data.glockKills-1)/2; data.expireGlock=data.lastGlock+20; }
            data.glockKills = 0;
            data.refresh = 0;
        }
        if(!p.IsAlive()) continue;
        Publish(p,data);
        if (!data.panel) continue;
        CBaseEntity@ gun = p.m_hActiveItem.GetEntity();
        if (gun is null) { data.shown = -2; continue; }
        const int k = WeaponID(gun.GetClassname());
        if (k == data.shown && (k < 0 || g_Engine.time < data.refresh)) continue;
        data.shown = k;
        data.refresh = g_Engine.time + (Rank(data,data.uid)>=3?0.15f:0.45f);
        DrawPanel(p, data, k);
    }
}

void ShowSkill(CBasePlayer@ p, Profile@ data, int k)
{
    const int lv = data.lv[k];
    string xp = "已满级";
    if (lv < MAX_LEVEL) xp = "" + data.progress[k] + "/" + Need(lv) + " 击杀";
    Tell(p, "" + (k+1) + " " + NAMES[k] + " Lv." + lv + " | " + xp
        + " | 基础伤害 " + BasePercent(k, lv) + "% | 技能 " + Tier(lv) + "/3");
    Tell(p, "当前 " + Perk(k, lv));
    Tell(p, DETAILS[k]);
    if (k == 1) Tell(p,"Glock 10秒内续杀每次+3%无上限，吸血20% | 沙鹰爆炸 | 左轮穿透秒杀");
    if (k == 5) Tell(p,"每发+5%，最多原速500%，停火0.45秒重置，M249满级500发。");
    if(k==2) Tell(p,"与 M16 共用超级瞄准");
    if (k == 3)
    {
        Tell(p, "射速 +" + lv + "%  弹匣 " + (60 + lv) + "  榴弹进度 左" + data.rifleKills + " 右" + data.explosiveKills + " /"+(Rank(data,8)>=2?2:3));
        AmmoLimit@ nades = AmmoEntry(data,data.nadeAmmo);
        if (nades !is null) Tell(p, "榴弹备弹 " + Backpack(p,nades) + "/" + nades.limit);
    }
    if (lv >= 10) Tell(p, "最近解锁 " + Milestone((lv/10)*10) + "  !wm perks 查看全部");
    if (k == 9) Tell(p, "高斯和胶子炮辅助判定半径 +" + (lv*96/100) + " 单位");
    if (k > 0) Tell(p, "击杀回弹 | 每秒恢复上限10% | 按武器扩容，共用弹药只回一次。");
    if (k > 0)
    {
        CBasePlayerWeapon@ gun = cast<CBasePlayerWeapon@>(p.m_hActiveItem.GetEntity());
        if (gun !is null && WeaponID(gun.GetClassname()) == k && gun.m_iPrimaryAmmoType >= 0)
        {
            const int idx = gun.m_iPrimaryAmmoType;
            int cap = GunId(gun.GetClassname())==7 && Rank(data,7)>=1?300:Capacity(gun,k,lv);
            AmmoLimit@ a = AmmoEntry(data,idx);
            string info = "备弹 " + p.m_rgAmmo(idx) + "/" + p.GetMaxAmmo(idx);
            if (a !is null) info = "备弹 " + Backpack(p,a) + "/" + a.limit;
            if (cap > 0) info = "弹匣 " + Loaded(gun) + "/" + cap + " | " + info;
            Tell(p, info);
        }
    }
    if(data.uid>=0 && groupOf[data.uid]==k)
    {
        int slot=3*data.uid+PickU(data,data.uid);
        Tell(p,"100级 双击R "+uNames[slot]+"  持续"+uTime[slot]+"秒 基础冷却"+uWait[slot]+"秒 | !ult");
    }
    else Tell(p,"持有对应武器后输入 !ult 查看三档大招");
}

void ShowList(CBasePlayer@ p, Profile@ data)
{
    for (int line = 0; line*5 < SKILLS; ++line)
    {
        string text;
        for (int i = 5 * line; i < SKILLS && i < 5 * line + 5; ++i)
            text += "" + (i+1) + "." + NAMES[i] + " Lv" + data.lv[i] + "  ";
        Tell(p, text);
    }
    Tell(p, "输入 !wm 5 查看第5项技能。");
}

void Help(CBasePlayer@ p)
{
    Tell(p, "!wm 当前专精 | !wm all 全部 | !wm 1 到 !wm 18 详情 | !aw 觉醒");
    Tell(p, "!wm perks 十级技能 | !wm blast 开关弩箭实测");
    Tell(p, "!wm stats 本图战绩 | !wm hud 开关面板 | !wm feed 开关击杀提示");
    if (g_PlayerFuncs.AdminLevel(p) >= ADMIN_YES)
    {
        Tell(p, "!wm set 0 同步清除目标组觉醒点，设 1~99 级保留觉醒。");
        Tell(p, "!wm who 查编号 | !wm max 自己满级 | !wm set 25 自己全部25级");
        Tell(p, "!wm set 等级 [me/#编号/all] [专精编号] | !wm max [me/#编号/all] [专精编号]");
        Tell(p, "调级将重置所选专精的级内进度；all 仅影响当前在线玩家。");
    }
}

// Group level is shared. Further awakening and explicit !aw overrides are per weapon.
void GroupMilestone(Profile@ data,int skill,int level)
{
    if(level!=0 && level!=MAX_LEVEL) return;
    for(int j=0;j<GUNS;++j)
    {
        if(groupOf[j]!=skill) continue;
        if(level==0) data.ax[j]=0;
        else if(data.ax[j]<gates[1]) data.ax[j]=gates[1];
    }
    data.dirty=true;
}

void SetLevels(Profile@ data, int skill, int level)
{
    for (int i = 0; i < SKILLS; ++i)
    {
        if (skill != -1 && skill != i) continue;
        if(level==0 || data.lv[i]!=level) GroupMilestone(data,i,level);
        data.lv[i] = level;
        data.progress[i] = 0;
        if (i == 8) data.rockets = 0;
    }
    data.dirty = true;
    Recount(data);
}

void Admin(CBasePlayer@ admin, const CCommand@ cmd)
{
    if (g_PlayerFuncs.AdminLevel(admin) < ADMIN_YES)
    {
        Tell(admin, "只有服务器管理员可以使用此指令。");
        return;
    }
    const int argc = cmd.ArgC();
    if (cmd[1] == "who")
    {
        for (int i = 1; i <= g_Engine.maxClients; ++i)
        {
            CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(i);
            if (q !is null && q.IsConnected()) Tell(admin, "#" + i + " " + string(q.pev.netname));
        }
        return;
    }
    const bool maxed = cmd[1] == "max";
    const int first = maxed ? 2 : 3;
    if ((!maxed && cmd[1] != "set") || argc < first || argc > first + 2)
    {
        Help(admin);
        return;
    }
    const int level = maxed ? MAX_LEVEL : Number(cmd[2], MAX_LEVEL);
    if (level < 0) { Tell(admin, "等级必须是 0 到 100 的整数。"); return; }
    string target = "me";
    if (argc > first) target = cmd[first];
    int slot = admin.entindex();
    if (target == "all") slot = 0;
    else if (target != "me")
    {
        if (target.Length() < 2 || target.SubString(0, 1) != "#")
        {
            Tell(admin, "目标用 me、#编号 或 all。用 !wm who 查看编号。");
            return;
        }
        slot = Number(target.SubString(1), g_Engine.maxClients);
        if (slot <= 0) { Tell(admin, "玩家编号无效。"); return; }
    }
    int skill = -1;
    if (argc == first + 2)
    {
        int selector = Number(cmd[first + 1], SKILLS);
        if (selector < 1) { Tell(admin, "专精编号必须为 1 到 18。"); return; }
        skill = selector - 1;
    }
    string label = "全部专精";
    if (skill >= 0) label = NAMES[skill];
    int changed = 0, failed = 0, pending = 0;
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        if (slot != 0 && slot != i) continue;
        CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(i);
        if (q is null || !q.IsConnected()) continue;
        Profile@ data = PlayerData(q);
        if (data is null) { ++pending; continue; }
        CancelAbility(q, data);
        SetLevels(data, skill, level);
        Publish(q,data);
        RecheckAmmo(q, data);
        ++changed;
        const bool stored = Save(data);
        if (!stored) ++failed;
        Tell(q, "管理员已将" + label + "设为 Lv." + level + (level==0?"，对应觉醒已清零":"") + (stored ? "，已保存。" : "，写盘失败，稍后重试。"));
    }
    Tell(admin, "已调整 " + changed + " 人 | 待认证 " + pending + " | 写盘失败 " + failed);
    g_Game.AlertMessage(at_console, "[WeaponMastery] admin #" + admin.entindex()
        + " target=" + target + " skill=" + (skill+1) + " level=" + level + " changed=" + changed + "\n");
}

HookReturnCode OnChat(SayParameters@ args)
{
    const CCommand@ cmd = args.GetArguments();
    if(cmd.ArgC()>0 && (cmd[0]=="!fx" || cmd[0]=="!record"))
    {
        args.ShouldHide=true;
        FxCommand(args.GetPlayer(),cmd);
        return HOOK_HANDLED;
    }
    if(cmd.ArgC()>0 && (cmd[0]=="!ult" || (cmd[0]=="!wm" && cmd.ArgC()>1 && cmd[1]=="fx")))
    {
        args.ShouldHide=true;
        UltChat(args.GetPlayer(),cmd);
        return HOOK_HANDLED;
    }
    if(cmd.ArgC()>0 && cmd[0]=="!aw")
    {
        args.ShouldHide=true;
        AwChat(args.GetPlayer(),cmd);
        return HOOK_HANDLED;
    }
    if (cmd.ArgC() < 1 || cmd[0] != "!wm") return HOOK_CONTINUE;
    args.ShouldHide = true;
    CBasePlayer@ p = args.GetPlayer();
    if (cmd.ArgC() == 2 && cmd[1] == "version")
    {
        Tell(p,"WeaponMastery 5.2 beta | !fx !record | 火箭错峰 | 按武器扩容 | 每秒回复10%");
        return HOOK_HANDLED;
    }
    if (cmd.ArgC() > 1 && (cmd[1] == "who" || cmd[1] == "max" || cmd[1] == "set"))
    {
        Admin(p, cmd);
        return HOOK_HANDLED;
    }
    if(cmd.ArgC()==2 && (cmd[1]=="r1" || cmd[1]=="r2" || cmd[1]=="r3" || cmd[1]=="cast"))
    {
        Profile@ d=PlayerData(p);
        if(d is null) return HOOK_HANDLED;
        if(cmd[1]=="cast") d.castNow=p.IsAlive();
        else { d.modeR=cmd[1]=="r1"?1:(cmd[1]=="r2"?2:3); d.dirty=true; Tell(p,"大招触发模式: "+(d.modeR==1?"单击R":(d.modeR==2?"双击R(默认)":"长按R"))); }
        return HOOK_HANDLED;
    }
    if (cmd.ArgC() > 2 || (cmd.ArgC() == 2 && cmd[1] == "help"))
    {
        Help(p);
        return HOOK_HANDLED;
    }
    Profile@ data = PlayerData(p);
    if (data is null)
    {
        Tell(p, "未取得有效 SteamID，暂时仅有基础增伤。");
        return HOOK_HANDLED;
    }
    if (data.warned) Tell(p, "存档失败，请管理员检查 store 权限和配额。");
    if (cmd.ArgC() == 1)
    {
        if (IsIn4UltActive(p))
        {
            SyncIn4WmSnapshot(p, data);
            CustomKeyvalues@ kv = p.GetCustomKeyvalues();
            if (kv !is null)
            {
                data.in4WmOpenSeq = (data.in4WmOpenSeq >= 200000000) ? 1 : (data.in4WmOpenSeq + 1);
                kv.SetKeyvalue("$i_wm_open_wm_seq", (data.in4WmOpenSeq << 2) | 0);
            }
            return HOOK_HANDLED;
        }
        CBaseEntity@ gun = p.m_hActiveItem.GetEntity();
        int k = gun is null ? -1 : WeaponID(gun.GetClassname());
        if (k >= 0) ShowSkill(p, data, k);
        else Tell(p, "当前武器没有对应专精。输入 !wm all 查看专精列表。");
    }
    else if (cmd[1] == "fallback" || cmd[1] == "menu" || cmd[1] == "classic")
    {
        CBaseEntity@ gun = p.m_hActiveItem.GetEntity();
        int k = gun is null ? -1 : WeaponID(gun.GetClassname());
        if (k >= 0) ShowSkill(p, data, k);
        else ShowList(p, data);
    }
    else if (cmd[1] == "perks")
    {
        for (int i = 10; i <= 100; i += 20) Tell(p, Milestone(i) + " | " + Milestone(i + 10));
    }
    else if (cmd[1] == "blast")
    {
        data.checkBlast = !data.checkBlast;
        ResetReport(data);
        data.nextReport = 0;
        Tell(p, data.checkBlast ? "已开弩箭实测。瞄准敌人脚边地面射击。" : "弩箭实测已关闭。");
    }
    else if (cmd[1] == "stats")
    {
        Tell(p, "本图本次在线击杀 " + data.total + " | 专精击杀 " + data.credited
            + " | 当前连杀 " + LiveChain(data) + " | 最高连杀 " + data.best);
    }
    else if (cmd[1] == "hud")
    {
        data.panel = !data.panel;
        data.shown = -2;
        Tell(p, data.panel ? "武器面板已开启。" : "武器面板已关闭。");
    }
    else if (cmd[1] == "feed")
    {
        data.feed = !data.feed;
        ClearBatch(data);
        data.feedUntil = 0;
        data.nextFeed = 0;
        Tell(p, data.feed ? "击杀与连杀提示已开启。" : "击杀与连杀提示已关闭。");
    }
    else if (cmd[1] == "all") ShowList(p, data);
    else
    {
        int choice = Number(cmd[1], SKILLS);
        if (choice >= 1) ShowSkill(p, data, choice - 1);
        else Help(p);
    }
    return HOOK_HANDLED;
}

const float RELOAD_SPEED_MULT = 6.0f;
const float SHELL_INTERVAL = 0.08f;
const float EMPTY_FIRST_SHELL = 0.14f;
const float RPG_RELOAD_TIME = 0.35f;
const float SHOT_INTERVAL = 0.16f;   // 连喷每秒最多约 6.25 发
const float RIFLE_INTERVAL = 0.085f; // M16 每秒最多约 11.8 发
const float GRENADE_INTERVAL = 0.65f;
const float RIFLE_RELOAD = 0.52f;
const int RIFLE_SIZE = 60;
const Vector SHOT_SPREAD(0.08716f, 0.04362f, 0.0f);
const int MASK_FIRE = IN_ATTACK | IN_ATTACK2;

class GunState
{
    EHandle item;
    int skill = -1;
    int level = -1;
    int capacity = 0;
    int keys = 0;
    int oldClip = 0;
    int oldReserve = 0;
    float rate = 1.0f;
    float oldPrimary = 0;
    float oldSecondary = 0;
    bool stream = false;
    int extra = 0;
    int fraction = 0;
    float nextExtra = 0;
    float step = 0;
    int burst = 0;
    float lastSpent = -5;
    float animAt = 0;
    int swing = 0;
    bool pending = false;
    bool barrage = false;
    int remaining = 0;
    float launchedAt = 0;
    EHandle lastRocket;
    float soundAt = 0.0f;
    bool charging = false;
    bool wick = false;
    bool blade = false;
    bool headFill = false;
    string name;
    bool nativeReload = false;
    float fillAt = 0.0f;
    float shotAt = 0.0f;
    float grenadeAt = 0.0f;
    float idleAt = 0.0f;
    float dryAt = 0.0f;
    bool firstEquip = false;
}

array<GunState@> slots(33);
array<EHandle> initializedClip;

void InitWeapons()
{
    for (uint i = 0; i < slots.length(); ++i) @slots[i] = null;
    stormShots.resize(0);
    stormShooters.resize(0);
    stormShots.resize(g_Engine.maxEntities);
    stormShooters.resize(g_Engine.maxEntities);
    portalShots.resize(0);
    portalShots.resize(g_Engine.maxEntities);
    launched.resize(0);
    owners.resize(0);
    launched.resize(g_Engine.maxEntities);
    owners.resize(g_Engine.maxEntities);
    initializedClip.resize(0);
    initializedClip.resize(g_Engine.maxEntities);
    g_Game.PrecacheModel("models/grenade.mdl");
    g_Game.PrecacheOther("rpg_rocket");
    g_Game.PrecacheModel("models/w_squeak.mdl");
    g_SoundSystem.PrecacheSound("squeek/sqk_deploy1.wav");
    g_SoundSystem.PrecacheSound("weapons/sniper_fire.wav");
    g_SoundSystem.PrecacheSound("weapons/rocketfire1.wav");
    g_SoundSystem.PrecacheSound("weapons/displacer_fire.wav");
    blastSprite = g_Game.PrecacheModel("sprites/zerogxplode.spr");
    g_SoundSystem.PrecacheSound("weapons/xbow_fire1.wav");
    g_SoundSystem.PrecacheSound("weapons/reload3.wav");
    g_SoundSystem.PrecacheSound("weapons/cbar_hitbod1.wav");
    g_SoundSystem.PrecacheSound("weapons/cbar_miss1.wav");
    g_SoundSystem.PrecacheSound("weapons/357_shot1.wav");
    g_SoundSystem.PrecacheSound("weapons/desert_eagle_fire.wav");
    g_SoundSystem.PrecacheSound("weapons/pl_gun3.wav");
    g_SoundSystem.PrecacheSound("weapons/sbarrel1.wav");
    g_SoundSystem.PrecacheSound("weapons/m16_single.wav");
    g_SoundSystem.PrecacheSound("weapons/glauncher.wav");
    g_SoundSystem.PrecacheSound("weapons/357_cock1.wav");
}

int Reserve(CBasePlayer@ p, int ammo)
{
    return ammo >= 0 ? p.m_rgAmmo(ammo) : 0;
}

// The only primary-ammo transfer. Re-read both values at commit time;
// a pending reload never holds a stale reserve or deducts anything in advance.
int TransferCount(int clip, int capacity, int reserve, int requested)
{
    if (clip < 0 || clip >= capacity || reserve <= 0 || requested <= 0) return 0;
    int n = capacity - clip;
    if (n > reserve) n = reserve;
    if (n > requested) n = requested;
    return n;
}

int Fill(CBasePlayer@ p, CBasePlayerWeapon@ w, int capacity, int requested)
{
    const int ammo = w.m_iPrimaryAmmoType;
    const int reserve = Reserve(p, ammo);
    const int count = TransferCount(Loaded(w), capacity, reserve, requested);
    if (count > 0)
    {
        p.m_rgAmmo(ammo, reserve - count);
        SetLoaded(w,Loaded(w)+count);
    }
    return count;
}

void Dry(CBasePlayer@ p, GunState@ state, float now)
{
    if (now < state.dryAt) return;
    state.dryAt = now + 0.40f;
    g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_WEAPON, "weapons/357_cock1.wav", 0.65f, ATTN_NORM, 0, PITCH_NORM);
}

void ShotFX(CBasePlayer@ p, CBasePlayerWeapon@ w, int seq, const string& in sound)
{
    p.pev.effects |= EF_MUZZLEFLASH;
    p.m_iWeaponVolume = LOUD_GUN_VOLUME;
    p.m_iWeaponFlash = NORMAL_GUN_FLASH;
    p.SetAnimation(PLAYER_ATTACK1);
    w.SendWeaponAnim(seq, 0, 0);
    g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_WEAPON, sound, 0.9f, ATTN_NORM, 0, PITCH_NORM);
}

// One trigger event, one round, one FireBullets call. Do not write m_iClip
// after FireBullets: kill rewards can add rounds from inside the damage hooks.
bool FireRound(CBasePlayer@ p, CBasePlayerWeapon@ w, bool shotgun)
{
    if (p.pev.waterlevel == WATERLEVEL_HEAD || w.m_iClip < 0) return false;
    const int ammo = w.m_iPrimaryAmmoType;
    if (w.m_iClip > 0) --w.m_iClip;
    else
    {
        if (!shotgun) return false;
        const int reserve = Reserve(p, ammo);
        if (reserve <= 0) return false;
        p.m_rgAmmo(ammo, reserve - 1);
    }

    const Vector src = p.GetGunPosition();
    Math.MakeVectors(p.pev.v_angle + p.pev.punchangle);

    if (shotgun)
    {
        GunState@ shotState = slots[p.entindex()];
        if (shotState is null || g_Engine.time >= shotState.soundAt)
        {
            ShotFX(p, w, 2, "weapons/sbarrel1.wav");
            if (shotState !is null) shotState.soundAt = g_Engine.time + SHOT_INTERVAL - 0.005f;
        }
        else w.SendWeaponAnim(2, 0, 0);
        p.pev.punchangle.x = -2.5f;
        Buckshot(p,w,shotState is null ? 0 : shotState.level);
    }
    else
    {
        ShotFX(p, w, 4, "weapons/m16_single.wav");
        p.pev.punchangle.x = -0.8f;
        Profile@ d = profiles[p.entindex()];
        if (d !is null) d.rifleShot = true;
        bool smart=Running(d,3)==5;
        if(smart) p.pev.punchangle=g_vecZero;
        Vector aim=smart?LockAim(p,d):p.GetAutoaimVector(AUTOAIM_5DEGREES);
        p.FireBullets(1,src,aim,smart?g_vecZero:VECTOR_CONE_2DEGREES,8192,BULLET_PLAYER_SAW,2);
        if(d !is null)
        {
            ++d.shots[8];
            if(smart && (d.tier>0 || Rank(d,8)==5) && d.shots[8]%(d.tier>0?5:8)==0 && p.IsAlive())
                Launch(p,w,true);
        }
        if (d !is null) d.rifleShot = false;
    }
    return true;
}

bool Launch(CBasePlayer@ p, CBasePlayerWeapon@ w,bool freeShot=false)
{
    if (p.pev.waterlevel == WATERLEVEL_HEAD) return false;
    const int ammo = NadePool(w);
    const bool loaded = w.m_iClip2 > 0;
    const int reserve = Reserve(p, ammo);
    if (!freeShot && !loaded && reserve <= 0) return false;

    Vector forward, right, up;
    g_EngineFuncs.AngleVectors(p.pev.v_angle + p.pev.punchangle, forward, right, up);
    const Vector src = p.GetGunPosition();
    const Vector muzzle = src + forward * 16.0f + right * 4.0f;
    TraceResult tr;
    g_Utility.TraceLine(src, muzzle, dont_ignore_monsters, p.edict(), tr);
    if (tr.fStartSolid != 0 || tr.fAllSolid != 0 || tr.flFraction < 1.0f) return false;
    if(g_EngineFuncs.NumberOfEntities()+2>=g_Engine.maxEntities*0.8f) return false;
    Profile@ shooter=profiles[p.entindex()];
    if(freeShot && shooter !is null) forward=LockAim(p,shooter);
    CGrenade@ grenade = g_EntityFuncs.ShootContact(p.pev, muzzle, forward * 900.0f);
    if (grenade is null) return false;
    if(LiveU(shooter,8) && FxOn(shooter,FX_RUN) && shooter.visual.mode!=0 && (shooter.modeFX&1)==0)
        FxBeam(p,shooter,muzzle,muzzle+forward*55,fxPalette[6],3,6);
    const int g = grenade.entindex();
    if (g > 0 && g < int(launched.length()))
    {
        launched[g] = EHandle(grenade);
        owners[g] = EHandle(p);
    }
    if(!freeShot)
    {
        if (loaded) --w.m_iClip2;
        else p.m_rgAmmo(ammo, reserve - 1);
    }
    ShotFX(p, w, 7, "weapons/glauncher.wav");
    if(Running(shooter,3)==5) p.pev.punchangle=g_vecZero;
    else p.pev.punchangle.x = -4.0f;
    return true;
}

// Keep native automatic reload and idle paths out of manual feeding. Never
// clear player-wide deploy, movement, death or other weapons' attack locks.
void GuardEmpty(CBasePlayerWeapon@ w, float baseTime)
{
    const float until = baseTime + 0.12f;
    if (w.m_flNextPrimaryAttack < until) w.m_flNextPrimaryAttack = until;
    if (w.m_flTimeWeaponIdle < until) w.m_flTimeWeaponIdle = until;
}

void FeedShell(CBasePlayer@ p, CBasePlayerWeapon@ w, GunState@ state,
               int buttons, int capacity, float now)
{
    if (w.m_iClip < 0 || w.m_iClip >= capacity || Reserve(p, w.m_iPrimaryAmmoType) <= 0)
    {
        state.fillAt = 0;
        return;
    }
    if ((buttons & MASK_FIRE) != 0 && w.m_iClip > 0)
    {
        state.fillAt = 0;
        return;
    }
    if (state.fillAt == 0)
    {
        if (w.m_iClip > 0 && (buttons & IN_RELOAD) == 0) return;
        state.fillAt = now + (w.m_iClip == 0 ? EMPTY_FIRST_SHELL : SHELL_INTERVAL);
    }
    if (now < state.fillAt) return;
    if (Fill(p, w, capacity, 1) == 1)
        g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_ITEM, "weapons/reload3.wav", 0.55f, ATTN_NORM, 0, 125);
    state.fillAt = now + SHELL_INTERVAL;
    if ((buttons & MASK_FIRE) != 0 || w.m_iClip >= capacity) state.fillAt = 0;
}

// Single and rapid fire share the armor-piercing pellet path.
// The native shotgun's private shell-reload state is never started by this path.
void ShellGun(CBasePlayer@ p, CBasePlayerWeapon@ w, GunState@ state,
              int buttons, float now, float baseTime)
{
    const bool shotgun = state.name == "weapon_shotgun";
    const bool rapid = shotgun && (buttons & MASK_FIRE) != 0;
    p.pev.button &= ~IN_RELOAD;
    if (rapid)
    {
        p.pev.button &= ~MASK_FIRE;
        state.fillAt = 0;
        GuardEmpty(w, baseTime);
        w.m_flNextSecondaryAttack = baseTime + 0.12f;
        if (now < state.shotAt) return;
        state.shotAt = now + (((buttons & IN_ATTACK2) != 0) ? SHOT_INTERVAL : 0.70f) / state.rate;
        if (!FireRound(p, w, true))
        {
            Dry(p, state, now);
            return;
        }
        if (state.wick) w.m_iClip = state.capacity;
        state.idleAt = now + 0.45f;
        return;
    }

    if (shotgun && now < state.shotAt) p.pev.button &= ~IN_ATTACK;
    FeedShell(p, w, state, buttons, state.capacity>0?state.capacity:(shotgun?8:5), now);
    if (w.m_iClip == 0)
    {
        // Neither an empty trigger nor the auto-reload branch may also feed.
        p.pev.button &= ~MASK_FIRE;
        GuardEmpty(w, baseTime);
        if ((buttons & MASK_FIRE) != 0 && Reserve(p, w.m_iPrimaryAmmoType) == 0)
            Dry(p, state, now);
    }
    if (shotgun && (buttons & IN_ATTACK) != 0) state.idleAt = 0;
    if (shotgun && state.idleAt > 0 && now >= state.idleAt)
    {
        w.SendWeaponAnim(0, 0, 0);
        state.idleAt = 0;
    }
}

void Rifle(CBasePlayer@ p, CBasePlayerWeapon@ w, GunState@ state,
           int buttons, float now, float baseTime)
{
    // Native M16 is a 30-round burst weapon. Don't call PrimaryAttack,
    // SecondaryAttack or DefaultReload on this class.
    p.pev.button &= ~(MASK_FIRE | IN_RELOAD);
    GuardEmpty(w, baseTime);
    w.m_flNextSecondaryAttack = baseTime + 0.12f;
    if (state.firstEquip)
    {
        state.firstEquip = false;
        const int id = w.entindex();
        CBaseEntity@ item = w;
        if (id > 0 && id < int(initializedClip.length()) && initializedClip[id].GetEntity() !is item)
        {
            // Top up a stock 30-round pickup only once, from real backpack rounds.
            initializedClip[id] = EHandle(w);
            if (w.m_iClip > 0) Fill(p, w, state.capacity, state.capacity);
        }
    }
    if (state.fillAt > 0 && now >= state.fillAt)
    {
        Fill(p, w, state.capacity, state.capacity);
        state.fillAt = 0;
        if (now >= state.idleAt)
        {
            w.SendWeaponAnim(2, 0, 0);
            state.idleAt = 0;
        }
    }

    // The grenade is independent of a magazine reload and has its own rate limit.
    if ((buttons & IN_ATTACK2) != 0 && now >= state.grenadeAt)
    {
        Profile@ user=profiles[p.entindex()];
        bool barrage=LiveU(user,8) && user.tier==1;
        if (Launch(p, w,barrage))
        {
            state.grenadeAt = now + (barrage?0.15f:GRENADE_INTERVAL*(Rank(profiles[p.entindex()],8)>=4?0.5f:1.0f));
            state.shotAt = now + 0.18f;
            state.idleAt = now + 0.55f;
            return;
        }
        state.grenadeAt = now + 0.15f;
        Dry(p, state, now);
    }
    if (state.fillAt > 0) return;

    const bool shoot = (buttons & IN_ATTACK) != 0;
    const bool reload = (buttons & IN_RELOAD) != 0 && !shoot;
    if ((reload || w.m_iClip == 0) && w.m_iClip < state.capacity
        && Reserve(p, w.m_iPrimaryAmmoType) > 0 && now >= state.shotAt)
    {
        state.fillAt = now + RIFLE_RELOAD;
        state.idleAt = state.fillAt;
        w.SendWeaponAnim(6, 0, 0);
        return;
    }
    if (shoot && now >= state.shotAt)
    {
        state.shotAt = now + RIFLE_INTERVAL / state.rate;
        if (FireRound(p, w, false))
        {
            state.idleAt = now + 0.40f;
            return;
        }
        Dry(p, state, now);
    }
    if (state.idleAt > 0 && now >= state.idleAt)
    {
        w.SendWeaponAnim(2, 0, 0);
        state.idleAt = 0;
    }
}

GunState@ Current(CBasePlayer@ p, CBasePlayerWeapon@ w)
{
    const int id = p.entindex();
    CBaseEntity@ item = w;
    GunState@ state = slots[id];
    if (state is null || state.item.GetEntity() !is item)
    {
        @state = GunState();
        state.item = EHandle(w);
        state.name = w.GetClassname();
        state.skill = WeaponID(state.name);
        state.firstEquip = true;
        @slots[id] = state;
    }
    return state;
}

// Standard weapons, including RPG: let the engine transfer ammunition and
// finish the reload. Scale only an outstanding deadline, once per transition.
float Shorten(float deadline, float baseTime, bool rpg)
{
    const float delay = deadline - baseTime;
    if (delay <= 0 || delay > 15.0f) return deadline;
    if (rpg) return delay > RPG_RELOAD_TIME ? baseTime + RPG_RELOAD_TIME : deadline;
    return baseTime + delay / RELOAD_SPEED_MULT;
}
float ShortenBy(float deadline, float baseTime, float mult, float minDelay = 0.02f)
{
    const float delay = deadline - baseTime;
    if (delay <= 0.0f || delay > 15.0f || mult <= 1.0f) return deadline;
    float next = delay / mult;
    if (next < minDelay) next = minDelay;
    return baseTime + next;
}


// Per-player runtime. Never write a global weapon definition or map skill value.
class AmmoLimit
{
    int index;
    int original;
    int baseline;
    int applied;
    int owners = 0;
    int granted = 0;
    int tenths = 0;
    int limit = 0;
    int bank = 0;
    bool present = false;
    bool mastered = false;
}

int TimeLeft(float deadline)
{
    const float dt = deadline - g_Engine.time;
    if (dt <= 0) return 0;
    return int(dt) + (dt > float(int(dt)) ? 1 : 0);
}

int MeleeHeal(int lv) { return 5 + (45 * lv) / 100; }

void Heal(CBasePlayer@ p, int hp, int ap, bool combat=true)
{
    float rate=combat?FarmRecovery(p):1.0f;
    if (hp > 0 && p.pev.health < p.pev.max_health)
    {
        const float amount = p.pev.health + hp*rate;
        p.pev.health = amount > p.pev.max_health ? p.pev.max_health : amount;
    }
    float maxA=ArmorCap(p);
    if (ap > 0 && p.pev.armorvalue < maxA)
    {
        const float amount = p.pev.armorvalue + ap*rate;
        p.pev.armorvalue = amount > maxA ? maxA : amount;
    }
}

bool Automatic(int k) { return k == 2 || k == 3 || k == 5; }

int Capacity(CBasePlayerWeapon@ w, int k, int lv)
{
    int j=GunId(w.GetClassname());
    int baseCap=k==3?60:(k==6?30:w.iMaxClip());
    if(baseCap<=0 || j<0) return baseCap;
    int target=fullClip[j];
    if(target<=baseCap && baseCap<200) target=baseCap*2;
    if(target>240 && j!=10) target=240;
    if(target<=baseCap) return baseCap;
    return baseCap+(target-baseCap)*lv/100;
}

// Keep the M249's native field in range. Overflow follows the weapon, not the player slot.
class Belt
{
    EHandle item;
    int extra=0;
}
array<Belt@> belts;
Belt@ BeltOf(CBasePlayerWeapon@ w)
{
    if(w is null || (w.GetClassname()!="weapon_m249" && w.GetClassname()!="weapon_saw" && w.GetClassname()!="weapon_uziakimbo")) return null;
    int i=w.entindex();
    if(i<=0 || i>=int(belts.length())) return null;
    CBaseEntity@ weapon=w;
    if(belts[i] is null || belts[i].item.GetEntity() !is weapon)
    {
        @belts[i]=Belt();
        belts[i].item=EHandle(w);
    }
    return belts[i];
}
int Loaded(CBasePlayerWeapon@ w)
{
    Belt@ b=BeltOf(w);
    return w.m_iClip+(b is null?0:b.extra);
}
void SetLoaded(CBasePlayerWeapon@ w,int n)
{
    Belt@ b=BeltOf(w);
    if(b is null){w.m_iClip=n;return;}
    w.m_iClip=n>200?200:n;
    b.extra=n-w.m_iClip;
}

AmmoLimit@ AmmoEntry(Profile@ d, int pool)
{
    if (d is null || pool <= 0) return null;
    for (uint i=0; i<d.ammo.length(); ++i)
        if (d.ammo[i].index == pool) return d.ammo[i];
    return null;
}

int Backpack(CBasePlayer@ p, AmmoLimit@ a)
{
    const int total = Reserve(p,a.index) + a.bank;
    return total > a.limit ? a.limit : total;
}

// On builds with a lower native ceiling the remainder stays in this player's
// reserve. Never discard the difference or feed rounds straight into the clip.
void WriteStock(CBasePlayer@ p, AmmoLimit@ a, int total)
{
    if (total < 0) return;
    if (total > a.limit) total = a.limit;
    const int nativeCap = a.applied > 0 ? a.applied : a.baseline;
    const int view = total > nativeCap ? nativeCap : total;
    if (Reserve(p,a.index) != view) p.m_rgAmmo(a.index,view);
    const int accepted = Reserve(p,a.index);
    a.bank = accepted >= 0 && accepted < total ? total-accepted : 0;
}

void RecheckAmmo(CBasePlayer@ p, Profile@ d)
{
    for (uint i = 0; i < d.ammo.length(); ++i)
    {
        AmmoLimit@ a = d.ammo[i];
        int bonus = 0;
        for (int k = 1; k < SKILLS; ++k)
            if ((a.owners & (1 << k)) != 0 && d.lv[k] > bonus) bonus = d.lv[k];
        const bool full = bonus >= MAX_LEVEL;
        const int actual = p.GetMaxAmmo(a.index);
        if (actual != a.applied && actual > 0)
        {
            a.baseline = actual;
            a.original = actual;
        }
        // Interpolate from the map default to the highest owned weapon target.
        int wanted = a.baseline;
        for (int k=1;k<SKILLS;++k)
        {
            if ((a.owners & (1<<k)) == 0) continue;
            int goal = a.baseline * 2;
            if(k==1) goal=180;
            if(k==12) goal=100;
            if(k>=13 && k<=15) goal=30;
            if (k==2 || k==3 || a.index==d.pools[2]) goal=480;
            if (k==5) goal=1000;
            if (k==4) goal=160;
            if (k==6) goal=180;
            if (k==7) goal=120;
            if (k==10) goal=50;
            if (k==9 && a.baseline>=100) goal=600;
            if (a.index==d.rpgPool) goal=120;
            if (a.index==d.portalPool) goal=600;
            if (a.index==d.nadeAmmo) goal=40;
            if (goal <= a.baseline) goal=a.baseline+a.baseline/2;
            const int candidate = a.baseline+(goal-a.baseline)*d.lv[k]/100;
            if (candidate>wanted) wanted=candidate;
        }
        const int oldStock = Reserve(p,a.index)+a.bank;
        const int previous = a.limit;
        if ((wanted != previous || actual != a.applied) && wanted != actual
            && (bonus > 0 || a.applied != a.original)) p.SetMaxAmmo(a.index,wanted);
        a.applied = p.GetMaxAmmo(a.index);
        a.limit = wanted;
        if (full && !a.mastered) WriteStock(p,a,wanted);
        else if (previous > wanted || a.bank > 0) WriteStock(p,a,oldStock);
        else if (!full && bonus > a.granted && oldStock >= 0 && oldStock < wanted)
            WriteStock(p,a,oldStock + bonus-a.granted);
        if (bonus > a.granted) a.granted = bonus;
        a.mastered = full;
    }
}

void RememberPool(Profile@ d, const string& in name, int pool)
{
    if (pool <= 0) return;
    if (name == "weapon_snark" || name == "weapon_snarks") d.snarkPool = pool;
    else if (name == "weapon_m16") d.riflePool = pool;
    else if (name == "weapon_rpg") d.rpgPool = pool;
    else if (name == "weapon_displacer") d.portalPool = pool;
    else if (name == "weapon_crossbow") d.boltPool = pool;
    else if (name == "weapon_shockrifle") d.shockPool = pool;
    else if (name == "weapon_hornetgun") d.hornetPool = pool;
    else if (name == "weapon_sporelauncher") d.sporePool = pool;
    else if (name == "weapon_handgrenade") d.handPool = pool;
    else if (name == "weapon_satchel") d.satchelPool = pool;
    else if (name == "weapon_tripmine") d.minePool = pool;
}

int KillPool(Profile@ d, CBaseEntity@ source, CBaseEntity@ gun, int skill, bool tagged, bool portal)
{
    if (d is null) return -1;
    if (tagged) return d.riflePool;
    if (portal) return d.portalPool;
    if (skill == 10) return d.snarkPool;
    if (skill == 0 || skill==11) return d.lastPool;
    if (source !is null && source !is gun && !source.IsPlayer())
    {
        const string name = source.GetClassname();
        if (name == "rpg_rocket") return d.rpgPool;
        if (name == "crossbow_bolt") return d.boltPool;
        if (name == "shock_beam") return d.shockPool;
        if (name == "hornet") return d.hornetPool;
        if (name == "displacer_ball" || name == "displacer_portal") return d.portalPool;
        if (name == "spore" || name == "sporegrenade") return d.sporePool;
        if (name == "grenade") return d.handPool;
        if (name == "monster_satchel") return d.satchelPool;
        if (name == "monster_tripmine") return d.minePool;
        return -1;
    }
    CBasePlayerWeapon@ w = cast<CBasePlayerWeapon@>(gun);
    if (w is null) return -1;
    return w.m_iPrimaryAmmoType > 0 ? w.m_iPrimaryAmmoType : d.lastPool;
}

// A single map timer visits each ammo index once even if two guns share it.
void AmmoTick()
{
    for (int id=1;id<=g_Engine.maxClients;++id)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(id);
        if (p is null || !p.IsConnected() || !p.IsAlive()) continue;
        Profile@ d = profiles[id];
        if (d is null) continue;
        for (uint j=0;j<d.ammo.length();++j) d.ammo[j].present = false;
        for (uint slot=0;slot<MAX_ITEM_TYPES;++slot)
        {
            CBasePlayerItem@ item = p.m_rgpPlayerItems(slot);
            for (int n=0;item !is null && n<64;++n)
            {
                CBasePlayerWeapon@ w = item.GetWeaponPtr();
                if (w !is null) EnsureAmmo(p,d,w,WeaponID(w.GetClassname()));
                @item = cast<CBasePlayerItem@>(item.m_hNextItem.GetEntity());
            }
        }
        RecheckAmmo(p,d);
        for (uint i=0;i<d.ammo.length();++i)
        {
            AmmoLimit@ a = d.ammo[i];
            if (!a.present || a.limit <= 0) continue;
            const int current = Backpack(p,a);
            if (current >= a.limit) { a.tenths=0; continue; }
            int rate=(a.index==d.hornetPool && Rank(d,19)>=1) || (a.index==d.shockPool && Rank(d,18)>=1)?3:1;
            a.tenths += a.limit*rate;
            const int amount = a.tenths/10;
            a.tenths %= 10;
            if (current+amount >= a.limit) a.tenths=0;
            if (amount>0 || a.bank>0) WriteStock(p,a,current+amount);
        }
    }
}


void EnsureAmmo(CBasePlayer@ p, Profile@ d, CBasePlayerWeapon@ w, int k)
{
    if (k < 0)
    {
        // Ammo-only vanilla items share an existing track without acquiring its damage / R.
        const string kind = w.GetClassname();
        if (kind == "weapon_sporelauncher" || kind == "weapon_medkit") k = 9;
        else if (kind == "weapon_handgrenade" || kind == "weapon_satchel" || kind == "weapon_tripmine") k = 8;
    }
    if (k == 0) return;
    if (k < 0) k = 0; // Unclassified weapons get base resupply only.
    int j=GunId(w.GetClassname());
    if(j>=0) d.pools[j]=w.m_iPrimaryAmmoType;
    RememberPool(d,w.GetClassname(),w.m_iPrimaryAmmoType);
    TrackAmmo(p, d, k, w.m_iPrimaryAmmoType, w.iMaxAmmo1());
    if (k != 3 && w.m_iSecondaryAmmoType > 0 && w.m_iSecondaryAmmoType != w.m_iPrimaryAmmoType
        && w.iMaxAmmo2() > 0) TrackAmmo(p,d,k,w.m_iSecondaryAmmoType,w.iMaxAmmo2());
    if (k == 3)
    {
        const int pool = NadePool(w);
        if (pool > 0 && pool != w.m_iPrimaryAmmoType)
        {
            d.nadeAmmo = pool;
            const int baseNades = w.iMaxAmmo2();
            TrackAmmo(p, d, 3, pool, baseNades > 0 ? baseNades : 10);
        }
    }
}

void TrackAmmo(CBasePlayer@ p, Profile@ d, int k, int idx, int fallback)
{
    if (idx <= 0) return;
    AmmoLimit@ a = null;
    for (uint i = 0; i < d.ammo.length(); ++i)
        if (d.ammo[i].index == idx) { @a = d.ammo[i]; break; }
    if (a is null)
    {
        const int prev = p.GetMaxAmmo(idx);
        int baseline = prev <= 0 ? fallback : prev;
        if (baseline <= 0) return;
        @a = AmmoLimit();
        a.index = idx;
        a.baseline = baseline;
        a.original = prev;
        a.applied = prev;
        d.ammo.insertLast(a);
    }
    a.present = true;
    if ((a.owners & (1 << k)) != 0) return;
    a.owners |= (1 << k);
    RecheckAmmo(p, d);
}

int Rainbow(int x)
{
    if (x < 180) return 255;
    if (x < 360) return 435 - x;
    if (x < 720) return 75;
    if (x < 900) return x - 645;
    return 255;
}

string Milestone(int level)
{
    if (level == 10) return "10 先手 满血敌人增伤10%";
    if (level == 20) return "20 续战 每3连杀回血3";
    if (level == 30) return "30 远袭 512单位外增伤12%";
    if (level == 40) return "40 加固 每5连杀回甲5";
    if (level == 50) return "50 背水 半血时增伤15%";
    if (level == 60) return "60 补给 每4连杀血甲各+4";
    if (level == 70) return "70 终结 敌血不高于25%增伤20%";
    if (level == 80) return "80 狂热 10连杀后增伤10%";
    if (level == 90) return "90 急救 自身不足30%血时杀敌回血8";
    return "100 凯旋 每10连杀回15血10甲";
}

int PowerFor(int k)
{
    if(k>=11 && k<18) return k+6;
    if (k == 0) return 1;
    if (k == 1 || k == 4) return 2;
    if (k == 7) return 3;
    if (k == 8) return 4;
    if (k == 2) return 5;
    if (k == 3) return 5;
    if (k == 5) return 7;
    if (k == 6) return 8;
    if (k == 9) return 9;
    if (k == 10) return 10;
    return 0;
}

string PowerName(int power)
{
    if(power>=11 && power<=23) return addedNames[power-11];
    if (power == 1) return "黑山剑圣";
    if (power == 2) return "张维克";
    if (power == 3) return "连发弩箭";
    if (power == 4) return "火箭风暴";
    if (power == 5) return "超级瞄准已部署";
    if (power == 7) return "钢铁堡垒";
    if (power == 8) return "致命一击";
    if (power == 10) return "宝可梦大师";
    return "能量过载";
}

string PowerEffect(int power)
{
    if(power>=11 && power<=23) return effects[power-11];
    if (power == 1) return "双倍移速与伤害，攻速再乘3，主攻距离3倍、截面6倍，近战每杀减1秒";
    if (power == 2) return "爆炸弹、无限弹药、移速1.5倍、射速2倍、伤害3倍";
    if (power == 3) return "5倍射速、无限箭、双倍爆炸伤害";
    if (power == 4) return "每轮3发，间隔0.09秒，免疫自己的技能火箭";
    if (power == 5) return "主射锁头、零散布、零后坐、伤害2倍，冲锋枪/M16每杀减1秒";
    if (power == 7) return "双倍伤害，每杀回15甲";
    if (power == 8) return "4倍伤害，每杀装满弹匣";
    if (power == 10) return "精英10% 稀有20% 史诗40% 传说30%，咬击和自爆4倍";
    return "2.5倍伤害，每杀血甲各+5";
}

float Duration(int power) { if(power>=11 && power<=23) return float(times[power-11]); return power == 1 ? 18.0f : (power == 5 ? 12.0f : (power == 2 ? 15.0f : 10.0f)); }
float Cooldown(int power) { if(power>=11 && power<=23) return float(waits[power-11]); return power == 1 ? 60.0f : (power == 5 ? 50.0f : (power == 4 || power == 10) ? 30.0f : (power <= 3 ? 8.0f : 15.0f)); }

bool IsRifleGrenade(CBaseEntity@ source, CBasePlayer@ p)
{
    if (source is null) return false;
    const int i = source.entindex();
    CBaseEntity@ player = p;
    return i > 0 && i < int(launched.length()) && launched[i].GetEntity() is source
        && owners[i].GetEntity() is player;
}

int NadePool(CBasePlayerWeapon@ w)
{
    int pool = w.m_iSecondaryAmmoType;
    if (pool <= 0) pool = g_PlayerFuncs.GetAmmoIndex("ARgrenades");
    return pool;
}

void RifleReward(CBasePlayer@ p, Profile@ d, int mode)
{
    if (d.nadeAmmo <= 0) return;
    if (mode == 2)
    {
        ++d.explosiveKills;
        if (d.explosiveKills < (Rank(d,8)>=2?2:3)) return;
        d.explosiveKills = 0;
    }
    else
    {
        ++d.rifleKills;
        if (d.rifleKills < (Rank(d,8)>=2?2:3)) return;
        d.rifleKills = 0;
    }
    const int add = Supply(p,d.nadeAmmo,mode == 2 ? 2 : 1);
    if (d.feed && add > 0) d.nadeGain += add;
}

bool Glock(const string& in n) { return n == "weapon_glock" || n == "weapon_9mmhandgun"; }

int Supply(CBasePlayer@ p, int pool, int count)
{
    if (pool <= 0) return 0;
    AmmoLimit@ a = AmmoEntry(profiles[p.entindex()],pool);
    if (a !is null)
    {
        const int before = Backpack(p,a);
        if (count <= 0 || before >= a.limit) return 0;
        WriteStock(p,a,before+count);
        return Backpack(p,a)-before;
    }
    const int old = Reserve(p,pool);
    const int room = p.GetMaxAmmo(pool) - old;
    if (old < 0 || room <= 0) return 0;
    if (count > room) count = room;
    p.m_rgAmmo(pool,old+count);
    return count;
}

int Pellets(int lv) { return 6 + (6 * lv) / 100; }

void SmallBlast(CBasePlayer@ p, Profile@ d, const Vector& in point, float radius, float damage)
{
    FxBlast(p,d,point,radius,d is null?-1:d.uid);
    array<CBaseEntity@> pool(128);
    const Vector extent = Vector(radius,radius,radius);
    const int n = g_EntityFuncs.EntitiesInBox(pool,point-extent,point+extent,FL_MONSTER);
    array<EHandle> targets;
    for (int i=0; i<n && i<int(pool.length()); ++i)
        if (Hostile(p,pool[i])) targets.insertLast(EHandle(pool[i]));
    for (uint j=0; j<targets.length(); ++j)
    {
        CBaseEntity@ e = targets[j].GetEntity();
        if (!Hostile(p,e)) continue;
        const Vector near = BoxPoint(e,point);
        const float dist = (near-point).Length();
        if (dist <= radius && (OpenPath(p,point,e.Center()) || OpenPath(p,point,near)))
            ExtraHit(p,d,e,damage*(1.0f-0.65f*dist/radius),DMG_BLAST);
    }
}

// Collect hits before applying damage. A disappearing victim must not invalidate
// the edict passed as the ignore argument to the next trace.
void Straight(CBasePlayer@ p, CBasePlayerWeapon@ w, GunState@ st, Profile@ d)
{
    const bool rifle = st.skill == 6;
    const bool magnum = st.name == "weapon_357";
    const bool eagle = st.name == "weapon_eagle";
    int weaponNum=GunId(st.name);
    int rank=Rank(d,weaponNum);
    if(d !is null && weaponNum>=0) ++d.shots[weaponNum];
    if(d !is null){++d.visual.seq; if(rifle) d.visual.pierce=0;}
    const int depth = (magnum || rifle) ? 32 : 1;
    Vector f,r,u;
    g_EngineFuncs.AngleVectors(p.pev.v_angle,f,r,u);
    Vector start = p.GetGunPosition();
    if(LiveU(d,weaponNum) && (weaponNum==2 || weaponNum==12 && d.tier==1)) f=LockAim(p,d);
    const Vector end = start + f * 8192.0f;
    CBaseEntity@ skip = p;
    array<EHandle> targets;
    array<int> groups;
    bool explode = false;
    Vector impact = end;
    for (int i=0; i<depth; ++i)
    {
        TraceResult tr;
        g_Utility.TraceLine(start,end,dont_ignore_monsters,skip.edict(),tr);
        if (tr.fAllSolid != 0 || tr.flFraction >= 1 || tr.pHit is null) break;
        if (i == 0 && eagle)
        {
            impact = tr.vecEndPos - f * 3.0f;
            explode = true;
        }
        CBaseEntity@ e = g_EntityFuncs.Instance(tr.pHit);
        if (e is null || (!Hostile(p,e) && !e.IsBreakable())) break;
        bool seen = false;
        for (uint j=0; j<targets.length(); ++j)
            if (targets[j].GetEntity() is e) seen = true;
        if (seen) break;
        targets.insertLast(EHandle(e));
        groups.insertLast(tr.iHitgroup);
        if (!Hostile(p,e)) break;
        @skip = e;
        start = tr.vecEndPos + f * 0.1f;
    }
    const float dmg = rifle ? SkillValue("sk_plr_762_bullet",110) :
        ((eagle || magnum) ? SkillValue("sk_plr_357_bullet",66) : SkillValue("sk_plr_9mm_bullet",12));
    for (uint j=0; j<targets.length(); ++j)
    {
        CBaseEntity@ e = targets[j].GetEntity();
        if (e is null) continue;
        if (!Hostile(p,e))
        {
            if (e.IsBreakable()) e.TakeDamage(p.pev,p.pev,dmg,DMG_BULLET);
            continue;
        }
        CBaseMonster@ m = cast<CBaseMonster@>(e);
        if (m !is null) m.m_LastHitGroup = groups[j];
        const float hp = e.pev.health;
        if(rifle && d !is null){++d.visual.pierce; d.visual.range=int((e.Center()-p.Center()).Length());}
        int resolvedIndex=e.entindex();
        if (magnum)
        {
            const float saved = e.pev.armorvalue;
            e.pev.armorvalue = 0;
            e.TakeDamage(w.pev,p.pev,hp+1.0f,DMG_GENERIC);
            @e = targets[j].GetEntity();
            if (e !is null && e.IsAlive()) e.pev.armorvalue = saved;
        }
        else e.TakeDamage(p.pev,p.pev,dmg*(rifle && rank>=4?1+0.5f*j:1.0f),DMG_BULLET);
        FxAfter(resolvedIndex,p);
        if (d !is null && Glock(st.name))
        {
            @e = targets[j].GetEntity();
            const float left = e is null ? 0.0f : High(0,e.pev.health);
            d.glockCarry += (LiveU(d,2) && d.tier==1?1.0f:rank>=2?0.40f:0.20f) * High(0,hp-left);
            const int heal = int(d.glockCarry);
            d.glockCarry -= float(heal);
            if(heal>0 && p.IsAlive())
            {
                float prev=p.pev.health;
                Heal(p,heal,0);
                if(p.pev.health>prev) d.visual.fight.hp+=int(p.pev.health-prev);
                if(p.pev.health>prev && FxOn(d,FX_PASSIVE))
                {
                    FxNote(d,"吸血 +"+int(p.pev.health-prev),1,0.42f);
                    if(d.visual.mode>=2 && FxOn(d,FX_HIT)) FxBeam(p,d,impact,p.Center(),fxPalette[8],1,3);
                }
            }
        }
    }
    if(explode && d !is null && p.IsAlive())
    {
        bool heavy=eagle && rank==5 && d.shots[3]%5==0;
        float rad=(eagle && rank>=2?240.0f:160.0f)*(heavy?2.0f:1.0f)*ReachScale(d,weaponNum);
        float blast=heavy?250.0f:50.0f;
        if(eagle && LiveU(d,3))
        {
            if(d.tier==0) Zone(p,d,3,impact,400,75,0,8,0.25f,4);
            if(d.tier==1) Zone(p,d,3,impact,450,3000,0.5f,1,12,18);
            if(d.tier==2){rad*=3;if(d.shots[3]%3==0) blast+=1500;}
        }
        SmallBlast(p,d,impact,rad,blast);
        if(eagle && rank>=3) Zone(p,d,3,impact,rad,blast,0.2f,1,0.1f,0);
        if(eagle && rank>=4) Zone(p,d,3,impact,rad+100,36,0,1,0.1f,1);
    }
    if(magnum && rank>=2) Cleave(p,d,4,p.GetGunPosition(),f,2048,18,80,6);
    if(d !is null && d.fx && rank>=1) Trail(p,d,p.GetGunPosition(),impact,weaponNum);
}

int GlockStacks(Profile@ d, float now)
{
    if (d is null) return 0;
    if (d.glockKills <= 1 || now - d.lastGlock >= CHAIN_TIME) return now<d.expireGlock?d.storedGlock:0;
    return d.glockKills - 1;
}

void GlockKill(Profile@ d, float now)
{
    if (now - d.lastGlock >= CHAIN_TIME)
    {
        d.glockKills=now<d.expireGlock?d.storedGlock:0;
        d.storedGlock=0; d.expireGlock=-1;
    }
    ++d.glockKills;
    d.lastGlock = now;
}

float GlockDelay(float normal, int stacks, float rate)
{
    return normal / (rate * (1.0f + float(stacks)*0.03f));
}

void Pistol(CBasePlayer@ p, CBasePlayerWeapon@ w, GunState@ st, int buttons, float now, float baseTime)
{
    Profile@ d = profiles[p.entindex()];
    const bool rev = st.name == "weapon_357";
    const bool de = st.name == "weapon_eagle";
    const bool gl = Glock(st.name);
    const bool alt = (buttons & IN_ATTACK2) != 0;
    p.pev.punchangle = g_vecZero;
    p.pev.button &= ~IN_ATTACK;
    if (alt) p.pev.button &= ~IN_ATTACK2;
    if ((buttons & IN_ATTACK) == 0 && !alt) { st.stream = false; return; }
    p.pev.button &= ~IN_ATTACK2;
    // Block the native fire path while the server resolves the straight trace.
    if (w.m_iClip > 0)
    {
        GuardEmpty(w,baseTime);
        if (alt) w.m_flNextSecondaryAttack = baseTime+0.12f;
    }
    const bool continuous = st.stream;
    st.stream = true;
    if (now < st.shotAt) return;
    if(!continuous){st.soundAt=0;st.animAt=0;}
    if (w.m_iClip <= 0)
    {
        st.stream = false;
        if (Reserve(p,w.m_iPrimaryAmmoType) <= 0) Dry(p,st,now);
        else p.pev.button |= IN_RELOAD;
        return;
    }
    if ((rev || de) && p.pev.waterlevel == WATERLEVEL_HEAD) return;
    const float audioGap = rev ? 0.60f : (de ? 0.22f : (alt ? 0.20f : 0.30f));
    const float normal = alt && !gl ? audioGap*0.6f : audioGap;
    p.pev.button &= ~IN_RELOAD;
    if (!continuous || !gl || now - st.shotAt > 0.10f) st.shotAt = now;
    // Preserve fractional intervals across frames. Never bank shots during a pause.
    int batch=0;
    while (st.shotAt <= now && w.m_iClip > 0 && ++batch<=12)
    {
        int stacks=gl?FxStacks(d,now):0;
        const float delay=GlockDelay(normal,stacks,st.rate);
        const float last = st.shotAt;
        st.shotAt += delay;
        w.m_flNextPrimaryAttack = baseTime + delay;
        w.m_flTimeWeaponIdle = baseTime + delay + 0.25f;
        if (!st.wick && !(rev && Rank(d,4)>=4 && (d.shots[4]+1)%6==0)) --w.m_iClip;
        // One damage clock, separate sound and model clocks. Never replay native damage.
        if(now>=st.animAt)
        {
            st.animAt=now+0.10f;
            p.SetAnimation(PLAYER_ATTACK1);
            int seq=rev?2:((de?5:3)+(w.m_iClip==0?1:0));
            w.SendWeaponAnim(seq,0,0);
            if(d is null || (d.fx && !fxQuiet && (d.modeFX&4)==0 && !FxOn(d,FX_STILL))) p.pev.effects |= EF_MUZZLEFLASH;
            p.m_iWeaponVolume=LOUD_GUN_VOLUME;
            p.m_iWeaponFlash=NORMAL_GUN_FLASH;
        }
        if(now>=st.soundAt)
        {
            st.soundAt=now+audioGap-0.005f;
            string sample=rev?"weapons/357_shot1.wav":(de?"weapons/desert_eagle_fire.wav":"weapons/pl_gun3.wav");
            // CHAN_WEAPON: KillSoundFX plays hitmarkers on CHAN_ITEM of the same entity and would cut this shot.
            g_SoundSystem.EmitSoundDyn(p.edict(),CHAN_WEAPON,sample,0.9f,ATTN_NORM,0,PITCH_NORM);
        }
        if(rev && LiveU(d,4) && d.tier==0) ++d.roundsU;
        Straight(p,w,st,d);
        if(rev && LiveU(d,4) && d.tier==0 && d.roundsU>=6){CancelAbility(p,d);return;}
        if (!p.IsAlive() || st.item.GetEntity() !is p.m_hActiveItem.GetEntity()) return;
        p.pev.punchangle = g_vecZero;
        if (!gl || st.shotAt <= last) break;
    }
}

// Leave native attack, damage, spin-up and audio deadlines intact. Insert up to
// four individually paid rounds between native rounds instead of shrinking timers.
void ResetBurst(GunState@ st)
{
    st.burst = 0;
    st.extra = 0;
    st.fraction = 0;
}

void MachineCycle(GunState@ st, float now, float interval)
{
    if (now - st.lastSpent > 0.45f) ResetBurst(st);
    if (st.burst < 80) ++st.burst;
    st.lastSpent = now;
    st.fraction += st.burst * 5;
    st.extra = st.fraction / 100;
    st.fraction %= 100;
    st.step = interval / float(st.extra+1);
    st.nextExtra = now + st.step;
}

void MachineRounds(CBasePlayer@ p,CBasePlayerWeapon@ w,GunState@ st,int buttons,float now)
{
    if ((buttons & IN_ATTACK) == 0 || w.m_fInReload || p.pev.waterlevel == WATERLEVEL_HEAD)
    { st.extra = 0; return; }
    while (st.extra > 0 && now >= st.nextExtra)
    {
        if (w.m_iClip > 0) --w.m_iClip;
        else if (w.m_iClip < 0 && Reserve(p,w.m_iPrimaryAmmoType) > 0)
            p.m_rgAmmo(w.m_iPrimaryAmmoType,Reserve(p,w.m_iPrimaryAmmoType)-1);
        else { st.extra = 0; return; }
        --st.extra;
        st.nextExtra += st.step;
        if (st.burst < 80) ++st.burst;
        st.lastSpent = now;
        Vector f,r,u;
        g_EngineFuncs.AngleVectors(p.pev.v_angle+p.pev.punchangle,f,r,u);
        Math.MakeVectors(p.pev.v_angle+p.pev.punchangle);
        p.FireBullets(1,p.GetGunPosition(),f,VECTOR_CONE_2DEGREES,8192,BULLET_PLAYER_SAW,2);
        if (!p.IsAlive() || st.item.GetEntity() !is p.m_hActiveItem.GetEntity()) return;
    }
}


void Sniper(CBasePlayer@ p,CBasePlayerWeapon@ w,GunState@ st,Profile@ d,int buttons,float now,float baseTime)
{
    p.pev.button &= ~(IN_ATTACK | IN_RELOAD);
    GuardEmpty(w,baseTime);
    if (st.firstEquip)
    {
        st.firstEquip = false;
        const int id = w.entindex();
        CBaseEntity@ weapon = w;
        if (id > 0 && id < int(initializedClip.length()) && initializedClip[id].GetEntity() !is weapon)
        {
            initializedClip[id] = EHandle(w);
            if (w.m_iClip > 0) Fill(p,w,st.capacity,st.capacity);
        }
    }
    if (st.fillAt > 0)
    {
        if (now < st.fillAt) return;
        st.fillAt = 0;
        Fill(p,w,st.capacity,st.capacity);
    }
    if ((w.m_iClip == 0 || (buttons & IN_RELOAD) != 0) && w.m_iClip < st.capacity
        && Reserve(p,w.m_iPrimaryAmmoType) > 0 && now >= st.shotAt)
    {
        st.fillAt = now + 0.6f;
        w.SendWeaponAnim(4,0,0);
        return;
    }
    if ((buttons & IN_ATTACK) == 0 || now < st.shotAt || p.pev.waterlevel == WATERLEVEL_HEAD) return;
    if (w.m_iClip <= 0) { Dry(p,st,now); return; }
    float gap=LiveU(d,12) && d.tier==1?0.10f:(Rank(d,12)>0?0.15f:0.2f);
    st.shotAt = (now - st.shotAt > 0.025f ? now : st.shotAt) + gap;
    w.m_flNextPrimaryAttack = baseTime + gap;
    w.m_flTimeWeaponIdle = baseTime + 0.5f;
    --w.m_iClip;
    if(now>=st.soundAt){st.soundAt=now+0.145f;ShotFX(p,w,2,"weapons/sniper_fire.wav");}
    Straight(p,w,st,d);
}

// Both triggers resolve identical AP pellets. Bypass hitgroup/helmet TraceAttack,
// preserve TakeDamage and death hooks. Restore armor on survivors.
void Buckshot(CBasePlayer@ p,CBasePlayerWeapon@ w,int lv)
{
    Vector f,r,u;
    g_EngineFuncs.AngleVectors(p.pev.v_angle,f,r,u);
    const Vector src = p.GetGunPosition();
    int rank=Rank(profiles[p.entindex()],9);
    const int count = rank==5?24:(rank>=1?16:Pellets(lv));
    bool equal=LiveU(profiles[p.entindex()],9) && profiles[p.entindex()].tier==2;
    const float damage = SkillValue("sk_plr_buckshot",9)*(equal?2:1);
    Profile@ d = profiles[p.entindex()];
    if(d !is null) ++d.visual.seq;
    const bool wick = Running(d,4) == 2;
    bool burst = false;
    Vector impact = src;
    for (int i=0;i<count;++i)
    {
        const float x = i == 0 ? 0.0f : Math.RandomFloat(-SHOT_SPREAD.x,SHOT_SPREAD.x);
        const float y = i == 0 ? 0.0f : Math.RandomFloat(-SHOT_SPREAD.y,SHOT_SPREAD.y);
        TraceResult tr;
        g_Utility.TraceLine(src,src+(f+(r*x+u*y)*(equal?0.2f:(rank>=2?0.5f:1.0f)))*2048.0f,dont_ignore_monsters,p.edict(),tr);
        if(i<3 && tr.flFraction<1 && FxOn(d,FX_HIT) && d.visual.mode>=2 && (d.modeFX&1)==0)
            FxBeam(p,d,src,tr.vecEndPos,FxTint(d,9,6),0,3);
        if (tr.flFraction >= 1 || tr.pHit is null) continue;
        if (wick && !burst && tr.fAllSolid == 0 && tr.fStartSolid == 0)
        {
            burst = true;
            impact = tr.vecEndPos - f*3.0f;
        }
        CBaseEntity@ e = g_EntityFuncs.Instance(tr.pHit);
        if (Hostile(p,e))
        {
            EHandle guard = EHandle(e);
            const float armor = e.pev.armorvalue;
            const float armorType = e.pev.armortype;
            e.pev.armortype = 0;
            e.pev.armorvalue = 0;
            CBaseMonster@ m = cast<CBaseMonster@>(e);
            if (m !is null) m.m_LastHitGroup = 0;
            if(rank>=3) Pierce(p,d,e,9,tr.vecEndPos,(tr.vecEndPos-src).Normalize(),damage,equal?5:2);
            @e=guard.GetEntity();
            if(e is null) continue;
            int resolvedIndex=e.entindex();
            e.TakeDamage(w.pev,p.pev,damage,DMG_GENERIC);
            FxAfter(resolvedIndex,p);
            @e = guard.GetEntity();
            if (e !is null && e.IsAlive()) { e.pev.armorvalue = armor; e.pev.armortype = armorType; }
        }
        else if (e !is null && e.IsBreakable()) e.TakeDamage(p.pev,p.pev,damage,DMG_BULLET);
    }
    // One blast per shell, after all pellet traces have resolved.
    if (burst && d !is null && p.IsAlive()) SmallBlast(p,d,impact,160.0f,50.0f);
}

// A round is identified by both its edict serial and its original shooter.
// Keep the handle until the round is gone, including after a weapon swap.
HookReturnCode StormDamage(DamageInfo@ hit)
{
    CBaseEntity@ src = hit.pInflictor;
    CBaseEntity@ victim = hit.pVictim;
    if (victim is null || !victim.IsPlayer()) return HOOK_CONTINUE;
    ShieldDamage(hit,cast<CBasePlayer@>(victim));
    if (src is null || src.IsPlayer()) @src = hit.pAttacker;
    if (src is null || src.IsPlayer()) return HOOK_CONTINUE;
    // Native RPGs identify the shooter in pAttacker. Do not suppress any other
    // blast, and do not depend on the shooter's currently equipped weapon.
    if (src.GetClassname() == "rpg_rocket" && hit.pAttacker is victim)
    {
        hit.flDamage = 0;
        return HOOK_CONTINUE;
    }
    const int id = src.entindex();
    if (id > 0 && id < int(stormShots.length()) && stormShots[id].GetEntity() is src
        && stormShooters[id].GetEntity() is victim) hit.flDamage = 0;
    return HOOK_CONTINUE;
}

// Predict minimum separation over the next firing interval using relative motion.
bool RocketClear(const Vector& in gap,const Vector& in relative)
{
    const float v2 = DotProduct(relative,relative);
    const float t = v2 < 0.01f ? 0.0f : Low(0.09f,High(0.0f,-DotProduct(gap,relative)/v2));
    return (gap + relative*t).Length() >= 42.0f;
}

void Storm(CBasePlayer@ p,CBasePlayerWeapon@ w,GunState@ st,int buttons,float now,float baseTime)
{
    p.pev.button &= ~(MASK_FIRE | IN_RELOAD);
    GuardEmpty(w,baseTime);
    Profile@ sd=profiles[p.entindex()];
    bool five=st.name=="weapon_rpg" && Rank(sd,14)>=4;
    if (p.pev.waterlevel == WATERLEVEL_HEAD) { st.remaining = 0; return; }
    if (now < st.shotAt) return;
    if (st.remaining == 0)
    {
        if ((buttons & IN_ATTACK) == 0) return;
        st.remaining = five?5:3;
    }
    if (g_EngineFuncs.NumberOfEntities()+1 >= g_Engine.maxEntities*0.8f)
    { st.remaining = 0; st.shotAt = now + 0.15f; return; }

    // One creation per update. Never replay missed frames in a single burst.
    const float yaw=st.remaining==5?-6:(st.remaining==4?6:(st.remaining==3?0:(st.remaining==2?-3:3)));
    const Vector angles = p.pev.v_angle + Vector(0,yaw,0);
    Vector f,r,u;
    g_EngineFuncs.AngleVectors(angles,f,r,u);
    const Vector src = p.GetGunPosition();
    const Vector start = src + f*26.0f;
    const float running = High(0.0f,DotProduct(p.pev.velocity,f));
    const bool portal = st.name == "weapon_displacer";
    const Vector velocity = f * ((portal?500.0f:(Rank(sd,14)>=2?1800.0f:900.0f))+running);
    CBaseEntity@ last = st.lastRocket.GetEntity();
    if (last !is null && !RocketClear(last.pev.origin-start,last.pev.velocity-velocity))
    {
        if (now - st.launchedAt > 0.30f) st.remaining = 0;
        return;
    }
    TraceResult tr;
    const Vector ahead = src+f*(62.0f + Low(36.0f,running*0.04f));
    g_Utility.TraceLine(src,ahead,dont_ignore_monsters,p.edict(),tr);
    if (tr.fStartSolid != 0 || tr.fAllSolid != 0 || tr.flFraction < 1.0f)
    {
        st.remaining = 0;
        st.shotAt = now+0.09f;
        return;
    }
    // Do not fire past a door frame that the moving player is about to cross.
    const Vector drift = (p.pev.velocity-f*DotProduct(p.pev.velocity,f))*0.04f;
    if (drift.Length() > 1.0f)
    {
        g_Utility.TraceLine(src,ahead+drift,dont_ignore_monsters,p.edict(),tr);
        if (tr.fStartSolid != 0 || tr.fAllSolid != 0 || tr.flFraction < 1.0f)
        {
            st.remaining = 0;
            st.shotAt = now+0.09f;
            return;
        }
    }
    CBaseEntity@ rocket = null;
    if (portal) @rocket = PortalBall(p,start,velocity);
    else @rocket = g_EntityFuncs.CreateRPGRocket(start,angles,velocity,p.edict());
    st.shotAt = now+0.09f;
    if (rocket is null) { st.remaining = 0; return; }
    if(FxOn(sd,FX_RUN) && sd.visual.mode!=0 && (sd.modeFX&1)==0 && velocity.Length()>0)
        FxBeam(p,sd,start,start+velocity.Normalize()*54,fxPalette[portal?4:6],3,7);
    st.lastRocket = EHandle(rocket);
    st.launchedAt = now;
    const int id = rocket.entindex();
    if (id > 0 && id < int(stormShots.length()))
    {
        stormShots[id] = EHandle(rocket);
        stormShooters[id] = EHandle(p);
        if (st.name == "weapon_displacer") portalShots[id] = EHandle(rocket);
    }
    if (st.remaining == (five?5:3))
        ShotFX(p,w,portal ? 4 : 3,portal ? "weapons/displacer_fire.wav" : "weapons/rocketfire1.wav");
    --st.remaining;
}


CBaseEntity@ PortalBall(CBasePlayer@ p,const Vector& in start,const Vector& in velocity)
{
    return g_EntityFuncs.CreateDisplacerPortal(start,velocity,p.edict(),
        SkillValue("sk_plr_displacer_other",250),SkillValue("sk_plr_displacer_radius",300)*(Rank(profiles[p.entindex()],15)>=2?2.0f:1.0f));
}

void Portal(CBasePlayer@ p,CBasePlayerWeapon@ w,GunState@ st,int buttons,float now,float baseTime)
{
    if ((buttons & IN_ATTACK) == 0 || (buttons & IN_ATTACK2) != 0) return;
    p.pev.button &= ~IN_ATTACK;
    if (now < st.shotAt || p.pev.waterlevel == WATERLEVEL_HEAD) return;
    const int pool = w.m_iPrimaryAmmoType;
    const int ammo = Reserve(p,pool);
    const int cost=Rank(profiles[p.entindex()],15)>0?10:20;
    if (ammo < cost) { Dry(p,st,now); return; }
    Vector f,r,u;
    g_EngineFuncs.AngleVectors(p.pev.v_angle,f,r,u);
    const Vector src = p.GetGunPosition();
    const Vector start = src + f*18.0f;
    TraceResult tr;
    g_Utility.TraceLine(src,start,dont_ignore_monsters,p.edict(),tr);
    if (tr.flFraction < 1 || tr.fStartSolid != 0 || tr.fAllSolid != 0) return;
    if (g_EngineFuncs.NumberOfEntities()+1 >= g_Engine.maxEntities*0.8f) return;
    CBaseEntity@ ball = PortalBall(p,start,f*500.0f);
    if (ball is null) return;
    const int id = ball.entindex();
    if (id > 0 && id < int(portalShots.length())) portalShots[id] = EHandle(ball);
    p.m_rgAmmo(pool,ammo-cost);
    st.shotAt = now + 1.5f/3.0f;
    w.m_flNextPrimaryAttack = baseTime + 0.50f;
    w.m_flTimeWeaponIdle = baseTime + 0.6f;
    ShotFX(p,w,4,"weapons/displacer_fire.wav");
}


int Specific(Profile@ d,int k)
{
    if(d !is null && d.uid>=0 && groupOf[d.uid]==k) return powers[d.uid];
    return PowerFor(k);
}
int Running(Profile@ d, int k)
{
    if (d is null || k < 0 || k >= SKILLS || d.lv[k] < MAX_LEVEL
        || (d.form>=0 && d.form!=d.uid) || d.ability == 0 || Specific(d,k) != d.ability || g_Engine.time >= d.activeUntil)
        return 0;
    return d.ability;
}

string EquippedPower(Profile@ d,int power)
{
    if(d.uid>=0) return uNames[3*d.uid+(LiveU(d,d.uid)?d.tier:PickU(d,d.uid))];
    return (power == 4 && d.displacer) ? "传送枪风暴" : PowerName(power);
}

string AbilityLine(Profile@ d, int k)
{
    const int power = Specific(d,k);
    if (power == 0 || d.uid<0 || d.lv[k] < MAX_LEVEL) return "";
    if (Running(d, k) != 0) return EquippedPower(d,power) + "  剩余 " + TimeLeft(d.activeUntil) + "秒  击杀 "+d.fragU;
    if (g_Engine.time < d.readyAt[ClockU(d.uid)])
        return EquippedPower(d,power) + "  冷却 " + TimeLeft(d.readyAt[ClockU(d.uid)]) + "秒";
    if(d.activeUntil>g_Engine.time && d.form>=0 && d.form!=d.uid) return "其他大招剩余 "+TimeLeft(d.activeUntil)+"秒";
    string rHint = d.modeR==2 ? "[双击R] " : (d.modeR==3 ? "[长按R] " : "[R] ");
    return rHint + EquippedPower(d,power) + "  就绪";
}

void RestoreSpeed(CBasePlayer@ p, Profile@ d)
{
    if (d.appliedSpeed != -1 && p.GetMaxSpeedOverride() == d.appliedSpeed)
        p.SetMaxSpeedOverride(d.savedSpeed);
    d.appliedSpeed = -1;
}

void CancelAbility(CBasePlayer@ p, Profile@ d)
{
    RestoreSpeed(p, d);
    if (d.ability != 0 && g_Engine.time < d.activeUntil)
        d.readyAt[ClockU(d.form)] = g_Engine.time + High(0,d.readyAt[ClockU(d.form)]-d.activeUntil);
    d.tier=0; d.form=-1;
    d.ability = 0;
    d.activeUntil = 0;
    d.refresh = 0;
}

void SpeedFor(CBasePlayer@ p, Profile@ d, int power)
{
    int mult=power==1?200:((power==2 || power==22)?150:100);
    if(d.uid==6 && Rank(d,6)>=1) mult=g_Engine.time<d.runUntil?180:130;
    if(d.uid==11 && (power==12 || Rank(d,11)>=1)) mult=power==12?200:150;
    if(LiveU(d,d.uid))
    {
        int j=d.uid;
        if(j==2 && d.tier==0 || j==18 && d.tier==2) mult=200;
        if(j==6 && d.tier>0) mult=300;
        if((j==0 || j==7) && d.tier==2) mult=250;
    }
    if(d.boostU>g_Engine.time) mult+=50;
    if(mult==100){ RestoreSpeed(p,d);d.oldPower=-1;return; }
    if(d.oldPower!=mult) RestoreSpeed(p,d);
    d.oldPower=mult;
    if (d.appliedSpeed != -1) return;
    d.savedSpeed = p.GetMaxSpeedOverride();
    const int baseline = d.savedSpeed >= 0 ? d.savedSpeed : p.GetMaxSpeed();
    if (baseline <= 0) return;
    d.appliedSpeed = baseline*mult/100;
    p.SetMaxSpeedOverride(d.appliedSpeed);
}

bool AbilityButton(CBasePlayer@ p, Profile@ d, int k, bool pressed, bool canUse)
{
    const int power = Specific(d,k);
    const float now = g_Engine.time;
    if (d.ability != 0 && (now>=d.activeUntil || (d.form>=0 && LimitU(d,d.form)<d.tier))) CancelAbility(p,d);
    bool used = false;
    if (pressed && canUse && d.uid>=0 && d.ability==0 && power > 0 && d.lv[k] == MAX_LEVEL && now >= d.readyAt[ClockU(d.uid)])
    {
        CancelAbility(p, d);
        d.ability = power;
        d.form=d.uid;
        d.extender=0;
        d.tickAt=now;
        d.marks=0;
        d.tier=PickU(d,d.uid);
        if(d.uid==4) d.lastRevolverU=d.tier;
        int index=3*d.uid+d.tier;
        d.activeUntil=now+float(uTime[index]);
        d.readyAt[ClockU(d.uid)]=d.activeUntil+(d.testU?0.0f:float(uWait[index])*(d.collection>=10?0.9f:1.0f));
        StartU(p,d,power);
        if(d.ability==0) return true;
        FxCast(p,d);
        used = true;
        Tell(p, EquippedPower(d,power) + " 已发动，持续 " + TimeLeft(d.activeUntil) + " 秒。");
    }
    SpeedFor(p, d, Running(d, k));
    return used;
}

HookReturnCode NewLife(CBasePlayer@ p)
{
    if (p is null) return HOOK_CONTINUE;
    const int id = p.entindex();
    if (id < 1 || id >= int(profiles.length())) return HOOK_CONTINUE;
    DropPets(id);
    @slots[id] = null;
    Profile@ d = profiles[id];
    if (d is null) return HOOK_CONTINUE;
    CancelAbility(p, d);
    FxReset(p,d);
    d.chain = 0;
    d.beamDirect.resize(0);
    d.nextBeam = 0.0f;
    d.rockets = 0;
    d.rpgPool = -1;
    d.lastPool = d.riflePool = d.snarkPool = d.portalPool = -1;
    d.boltPool = d.shockPool = d.hornetPool = d.sporePool = -1;
    d.handPool = d.satchelPool = d.minePool = -1;
    d.glockKills = 0;
    d.lastGlock = -20.0f;
    d.glockCarry = 0;
    d.storedGlock=0; d.expireGlock=-1; d.gearRank=-1;
    d.rifleKills = 0;
    d.explosiveKills = 0;
    d.nadeAmmo = -1;
    d.rifleShot = false;
    ResetReport(d);
    d.feedUntil = 0;
    d.shown = -2;
    d.reloadHeld = false;
    d.consumeReload = false;
    ClearBatch(d);
    for (uint i = 0; i < d.ammo.length(); ++i)
    {
        AmmoLimit@ a = d.ammo[i];
        if (a.applied == a.original || p.GetMaxAmmo(a.index) != a.applied) continue;
        if (Reserve(p,a.index) > a.baseline) p.m_rgAmmo(a.index,a.baseline);
        if (a.original < 0) p.ResetMaxAmmoToDefault(a.index);
        else p.SetMaxAmmo(a.index, a.original);
    }
    d.ammo.resize(0);
    d.fortU=0;d.boostU=0;d.guardU=0;d.lastStandU=0;
    d.uid=-1; d.castNow=false; d.lock=EHandle(); d.focus=EHandle();
    d.holdR=-1; d.lastR=-5; d.protect=0; d.runUntil=0;
    for(int j=0;j<GUNS;++j) d.pools[j]=-1;
    ++d.token;
    p.GetCustomKeyvalues().SetKeyvalue("$i_wma_rank",0);
    p.GetCustomKeyvalues().SetKeyvalue("$i_wma_entity",0);
    return HOOK_CONTINUE;
}


// Additional attacks always pass through the same damage / kill handlers.
// Ignore allies, players, props, triggers and the world.
bool Hostile(CBasePlayer@ p, CBaseEntity@ e)
{
    return e !is null && !e.IsPlayer() && e.IsMonster() && e.IsAlive()
        && !e.IsPlayerAlly() && e.IRelationship(p, true) > 0;
}

float SkillValue(const string& in key, float fallback)
{
    const float val = g_EngineFuncs.CVarGetFloat(key);
    return val > 0 ? val : fallback;
}

void ExtraHit(CBasePlayer@ p, Profile@ d, CBaseEntity@ target, float damage, int damageType)
{
    if (!Hostile(p, target) || damage <= 0 || d.internalHit) return;
    CBaseMonster@ m = cast<CBaseMonster@>(target);
    if (m is null) return;
    d.internalHit = true;
    m.m_LastHitGroup = 0;
    int resolvedIndex=target.entindex();
    target.TakeDamage(p.pev, p.pev, damage, damageType);
    FxAfter(resolvedIndex,p);
    d.internalHit = false;
}

float Low(float a, float b) { return a < b ? a : b; }
float High(float a, float b) { return a > b ? a : b; }

Vector BoxPoint(CBaseEntity@ e, const Vector& in v)
{
    const Vector lo = e.pev.absmin;
    const Vector hi = e.pev.absmax;
    return Vector(High(lo.x, Low(hi.x, v.x)), High(lo.y, Low(hi.y, v.y)), High(lo.z, Low(hi.z, v.z)));
}

bool OpenPath(CBasePlayer@ p, const Vector& in start, const Vector& in finish)
{
    TraceResult wall;
    g_Utility.TraceLine(start, finish, ignore_monsters, p.edict(), wall);
    return wall.fStartSolid == 0 && wall.fAllSolid == 0 && wall.flFraction >= 0.9999f;
}

// Only handle the active ability's primary attack. Start with a line to
// preserve crosshair precision, follow with a hull for moving targets.
void Sword(CBasePlayer@ p, CBasePlayerWeapon@ w, GunState@ st, Profile@ d, float now, float baseTime)
{
    p.pev.button &= ~MASK_FIRE;
    if (now < st.shotAt) return;
    const bool wrench = st.name == "weapon_pipewrench";
    const float interval = (wrench ? 0.50f : 0.25f) / st.rate;
    st.shotAt = now + interval;
    w.m_flNextPrimaryAttack = baseTime + interval;
    w.m_flTimeWeaponIdle = baseTime + 0.45f;
    const Vector start = p.GetGunPosition();
    Vector f, r, u;
    g_EngineFuncs.AngleVectors(p.pev.v_angle, f, r, u);
    int j=wrench?1:0;
    bool active=Running(d,0)>0;
    float reach=active?(wrench?128.0f:96.0f):48.0f;
    const Vector end=start+f*reach;
    TraceResult tr;
    g_Utility.TraceLine(start, end, dont_ignore_monsters, p.edict(), tr);
    if (tr.flFraction >= 1.0f)
        g_Utility.TraceHull(start, end, dont_ignore_monsters, head_hull, p.edict(), tr);
    CBaseEntity@ e = null;
    if (tr.flFraction < 1.0f && tr.fAllSolid == 0) @e = g_EntityFuncs.Instance(tr.pHit);
    const bool hit = Hostile(p, e) && OpenPath(p, start, BoxPoint(e, start));
    const string sound = hit ? "weapons/cbar_hitbod1.wav" : "weapons/cbar_miss1.wav";
    p.SetAnimation(PLAYER_ATTACK1);
    // Damage has its own clock. Let the viewmodel actually advance before restarting it.
    if (now >= st.animAt)
    {
        st.animAt = now + 0.15f;
        if(d !is null && d.fx && (d.modeFX&2)==0 && awBeam>0 && ((active && FxOn(d,FX_RUN)) || Rank(d,j)==5) && now>=d.fxAt)
        {
            d.fxAt=now+0.22f;
            Vector center=start+f*38-u*9;
            Vector c=active && Rank(d,j)<5?fxPalette[fxHues[3*j+d.tier]]:FxTint(d,j,2);
            FxBeam(p,d,center-r*18-f*6,center,c,0,6);
            FxBeam(p,d,center,center+r*18-f*6,c,0,6);
        }
        st.swing = (st.swing+1)%3;
        const int index = st.swing;
        int seq = 0;
        if (wrench) seq = (hit ? 5 : 6) + 2*index;
        else if (index == 0) seq = hit ? 3 : 4;
        else seq = (hit ? 4 : 3) + 2*index;
        w.SendWeaponAnim(seq,0,0);
        g_SoundSystem.EmitSoundDyn(p.edict(),CHAN_WEAPON,sound,0.82f,ATTN_NORM,0,PITCH_NORM);
    }
    const float dmg = wrench ? SkillValue("sk_plr_wrench",22) : SkillValue("sk_plr_crowbar",15);
    if(active) Cleave(p,d,j,start,f,reach,(wrench?48.0f:39.192f)*ReachScale(d,j),dmg,12);
    if(!wrench && Rank(d,0)>=2)
    {
        ++d.shots[0];
        int rays=Rank(d,0)==5?(active?9:5):(d.shots[0]%3==0?1:0);
        for(int a=0;a<rays && p.IsAlive();++a)
        {
            Vector dir=f+r*(float(a-rays/2)*0.14f);
            Cleave(p,d,0,start,dir.Normalize(),720,14,dmg,6);

        }
    }
    if (!active && hit) ExtraHit(p, d, e, dmg, DMG_CLUB);
    else if (!hit && e !is null && e.IsBreakable()) e.TakeDamage(p.pev, p.pev, dmg * 2.0f, DMG_CLUB);
}

void AssistBeam(CBasePlayer@ p, Profile@ d, bool gauss, bool charged)
{
    float width=float(d.lv[9])*0.96f*ReachScale(d,d.uid);
    if(Rank(d,d.uid)>=(gauss?3:2)) width*=2;
    if(gauss && Running(d,9)==13) width*=4;
    if (width <= 0) return;
    Vector f, r, u;
    g_EngineFuncs.AngleVectors(p.pev.v_angle, f, r, u);
    const Vector src = p.GetGunPosition();
    const float range = gauss ? 8192.0f : 2048.0f;
    TraceResult wall;
    g_Utility.TraceLine(src, src + f * range, ignore_monsters, p.edict(), wall);
    const float reach = range * wall.flFraction;
    const Vector end = src + f * reach;
    const Vector lo = Vector(Low(src.x,end.x)-width, Low(src.y,end.y)-width, Low(src.z,end.z)-width);
    const Vector hi = Vector(High(src.x,end.x)+width, High(src.y,end.y)+width, High(src.z,end.z)+width);
    array<CBaseEntity@> pool(192);
    const int count = g_EntityFuncs.EntitiesInBox(pool, lo, hi, FL_MONSTER);
    array<EHandle> targets;
    for (int i = 0; i < count && i < int(pool.length()) && targets.length() < 8; ++i)
    {
        CBaseEntity@ e = pool[i];
        if (!Hostile(p, e)) continue;
        bool native = false;
        for (uint j = 0; j < d.beamDirect.length(); ++j)
            if (d.beamDirect[j].GetEntity() is e) { native = true; break; }
        if (native) continue;
        const float along = DotProduct(e.Center() - src, f);
        if (along < 0 || along > reach + 32.0f) continue;
        const Vector sample = src + f * Low(reach, along);
        const Vector near = BoxPoint(e, sample);
        if ((near - sample).Length() > width || !OpenPath(p, src, near)) continue;
        targets.insertLast(EHandle(e));
    }
    if(gauss) d.visual.beam=int(targets.length());
    float amount = gauss ? SkillValue("sk_plr_gauss",19) : SkillValue("sk_plr_egon_wide",12);
    if (gauss && charged) amount = SkillValue("sk_plr_secondarygauss",190);
    if(gauss && charged && (Running(d,9)==13 || Rank(d,16)==5))
    {
        Trail(p,d,src,end,16);
        int pulses=Rank(d,16)==5?6:3;
        for(int i=1;i<=pulses;++i) Zone(p,d,16,src+f*(reach*i/pulses),200,190,0.05f*i,1,0.1f,0);
    }
    for (uint j = 0; j < targets.length(); ++j)
        ExtraHit(p, d, targets[j].GetEntity(), amount*(gauss?1.0f+Low(2,0.25f*j):1.0f), DMG_ENERGYBEAM);
}

int BoltRadius(int lv) { return 160 + 120 * lv / 100; }

void ResetReport(Profile@ d)
{
    d.directHits = 0;
    d.scanned = 0;
    d.blocked = 0;
    d.splashHits = 0;
    d.splashDamage = 0;
}

int blastSprite = 0;
void BoltBlast(CBasePlayer@ p, Profile@ d, const Vector& in point, int lv, bool boosted)
{
    const float radius = float(BoltRadius(lv))*ReachScale(d,13);
    const float damage = (boosted ? 160.0f : 80.0f)*(Rank(d,13)>=2?2.0f:1.0f);
    FxBlast(p,d,point,radius,13);
    d.visual.splash=0;

    array<CBaseEntity@> pool(128);
    const Vector extent = Vector(radius,radius,radius);
    const int n = g_EntityFuncs.EntitiesInBox(pool, point - extent, point + extent, FL_MONSTER);
    array<EHandle> targets;
    for (int j = 0; j < n && j < int(pool.length()); ++j)
    {
        CBaseEntity@ candidate = pool[j];
        if (Hostile(p, candidate)) targets.insertLast(EHandle(candidate));
    }
    for (uint i = 0; i < targets.length(); ++i)
    {
        CBaseEntity@ e = targets[i].GetEntity();
        if (!Hostile(p, e)) continue;
        const Vector near = BoxPoint(e, point);
        const float dist = (near - point).Length();
        if (dist > radius) continue;
        ++d.scanned;
        if (!OpenPath(p, point, e.Center()) && !OpenPath(p, point, near))
        {
            ++d.blocked;
            continue;
        }
        const float before = e.pev.health;
        ExtraHit(p, d, e, damage * (1.0f - 0.65f * dist / radius), DMG_BLAST);
        @e = targets[i].GetEntity();
        const float after = e is null ? 0.0f : High(0.0f, e.pev.health);
        if (after < before)
        {
            ++d.splashHits;
            ++d.visual.splash;
            d.splashDamage += before - after;
        }
    }
    if (d.checkBlast && g_Engine.time >= d.nextReport)
    {
        Tell(p, "弩 半径" + int(radius) + " 直击" + d.directHits + " 范围内" + d.scanned
            + " 遮挡" + d.blocked + " 溅射命中" + d.splashHits + " 实扣血" + int(d.splashDamage));
        d.nextReport = g_Engine.time + 0.6f;
        ResetReport(d);
    }
}

// Replace the primary shot only. Secondary zoom and ordinary reload stay native.
void Crossbow(CBasePlayer@ p, CBasePlayerWeapon@ w, GunState@ state, Profile@ d,
              int buttons, float now, float baseTime)
{
    const bool boosted = Running(d, 7) == 3;
    if ((buttons & IN_ATTACK) == 0 || (w.m_iClip <= 0 && !boosted)) return;
    if ((buttons & IN_ATTACK2) != 0) { p.pev.button &= ~IN_ATTACK; return; }
    p.pev.button &= ~(IN_ATTACK | IN_RELOAD);
    if (now < state.shotAt || w.m_flNextPrimaryAttack > baseTime) return;
    const int lv = d.lv[7];
    const float interval = boosted ? 0.15f : (Rank(d,13)>0?0.5f:0.75f);
    state.shotAt = now + interval;
    w.m_flNextPrimaryAttack = baseTime + interval;
    w.m_flTimeWeaponIdle = baseTime + interval + 0.25f;
    if (!boosted) --w.m_iClip;
    const Vector src = p.GetGunPosition();
    Vector f, r, u;
    g_EngineFuncs.AngleVectors(p.pev.v_angle + p.pev.punchangle, f, r, u);
    TraceResult tr;
    g_Utility.TraceLine(src, src + f * 8192.0f, dont_ignore_monsters, p.edict(), tr);
    if (now >= state.soundAt)
    {
        ShotFX(p, w, w.m_iClip > 0 ? 4 : 6, "weapons/xbow_fire1.wav");
        state.soundAt = now + 0.74f;
    }
    else w.SendWeaponAnim(4, 0, 0);
    if (tr.flFraction >= 1 || tr.fStartSolid != 0 || tr.fAllSolid != 0) return;
    const Vector point = tr.vecEndPos + tr.vecPlaneNormal * 6.0f - f * 1.0f;
    Trail(p,d,src,point,13);
    CBaseEntity@ e = g_EntityFuncs.Instance(tr.pHit);
    if (Hostile(p, e))
    {
        CBaseMonster@ m = cast<CBaseMonster@>(e);
        ++d.directHits;
        if (m !is null) m.m_LastHitGroup = tr.iHitgroup;
        int resolvedIndex=e.entindex();
        e.TakeDamage(p.pev, p.pev, SkillValue("sk_plr_xbow_bolt_monster",60), DMG_BULLET);
        FxAfter(resolvedIndex,p);
    }
    else if (e !is null && e.IsBreakable()) e.TakeDamage(p.pev, p.pev, 60.0f, DMG_BULLET);
    BoltBlast(p,d,point,lv,boosted);
    if(Rank(d,13)>=3) Zone(p,d,13,point,280,boosted?140:70,0,boosted && Rank(d,13)==5?6:2,0.10f,0);
}

// Snapshot the active weapon once before native firing, then evaluate each
// new attack deadline once. We also check at the next pre-think on builds
// that run the native ItemPostFrame after the script's post-think hook.
void FinishNative(CBasePlayer@ p, CBasePlayerWeapon@ w, GunState@ state, Profile@ d, bool finalPass)
{
    if (state.headFill)
    {
        if (state.capacity > 0) w.m_iClip = state.capacity;
        state.headFill = false;
    }
    if (!state.pending || d is null) return;
    const int k = state.skill;
    const bool primary = w.m_flNextPrimaryAttack > state.oldPrimary + 0.0001f;
    const bool secondary = w.m_flNextSecondaryAttack > state.oldSecondary + 0.0001f;
    const bool spent = w.m_iClip >= 0 && w.m_iClip < state.oldClip;
    const bool energy = state.name == "weapon_gauss" || state.name == "weapon_egon";
    const bool drain = (energy || Automatic(k)) && Reserve(p, w.m_iPrimaryAmmoType) < state.oldReserve;
    if (!primary && !secondary && !spent && !drain && !finalPass
        && !(energy && d.beamDirect.length() > 0)) return;
    state.pending = false;
    if (w.m_fInReload || state.nativeReload || k < 0) return;
    const bool firing = (state.keys & MASK_FIRE) != 0;
    if (!firing && !drain && !state.charging && !(energy && d.beamDirect.length() > 0)) return;
    const float base = g_WeaponFuncs.WeaponTimeBase();
    const bool fired = (primary && k>=9) || spent || (state.oldClip > 0 && primary) || k == 0 || (Automatic(k) && drain);
    if (k == 5 && (state.keys & IN_ATTACK) != 0 && (spent || drain || (primary && state.oldClip > 0)))
    {
        const float gap = w.m_flNextPrimaryAttack - base;
        if(d.uid==10 && Rank(d,10)>=3 && state.burst<80) ++state.burst;
        MachineCycle(state,g_Engine.time,(gap > 0 && gap < 0.25f) ? gap : 0.08f);
    }
    int ult=Running(d,k);
    if(ult==12 || ult==13 || ult==14 || ult==15 || ult==18 || ult==23)
    {
        if(spent) w.m_iClip=state.oldClip;
        if(state.oldReserve>0 && Reserve(p,w.m_iPrimaryAmmoType)<state.oldReserve)
            p.m_rgAmmo(w.m_iPrimaryAmmoType,state.oldReserve);
    }
    if(energy && drain && ult!=13 && ult!=14 && state.name=="weapon_egon" && Rank(d,17)>=1)
    {
        d.halfDrain+=float(state.oldReserve-Reserve(p,w.m_iPrimaryAmmoType))*0.5f;
        int refund=int(d.halfDrain); d.halfDrain-=refund;
        Supply(p,w.m_iPrimaryAmmoType,refund);
    }
    if (fired && state.rate > 1.0f)
    {
        if (primary && w.m_flNextPrimaryAttack > base)
            w.m_flNextPrimaryAttack = base + (w.m_flNextPrimaryAttack - base) / state.rate;
        if (secondary && w.m_flNextSecondaryAttack > base && (k == 0 || k == 1 || k == 4))
            w.m_flNextSecondaryAttack = base + (w.m_flNextSecondaryAttack - base) / state.rate;
    }
    if(k==5 && state.name=="weapon_minigun" && Rank(d,11)>=2 && primary && w.m_flNextPrimaryAttack>base+0.25f)
        w.m_flNextPrimaryAttack=base+(w.m_flNextPrimaryAttack-base)*0.25f;
    if (state.wick && spent) w.m_iClip = state.oldClip;
    if(energy && state.name=="weapon_gauss" && (ult==13 || Rank(d,16)>=1) && secondary && w.m_flNextSecondaryAttack>base)
        w.m_flNextSecondaryAttack=base+(w.m_flNextSecondaryAttack-base)*(ult==13?0.10f:0.5f);
    if (energy && d.lv[9] > 0)
    {
        const bool gauss = state.name == "weapon_gauss";
        const bool released = gauss && state.charging && (state.keys & IN_ATTACK2) == 0;
        if (released) state.charging = false;
        if (drain && gauss && (state.keys & IN_ATTACK2) != 0) state.charging = true;
        const bool pulse = d.beamDirect.length() > 0 || (drain && (!gauss || (state.keys & IN_ATTACK) != 0))
            || (released && primary);
        if (pulse && g_Engine.time >= d.nextBeam)
        {
            d.nextBeam = g_Engine.time + (gauss ? 0.06f : 0.09f);
            AssistBeam(p, d, gauss, released);
        }
    }
}

void EndReload(CBasePlayer@ p, CBasePlayerWeapon@ w, GunState@ state)
{
    if (!state.nativeReload || w.m_fInReload) return;
    state.nativeReload = false;
    if (state.capacity > w.iMaxClip() && w.m_iClip >= w.iMaxClip())
        Fill(p, w, state.capacity, state.capacity);
}

HookReturnCode BeforeMove(CBasePlayer@ p, uint& out flags)
{
    if (p is null) return HOOK_CONTINUE;
    const int id = p.entindex();
    if (id < 1 || id >= int(slots.length()) || !p.IsConnected() || !p.IsAlive()) return HOOK_CONTINUE;
    Profile@ d = PlayerData(p);
    bool held=(p.pev.button & IN_RELOAD)!=0;
    bool wasHeld=d !is null && d.reloadHeld;
    bool pressed=d !is null && held && !d.reloadHeld;
    if(d !is null)
    {
        int j=EquippedId(p);
        if(j!=d.uid)
        {
            d.holdR=-1; d.lastR=-5; d.lock=EHandle(); d.focus=EHandle();
            d.uid=j; d.refresh=0;
        }
        if(d.modeR==2 && pressed)
        {
            pressed=g_Engine.time-d.lastR<=0.35f;
            d.lastR=pressed?-5:g_Engine.time;
        }
        if(d.modeR==3)
        {
            if(pressed) d.holdR=g_Engine.time;
            pressed=held && d.holdR>=0 && g_Engine.time-d.holdR>=0.38f;
            if(pressed || !held) d.holdR=-1;
        }
        pressed=pressed || d.castNow;
        d.castNow=false;
    }
    if (d !is null)
    {
        d.reloadHeld = held;
        if (!held && !wasHeld) d.consumeReload = false;
        SyncCustomMaxMask(p, d);
    }
    CBasePlayerWeapon@ w = cast<CBasePlayerWeapon@>(p.m_hActiveItem.GetEntity());
    if (w is null || p.m_hTank.IsValid() || (p.pev.flags & (FL_FROZEN | FL_ONTRAIN)) != 0)
    {
        if (d !is null) { RestoreSpeed(p,d);d.uid=-1; }
        @slots[id] = null;
        return HOOK_CONTINUE;
    }
    GunState@ state = Current(p, w);
    if(IsCustomWeapon(state.name))
    {
        if(d !is null) { RestoreSpeed(p,d); d.uid=-1; }
        const int ck = state.skill;
        const int clv = (d is null || ck < 0) ? 0 : d.lv[ck];
        const float cnow = g_Engine.time;
        if (state.level != clv)
        {
            state.level = clv;
            state.capacity = CustomClipCap(w, ck, clv);
            if (d !is null && ck > 0)
            {
                EnsureAmmo(p, d, w, ck);
                if (w.m_iPrimaryAmmoType > 0) d.lastPool = w.m_iPrimaryAmmoType;
            }
        }
        if (ck > 0)
        {
            EndReload(p, w, state);
            if (state.firstEquip)
            {
                state.firstEquip = false;
                const int wid = w.entindex();
                CBaseEntity@ itemEnt = w;
                if (clv >= MAX_LEVEL && state.capacity > w.iMaxClip() && w.iMaxClip() > 0 && w.m_iClip == w.iMaxClip()
                    && wid > 0 && wid < int(initializedClip.length()) && initializedClip[wid].GetEntity() !is itemEnt)
                {
                    initializedClip[wid] = EHandle(w);
                    Fill(p, w, state.capacity, state.capacity);
                }
            }
            if (clv >= MAX_LEVEL && state.capacity > w.iMaxClip() && w.iMaxClip() > 0 && w.m_iClip >= w.iMaxClip() && !w.m_fInReload)
            {
                if ((p.pev.button & MASK_FIRE) != 0) state.fillAt = 0;
                if (w.m_iClip < state.capacity && (p.pev.button & IN_RELOAD) != 0
                    && (p.pev.button & MASK_FIRE) == 0 && Reserve(p, w.m_iPrimaryAmmoType) > 0 && state.fillAt == 0)
                    state.fillAt = cnow + 0.30f;
                p.pev.button &= ~IN_RELOAD;
                if (state.fillAt > 0 && cnow >= state.fillAt)
                {
                    Fill(p, w, state.capacity, state.capacity);
                    g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_ITEM, "weapons/reload3.wav", 0.55f, ATTN_NORM, 0, 125);
                    state.fillAt = 0;
                }
            }
            state.keys = p.pev.button;
            state.oldPrimary = w.m_flNextPrimaryAttack;
            state.oldSecondary = w.m_flNextSecondaryAttack;
            state.oldClip = w.m_iClip;
            state.pending = (clv >= MAX_LEVEL);
        }
        state.nativeReload = w.m_fInReload;
        return HOOK_CONTINUE;
    }
    const int k = state.skill;
    const int lv = (d is null || k < 0) ? 0 : d.lv[k];
    if (d !is null) d.displacer = state.name == "weapon_displacer";
    const bool rifle = k == 3;
    const bool shell = k == 4 || state.name == "weapon_sporelauncher";
    const float now = g_Engine.time;
    const float baseTime = g_WeaponFuncs.WeaponTimeBase();
    FinishNative(p, w, state, d, true);
    if (state.level != lv || (d !is null && d.gearRank!=Rank(d,d.uid)))
    {
        state.level = lv;
        if (d !is null)
        {
            EnsureAmmo(p,d,w,k);
            if (w.m_iPrimaryAmmoType > 0) d.lastPool = w.m_iPrimaryAmmoType;
        }
        state.capacity = Capacity(w, k, lv);
        if(d !is null)
        {
            d.gearRank=Rank(d,d.uid);
            if(d.uid==7 && d.gearRank>=1) state.capacity=300;
        }
    }
    if(state.name=="weapon_m249" || state.name=="weapon_saw" || state.name=="weapon_uziakimbo")
    {
        int loaded=Loaded(w);
        if(loaded>state.capacity && state.capacity>0)
        {
            Supply(p,w.m_iPrimaryAmmoType,loaded-state.capacity);
            loaded=state.capacity;
        }
        if(loaded>=0) SetLoaded(w,loaded);
    }
    EndReload(p, w, state);
    if (k == 1) p.pev.punchangle = g_vecZero;
    if (k == 5 && now - state.lastSpent > (state.name=="weapon_m249" && Rank(d,10)==5?3.0f:0.45f)) ResetBurst(state);
    const bool canUse = p.m_flNextAttack <= baseTime && !w.m_fInReload;
    if (d !is null)
    {
        int abilityId=Specific(d,k);
        if(abilityId>0 && d.uid>=0 && d.activeUntil<=now && lv==100 && now>=d.readyAt[ClockU(d.uid)])
        {
            if(d.modeR==2 && now-d.lastR<=0.35f && !pressed) p.pev.button&=~IN_RELOAD;
            if(d.modeR==2 && d.lastR>0 && now-d.lastR>0.35f)
            {p.pev.button|=IN_RELOAD; d.lastR=-5;}
            if(d.modeR==3 && held && !pressed) p.pev.button&=~IN_RELOAD;
            if(d.modeR==3 && !held && wasHeld && !d.consumeReload) p.pev.button|=IN_RELOAD;
        }
        if (AbilityButton(p, d, k, pressed, canUse))
        {
            d.consumeReload = true;
            state.fillAt = 0;
        }
        if (d.consumeReload) p.pev.button &= ~IN_RELOAD;
        if(!held) d.consumeReload=false;
        if (d.beamDirect.length() > 0) d.beamDirect.resize(0);
    }
    state.wick = Running(d, k) == 2;
    state.blade = Running(d,k)==1 || Running(d,k)==11;
    if(k==0 && d !is null && Rank(d,d.uid)>=1 && d.uid==0) state.blade=true;
    state.barrage = Running(d, k) == 4;
    if (!state.barrage || !canUse) state.remaining = 0;
    state.rate = 1.0f;
    if (k == 0 || rifle) state.rate += float(lv) * 0.01f;
    if (Running(d,k)==1 || Running(d,k)==11) state.rate *= 3.0f;
    if (state.wick) state.rate = 2.0f;
    if(d !is null && LiveU(d,d.uid))
    {
        int j=d.uid;
        if(j==8 && d.tier==2) state.rate*=2.5f;
        if(j==2) state.rate=d.tier==0?4.0f:(d.tier==1?3.0f+0.3f*d.fragU:4.0f);
        if(j==3) state.rate=d.tier==2?2.5f:1.0f;
        if(j==4) state.rate=d.tier==1?4.0f:1.0f;
        if(d.tier>0 && j==9) state.rate=d.tier==1?3.0f:4.0f;
        if(d.tier>0 && j<=19 && j>=5 && canUse)
        {
            if(state.capacity>0 && w.m_iClip>=0) SetLoaded(w,state.capacity);
            if(w.m_iPrimaryAmmoType>0 && Reserve(p,w.m_iPrimaryAmmoType)<10) Supply(p,w.m_iPrimaryAmmoType,10);
        }
    }
    if(d !is null && d.boostU>now) state.rate*=1.5f;
    if(d !is null) AdjustWeapon(p,d,w,state,now);
    if (Running(d, k) == 3)
    {
        p.pev.button &= ~IN_RELOAD;
        if (canUse && w.m_iClip == 0) w.m_iClip = 1;
    }
    if (state.wick)
    {
        p.pev.button &= ~IN_RELOAD;
        if (canUse && w.m_iClip >= 0 && state.capacity > 0) w.m_iClip = state.capacity;
    }
    if (!canUse)
    {
        state.stream = false;
        state.extra = 0;
        if (rifle) p.pev.button &= ~(MASK_FIRE | IN_RELOAD);
        else if (k == 1 || k == 7 || k == 6 || k == 10 || state.blade || state.barrage) p.pev.button &= ~MASK_FIRE;
        else if (k == 4) p.pev.button &= ~(MASK_FIRE | IN_RELOAD);
        return HOOK_CONTINUE;
    }
    const int buttons = p.pev.button;
    if(k==2 && d !is null && (Running(d,2)==5 || (d.uid==5 && Rank(d,5)>=1) || (d.uid==6 && Rank(d,6)>=3 && (p.pev.flags & FL_ONGROUND)==0)) && (buttons & IN_ATTACK)!=0)
    {
        SmartSmg(p,w,state,d,now,baseTime);
        return HOOK_CONTINUE;
    }
    if (k == 5)
    {
        MachineRounds(p,w,state,buttons,now);
        if (!p.IsAlive() || state.item.GetEntity() !is p.m_hActiveItem.GetEntity()) return HOOK_CONTINUE;
    }
    if(d !is null && (d.uid==23 || d.uid==25))
    {
        DeploySpecial(p,d,w,state,buttons,now,baseTime);
        return HOOK_CONTINUE;
    }
    if (state.barrage)
    {
        Storm(p,w,state,buttons,now,baseTime);
        return HOOK_CONTINUE;
    }
    if (k == 10)
    {
        ThrowPet(p,w,state,d,buttons,now,baseTime);
        return HOOK_CONTINUE;
    }
    if (state.name == "weapon_displacer")
    {
        Portal(p,w,state,buttons,now,baseTime);
        return HOOK_CONTINUE;
    }
    if (k == 6)
    {
        Sniper(p,w,state,d,buttons,now,baseTime);
        return HOOK_CONTINUE;
    }
    if (k == 1)
    {
        Pistol(p, w, state, buttons, now, baseTime);
        return HOOK_CONTINUE;
    }
    if (state.blade && (buttons & IN_ATTACK) != 0)
    {
        Sword(p, w, state, d, now, baseTime);
        return HOOK_CONTINUE;
    }
    if (rifle)
    {
        Rifle(p, w, state, buttons, now, baseTime);
        return HOOK_CONTINUE;
    }
    if (shell)
    {
        ShellGun(p, w, state, buttons, now, baseTime);
        return HOOK_CONTINUE;
    }
    if (k == 7 && d !is null)
    {
        Crossbow(p, w, state, d, buttons, now, baseTime);
        if ((buttons & IN_ATTACK) != 0 && w.m_iClip > 0) return HOOK_CONTINUE;
    }
    if (k < 0 || d is null) return HOOK_CONTINUE;
    // A native reload cannot start above the original clip limit. In that
    // interval use a short, interruptible top-up from the same ammo pool.
    if (!shell && state.capacity > w.iMaxClip() && w.iMaxClip() > 0 && w.m_iClip >= w.iMaxClip())
    {
        if ((buttons & MASK_FIRE) != 0) state.fillAt = 0;
        if (Loaded(w) < state.capacity && (p.pev.button & IN_RELOAD) != 0
            && (buttons & MASK_FIRE) == 0 && state.fillAt == 0) state.fillAt = now + 0.4f;
        p.pev.button &= ~IN_RELOAD;
        if (state.fillAt > 0 && now >= state.fillAt)
        {
            Fill(p, w, state.capacity, state.capacity);
            state.fillAt = 0;
        }
    }
    state.keys = p.pev.button;
    state.oldPrimary = w.m_flNextPrimaryAttack;
    state.oldSecondary = w.m_flNextSecondaryAttack;
    state.oldClip = w.m_iClip;
    state.oldReserve = Reserve(p, w.m_iPrimaryAmmoType);
    state.pending = true;
    return HOOK_CONTINUE;
}

HookReturnCode AfterMove(CBasePlayer@ p)
{
    if (p is null || !p.IsConnected() || !p.IsAlive()) return HOOK_CONTINUE;
    const int id = p.entindex();
    if (id < 1 || id >= int(slots.length())) return HOOK_CONTINUE;
    GunState@ state = slots[id];
    if (state is null) return HOOK_CONTINUE;
    CBaseEntity@ active = p.m_hActiveItem.GetEntity();
    if (active is null || state.item.GetEntity() !is active) return HOOK_CONTINUE;
    CBasePlayerWeapon@ w = cast<CBasePlayerWeapon@>(active);
    if (w is null) return HOOK_CONTINUE;
    if(IsCustomWeapon(state.name))
    {
        Profile@ d = profiles[id];
        const int ck = state.skill;
        const int clv = (d is null || ck < 0) ? 0 : d.lv[ck];
        const float t = g_WeaponFuncs.WeaponTimeBase();
        EndReload(p, w, state);
        if (clv >= MAX_LEVEL && state.name == "weapon_crow3" && state.oldClip < w.iMaxClip()
            && w.m_iClip >= w.iMaxClip() && state.capacity > w.iMaxClip())
            Fill(p, w, state.capacity, state.capacity);
        bool isIns2 = state.name.Length() >= 11 && state.name.SubString(0, 11) == "weapon_ins2";
        if (w.m_fInReload && !state.nativeReload)
        {
            if (!isIns2 && state.name != "weapon_crow3")
            {
                p.m_flNextAttack = Shorten(p.m_flNextAttack, t, false);
                w.m_flNextPrimaryAttack = Shorten(w.m_flNextPrimaryAttack, t, false);
                w.m_flNextSecondaryAttack = Shorten(w.m_flNextSecondaryAttack, t, false);
                w.m_flTimeWeaponIdle = Shorten(w.m_flTimeWeaponIdle, t, false);
            }
            else if (isIns2 && clv >= MAX_LEVEL)
            {
                p.m_flNextAttack = ShortenBy(p.m_flNextAttack, t, 3.0f, 0.05f);
                w.m_flNextPrimaryAttack = ShortenBy(w.m_flNextPrimaryAttack, t, 3.0f, 0.05f);
                w.m_flNextSecondaryAttack = ShortenBy(w.m_flNextSecondaryAttack, t, 3.0f, 0.05f);
                w.m_flTimeWeaponIdle = ShortenBy(w.m_flTimeWeaponIdle, t, 3.0f, 0.05f);
            }
        }
        if (state.pending && clv >= MAX_LEVEL && ck > 0 && !w.m_fInReload && !state.nativeReload && state.name != "weapon_m134hero")
        {
            state.pending = false;
            bool spent = (w.m_iClip >= 0 && w.m_iClip < state.oldClip);
            bool aeolisFlame = (state.name == "weapon_aeolis" && (state.keys & IN_ATTACK2) != 0);
            bool hasAmmo = (w.iMaxClip() <= 0 || state.oldClip > 0 || aeolisFlame);
            bool priSet = w.m_flNextPrimaryAttack > state.oldPrimary + 0.0001f && (w.m_flNextPrimaryAttack - t) <= 3.0f;
            bool secSet = w.m_flNextSecondaryAttack > state.oldSecondary + 0.0001f && (w.m_flNextSecondaryAttack - t) <= 3.0f;
            if (hasAmmo && (spent || ((state.keys & MASK_FIRE) != 0 && (priSet || secSet))))
            {
                if (priSet) w.m_flNextPrimaryAttack = ShortenBy(w.m_flNextPrimaryAttack, t, 2.0f, 0.02f);
                if (secSet) w.m_flNextSecondaryAttack = ShortenBy(w.m_flNextSecondaryAttack, t, 2.0f, 0.02f);
            }
        }
        else if (state.pending)
        {
            state.pending = false;
        }
        state.nativeReload = w.m_fInReload;
        return HOOK_CONTINUE;
    }
    Profile@ info=profiles[id];
    if (state.skill == 1 || Running(info,state.skill)==5 || (state.skill==5 && Rank(info,10)>=2)) p.pev.punchangle = g_vecZero;
    FinishNative(p, w, state, profiles[id], false);
    if (state.name == "weapon_m16" || state.name == "weapon_shotgun" || state.name == "weapon_sporelauncher")
        return HOOK_CONTINUE;
    EndReload(p, w, state);
    if (w.m_fInReload && !state.nativeReload)
    {
        const bool rpg = state.name == "weapon_rpg";
        const float t = g_WeaponFuncs.WeaponTimeBase();
        p.m_flNextAttack = Shorten(p.m_flNextAttack, t, rpg);
        w.m_flNextPrimaryAttack = Shorten(w.m_flNextPrimaryAttack, t, rpg);
        w.m_flNextSecondaryAttack = Shorten(w.m_flNextSecondaryAttack, t, rpg);
        w.m_flTimeWeaponIdle = Shorten(w.m_flTimeWeaponIdle, t, rpg);
    }
    state.nativeReload = w.m_fInReload;
    return HOOK_CONTINUE;
}

// --- Companion rules and bounded scheduler ---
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
const int TRAIT_COUNT = 14;
const float AURA_RADIUS = 512.0f;
const float WARP_RANGE = 1024.0f;
const float SPLIT_TTL = 8.0f;
const array<string> TRAIT_NAMES = { "", "坚硬", "反射", "自爆", "急速", "吸血", "再生", "不屈", "冰霜", "分裂", "狂暴", "剧毒", "虚空", "领袖", "复仇" };
const array<string> QUALITY = { "普通", "精英", "稀有", "史诗", "传说","神话" };

int QualityFor(int roll)
{
    // Master throws only. LightFarm's enemy distribution is independent.
    if (roll <= 10) return 1;
    if (roll <= 30) return 2;
    if (roll <= 70) return 3;
    return 4;
}

float HealthScale(int rank)
{
    if(rank==5) return 50.0f;
    if (rank == 4) return 10.0f;
    if (rank == 3) return 5.0f;
    if (rank == 2) return 3.0f;
    return rank == 1 ? 1.5f : 1.0f;
}

int Bit(int trait) { return 1 << (trait - 1); }

// Pick by ordinal among the remaining traits. Every draw is finite and uniform.
int DrawTraits(int rank)
{
    int mask = 0;
    for (int n = 0; n < rank; ++n)
    {
        int pick = Math.RandomLong(1, TRAIT_COUNT - n);
        for (int j = 1; j <= TRAIT_COUNT; ++j)
        {
            if ((mask & Bit(j)) != 0) continue;
            --pick;
            if (pick == 0) { mask |= Bit(j); break; }
        }
    }
    return mask;
}

Vector QualityColor(int rank)
{
    if(rank==5) return Vector(255,45,115);
    if (rank == 4) return Vector(255, 145, 20);
    if (rank == 3) return Vector(195, 65, 255);
    if (rank == 2) return Vector(45, 145, 255);
    return Vector(45, 230, 125);
}

// Friendly snarks use the stock model and bounce physics. Their attacks have
// a player attacker and a persistent wm_snark inflictor even after weapon swaps.
class Pet
{
    EHandle mob, owner, target, reflected;
    int slot = 0, rank = 0, traits = 0, fallen = 0;
    float expires = 0, bite = 0, scan = 0, regen = 0, warp = 0, lockUntil = 0, reflect = 0;
    bool beast=false;
    bool dead = false;
}
class BiteEffect
{
    EHandle mob, owner;
    float thaw = 0, rate = 0, applied = 0, tick = 0;
    int ticks = 0;
}
array<Pet@> pets;
array<BiteEffect@> bites;
CScheduledFunction@ petTimer;
const int PET_LIMIT = 30;
const int PLAYER_PETS = 10;

bool Trait(Pet@ a,int id) { return (a.traits & Bit(id)) != 0; }

Pet@ PetOf(CBaseEntity@ entity)
{
    for (uint i=0; i<pets.length(); ++i)
        if (pets[i].mob.GetEntity() is entity) return pets[i];
    return null;
}

class WMSnark : ScriptBaseMonsterEntity
{
    int Classify() { return CLASS_PLAYER_ALLY; }
    void Spawn()
    {
        pev.movetype = MOVETYPE_BOUNCE;
        pev.solid = SOLID_BBOX;
        pev.takedamage = DAMAGE_YES;
        pev.flags |= FL_MONSTER;
        pev.gravity = 0.55f;
        pev.friction = 0.65f;
        pev.health = 20;
        pev.max_health = 20;
        pev.sequence = 3;
        g_EntityFuncs.SetModel(self,"models/w_squeak.mdl");
        g_EntityFuncs.SetSize(self.pev,Vector(-4,-4,-3),Vector(4,4,5));
        self.ResetSequenceInfo();
        pev.framerate = 1.0f;
    }
    int TakeDamage(entvars_t@ inf, entvars_t@ att, float amount, int bits)
    {
        Pet@ a = PetOf(self);
        if (a is null || a.dead || a.lockUntil > g_Engine.time || amount <= 0) return 0;
        CBaseEntity@ enemy = null;
        if (att !is null) @enemy = g_EntityFuncs.Instance(att);
        if (enemy !is null && (enemy.IsPlayer() || enemy.IsPlayerAlly())) return 0;
        if (Trait(a,HARD)) amount *= HARD_TAKEN;
        if (Trait(a,REFLECT) && enemy !is null && enemy.IsMonster())
        {
            if (a.reflected.GetEntity() !is enemy) a.reflect = 0;
            a.reflected = EHandle(enemy);
            a.reflect += amount * REFLECT_SHARE;
        }
        if (amount >= pev.health && Trait(a,DEFY) && a.lockUntil == 0)
        {
            a.lockUntil = g_Engine.time + 3.0f;
            pev.health = 1;
            return 1;
        }
        pev.health -= amount;
        if (pev.health <= 0)
        {
            a.dead = true;
            pev.takedamage = DAMAGE_NO;
            pev.solid = SOLID_NOT;
        }
        return 1;
    }
}

void ThawEnemy(BiteEffect@ b)
{
    CBaseEntity@ e = b.mob.GetEntity();
    if (b.thaw > 0 && e !is null && e.IsAlive() && e.pev.framerate == b.applied)
        e.pev.framerate = b.rate;
    b.thaw = 0;
}

void DropPets(int slot)
{
    for (int i=int(bites.length())-1; i>=0; --i)
    {
        CBaseEntity@ p = bites[i].owner.GetEntity();
        if (slot > 0 && p !is null && p.entindex() != slot) continue;
        ThawEnemy(bites[i]);
        bites.removeAt(i);
    }
    for (int i=int(pets.length())-1; i>=0; --i)
    {
        if (slot > 0 && pets[i].slot != slot) continue;
        CBaseEntity@ e = pets[i].mob.GetEntity();
        pets.removeAt(i);
        if (e !is null) g_EntityFuncs.Remove(e);
    }
}

void ResetPets()
{
    if (petTimer !is null && !petTimer.HasBeenRemoved()) g_Scheduler.RemoveTimer(petTimer);
    @petTimer = null;
    DropPets(0);
}

bool MakePet(CBasePlayer@ p,const Vector& in pos,const Vector& in velocity,bool elite,bool child)
{
    if (pets.length() >= PET_LIMIT || g_EngineFuncs.NumberOfEntities()+1 >= g_Engine.maxEntities*0.8f
        || g_EngineFuncs.PointContents(pos)!=CONTENTS_EMPTY) return false;
    int count=0;
    for(uint i=0;i<pets.length();++i)
    {
        if(pets[i].owner.GetEntity() !is p) continue;
        ++count;

    }
    if(count>=PLAYER_PETS) return false;
    CBaseEntity@ e = g_EntityFuncs.Create("wm_snark",pos,g_vecZero,false,p.edict());
    if (e is null) return false;
    Pet@ a = Pet();
    a.owner = EHandle(p);
    a.slot = p.entindex();
    a.mob = EHandle(e);
    const float now = g_Engine.time;
    a.expires = now + (child ? 6.0f : (elite ? 10.0f : 15.0f));
    a.scan = now + 0.05f+0.05f*float(pets.length()%7);
    a.regen = now + 1.0f;
    a.warp = now + 5.0f;
    int awake=Rank(profiles[p.entindex()],20);
    if(awake>=1){ e.pev.health*=2; e.pev.max_health=e.pev.health; }
    Profile@ master=profiles[p.entindex()];
    if(elite && LiveU(master,20) && master.tier>0 && master.roundsU>0)
    {
        a.beast=master.tier==2;
        a.expires=now+(a.beast?45:30);
        a.rank=a.beast || Math.RandomLong(1,2)==1?5:4;
        a.traits=DrawTraits(a.beast?8:(a.rank==5?6:4));
        e.pev.health*=a.beast?100:HealthScale(a.rank);
        e.pev.max_health=e.pev.health;
        e.pev.renderfx=19;e.pev.renderamt=8;e.pev.rendercolor=QualityColor(a.rank);
    }
    else if (elite || (!child && awake>=2 && Math.RandomLong(1,100)<=30))
    {
        int roll=Math.RandomLong(1,100);
        a.rank=!elite?1:(awake==5?(roll<=30?3:(roll<=80?4:5)):(awake==4?(roll<=50?3:4):QualityFor(roll)));
        a.traits = DrawTraits(a.rank==5?6:a.rank);
        e.pev.health *= HealthScale(a.rank);
        e.pev.max_health = e.pev.health;
        e.pev.renderfx = 19;
        e.pev.renderamt = 6;
        e.pev.rendercolor = QualityColor(a.rank);
        string label = QUALITY[a.rank];
        for (int j=1;j<=TRAIT_COUNT;++j) if (Trait(a,j)) label += "·" + TRAIT_NAMES[j];
        Tell(p,"宝可梦大师 [" + label + "] 虫子");
    }
    e.pev.velocity = velocity;
    if(LiveU(master,20) && FxOn(master,FX_RUN))
        FxShape(p,master,fxForms[60+master.tier],pos,QualityColor(a.rank),3,24,true);
    pets.insertLast(a);
    return true;
}

void ThrowPet(CBasePlayer@ p,CBasePlayerWeapon@ w,GunState@ st,Profile@ d,int buttons,float now,float baseTime)
{
    if ((buttons & IN_ATTACK) == 0) return;
    p.pev.button &= ~MASK_FIRE;
    if (now < st.shotAt) return;
    st.shotAt = now + 0.30f;
    const int pool = w.m_iPrimaryAmmoType;
    const int n = Reserve(p,pool);
    if (n <= 0) { Dry(p,st,now); return; }
    Vector f,r,u;
    g_EngineFuncs.AngleVectors(p.pev.v_angle,f,r,u);
    const Vector src = p.GetGunPosition();
    const Vector pos = src + f*28.0f;
    TraceResult tr;
    g_Utility.TraceLine(src,pos,dont_ignore_monsters,p.edict(),tr);
    if (tr.fStartSolid != 0 || tr.fAllSolid != 0 || tr.flFraction < 1) return;
    if(pets.length()<PET_LIMIT)
    {
        int own=0,old=-1;
        for(uint i=0;i<pets.length();++i)
            if(pets[i].owner.GetEntity() is p)
            {
                ++own;
                if(old<0 && pets[i].rank==0 && !pets[i].dead) old=int(i);
            }
        if(own>=PLAYER_PETS && old>=0 && g_EngineFuncs.PointContents(pos)==CONTENTS_EMPTY)
        {
            CBaseEntity@ retired=pets[old].mob.GetEntity();
            pets.removeAt(old);
            if(retired !is null) g_EntityFuncs.Remove(retired);
        }
    }
    if (!MakePet(p,pos,f*420.0f+p.pev.velocity,Running(d,10)==10,false)) return;
    p.m_rgAmmo(pool,n-1);
    w.m_flNextPrimaryAttack = baseTime + 0.30f;
    w.m_flTimeWeaponIdle = baseTime + 0.55f;
    w.SendWeaponAnim(5,0,0);
    p.SetAnimation(PLAYER_ATTACK1);
    g_SoundSystem.EmitSoundDyn(p.edict(),CHAN_WEAPON,"squeek/sqk_deploy1.wav",0.8f,ATTN_NORM,0,PITCH_NORM);
}

void ApplyBite(CBasePlayer@ p,CBaseEntity@ e,Pet@ a,float now)
{
    if (!Hostile(p,e) || (!Trait(a,FROST) && !Trait(a,TOXIC))) return;
    BiteEffect@ b = null;
    for (uint i=0;i<bites.length();++i)
        if (bites[i].mob.GetEntity() is e) { @b = bites[i]; break; }
    if (b is null)
    {
        if (bites.length() >= 96) return;
        @b = BiteEffect();
        b.mob = EHandle(e);
        bites.insertLast(b);
    }
    b.owner = EHandle(p);
    if (Trait(a,FROST))
    {
        if (b.thaw == 0)
        {
            b.rate = e.pev.framerate;
            b.applied = b.rate * 0.5f;
            e.pev.framerate = b.applied;
        }
        b.thaw = now+3.0f;
    }
    if (Trait(a,TOXIC))
    {
        if (b.ticks <= 0) b.tick = now+1.0f;
        b.ticks = 5;
    }
}

void PetEffects(float now)
{
    for (int i=int(bites.length())-1;i>=0;--i)
    {
        if (i>=int(bites.length())) continue;
        BiteEffect@ b = bites[i];
        CBaseEntity@ e = b.mob.GetEntity();
        CBasePlayer@ p = cast<CBasePlayer@>(b.owner.GetEntity());
        if (p is null || !p.IsAlive() || !Hostile(p,e))
        { ThawEnemy(b); bites.removeAt(i); continue; }
        if (b.thaw > 0 && now >= b.thaw) ThawEnemy(b);
        if (b.ticks <= 0 && b.thaw == 0) { bites.removeAt(i); continue; }
        if (b.ticks > 0 && now >= b.tick)
        {
            --b.ticks;
            b.tick = now+1.0f;
            Profile@ d = profiles[p.entindex()];
            if (d is null) continue;
            d.petHit = true;
            e.TakeDamage(p.pev,p.pev,5.0f,DMG_GENERIC);
            d.petHit = false;
        }
    }
}

float PetPower(Pet@ a,CBaseEntity@ e)
{
    if(a.beast) return 20;
    float factor = a.rank > 0 ? 4.0f : 1.0f;
    factor *= 1.0f + float(a.fallen)*0.1f;
    if (Trait(a,RAGE) && e.pev.health < 0.3f*e.pev.max_health) factor *= 4.0f;
    if (a.rank == 0)
    {
        for (uint j=0;j<pets.length();++j)
        {
            Pet@ other = pets[j];
            if (other.dead || !Trait(other,LEADER)) continue;
            CBaseEntity@ leader = other.mob.GetEntity();
            if (leader !is null && (leader.pev.origin-e.pev.origin).Length() <= AURA_RADIUS) return factor*2.0f;
        }
    }
    return factor;
}

void FinishPet(Pet@ a,CBasePlayer@ p,CBaseEntity@ e)
{
    a.dead = true;
    e.pev.solid = SOLID_NOT;
    const Vector pos = e.pev.origin;
    if (a.rank == 0)
    {
        for (uint j=0;j<pets.length();++j)
        {
            Pet@ other = pets[j];
            CBaseEntity@ ally = other.mob.GetEntity();
            if (ally !is null && !other.dead && Trait(other,REVENGE)
                && (ally.pev.origin-pos).Length() <= AURA_RADIUS) ++other.fallen;
        }
    }
    Profile@ d = profiles[p.entindex()];
    if (d !is null)
    {
        const bool bomb = Trait(a,BOMB);
        d.petHit = true;
        SmallBlast(p,d,pos,bomb ? BOMB_RADIUS : 88.0f,
            (bomb ? BOMB_CENTER : SkillValue("sk_snark_dmg_pop",5))*PetPower(a,e));
        d.petHit = false;
    }
    if (Trait(a,SPLIT) && p.IsAlive())
    {
        for (int j=-1;j<=1;++j)
            MakePet(p,pos,Vector(float(j*180),float(120-j*j*240),160),false,true);
    }
}

void SeekPet(Pet@ a,CBaseEntity@ e,CBasePlayer@ p,float now)
{
    a.scan = now + 0.40f;
    CBaseEntity@ previous=a.target.GetEntity();
    if(Hostile(p,previous) && (previous.Center()-e.pev.origin).Length()<1024 && !Trait(a,WARP)
        && OpenPath(p,e.Center(),previous.Center())) return;
    a.target=EHandle();
    array<CBaseEntity@> pool(128);
    const Vector range = Vector(1024,1024,1024);
    const Vector pos = e.pev.origin;
    const int n = g_EntityFuncs.EntitiesInBox(pool,pos-range,pos+range,FL_MONSTER);
    float best = 1024;
    CBaseEntity@ found = null;
    for (int j=0;j<n && j<int(pool.length());++j)
    {
        CBaseEntity@ t = pool[j];
        if (!Hostile(p,t) || t.GetClassname() == "wm_snark") continue;
        const float dist = (t.Center()-pos).Length();
        if (dist < best && OpenPath(p,pos,t.Center())) { @found = t; best = dist; }
    }
    if (found is null) return;
    a.target = EHandle(found);
    if (Trait(a,WARP) && now >= a.warp)
    {
        a.warp = now + 5.0f;
        Vector f,r,u;
        g_EngineFuncs.AngleVectors(Vector(0,found.pev.angles.y,0),f,r,u);
        const Vector back = found.Center()-f*54.0f;
        TraceResult tr;
        g_Utility.TraceHull(back,back,dont_ignore_monsters,head_hull,e.edict(),tr);
        if (tr.fStartSolid == 0 && tr.fAllSolid == 0 && tr.flFraction >= 1 && OpenPath(p,found.Center(),back)
            && g_EngineFuncs.PointContents(back) == CONTENTS_EMPTY) g_EntityFuncs.SetOrigin(e,back);
    }
}

void PetTick()
{
    AwTick();
    const float now = g_Engine.time;
    int scans=lagU>=10?4:8;
    if (bites.length() > 0) PetEffects(now);
    for (int i=int(pets.length())-1;i>=0;--i)
    {
        if (i>=int(pets.length())) continue;
        Pet@ a = pets[i];
        CBaseEntity@ e = a.mob.GetEntity();
        CBasePlayer@ p = cast<CBasePlayer@>(a.owner.GetEntity());
        if (p is null || !p.IsConnected() || !p.IsAlive() || e is null)
        {
            pets.removeAt(i);
            if (e !is null) g_EntityFuncs.Remove(e);
            continue;
        }
        if (a.reflect > 0)
        {
            CBaseEntity@ enemy = a.reflected.GetEntity();
            const float amount = a.reflect;
            a.reflect = 0;
            if (Hostile(p,enemy)) enemy.TakeDamage(e.pev,p.pev,amount,DMG_GENERIC);
        }
        if (!p.IsAlive() || !a.mob.IsValid()) continue;
        if (a.dead || now >= a.expires)
        {
            pets.removeAt(i);
            FinishPet(a,p,e);
            g_EntityFuncs.Remove(e);
            continue;
        }
        if (Trait(a,REGEN) && now >= a.regen && now >= a.lockUntil)
        {
            e.pev.health = Low(e.pev.max_health,e.pev.health+0.1f*e.pev.max_health);
            a.regen = now+1.0f;
        }
        if (now >= a.scan && scans>0) {--scans; SeekPet(a,e,p,now);}
        CBaseEntity@ t = a.target.GetEntity();
        if (!Hostile(p,t)) continue;
        const Vector dir = t.Center()-e.pev.origin;
        const bool fast = a.beast || Trait(a,HASTE);
        if (dir.Length() > 1.0f)
        {
            e.pev.angles = Math.VecToAngles(dir);
            e.pev.velocity = dir.Normalize() * Low(fast ? 1000.0f : 250.0f,dir.Length()*10.0f);
        }
        if (now < a.bite || (BoxPoint(t,e.pev.origin)-e.pev.origin).Length() > 26.0f
            || !OpenPath(p,e.pev.origin,t.Center())) continue;
        a.bite = now + (a.beast?0.08f:fast ? 0.1f : 0.4f);
        const float hp = t.pev.health;
        EHandle before=EHandle(t);
        int awake=Rank(profiles[p.entindex()],20);
        t.TakeDamage(e.pev,p.pev,SkillValue("sk_snark_dmg_bite",10)*PetPower(a,e)*(awake>0?2:1),DMG_SLASH);
        if(awake>=3 && a.rank<(awake==5?5:4) && (!before.IsValid() || !before.GetEntity().IsAlive()) && a.mob.IsValid())
        {
            float old=HealthScale(a.rank);
            ++a.rank;
            a.traits=DrawTraits(a.rank==5?6:a.rank);
            e.pev.max_health*=HealthScale(a.rank)/old;
            e.pev.health=e.pev.max_health;
            e.pev.renderfx=19; e.pev.renderamt=6; e.pev.rendercolor=QualityColor(a.rank);
        }
        if (!p.IsAlive() || !a.mob.IsValid()) continue;
        @t = a.target.GetEntity();
        const float lost = hp - (t is null ? 0.0f : High(0,t.pev.health));
        if (lost <= 0) continue;
        if (Trait(a,LEECH) && now >= a.lockUntil) e.pev.health = Low(e.pev.max_health,e.pev.health+lost);
        ApplyBite(p,t,a,now);
    }
}


// Awakening runtime. Every delayed effect carries the original owner, weapon and life token.
const array<string> effects={"闪电重锤","减伤80% 无限弹链","强化宽光束","持续分解","连锁20目标","蜂群追击","吸引吞噬","剧毒孢子","区域轰炸","跨武器标记","旋转激光","团队救援","强化灼烧"};
const array<string> milestones={
"远击|剑气|血甲75|延时|万剑归宗","重锤|冲击|破甲|加速|一锤定音","拔枪|吸血|枪斗术|保留层数|双枪完全体","大口径|高爆|复爆|破片|人间大炮","快枪|宽弹道|弹射|第六弹|死神之眼",
"精准|穿甲|集中|延时|智能杀戮","轻量|跑打|空中|机动|追踪","扩容|双目标|弹幕|扫射|死亡华尔兹","穿甲|榴弹补给|集束|覆盖|战争机器","装药|缩口|穿透|近战|众生平等",
"弹链|稳定|预热|压制|金属风暴","外骨骼|启动|装甲|贫铀|堡垒","快射|猎杀|回弹|反器材|死神","弓弦|爆破|三箭|连锁|七箭","高爆|高速|集束|五发|核弹",
"节能|扩张|引力|坍缩|黑洞","电容|回能|扩散|连锁|电磁炮","节能|扩宽|分裂|分解|湮灭","充能|高压|传导|麻痹|雷霆","繁殖|毒刺|蜂群|寄生|天灾",
"培育|词条|进化|大师球|神话","汲取|强化|吞噬|强韧|深渊","强化|腐蚀|毒雾|传染|生化","装药|高爆|强化|集束|爆破","部署|装药|广域|感应|拆迁","安装|穿透|识别|修复|射线","强化|救援|回甲|群疗|圣光","强化|点燃|叠层|蔓延|炼狱"};
string StageName(int j,int n)
{
    array<string>@ names=milestones[j].Split("|");
    return names[n-1];
}
int FarmRank(CBaseEntity@ m)
{
    if(m is null) return 0;
    CustomKeyvalues@ kv=m.GetCustomKeyvalues();
    if(kv !is null && kv.HasKeyvalue("$i_lf_rank")) return kv.GetKeyvalue("$i_lf_rank").GetInteger();
    if(m.pev.renderfx!=19) return 0;
    Vector c=m.pev.rendercolor;
    if(c.x==255 && ((c.y==45 && c.z==115) || (c.y==0 && c.z==0))) return 5;
    if(c.x==255 && c.y==145 && c.z==20) return 4;
    if(c.x==195 && c.y==65 && c.z==255) return 3;
    if(c.x==45 && c.y==145 && c.z==255) return 2;
    if(c.x==45 && c.y==230 && c.z==125) return 1;
    return 0;
}
float ReachScale(Profile@ d,int j)
{
    if(Rank(d,j)<5) return 1.0f;
    return 1.0f+float((d.ax[j]-10000)/10000)*0.01f;
}
int RankPoints(int n)
{
    return n>=5?100:(n==4?25:(n==3?10:(n==2?5:(n==1?3:1))));
}
float PercentBase(CBaseEntity@ e)
{
    if(e is null || e.pev.max_health<=0 || string(e.pev.targetname)!="") return 0;
    string name=e.GetClassname();
    if(name=="monster_nihilanth" || name=="monster_bigmomma" || name=="monster_geneworm" || name=="monster_tentacle") return 0;
    return e.pev.max_health*High(0.2f,Low(1,1.2f-0.2f*FarmRank(e)));
}
float ArmorCap(CBasePlayer@ p)
{
    CustomKeyvalues@ kv=p.GetCustomKeyvalues();
    return kv !is null && kv.HasKeyvalue("$f_pxp_max_ap")?kv.GetKeyvalue("$f_pxp_max_ap").GetFloat():100.0f;
}
void CutCD(Profile@ d,int power,float amount)
{
    for(int j=0;j<GUNS;++j)
    {
        if(powers[j]!=power) continue;
        int key=ClockU(j);
        float limit=j==d.form?High(g_Engine.time,d.activeUntil):g_Engine.time;
        if(d.readyAt[key]>limit) d.readyAt[key]=High(limit,d.readyAt[key]-amount);
    }
}
void HuntBonus(CBasePlayer@ p,Profile@ d,Strike@ s)
{
    int j=s.uid;
    int rank=Rank(d,j);
    int n=s.rarity;
    if(n>0)
    {
        for(int i=1;i<=23;++i) CutCD(d,i,n>=5?1000:(n==4?10:(n==3?5:n)));
        if(n==1) Heal(p,10,0);
        if(n==2) Heal(p,20,20);
        if(n==3)
        {
            CBasePlayerWeapon@ w=cast<CBasePlayerWeapon@>(p.m_hActiveItem.GetEntity());
            if(w !is null && w.m_iClip>=0 && d.uid>=0 && !w.m_fInReload)
            {
                int size=Capacity(w,groupOf[d.uid],d.lv[groupOf[d.uid]]);
                if(size>0) SetLoaded(w,size);
            }
        }
        if(n==4) for(uint a=0;a<d.ammo.length();++a)
            if(d.ammo[a].present) WriteStock(p,d.ammo[a],d.ammo[a].limit);
        if(n>=5) Heal(p,int(High(0,p.pev.max_health-p.pev.health)+0.99f),
                         int(High(0,ArmorCap(p)-p.pev.armorvalue)+0.99f));
    }
    if(j==0 && rank>=3) Heal(p,25,25);
    if(j==0 && d.tier!=1 && rank>=4 && Running(d,0)==1 && d.extender<15)
    { d.extender+=0.5f; d.activeUntil+=0.5f; d.readyAt[1]+=0.5f; }
    if(j==6 && rank>=4) d.runUntil=g_Engine.time+2;
    if(j==11) Heal(p,Running(d,5)==12?20:0,Running(d,5)==12?20:15);
    if(j==21) Heal(p,0,20);
    if(j==23 && ++d.shots[23]%3==0) Supply(p,s.pool,1);
    if(j==25) Supply(p,s.pool,1);
    if(j==19) Supply(p,s.pool,1);
    if(j==23 && d.tier==0 && d.form==23 && d.marks<40 && g_Engine.time<d.activeUntil)
    { ++d.marks; CutCD(d,19,0.5f); }
    if(s.extra) return;
    CBaseEntity@ e=s.victim.GetEntity();
    if(e is null) return;
    if(j==3 || (j==13 && rank>=4) || (j==17 && rank==5) || (j==22 && rank>=4) || (j==27 && rank>=4))
        Zone(p,d,j,e.Center(),180,64,0.1f,1,0.1f,0);
    if(j==4 && rank==5 && ++d.carry%6==0) Zone(p,d,4,p.GetGunPosition(),1600,50000,0,1,0.1f,2);
    if(j==19 && rank>=4) Zone(p,d,19,e.Center(),480,45,0,rank==5?5:1,1,3);
    if(j==22 && rank>=4) Zone(p,d,22,e.Center(),240,24,0,4,1,5);
    if(j==27 && rank>=4) Zone(p,d,27,e.Center(),210,35,0,5,1,0);
}
int awBeam=0;
void Trail(CBasePlayer@ p,Profile@ d,const Vector& in start,const Vector& in end,int j)
{
    if(d is null || j<0 || j>=GUNS || j==0 || j==1 || j==21 || j==26 || lagU>0) return;
    if(d.visual.mode==0 || fxQuiet || (LiveU(d,j) && !FxOn(d,FX_RUN))) return;
    if((d.modeFX&1)!=0 || !d.fx || awBeam<=0 || g_Engine.time<d.fxAt) return;
    d.fxAt=g_Engine.time+0.09f;
    Vector tint=FxTint(d,j,fxColors[j]);
    if(LiveU(d,j) && FxOn(d,FX_RUN)) tint=fxPalette[fxHues[j*3+d.tier]];
    FxBeam(p,d,start,end,tint,0,4);
}
void Secondary(CBasePlayer@ p,Profile@ d,CBaseEntity@ e,int j,float damage)
{
    if(!p.IsAlive() || d.secondaryHit || !Hostile(p,e) || damage<=0) return;
    int previous=d.sourceId;
    d.secondaryHit=true;
    d.sourceId=j;
    int resolvedIndex=e.entindex();
    e.TakeDamage(p.pev,p.pev,damage,DMG_GENERIC);
    FxAfter(resolvedIndex,p);
    d.sourceId=previous;
    d.secondaryHit=false;
}
void Cleave(CBasePlayer@ p,Profile@ d,int j,const Vector& in src,const Vector& in dir,float length,float width,float amount,int limit)
{
    Vector mid=src+dir*(length*0.5f);
    float edge=length*0.5f+width;
    Vector box(edge,edge,edge);
    array<CBaseEntity@> pool(96);
    int n=g_EntityFuncs.EntitiesInBox(pool,mid-box,mid+box,FL_MONSTER);
    array<EHandle> targets;
    for(int i=0;i<n && i<96 && int(targets.length())<limit;++i)
    {
        CBaseEntity@ e=pool[i];
        if(!Hostile(p,e)) continue;
        float pos=DotProduct(e.Center()-src,dir);
        if(pos<0) continue;
        Vector point=src+dir*Low(length,pos);
        Vector near=BoxPoint(e,point);
        if(DotProduct(near-src,dir)>length+0.1f || (near-point).Length()>width || !OpenPath(p,src,near)) continue;
        targets.insertLast(EHandle(e));
    }
    for(uint i=0;i<targets.length() && p.IsAlive();++i)
    {
        CBaseEntity@ e=targets[i].GetEntity();
        if(j<=1 && length<=128) ExtraHit(p,d,e,amount,DMG_CLUB);
        else Secondary(p,d,e,j,amount);
    }
}
void Pierce(CBasePlayer@ p,Profile@ d,CBaseEntity@ first,int j,const Vector& in start,const Vector& in dir,float damage,int depth)
{
    Vector src=start;
    CBaseEntity@ prev=first;
    array<EHandle> targets;
    for(int a=0;a<depth;++a)
    {
        TraceResult tr;
        g_Utility.TraceLine(src,start+dir*2048,dont_ignore_monsters,prev.edict(),tr);
        if(tr.pHit is null || tr.flFraction>=1) break;
        CBaseEntity@ e=g_EntityFuncs.Instance(tr.pHit);
        if(e is first || e is prev || !Hostile(p,e)) break;
        targets.insertLast(EHandle(e)); @prev=e; src=tr.vecEndPos+dir;
    }
    for(uint a=0;a<targets.length();++a) Secondary(p,d,targets[a].GetEntity(),j,damage);
}
Vector LockPoint(CBasePlayer@ p,CBaseEntity@ e)
{
    Vector src=p.GetGunPosition();
    Vector head=e.Center();
    head.z=e.pev.absmax.z-0.14f*(e.pev.absmax.z-e.pev.absmin.z);
    Vector fallback=g_vecZero;
    for(int a=0;a<3;++a)
    {
        Vector pos=a==0?(e.pev.origin+e.pev.view_ofs):(a==1?head:e.Center());
        TraceResult tr;
        g_Utility.TraceLine(src,pos,dont_ignore_monsters,p.edict(),tr);
        if(tr.pHit is null || g_EntityFuncs.Instance(tr.pHit) !is e) continue;
        if(tr.iHitgroup==1) return pos;
        fallback=pos;
    }
    return fallback;
}
Vector LockAim(CBasePlayer@ p,Profile@ d)
{
    Vector src=p.GetGunPosition();
    Vector f,r,u;
    g_EngineFuncs.AngleVectors(p.pev.v_angle,f,r,u);
    CBaseEntity@ old=d.lock.GetEntity();
    if(Hostile(p,old))
    {
        Vector delta=old.Center()-src;
        if(delta.Length()<LOCK_RANGE && DotProduct(delta.Normalize(),f)>0.55f)
        {
            Vector pos=LockPoint(p,old);
            if(pos.Length()>0) { FxLock(p,d,pos); return (pos-src).Normalize(); }
        }
    }
    if(old is null && g_Engine.time<d.nextTag) return f;
    d.nextTag=g_Engine.time+0.20f;
    d.lock=EHandle();
    Vector ext(LOCK_RANGE,LOCK_RANGE,LOCK_RANGE);
    array<CBaseEntity@> found(128);
    int n=g_EntityFuncs.EntitiesInBox(found,src-ext,src+ext,FL_MONSTER);
    float best=-1;
    Vector aim=f;
    int traces=0;
    for(int i=0;i<n && i<128 && traces<12;++i)
    {
        CBaseEntity@ e=found[i];
        if(!Hostile(p,e)) continue;
        Vector delta=e.Center()-src;
        float dist=delta.Length();
        if(dist<1 || dist>LOCK_RANGE) continue;
        float dot=DotProduct(f,delta.Normalize());
        float score=dot-dist/12288.0f;
        if(dot<0.55f || score<=best) continue;
        ++traces;
        Vector pos=LockPoint(p,e);
        if(pos.Length()<=0) continue;
        best=score; aim=(pos-src).Normalize(); d.lock=EHandle(e); d.visual.lockAt=pos;
    }
    if(d.lock.IsValid()) FxLock(p,d,d.visual.lockAt);
    return aim;
}
void SmartSmg(CBasePlayer@ p,CBasePlayerWeapon@ w,GunState@ st,Profile@ d,float now,float base)
{
    p.pev.punchangle=g_vecZero;
    p.pev.button &= ~IN_ATTACK;
    if(w.m_iClip<=0){p.pev.button|=IN_RELOAD;return;}
    if(now<st.shotAt || p.pev.waterlevel==WATERLEVEL_HEAD) return;
    float gap=d.uid==5?0.1f:(d.uid==6?0.075f:0.055f);
    if(LiveU(d,d.uid) && d.tier>0) gap/=d.tier==2 || d.uid==6?3.0f:2.5f;
    st.shotAt=now+gap;
    w.m_flNextPrimaryAttack=base+gap;
    if(d.uid==5) w.m_flTimeWeaponIdle=base+gap+0.25f;
    --w.m_iClip;
    Vector f,r,u;
    Vector aim=g_vecZero;
    g_EngineFuncs.AngleVectors(p.pev.v_angle,f,r,u);
    aim=f;
    bool smart=Running(d,2)==5 || (d.uid==5 && Rank(d,5)==5);
    if(smart) aim=LockAim(p,d);
    Vector cone=smart || d.uid==6?g_vecZero:VECTOR_CONE_2DEGREES*0.75f;
    Math.MakeVectors(p.pev.v_angle);
    p.FireBullets(1,p.GetGunPosition(),aim,cone,8192,BULLET_PLAYER_MP5,2);
    if(p.IsAlive() && now>=st.soundAt)
    {
        st.soundAt=now+(d.uid==5?0.095f:0.07f);
        // v_9mmar: 3 reload, 6 fire across SC, HL, OpFor and Blue Shift.
        ShotFX(p,w,d.uid==5?6:3,d.uid==5?"weapons/hks1.wav":"weapons/uzi/shoot1.wav");
    }
}

class Field
{
    EHandle owner;
    EHandle anchor;
    EHandle skip;
    int token;
    int j;
    int kind;
    int left;
    float due;
    float step;
    float radius;
    float damage;
    Vector point;
    Vector beamEnd;
}
array<Field@> awZones;
// 0 pulse, 1 fragments, 2 execution, 3 burst, 4 vacuum, 5 poison, 6 attached,
// 7 chain, 8 bombardment, 9 laser, 10 bees, 11 marks, 12 pull, 13 burn.
void Zone(CBasePlayer@ p,Profile@ d,int j,const Vector& in point,float radius,float damage,float delay,int count,float step,int kind,CBaseEntity@ anchor=null)
{
    int owned=0;
    for(uint i=0;i<awZones.length();++i)
    {
        Field@ prev=awZones[i];
        if(prev.owner.GetEntity() !is p || prev.token!=d.token) continue;
        if(prev.kind==kind && prev.j==j)
        {
            ++owned;
            if((kind==6 || kind==11 || kind==13 || kind==15) && prev.anchor.GetEntity() is anchor)
            {
                if(kind==13) prev.damage=Low(prev.damage+damage,damage*(Rank(d,27)>=3?5:1));
                if(kind!=11) prev.left=count;
                return;
            }
            if(kind==5 && (prev.point-point).Length()<radius)
            { prev.left=count;prev.point=point;return; }
        }
    }
    if(owned>=(kind==11?15:(kind==5?6:8)) || awZones.length()>=64) return;
    if(count>1 && kind!=6 && kind!=13)
    {
        int persistent=0;
        for(uint i=0;i<awZones.length();++i)
            if(awZones[i].left>1 && awZones[i].kind!=6 && awZones[i].kind!=13) ++persistent;
        if(persistent>=24) return;
    }
    Field@ a=Field();
    a.owner=EHandle(p); a.token=d.token; a.point=point;
    a.j=j; a.radius=radius*ReachScale(d,j); a.damage=damage; a.kind=kind;
    a.due=g_Engine.time+delay; a.step=step; a.left=count;
    if(anchor !is null)
    {
        if(kind==6 || kind==11 || kind==13 || kind==15) a.anchor=EHandle(anchor);
        else a.skip=EHandle(anchor);
    }
    awZones.insertLast(a);
}
void Pulse(CBasePlayer@ p,Profile@ d,Field@ a)
{
    int j=a.j,kind=a.kind;
    int awake=Rank(d,j);
    Vector center=a.point;
    if(kind==10 || kind==12 || kind==2) center=p.GetGunPosition();
    if(LiveU(d,j) && j!=20 && j!=26 && kind!=15 && kind!=11 && a.radius>0
        && FxOn(d,FX_RUN) && d.visual.nextZone<=g_Engine.time)
    {
        d.visual.nextZone=g_Engine.time+0.45f;
        if((center-p.Center()).Length()<1800 && OpenPath(p,p.GetGunPosition(),center))
            FxRing(p,d,center,fxPalette[fxHues[j*3+d.tier]],a.radius,3);
    }
    if(kind==15)
    {
        CBaseEntity@ victim=a.anchor.GetEntity();
        if(!Hostile(p,victim)) {a.left=0;return;}
        victim.pev.velocity=g_vecZero;
        return;
    }
    if(kind==14)
    {
        Vector ray=a.beamEnd-center;
        float length=ray.Length();
        if(length<=1){a.left=0;return;}
        Vector dir=ray.Normalize();
        Trail(p,d,center,a.beamEnd,25);
        Vector mid=(center+a.beamEnd)*0.5f;
        float b=length*0.5f+40;
        Vector span(b,b,b);
        array<CBaseEntity@> local(48);
        int count=g_EntityFuncs.EntitiesInBox(local,mid-span,mid+span,FL_MONSTER);
        for(int i=0;i<count && i<48;++i)
        {
            CBaseEntity@ target=local[i];
            if(!Hostile(p,target)) continue;
            float proj=DotProduct(target.Center()-center,dir);
            if(proj<0 || proj>length) continue;
            Vector pt=center+dir*proj;
            if((BoxPoint(target,pt)-pt).Length()>8 || !OpenPath(p,center,pt)) continue;
            if(awake==5)
            {
                if(a.left>75) a.left=75;
                Secondary(p,d,target,25,160);
                return;
            }
            Vector targetCenter=target.Center();
            if(awake>=2) Secondary(p,d,target,25,120);
            Zone(p,d,25,targetCenter,220,a.damage,0,1,0.1f,0);
            if(awake<4 || Math.RandomLong(1,2)!=1) a.left=0;
            else a.due=g_Engine.time+2;
            return;
        }
        return;
    }
    if(kind==6 || kind==13)
    {
        CBaseEntity@ victim=a.anchor.GetEntity();
        if(!Hostile(p,victim)){a.left=0;return;}
        Secondary(p,d,victim,j,a.damage+PercentBase(victim)*(kind==13?0.02f:0.01f));
        return;
    }
    Vector ext(a.radius,a.radius,a.radius);
    array<CBaseEntity@> pool(96);
    int total=g_EntityFuncs.EntitiesInBox(pool,center-ext,center+ext,FL_MONSTER);
    array<EHandle> list;
    Vector forward,side,up;
    g_EngineFuncs.AngleVectors(p.pev.v_angle,forward,side,up);
    int limit=kind==2?12:(kind==1?8:(kind==3?3:(kind==10?2:(kind==7?int(a.step):16))));
    if(kind==12) limit=12;
    if(kind>=16) limit=int(Low(25,a.step));
    for(int i=0;i<total && i<96 && int(list.length())<limit;++i)
    {
        CBaseEntity@ e=pool[i];
        if(!Hostile(p,e) || a.skip.GetEntity() is e) continue;
        Vector delta=e.Center()-center;
        if(delta.Length()>a.radius || !OpenPath(p,center,e.Center())) continue;
        if((kind==2 || (kind==7 && j!=7 && j!=18 && j!=19 && j!=17)) && DotProduct(delta.Normalize(),forward)<0.55f) continue;
        list.insertLast(EHandle(e));
    }
    Vector strike=center;
    if(kind==8 && list.length()>0) strike=list[Math.RandomLong(0,int(list.length())-1)].GetEntity().Center();
    if(kind==9)
    {
        for(int n=0;n<6;++n)
        {
            Vector f,r,u;
            g_EngineFuncs.AngleVectors(Vector(0,g_Engine.time*90+60*n,0),f,r,u);
            d.fxAt=0;
            Trail(p,d,center,center+f*a.radius,j);
        }
    }
    if(kind==8 || kind==0 || kind==11) Trail(p,d,strike+Vector(0,0,kind==8?400:64),strike,j);
    for(uint i=0;i<list.length() && p.IsAlive();++i)
    {
        CBaseEntity@ e=list[i].GetEntity();
        if(!Hostile(p,e)) continue;
        Vector dest=e.Center();
        if(kind==8 && (dest-strike).Length()>210) continue;
        float amount=a.damage;
        if(kind==9)
        {
            bool inside=false;
            for(int a1=0;a1<3;++a1)
            {
                Vector f,r,u;
                g_EngineFuncs.AngleVectors(Vector(0,g_Engine.time*90+a1*60,0),f,r,u);
                if(High(DotProduct(dest-center,r),-DotProduct(dest-center,r))<55) inside=true;
            }
            if(!inside) continue;
            e.pev.velocity=e.pev.velocity*0.6f;
        }
        if(kind==4 || kind==12)
        {
            if(FarmRank(e)<4 && PercentBase(e)>0 && (dest-center).Length()>48)
                e.pev.velocity=(center-dest).Normalize()*320;
            if(kind==12) amount+=PercentBase(e)*0.03f;
            if(kind==4 && a.left==1 && awake>=4) amount+=220;
        }
        if(kind==5)
        {
            amount+=PercentBase(e)*(awake==5?0.10f:0.005f+0.00025f*d.lv[12])*(Running(d,12)==18?3:1);
            if(Running(d,12)==18) e.pev.velocity=e.pev.velocity*0.5f;
        }
        if(kind==11 && a.anchor.GetEntity() is e) amount+=PercentBase(e)*0.1f;
        if(kind==7 && j==18 && Running(d,9)!=15) amount*=High(0.1f,1-0.1f*i);
        if(kind>=16)
        {
            if(kind==17) amount+=PercentBase(e)*0.025f;
            if(kind==18) amount+=PercentBase(e)*0.10f;
            if(kind==19) amount+=PercentBase(e)*0.04f;
            if(kind==20 && FarmRank(e)==0 && PercentBase(e)>0) amount=High(amount,e.pev.health+1);
            if(kind==21 && PercentBase(e)>0 && FarmRank(e)<4) e.pev.velocity=e.pev.velocity*0.3f;
            if(j>=2 && j!=21 && j!=26) Trail(p,d,center,dest,j);
        }
        if(kind==7 || kind==10 || kind==2) Trail(p,d,center,dest,j);
        if(j==19 || j==22 || j==27)
        {
            if(d.visual.tag!=j || d.visual.tagUntil<g_Engine.time) d.visual.tagCount=0;
            d.visual.tag=j; ++d.visual.tagCount; d.visual.tagUntil=g_Engine.time+0.75f;
        }
        Secondary(p,d,e,j,amount);
    }
}
void ShieldDamage(DamageInfo@ hit,CBasePlayer@ p)
{
    if(p is null) return;
    CustomKeyvalues@ tkv=p.GetCustomKeyvalues();
    if(tkv !is null && tkv.HasKeyvalue("$i_sfe_true_kill") && tkv.GetKeyvalue("$i_sfe_true_kill").GetInteger()!=0) return;
    Profile@ d=profiles[p.entindex()];
    if(d is null) return;
    if(d.guardU>g_Engine.time) hit.flDamage*=0.2f;
    else if(d.boostU>g_Engine.time) hit.flDamage*=0.4f;
    else if(d.fortU>g_Engine.time) hit.flDamage*=0.5f;
    if(LiveU(d,d.uid))
    {
        int j=d.uid;
        if(j==2 && d.tier==0 || j==6 && d.tier==2) hit.flDamage*=0.25f;
        if(j==0 && d.tier==1 || j==1 && d.tier==2) hit.flDamage*=0.1f;
        if(j==8 && d.tier==2 || j==10 && d.tier==0) hit.flDamage*=0.5f;
        if(hit.pAttacker is p && (j==3 || j==8 || j==14 || j==15 || j==23)) hit.flDamage=0;
    }
    if(d.lastStandU>g_Engine.time && hit.flDamage>=p.pev.health)
    {d.lastStandU=0;hit.flDamage=0;d.protect=g_Engine.time+1;}
    if(d.protect>g_Engine.time){hit.flDamage=0;return;}
    CBaseEntity@ e=hit.pInflictor;
    if(e !is null && hit.pAttacker is p && !e.IsPlayer())
    {
        int j=ShotId(e,null,d,IsRifleGrenade(e,p),false);
        if(j==23 || j==24 || j==27){hit.flDamage=0;return;}
    }
    if(d.uid==11)
    {
        if(Running(d,5)==12) hit.flDamage*=0.2f;
        else if((p.pev.button & IN_ATTACK)!=0) hit.flDamage*=Rank(d,11)==5?0.3f:(Rank(d,11)>=3?0.6f:0.7f);
    }
    if(d.uid==21) hit.flDamage*=Running(d,11)==17?(Rank(d,21)==5?0.25f:0.4f):(Rank(d,21)>=4?0.8f:1.0f);
}
void CustomAwDamage(CBasePlayer@ p, Profile@ d, Strike@ s, DamageInfo@ hit, CBaseEntity@ e, float dist)
{
    if (p is null || d is null || s is null || e is null || s.uid >= 0 || s.skill < 0 || s.extra) return;
    float now = g_Engine.time;
    int rank = GroupAwakenRank(d, s.skill);
    const array<float> resScale = {1.0f, 1.4f, 1.9f, 2.5f, 3.2f, 4.0f};
    float scale = resScale[rank];
    if (d.collection >= 5) scale *= 1.1f;
    if (rank == 5) scale += float(GroupAwakenOverflow(d, s.skill)) * 0.01f;

    string w = s.weapon;
    if (w.IsEmpty() && hit.pInflictor !is null) w = hit.pInflictor.GetClassname();
    CBaseMonster@ mob = cast<CBaseMonster@>(e);
    bool head = mob !is null && mob.m_LastHitGroup == 1;
    bool isElite = s.rarity > 0;

    // Plan C: per-weapon differentiation & tuning (CSO parity vs INS2 tactical precision/anti-armor)
    if (w == "weapon_dualsword" || w == "ef_dualsword" || w == "weapon_buffak" || w == "csoproj_buffak" || w == "weapon_m134hero")
        scale *= 0.85f;
    else if (w == "weapon_augex" || w == "augex_grenade")
        scale *= 0.90f;
    else if (w == "weapon_crow3")
        scale *= 1.25f;
    else if (w == "weapon_aeolis" || w == "csoproj_flame" || w == "cso_dotent" || w == "weapon_ethereal")
        scale *= 1.15f;
    else if (w == "weapon_svdex" || w == "svd_rocket")
    {
        scale *= 1.15f;
        if (head) scale *= 1.25f;
    }
    else if (w == "weapon_ins2mp5sd")
    {
        scale *= 1.15f;
        if (head) scale *= 1.75f;
        if (isElite) scale *= 1.20f;
    }
    else if (w == "weapon_ins2saiga12")
    {
        if (dist <= 192.0f) scale *= 1.20f;
        if (head) scale *= 1.60f;
        if (isElite) scale *= 1.20f;
    }
    else if (w == "weapon_ins2pzschreck" || w == "proj_ins2pzschreck")
    {
        scale *= 1.35f;
        if (isElite) scale *= 1.50f;
    }

    hit.flDamage *= scale;

    // Plan A + C: Elite / Mythic / BOSS %HP floor (never multiplied by scale; uses safe PercentBase)
    if (!isElite) return;
    float base = PercentBase(e);
    if (base <= 0.0f) return;
    if (d.customPctGate > now + 2.0f) d.customPctGate = 0.0f;
    if (now < d.customPctGate) return;

    if (w == "weapon_ins2pzschreck" || w == "proj_ins2pzschreck")
    {
        if (rank >= 2)
        {
            d.customPctGate = now + 0.35f;
            hit.flDamage += base * (rank == 5 ? 0.08f : (rank >= 4 ? 0.055f : 0.03f));
        }
    }
    else if (w == "weapon_svdex" || w == "svd_rocket")
    {
        if (rank >= 4)
        {
            d.customPctGate = now + 0.25f;
            hit.flDamage += base * (head ? (rank == 5 ? 0.06f : 0.04f) : (rank == 5 ? 0.03f : 0.02f));
        }
    }
    else if (rank >= 4)
    {
        d.customPctGate = now + 0.20f;
        hit.flDamage += base * (rank == 5 ? 0.015f : 0.008f);
    }
}
void AwDamage(CBasePlayer@ p,Profile@ d,Strike@ s,DamageInfo@ hit,CBaseEntity@ e,float dist)
{
    int j=s.uid,rank=Rank(d,j);
    if(j<0) return;
    if(s.extra) return;
    float now=g_Engine.time;
    int power=Running(d,s.skill);
    float scale=d.collection>=5?1.1f:1.0f;
    if(rank==5) scale+=float((d.ax[j]-10000)/1000)*0.01f;
    if(j==1) scale*=power==11?6.0f:(rank>=1?2.0f:1.0f);
    if(j==3 && rank>=1) scale*=1.75f;
    if(j==6 && p.pev.velocity.Length()>30) scale*=rank>=2?3.0f:2.0f;
    if(j==6 && rank>=3 && (p.pev.flags & FL_ONGROUND)==0) scale*=2;
    if(j==9 && rank>=4 && dist<=120) scale*=4;
    if(j==11 && rank>=4 && s.rarity>0) scale*=3;
    if(j==12 && rank>=2) scale*=1+Low(3,dist/800);
    if(j==14 && rank>=1) scale*=2;
    if(j==16 && power==13) scale*=5;
    if(j==17 && power==14) scale*=3;
    if(j==18 && rank>=2) scale*=2;
    if(j==25 && rank>=1) scale*=2;
    if(j==22 && rank>=1) scale*=2;
    if(j==1 && rank>=3 && s.rarity>0) scale*=1.5f;
    if(j==22 && rank>=2 && s.rarity>0) scale*=1.5f;
    if(j==27 && rank>=1) scale*=2;
    if(j==24 && s.rarity>0) scale*=2;
    if(j==24 && rank>=2) scale*=3;
    if(j==27 && power==23) scale*=4;
    if(j==23 && rank>=1) scale*=2;
    if(j==5 || j==17 || j==7)
    {
        if((d.focus.GetEntity() !is e && j!=7) || now>d.focusAt+1) d.streakStart=now;
        d.focus=EHandle(e); d.focusAt=now;
        if(j==5) scale*=1+Low(rank>=3?5:3,(now-d.streakStart)*2);
        if(j==17) scale*=1+Low(rank>=4?10:5,now-d.streakStart);
        if(j==7 && rank>=4) scale*=1+Low(3,now-d.streakStart);
    }
    if(j==10 && rank==5 && slots[p.entindex()] !is null && slots[p.entindex()].burst>=80) scale*=3;
    if(j==11 && power==12) scale*=4;
    if(j==17 && (rank==5 || power==14) && now>=d.poisonGate)
    { d.poisonGate=now+0.1f;hit.flDamage+=PercentBase(e)*(rank==5?0.015f:0.005f)/scale; }
    hit.flDamage*=scale;
    float base=PercentBase(e);
    CBaseMonster@ mob=cast<CBaseMonster@>(e);
    bool head=mob !is null && mob.m_LastHitGroup==1;
    if(j==9) hit.flDamage+=base*(rank==5?0.01f:0.005f);
    if(j==12 && head)
    {
        hit.flDamage+=base*(rank==5?0.5f:0.2f);
        CBasePlayerWeapon@ w=cast<CBasePlayerWeapon@>(p.m_hActiveItem.GetEntity());
        if(rank>=3 && w !is null && d.uid==12) SetLoaded(w,int(Low(60,Loaded(w)+30)));
        if(rank==5) Zone(p,d,j,e.Center(),270,250,0,1,0.1f,0);
    }
    if(j==1 && rank==5 && (p.pev.button & IN_ATTACK2)!=0) hit.flDamage+=base*0.5f;
    if(j==21)
    {
        if(rank>=2) hit.flDamage*=2;
        Heal(p,int(Low(e.pev.health,hit.flDamage)*(rank>=1?0.75f:0.5f)),rank>=3?10:0);
        if(d.lv[11]>=100 && s.rarity==0 && base>0) e.pev.velocity=(p.Center()-e.Center()).Normalize()*240;
    }
    if(d.ability==20 && d.tier==0 && now<d.activeUntil && d.marks<15)
    {
        uint beforeMarks=awZones.length();
        Zone(p,d,24,e.Center(),250,1000,3,1,0.1f,11,e);
        if(awZones.length()>beforeMarks) ++d.marks;
    }
    if(d.internalHit && j!=1) return;
    Vector point=e.Center();
    if(j==19 && rank>=2) Zone(p,d,j,point,0,15,1,5,1,6,e);
    if(j==27) Zone(p,d,j,point,0,20,1,5,1,13,e);
    if(j==18 && Math.RandomLong(1,100)<=(rank>=4?30:20) && base>0 && s.rarity<4 && now>=d.slowGate)
    { Zone(p,d,j,point,0,0,0,rank>=4?10:5,0.1f,15,e); d.slowGate=now+0.2f; }
    if(now<d.procAt) return;
    d.procAt=now+0.045f;
    int more=0;
    if(j==2 && rank==5) more=2;
    if(j==4 && rank>=3) more=2;
    if(j==5 && power==5 && rank==5) more=4;
    if(j==6 && rank==5 && p.pev.velocity.Length()>30) more=2;
    if(j==7 && rank>=2) more=rank==5 && power==5?7:(rank>=3?2:1);
    if(j==16 && rank>=4) more=5;
    if(j==17 && (rank>=3 || power==14)) more=power==14?5:3;
    if(j==18) more=power==15?20:1+d.lv[9]/10;
    if(j==19) more=d.lv[9]/20+(rank>=3?2:0);
    if(j==13 && rank>=3) more=rank==5 && power==3?6:2;
    if(j==1 && power==11) more=5;
    if(more>0) Zone(p,d,j,(j==7 || j==2 || j==5 || j==6 || j==4)?p.GetGunPosition():point,
        j==7 || j==2 || j==5 || j==6 || j==4?1600:600,hit.flDamage*(j==17?0.5f:1),0,1,float(more),7,e);
    if(j==1 && rank>=2) Zone(p,d,j,point,150,100,0,1,0.1f,0);
    if(j==1 && power==11 && (p.pev.button & IN_ATTACK2)!=0 && now>=d.lastShotFx)
    { Zone(p,d,j,point,450,450,0,1,0.1f,0);d.lastShotFx=now+2; }
    if(j==4 && rank>=4 && d.shots[4]%6==0) Zone(p,d,j,point,190,320,0,1,0.1f,0);
    if(j==8 && s.rifleMode==2 && (++d.grenadeCount%5==0 || rank>=3)) Zone(p,d,j,point,rank>=4?330:220,110,0,3,0.10f,0);
    if(j==14)
    {
        bool nuclear=rank==5 && ++d.shots[14]%5==0;
        Zone(p,d,j,point,nuclear?630:210,nuclear?1000:70,0,6,0.1f,0);
    }
    if(j==15)
    {
        bool hole=rank==5 && ++d.shots[15]%3==0;
        Zone(p,d,j,point,400,hole?90:20,0,hole?20:6,0.2f,4);
    }
    if(j==22) Zone(p,d,j,point,(100+2*d.lv[12])*(power==18?2:1),35,0,3+d.lv[12]/20,1,5);
    if(j==23) Zone(p,d,j,point,(150.0f+1.5f*d.lv[13])*(rank>=2?2.0f:1.0f),120,0,rank>=4?5:1,0.1f,0);
    if(j==24 && rank>=3) Zone(p,d,24,point,420,200,0,1,0.1f,0);
    if(j==24 && rank==5) Zone(p,d,j,point,380,250,0,10,0.5f,8);
    if(j==25 && rank==5) Zone(p,d,j,point,350,170,0,75,0.2f,9);
    if(j==18 && rank==5 && ++d.shots[18]%10==0) Zone(p,d,j,point,600,200,0,1,15,7);
    if((j==5 && rank>=2) || (j==8 && rank>=1 && s.rifleMode!=2) || (j==10 && rank>=4))
        Zone(p,d,j,point,260,hit.flDamage*0.6f,0,1,j==10?5:3,7,e);
    // Trail emission is gated on confirmed health loss in FxSettle.
}

void AdjustWeapon(CBasePlayer@ p,Profile@ d,CBasePlayerWeapon@ w,GunState@ st,float now)
{
    int j=d.uid;
    if(j<0) return;
    int power=Running(d,st.skill);
    int rank=Rank(d,j);
    if(j==2 && rank>=1) st.rate*=1.5f;
    if(j==4 && rank>=1) st.rate*=2;
    if(j==1 && rank>=4) st.rate*=4;
    if(j==26 && rank>=2) st.rate*=1.5f;
    if(j==22 && rank>=1) st.rate*=1.5f;
    if(power==15 || power==18) st.rate*=4;
    if(power==23) st.rate*=2;
    if(j==24 || j==25) st.rate*=3;
    if((power==12 || power==13 || power==14 || power==15 || power==18 || power==23) && !w.m_fInReload)
    {
        if(w.m_iClip>=0 && st.capacity>0 && w.m_iClip<st.capacity) w.m_iClip=st.capacity;
        if(w.m_iPrimaryAmmoType>0 && Reserve(p,w.m_iPrimaryAmmoType)<20) Supply(p,w.m_iPrimaryAmmoType,20);
    }
    if(power==5 || (j==6 && rank>=3 && (p.pev.flags & FL_ONGROUND)==0)) p.pev.punchangle=g_vecZero;
    if(j==24 && (p.pev.button & IN_ATTACK2)!=0)
        for(uint i=0;i<awZones.length();++i)
            if(awZones[i].kind==11 && awZones[i].owner.GetEntity() is p) awZones[i].due=now;
}
void AidXP(CBasePlayer@ p,Profile@ d,int value)
{
    if(value<=0) return;
    if(d.lv[16]==100){Award(p,d,26,value);return;}
    d.progress[16]+=value;
    while(d.lv[16]<100 && d.progress[16]>=Need(d.lv[16]))
    {
        d.progress[16]-=Need(d.lv[16]);
        ++d.lv[16];
        Tell(p,"医疗专精 Lv."+d.lv[16]);
    }
    if(d.lv[16]>=100)
    {
        d.progress[16]=0;
        GroupMilestone(d,16,MAX_LEVEL);
        Recount(d);
        Publish(p,d);
        Tell(p,"医疗满级，至少一觉。");
    }
    d.dirty=true;
    d.refresh=0;
}
void Aid(CBasePlayer@ p,Profile@ d,bool rescue)
{
    float now=g_Engine.time;
    int rank=Rank(d,26);
    Vector f,r,u;
    g_EngineFuncs.AngleVectors(p.pev.v_angle,f,r,u);
    bool used=false;
    for(int i=1;i<=g_Engine.maxClients;++i)
    {
        CBasePlayer@ q=g_PlayerFuncs.FindPlayerByIndex(i);
        if(q is null || !q.IsConnected()) continue;
        Vector delta=q.Center()-p.GetGunPosition();
        if(delta.Length()>(rescue?1000:80+d.lv[16]*1.2f)) continue;
        if(!rescue && (q is p || (DotProduct(delta.Normalize(),f)<0.7f && rank<4))) continue;
        if(!OpenPath(p,p.GetGunPosition(),q.Center())) continue;
        Profile@ ally=PlayerData(q);
        if(ally is null) continue;
        if(!q.IsAlive())
        {
            if(!rescue || !q.IsRevivable() || q.pev.deadflag==0) continue;
            q.GetObserver().RemoveDeadBody();
            q.Revive();
            if(!q.IsAlive()) continue;
            AidXP(p,d,10);
            ++d.visual.revives;
            CutCD(d,22,5);
        }
        if(rescue && ally.blockUntil<=now)
        {ally.protect=now+5;ally.blockUntil=now+30;}
        float hp=q.pev.health,ap=q.pev.armorvalue;
        int amt=rescue?10000:(10+d.lv[16]*3/10);
        if(!rescue && used) amt/=2;
        Heal(q,amt,rescue || rank>=3?amt:amt*d.lv[16]/100,false);
        float effective=q.pev.health-hp+q.pev.armorvalue-ap;
        if(effective>0)
        {
            d.visual.care+=int(effective);
            if(rescue) FxSkill(p,d,26,q.Center());
            else if(FxOn(d,FX_HIT)) FxShape(p,d,8,q.Center(),fxPalette[5],1,28);
        }
        if(rescue) continue;
        float gain=q.pev.health-hp+q.pev.armorvalue-ap;
        if(gain<=0) continue;
        d.medPoints+=int(gain);
        if(d.medPoints>=100){AidXP(p,d,d.medPoints/100);d.medPoints%=100;}
        if(hp<q.pev.max_health*0.2f && q.pev.health>=q.pev.max_health*0.2f) AidXP(p,d,2);
        used=true;
        if(rank<4) break;
    }
    if(used && !rescue && d.pools[26]>0)
    {
        int ammo=Reserve(p,d.pools[26]);
        if(ammo>0) p.m_rgAmmo(d.pools[26],ammo-1);
    }
}
void BeginPower(CBasePlayer@ p,Profile@ d,int power)
{
    Vector f,r,u;
    g_EngineFuncs.AngleVectors(p.pev.v_angle,f,r,u);
    TraceResult tr;
    Vector src=p.GetGunPosition();
    g_Utility.TraceLine(src,src+f*2048,dont_ignore_monsters,p.edict(),tr);
    Vector point=tr.vecEndPos-f*6;
    if(power==19) Zone(p,d,23,point,600,500,0,40,0.2f,8);
    if(power==21) Zone(p,d,25,p.Center(),450,120,0,100,0.2f,9);
    if(power==17) Zone(p,d,21,p.Center(),500,10,0,60,0.2f,12);
    if(power==16) Zone(p,d,19,src,1200,65,0,90,0.16f,10);
    if(power==22) Aid(p,d,true);
}
void AwTick()
{
    float now=g_Engine.time;
    // Track scheduler lag rather than assume a particular server FPS.
    if(now<lastPulseU) lagU=0;
    else if(lastPulseU>0 && now-lastPulseU>0.18f) lagU=int(Low(20,lagU+4));
    else if(lagU>0) --lagU;
    lastPulseU=now;
    FxClock(now);
    for(int slot=1;slot<=g_Engine.maxClients;++slot)
        if(profiles[slot] !is null)
        {
            FxState@ view=profiles[slot].visual;
            view.fields=0; view.burn=0; view.clouds=0; view.nextMark=0;
        }
    int budget=lagU>=10?8:(lagU>0?16:32);
    for(int i=int(awZones.length())-1;i>=0;--i)
    {
        Field@ a=awZones[i];
        CBasePlayer@ p=cast<CBasePlayer@>(a.owner.GetEntity());
        Profile@ d=p is null?null:profiles[p.entindex()];
        if(d is null || !p.IsConnected() || !p.IsAlive() || d.token!=a.token)
        {awZones.removeAt(i);continue;}
        if(a.j==25 && (a.kind==14 || a.kind==9 || a.kind==21)) ++d.visual.fields;
        if(a.j==22 && a.kind==5) ++d.visual.clouds;
        if(a.kind==13 && a.damage>20*d.visual.burn) d.visual.burn=int(a.damage/20);
        if(a.kind==11 && (d.visual.nextMark==0 || a.due<d.visual.nextMark)) d.visual.nextMark=a.due;
        if(a.kind==11)
        {
            CBaseEntity@ e=a.anchor.GetEntity();
            if(Hostile(p,e)) a.point=e.Center(); else a.due=now;
        }
        if(now+0.001f<a.due || budget<=0) continue;
        --budget;
        a.due=High(now+0.05f,a.due+a.step);
        Pulse(p,d,a);
        if(--a.left<=0)
        {
            if(a.kind==11 && d.marks>0 && d.form==24) --d.marks;
            awZones.removeAt(i);
        }
    }
    for(int id=1;id<=g_Engine.maxClients;++id)
    {
        Profile@ d=profiles[id];
        if(d is null) continue;
        CBasePlayer@ p=g_PlayerFuncs.FindPlayerByIndex(id);
        if(p is null || !p.IsConnected() || !p.IsAlive()) continue;
        if(d.uid==26 && !p.m_hTank.IsValid() && (p.pev.flags & (FL_FROZEN | FL_ONTRAIN))==0 && now>=d.healAt && (p.pev.button & IN_ATTACK)!=0 && Reserve(p,d.pools[26])>0)
        { d.healAt=now+0.35f; Aid(p,d,false); }
        if(d.activeUntil<=now || d.form<0 || LimitU(d,d.form)<d.tier || p.m_hTank.IsValid() || (p.pev.flags & (FL_FROZEN | FL_ONTRAIN))!=0) continue;
        if(now>=d.pulseU) TickU(p,d,now);
        if(d.tier!=0 || d.tickAt>now) continue;
        d.tickAt=now+1;
        if(d.ability==17) Heal(p,30,20,false);
        if(d.ability==15) Zone(p,d,18,p.Center(),700,145,0,1,15,7);
        if(d.ability==22)
        {
            for(int i=1;i<=g_Engine.maxClients;++i)
            {
                CBasePlayer@ ally=g_PlayerFuncs.FindPlayerByIndex(i);
                if(ally !is null && ally.IsConnected() && ally.IsAlive() && (p.Center()-ally.Center()).Length()<1000)
                    Heal(ally,30,30,false);
            }
        }
    }
}

array<CTextMenu@> awMenus(33);
array<int> awSeq(33,0);
void CloseAw(int id)
{
    ++awSeq[id];
    CTextMenu@ m=awMenus[id];
    @awMenus[id]=null;
    if(m !is null && m.IsRegistered()) m.Unregister();
}
void SetAw(CBasePlayer@ p,Profile@ d,int j,int level)
{
    for(int i=0;i<GUNS;++i)
    {
        if(j>=0 && i!=j) continue;
        if(level>0){d.lv[groupOf[i]]=100;d.progress[groupOf[i]]=0;}
        d.ax[i]=gates[level];
    }
    Recount(d);
    RecheckAmmo(p,d);
    d.dirty=true;
    Publish(p,d);
    Tell(p,"觉醒已设置为 "+level+" 觉");
    Save(d);
}
void AwSelect(CTextMenu@ m,CBasePlayer@ p,int pg,const CTextMenuItem@ item)
{
    if(p is null || item is null || m is null || !p.IsConnected() || g_PlayerFuncs.AdminLevel(p)<ADMIN_YES) return;
    int id=p.entindex();
    if(awMenus[id] !is m) return;
    for(uint i=0;i<m.GetItemCount();++i)
        if(m.GetItem(i) is item)
        {
            int seq=++awSeq[id];
            g_Scheduler.SetTimeout("AwMenu",0.05f,EHandle(p),seq,int(i),EquippedId(p));
            return;
        }
}
void AwMenu(EHandle player,int seq,int choice,int j)
{
    CBasePlayer@ p=cast<CBasePlayer@>(player.GetEntity());
    if(p is null || !p.IsConnected() || g_PlayerFuncs.AdminLevel(p)<ADMIN_YES) return;
    int id=p.entindex();
    if(seq!=awSeq[id]) return;
    CloseAw(id);
    Profile@ d=PlayerData(p);
    if(d is null) return;
    if(choice>=0 && choice<=4 && j>=0 && j==EquippedId(p)) SetAw(p,d,j,choice+1);
    if(choice==6){SetAw(p,d,-1,5);return;}
    CTextMenu@ m=CTextMenu(@AwSelect);
    @awMenus[id]=m;
    m.SetTitle("觉醒管理 · 本人（覆盖已有进度）");
    for(int i=1;i<=5;++i) m.AddItem("当前武器设为 "+i+" 觉");
    m.AddItem("全部五觉 >");
    if(choice==5) m.AddItem("确认覆盖本人所有武器");
    if(m.Register()) m.Open(25,0,p);
}
void AwChat(CBasePlayer@ p,const CCommand@ cmd)
{
    if(p is null || !p.IsConnected()) return;
    Profile@ d=PlayerData(p);
    if(d is null) return;
    string key=cmd.ArgC()>1?cmd[1]:"";
    int j=EquippedId(p);
    if(key=="hud" || key=="fx")
    {
        if(key=="hud") d.showAw=!d.showAw; else d.fx=!d.fx;
        d.dirty=true; d.refresh=0;
        Tell(p,"觉醒面板 "+(d.showAw?"开":"关")+" 个人弹道 "+(d.fx?"开":"关"));
        return;
    }
    if(key=="all")
    {
        for(int i=0;i<GUNS;i+=4)
        {
            string line="";
            for(int k=i;k<i+4;++k) line+=tags[k]+" "+Rank(d,k)+"觉 "+d.ax[k]+"  ";
            Tell(p,line);
        }
        return;
    }
    if(key=="fallback" || key=="menu" || key=="classic")
    {
        if(j>=0)
        {
            Tell(p,tags[j]+" "+Rank(d,j)+"觉 "+d.ax[j]+" · "+crowns[j]);
            for(int a=1;a<=5;++a) Tell(p,"["+gates[a]+"] "+StageName(j,a));
        }
        Tell(p,"五觉收藏 "+d.collection+" | !aw info/all/hud/fx | !wm r1/r2/r3/cast");
        return;
    }
    if(key=="" && IsIn4UltActive(p))
    {
        SyncIn4AwSnapshot(p,d);
        CustomKeyvalues@ kv=p.GetCustomKeyvalues();
        if(kv !is null)
        {
            d.in4AwOpenSeq=(d.in4AwOpenSeq>=999999999)?1:(d.in4AwOpenSeq+1);
            kv.SetKeyvalue("$i_wm_aw_open_seq",d.in4AwOpenSeq);
        }
        return;
    }
    if(key=="" || key=="info")
    {
        if(j>=0)
        {
            Tell(p,tags[j]+" "+Rank(d,j)+"觉 "+d.ax[j]+" · "+crowns[j]);
            if(key=="info") for(int a=1;a<=5;++a) Tell(p,"["+gates[a]+"] "+StageName(j,a));
        }
        Tell(p,"五觉收藏 "+d.collection+" | !aw info/all/hud/fx | !wm r1/r2/r3/cast");
        return;
    }
    if(key=="reset")
    {
        if(cmd.ArgC()==3 && cmd[2]=="confirm" && d.resetUntil>g_Engine.time)
        { d.resetUntil=0;SetAw(p,d,-1,0); }
        else {d.resetUntil=g_Engine.time+10;Tell(p,"清空本人所有觉醒进度请在10秒内输入 !aw reset confirm");}
        return;
    }
    if(g_PlayerFuncs.AdminLevel(p)<ADMIN_YES){Tell(p,"仅管理员可用");return;}
    if(key=="menu")
    {
        int seq=++awSeq[p.entindex()];
        g_Scheduler.SetTimeout("AwMenu",0.05f,EHandle(p),seq,-1,j);
        return;
    }
    if(key!="set" && key!="max") return;
    int start=key=="max"?2:3;
    if(cmd.ArgC()<start || cmd.ArgC()>start+2) return;
    int level=key=="max"?5:Number(cmd[2],5);
    if(level<0) return;
    int slot=p.entindex(),which=-1;
    for(int a=start;a<cmd.ArgC();++a)
    {
        string arg=cmd[a];
        if(arg.Length()>1 && arg.SubString(0,1)=="#")
        {slot=Number(arg.SubString(1),g_Engine.maxClients);if(slot<=0) return;}
        else
        {
            which=GunId("weapon_"+arg);
            if(which<0){Tell(p,"武器名无效，请用 !aw all 查看");return;}
        }
    }
    CBasePlayer@ q=g_PlayerFuncs.FindPlayerByIndex(slot);
    if(q is null || !q.IsConnected()) return;
    Profile@ target=PlayerData(q);
    if(target !is null) SetAw(q,target,which,level);
}

void DeploySpecial(CBasePlayer@ p,Profile@ d,CBasePlayerWeapon@ w,GunState@ st,int buttons,float now,float timeBase)
{
    p.pev.button&=~IN_ATTACK;
    if((buttons & IN_ATTACK)==0 || now<st.shotAt || w.m_iPrimaryAmmoType<=0) return;
    int pool=w.m_iPrimaryAmmoType;
    int reserve=Reserve(p,pool);
    if(reserve<=0){Dry(p,st,now);return;}
    int j=d.uid;
    int rank=Rank(d,j);
    Vector f,r,u;
    g_EngineFuncs.AngleVectors(p.pev.v_angle,f,r,u);
    Vector src=p.GetGunPosition();
    TraceResult tr;
    st.shotAt=now+0.15f;
    if(j==23)
    {
        if(p.pev.waterlevel==WATERLEVEL_HEAD || g_EngineFuncs.NumberOfEntities()+6>=g_Engine.maxEntities*0.8f) return;
        g_Utility.TraceLine(src,src+f*26,dont_ignore_monsters,p.edict(),tr);
        if(tr.flFraction<1 || tr.fStartSolid!=0 || tr.fAllSolid!=0) return;
        int made=0;
        int n=rank==5?5:1;
        for(int i=0;i<n;++i)
        {
            Vector dir=(f+r*(float(i-n/2)*0.14f)).Normalize();
            CGrenade@ shot=g_EntityFuncs.ShootContact(p.pev,src+dir*18,dir*(rank>=1?1300:780)+p.pev.velocity);
            if(shot !is null) ++made;
        }
        if(made==0) return;
        st.shotAt=now+0.65f;
        ShotFX(p,w,3,"weapons/glauncher.wav");
    }
    else
    {
        // Script tripmines never use a native touch trigger. Only hostile monsters can set them off.
        g_Utility.TraceLine(src,src+f*128,dont_ignore_monsters,p.edict(),tr);
        if(tr.flFraction>=1 || tr.fStartSolid!=0 || tr.fAllSolid!=0) return;
        Vector normal=tr.vecPlaneNormal;
        Vector start=tr.vecEndPos+normal*4;
        TraceResult wall;
        g_Utility.TraceLine(start,start+normal*700,ignore_monsters,p.edict(),wall);
        if(wall.fStartSolid!=0 || wall.fAllSolid!=0 || wall.flFraction<0.05f) return;
        int old=int(awZones.length());
        Zone(p,d,25,start,0,150*(1+0.05f*d.lv[15]),0.3f,rank==5?75:300,0.2f,14);
        if(int(awZones.length())==old){Tell(p,"部署数量已达上限");st.shotAt=now+1;return;}
        awZones[old].beamEnd=wall.vecEndPos;
        st.shotAt=now+(rank>0?0.3f:0.5f);
        g_SoundSystem.EmitSoundDyn(p.edict(),CHAN_ITEM,"buttons/bell1.wav",0.35f,ATTN_NORM,0,PITCH_NORM);
    }
    w.m_flNextPrimaryAttack=timeBase+(st.shotAt-now);
    p.m_rgAmmo(pool,reserve-1);
}

// Three loadouts per weapon. No changes to WM3 or the PlayerXP bridge.
int ClockU(int j)
{
    if(j<0 || j>=GUNS) return 0;
    if(j==2 || j==3 || j==4 || j==6 || j==7 || j==8 || j==15) return 24+j;
    return powers[j];
}
bool LiveU(Profile@ d,int j)
{
    return d !is null && j>=0 && j==d.form && d.ability>0 && d.activeUntil>g_Engine.time;
}
int LimitU(Profile@ d,int j)
{
    if(j<0 || j>=GUNS || d.lv[groupOf[j]]<100) return -1;
    int n=Rank(d,j);
    return d.freeU || n>=5?2:(n>=3?1:0);
}
int PickU(Profile@ d,int j)
{
    if(j<0 || j>=GUNS) return 0;
    int top=LimitU(d,j);
    if(top<0) return 0;
    return d.autoU || d.picks[j]>top?top:d.picks[j];
}
string UltPath(Profile@ d,int bank)
{
    return "scripts/plugins/store/ult1_"+d.key+(bank==0?"_a.txt":"_b.txt");
}
void ReadUlt(Profile@ d,int bank)
{
    string row=ReadLineFrom(UltPath(d,bank));
    array<string>@ vals=row.Split("|");
    if(vals.length()!=33 || vals[0]!="U1" || vals[32]!="END") return;
    int rev=Number(vals[1],999999999),mode=Number(vals[2],1),fx=Number(vals[3],7);
    if(rev<=d.uRev || mode<0 || fx<0) return;
    array<int> picks(28,0);
    for(int i=0;i<28;++i)
    {
        picks[i]=Number(vals[4+i],2);
        if(picks[i]<0) return;
    }
    d.uRev=rev; d.autoU=mode==1; d.picks=picks; d.modeFX=fx;
}
void WriteUlt(Profile@ d)
{
    if(d.key.IsEmpty()) return;
    string path=UltPath(d,(d.uRev+1)%2);
    string row="U1|"+(d.uRev+1)+"|"+(d.autoU?1:0)+"|"+d.modeFX;
    for(int i=0;i<28;++i) row+="|"+d.picks[i];
    row+="|END";
    File@ f=g_FileSystem.OpenFile(path,OpenFile::WRITE);
    if(f is null || !f.IsOpen()) return;
    f.Write(row+"\n"); f.Close();
    if(ReadLineFrom(path)==row){++d.uRev;d.dirtyU=false;}
}
void ChooseU(CBasePlayer@ p,Profile@ d,int j,int n)
{
    if(j<0 || j>=GUNS || n<0 || n>2 || n>LimitU(d,j)){Tell(p,"需要满级 / 三觉 / 五觉");return;}
    if(d.activeUntil>g_Engine.time){Tell(p,"技能结束后可以换招");return;}
    d.autoU=false;d.picks[j]=n;d.dirtyU=true;d.refresh=0;
    Tell(p,tags[j]+" 已装备 "+uNames[j*3+n]+"，继承原冷却");
}
void UltSelect(CTextMenu@ m,CBasePlayer@ p,int pg,const CTextMenuItem@ item)
{
    if(p is null || m is null || item is null || !p.IsConnected()) return;
    int id=p.entindex();
    Profile@ d=profiles[id];
    if(d is null || awMenus[id] !is m) return;
    for(uint i=0;i<m.GetItemCount();++i)
        if(m.GetItem(i) is item)
        {
            int seq=++awSeq[id];
            g_Scheduler.SetTimeout("UltMenu",0.06f,EHandle(p),seq,int(i),d.menuGun);
            return;
        }
}
void UltMenu(EHandle owner,int seq,int choice,int j)
{
    CBasePlayer@ p=cast<CBasePlayer@>(owner.GetEntity());
    if(p is null || !p.IsConnected()) return;
    int id=p.entindex();
    if(seq!=awSeq[id]) return;
    CloseAw(id);
    Profile@ d=profiles[id];
    if(d is null) return;
    if(j>-2)
    {
        if(j<0 || j>=GUNS || j!=EquippedId(p)){Tell(p,"请持有目标武器重新输入 !ult");return;}
        if(choice>=0 && choice<=2) ChooseU(p,d,j,choice);
        if(choice==3 && d.activeUntil<=g_Engine.time){d.autoU=!d.autoU;d.dirtyU=true;}
    }
    d.menuGun=j;
    CTextMenu@ m=CTextMenu(@UltSelect);
    @awMenus[id]=m;
    if(j<=-2) FxMenu(p,d,m,-2-j,choice);
    else
    {
        m.SetTitle(tags[j]+" · 大招选择 · 持续/冷却");
        for(int i=0;i<3;++i)
        {
            int k=j*3+i;
            string mark=i>LimitU(d,j)?(i==0?"[满级]":i==1?"[三觉]":"[五觉]"):(PickU(d,j)==i?"[已装备]":"[可用]");
            m.AddItem(mark+uNames[k]+" "+uTime[k]+"/"+uWait[k]+"s | "+uBrief[k]);
        }
        m.AddItem((d.autoU?"[开] ":"[关] ")+"全武器自动装备已解锁最高档");
    }
    if(m.Register()) m.Open(25,0,p);
}
// ==================== In4Bridge v1 !ult 纯整型 IPC（无 $s_*，保留 CTextMenu 回退） ====================

bool IsIn4UltActive(CBasePlayer@ p)
{
    if (p is null || !p.IsConnected() || (p.pev.flags & FL_FAKECLIENT) != 0)
        return false;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null || !kv.HasKeyvalue("$i_in4_active"))
        return false;
    return kv.GetKeyvalue("$i_in4_active").GetInteger() != 0;
}

void SyncIn4UltSnapshot(CBasePlayer@ p, Profile@ d)
{
    if (p is null || d is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int limLo = 0, limHi = 0, pikLo = 0, pikHi = 0;
    for (int j = 0; j < 14; ++j)
    {
        int lim = LimitU(d, j) + 1;
        if (lim < 0) lim = 0; if (lim > 3) lim = 3;
        int pik = PickU(d, j);
        if (pik < 0) pik = 0; if (pik > 2) pik = 2;
        limLo |= (lim << (j * 2));
        pikLo |= (pik << (j * 2));
    }
    for (int j = 14; j < GUNS; ++j)
    {
        int lim = LimitU(d, j) + 1;
        if (lim < 0) lim = 0; if (lim > 3) lim = 3;
        int pik = PickU(d, j);
        if (pik < 0) pik = 0; if (pik > 2) pik = 2;
        limHi |= (lim << ((j - 14) * 2));
        pikHi |= (pik << ((j - 14) * 2));
    }
    int cur = EquippedId(p);
    if (cur < -1 || cur >= GUNS) cur = -1;
    int meta = (cur + 1) | (d.autoU ? 64 : 0) | (d.activeUntil > g_Engine.time ? 128 : 0) | (d.freeU ? 256 : 0);
    kv.SetKeyvalue("$i_wm_lim_lo",   limLo);
    kv.SetKeyvalue("$i_wm_lim_hi",   limHi);
    kv.SetKeyvalue("$i_wm_pik_lo",   pikLo);
    kv.SetKeyvalue("$i_wm_pik_hi",   pikHi);
    kv.SetKeyvalue("$i_wm_ult_meta", meta);
}

void PushIn4UltAck(CBasePlayer@ p, Profile@ d, int code, int gunIdx, int slot)
{
    if (p is null || d is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    d.in4UltAckSeq = (d.in4UltAckSeq % 255) + 1;
    int g = (gunIdx < 0) ? 0 : ((gunIdx > 63) ? 63 : gunIdx);
    int s = (slot < 0) ? 0 : ((slot > 3) ? 3 : slot);
    int c = (code < 0) ? 0 : ((code > 255) ? 255 : code);
    int packed = (d.in4UltAckSeq & 0xFF) | (c << 8) | (g << 16) | (s << 22);
    kv.SetKeyvalue("$i_wm_ult_ack", packed);
}

void SyncIn4AwSnapshot(CBasePlayer@ p, Profile@ d)
{
    if (p is null || d is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int rkLo = 0, rkMid = 0, rkHi = 0;
    for (int j = 0; j < GUNS; ++j)
    {
        int r = Rank(d, j);
        if (r < 0) r = 0;
        if (r > 5) r = 5;
        if (j < 10) rkLo |= (r << (j * 3));
        else if (j < 20) rkMid |= (r << ((j - 10) * 3));
        else rkHi |= (r << ((j - 20) * 3));

        int ax = d.ax[j];
        if (ax < 0) ax = 0;
        if (ax > 9999999) ax = 9999999;
        kv.SetKeyvalue("$i_wm_ax_" + j, ax);
    }
    int cur = EquippedId(p);
    if (cur < -1 || cur >= GUNS) cur = -1;
    int coll = d.collection;
    if (coll < 0) coll = 0;
    if (coll > GUNS) coll = GUNS;
    int modeR = d.modeR;
    if (modeR < 1 || modeR > 3) modeR = 2;
    int meta = (cur + 1) | (d.showAw ? 64 : 0) | (d.fx ? 128 : 0) | (modeR << 8) | (coll << 10);
    kv.SetKeyvalue("$i_wm_aw_rk_lo",  rkLo);
    kv.SetKeyvalue("$i_wm_aw_rk_mid", rkMid);
    kv.SetKeyvalue("$i_wm_aw_rk_hi",  rkHi);
    kv.SetKeyvalue("$i_wm_aw_meta",   meta);
}

void PushIn4AwAck(CBasePlayer@ p, Profile@ d, int code, int val)
{
    if (p is null || d is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    d.in4AwAckSeq = (d.in4AwAckSeq % 255) + 1;
    int c = (code < 0) ? 0 : ((code > 255) ? 255 : code);
    int v = (val < 0) ? 0 : ((val > 255) ? 255 : val);
    int packed = (d.in4AwAckSeq & 0xFF) | (c << 8) | (v << 16);
    kv.SetKeyvalue("$i_wm_aw_ack", packed);
}

void SyncIn4WmSnapshot(CBasePlayer@ p, Profile@ d)
{
    if (p is null || d is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int curGun = EquippedId(p);
    int curGrp = (curGun >= 0 && curGun < GUNS) ? groupOf[curGun] : -1;
    FxState@ x = d.visual;
    int mode = x.mode; if (mode < 0) mode = 0; if (mode > 3) mode = 3;
    int col  = x.color; if (col < 0) col = 0; if (col > 5) col = 5;
    int mfx  = d.modeFX & 7;
    int meta = (curGrp + 1) | (d.panel ? 32 : 0) | (d.feed ? 64 : 0) | (d.fx ? 128 : 0)
             | (mode << 8) | (col << 10) | (mfx << 13);
    kv.SetKeyvalue("$i_wm_meta", meta);
    kv.SetKeyvalue("$i_wm_fx_mask", x.mask & 524287);

    for (int i = 0; i < SKILLS; ++i)
    {
        int lv = d.lv[i]; if (lv < 0) lv = 0; if (lv > 100) lv = 100;
        int pr = d.progress[i]; if (pr < 0) pr = 0; if (pr > 99) pr = 99;
        kv.SetKeyvalue("$i_wm_sk_" + i, lv | (pr << 8));
    }

    kv.SetKeyvalue("$i_wm_st_total",  d.total);
    kv.SetKeyvalue("$i_wm_st_cred",   d.credited);
    kv.SetKeyvalue("$i_wm_st_chain",  LiveChain(d));
    kv.SetKeyvalue("$i_wm_st_best",   x.best);
    kv.SetKeyvalue("$i_wm_st_multi",  x.topMulti);
    kv.SetKeyvalue("$i_wm_st_single", x.single);
    kv.SetKeyvalue("$i_wm_st_dps",    x.dps);
    kv.SetKeyvalue("$i_wm_st_fast",   x.fastest);

    for (int j = 0; j < GUNS; ++j)
    {
        int kl = x.kills[j]; if (kl < 0) kl = 0; if (kl > 9999999) kl = 9999999;
        kv.SetKeyvalue("$i_wm_kl_" + j, kl);
    }
}

void PushIn4WmAck(CBasePlayer@ p, Profile@ d, int code, int val)
{
    if (p is null || d is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    d.in4WmAckSeq = (d.in4WmAckSeq % 255) + 1;
    int c = (code < 0) ? 0 : ((code > 255) ? 255 : code);
    int v = (val < 0) ? 0 : ((val > 255) ? 255 : val);
    kv.SetKeyvalue("$i_wm_ack", (d.in4WmAckSeq & 0xFF) | (c << 8) | (v << 16));
}

bool IsIn4Inspect(CBasePlayer@ p)
{
    if (p is null || !p.IsConnected() || (p.pev.flags & FL_FAKECLIENT) != 0)
        return false;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null || !kv.HasKeyvalue("$i_in4_inspect"))
        return false;
    return kv.GetKeyvalue("$i_in4_inspect").GetInteger() > 0;
}

void In4UltPollAll()
{
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        bool active = IsIn4UltActive(p);
        bool inspect = IsIn4Inspect(p);
        if (!active && !inspect) continue;
        Profile@ d = PlayerData(p);
        if (d is null) continue;

        if (d.in4UltNextSync > g_Engine.time + 2.0f) d.in4UltNextSync = 0.0f;
        if (g_Engine.time >= d.in4UltNextSync)
        {
            d.in4UltNextSync = g_Engine.time + 0.35f;
            if (active) SyncIn4UltSnapshot(p, d);
            SyncIn4AwSnapshot(p, d);
            SyncIn4WmSnapshot(p, d);
        }

        if (!active) continue;

        CustomKeyvalues@ kv = p.GetCustomKeyvalues();
        if (kv is null) continue;

        if (kv.HasKeyvalue("$i_in4_ult_seq") && kv.HasKeyvalue("$i_in4_ult_req"))
        {
            int seq = kv.GetKeyvalue("$i_in4_ult_seq").GetInteger();
            if (seq > 0 && seq != d.in4UltReqSeq)
            {
                d.in4UltReqSeq = seq;
                int req = kv.GetKeyvalue("$i_in4_ult_req").GetInteger();
                kv.SetKeyvalue("$i_in4_ult_req", 0);
                int gunIdx = req & 0x3F;
                int slot   = (req >> 8) & 0xF;

                if (slot == 9)
                {
                    if (d.activeUntil > g_Engine.time)
                    {
                        Tell(p, "技能结束后可以切换自动装备");
                        PushIn4UltAck(p, d, 2, 0, 0);
                    }
                    else
                    {
                        d.autoU = !d.autoU;
                        d.dirtyU = true;
                        d.refresh = 0;
                        Tell(p, d.autoU ? "自动装备开启" : "自动装备关闭");
                        SyncIn4UltSnapshot(p, d);
                        PushIn4UltAck(p, d, d.autoU ? 4 : 5, 0, 0);
                    }
                }
                else if (gunIdx >= 0 && gunIdx < GUNS && slot >= 0 && slot <= 2)
                {
                    if (slot > LimitU(d, gunIdx))
                    {
                        Tell(p, "需要满级 / 三觉 / 五觉");
                        PushIn4UltAck(p, d, 1, gunIdx, slot);
                    }
                    else if (d.activeUntil > g_Engine.time)
                    {
                        Tell(p, "技能结束后可以换招");
                        PushIn4UltAck(p, d, 2, gunIdx, slot);
                    }
                    else
                    {
                        ChooseU(p, d, gunIdx, slot);
                        SyncIn4UltSnapshot(p, d);
                        PushIn4UltAck(p, d, 0, gunIdx, slot);
                    }
                }
                else
                {
                    PushIn4UltAck(p, d, 3, 0, 0);
                }
            }
        }

        if (kv.HasKeyvalue("$i_in4_aw_seq") && kv.HasKeyvalue("$i_in4_aw_req"))
        {
            int awSeqIn = kv.GetKeyvalue("$i_in4_aw_seq").GetInteger();
            if (awSeqIn > 0 && awSeqIn != d.in4AwReqSeq)
            {
                d.in4AwReqSeq = awSeqIn;
                int awReq = kv.GetKeyvalue("$i_in4_aw_req").GetInteger();
                kv.SetKeyvalue("$i_in4_aw_req", 0);
                int action = awReq & 0xF;
                int argVal = (awReq >> 8) & 0xF;

                if (action == 1)
                {
                    d.showAw = !d.showAw;
                    d.dirty = true;
                    d.refresh = 0;
                    Tell(p, "觉醒面板 " + (d.showAw ? "开" : "关"));
                    SyncIn4AwSnapshot(p, d);
                    PushIn4AwAck(p, d, d.showAw ? 0 : 1, d.showAw ? 1 : 0);
                }
                else if (action == 2)
                {
                    d.fx = !d.fx;
                    d.dirty = true;
                    d.refresh = 0;
                    Tell(p, "个人弹道 " + (d.fx ? "开" : "关"));
                    SyncIn4AwSnapshot(p, d);
                    PushIn4AwAck(p, d, d.fx ? 2 : 3, d.fx ? 1 : 0);
                }
                else if (action == 3 && argVal >= 1 && argVal <= 3)
                {
                    d.modeR = argVal;
                    d.dirty = true;
                    Tell(p, "大招触发模式: " + (d.modeR == 1 ? "单击R" : (d.modeR == 2 ? "双击R(默认)" : "长按R")));
                    SyncIn4AwSnapshot(p, d);
                    PushIn4AwAck(p, d, 3 + d.modeR, d.modeR);
                }
                else
                {
                    PushIn4AwAck(p, d, 7, 0);
                }
            }
        }

        if (kv.HasKeyvalue("$i_in4_wm_seq") && kv.HasKeyvalue("$i_in4_wm_req"))
        {
            int wmSeqIn = kv.GetKeyvalue("$i_in4_wm_seq").GetInteger();
            if (wmSeqIn > 0 && wmSeqIn != d.in4WmReqSeq)
            {
                d.in4WmReqSeq = wmSeqIn;
                int wmReq = kv.GetKeyvalue("$i_in4_wm_req").GetInteger();
                kv.SetKeyvalue("$i_in4_wm_req", 0);
                int act = wmReq & 0xF;
                int arg = (wmReq >> 8) & 0xFF;
                FxState@ x = d.visual;

                if (act == 1)
                {
                    d.panel = !d.panel; d.shown = -2;
                    SyncIn4WmSnapshot(p, d);
                    PushIn4WmAck(p, d, d.panel ? 0 : 1, d.panel ? 1 : 0);
                }
                else if (act == 2)
                {
                    d.feed = !d.feed; ClearBatch(d); d.feedUntil = 0; d.nextFeed = 0;
                    SyncIn4WmSnapshot(p, d);
                    PushIn4WmAck(p, d, d.feed ? 2 : 3, d.feed ? 1 : 0);
                }
                else if (act == 3)
                {
                    d.fx = !d.fx; d.dirty = true; x.dirty = true; d.refresh = 0;
                    SyncIn4WmSnapshot(p, d); SyncIn4AwSnapshot(p, d);
                    PushIn4WmAck(p, d, d.fx ? 4 : 5, d.fx ? 1 : 0);
                }
                else if (act == 4 && arg >= 0 && arg <= 3)
                {
                    x.mode = arg; d.fx = true; d.dirty = true; x.dirty = true; d.refresh = 0;
                    SyncIn4WmSnapshot(p, d); SyncIn4AwSnapshot(p, d);
                    PushIn4WmAck(p, d, 6, arg);
                }
                else if (act == 5 && arg >= 0 && arg <= 5)
                {
                    x.color = arg; x.dirty = true; d.refresh = 0;
                    if (arg > 0) Tell(p, fxSkinNames[arg] + " 需要五觉后 +" + fxUnlock[arg] + " 点，未达标武器自动回退。");
                    SyncIn4WmSnapshot(p, d);
                    PushIn4WmAck(p, d, 7, arg);
                }
                else if (act == 6 && arg >= 0 && arg <= 18)
                {
                    x.mask ^= (1 << arg); x.dirty = true; d.refresh = 0;
                    SyncIn4WmSnapshot(p, d);
                    PushIn4WmAck(p, d, 8, arg);
                }
                else if (act == 7 && arg >= 0 && arg <= 2)
                {
                    d.modeFX ^= (1 << arg); d.dirtyU = true; x.dirty = true; d.refresh = 0;
                    SyncIn4WmSnapshot(p, d);
                    PushIn4WmAck(p, d, 8, 19 + arg);
                }
                else if (act == 8)
                {
                    x.mask = FX_BASE; x.mode = 1; x.color = 0; d.modeFX = 0; d.fx = true;
                    d.dirty = true; d.dirtyU = true; x.dirty = true; d.refresh = 0;
                    SyncIn4WmSnapshot(p, d); SyncIn4AwSnapshot(p, d);
                    PushIn4WmAck(p, d, 9, 0);
                }
                else
                {
                    PushIn4WmAck(p, d, 10, 0);
                }
            }
        }
    }
}

void UltChat(CBasePlayer@ p,const CCommand@ cmd)
{
    if(p is null || !p.IsConnected()) return;
    Profile@ d=PlayerData(p);
    if(d is null) return;
    int j=EquippedId(p),id=p.entindex();
    string key=cmd[0]=="!fx"?"fx":(cmd.ArgC()>1?cmd[1]:"");
    if(cmd[0]=="!ult" && (key=="fallback" || key=="menu" || key=="classic"))
    {
        int seq=++awSeq[id];
        g_Scheduler.SetTimeout("UltMenu",0.06f,EHandle(p),seq,-1,j);
        return;
    }
    if(cmd[0]=="!ult" && key=="" && IsIn4UltActive(p))
    {
        SyncIn4UltSnapshot(p,d);
        CustomKeyvalues@ kv=p.GetCustomKeyvalues();
        if(kv !is null)
        {
            d.in4UltOpenSeq=(d.in4UltOpenSeq>=999999999)?1:(d.in4UltOpenSeq+1);
            kv.SetKeyvalue("$i_wm_open_seq",d.in4UltOpenSeq);
        }
        return;
    }
    if(key=="" || key=="fx" || key=="info")
    {
        int seq=++awSeq[id];
        g_Scheduler.SetTimeout("UltMenu",0.06f,EHandle(p),seq,-1,key=="fx"?-2:j);
        return;
    }
    if(key=="auto" && d.activeUntil<=g_Engine.time)
    {d.autoU=!d.autoU;d.dirtyU=true;Tell(p,d.autoU?"自动装备开启":"自动装备关闭");return;}
    if(key=="all")
    {
        for(int i=0;i<GUNS;i+=4)
        {
            string line="";
            for(int n=i;n<i+4;++n) line+=tags[n]+" "+(LimitU(d,n)<0?"锁定":uNames[n*3+PickU(d,n)])+" ";
            Tell(p,line);
        }
        return;
    }
    if(key=="1" || key=="2" || key=="3")
    {
        if(cmd.ArgC()>2) j=GunId("weapon_"+cmd[2]);
        ChooseU(p,d,j,Number(key,3)-1);return;
    }
    if(g_PlayerFuncs.AdminLevel(p)<ADMIN_YES) return;
    if(key=="admin")
    {
        Tell(p,"召唤 "+pets.length()+"/30 区域 "+awZones.length()+"/64 调度压力 "+lagU+"/20");
        Tell(p,"!ult unlock [#编号] / resetcd [all] / test / stop 全服清场");return;
    }
    if(key=="test"){d.testU=!d.testU;Tell(p,d.testU?"本人免冷却开启":"本人免冷却关闭");return;}
    if(key=="stop" || key=="resetcd" || key=="unlock")
    {
        if(key=="stop" && cmd.ArgC()!=2){Tell(p,"!ult stop 会停止全服大招，不接受玩家参数");return;}
        int target=id;
        if(cmd.ArgC()>2)
        {
            string arg=cmd[2];
            if(arg=="all" && key=="resetcd") target=0;
            else if(arg.Length()>1 && arg.SubString(0,1)=="#")
            {target=Number(arg.SubString(1),g_Engine.maxClients);if(target<=0) return;}
            else return;
        }
        for(int i=1;i<=g_Engine.maxClients;++i)
        {
            if(key!="stop" && target!=0 && target!=i) continue;
            CBasePlayer@ q=g_PlayerFuncs.FindPlayerByIndex(i);
            Profile@ a=profiles[i];
            if(q is null || a is null || !q.IsConnected()) continue;
            if(key=="stop"){a.visual.action="";a.visual.bannerEnd=0;for(int k=0;k<28;++k) a.visual.armed[k]=false;a.visual.queued=-1; a.visual.mythStep=0; a.visual.rank=0; a.castNow=false;CancelAbility(q,a);a.fortU=0;a.boostU=0;a.guardU=0;a.lastStandU=0;a.testU=false;a.freeU=false;}
            if(key=="unlock"){a.freeU=!a.freeU;Tell(q,a.freeU?"本图满级武器临时解锁":"临时解锁关闭");}
            if(key=="resetcd") for(int n=0;n<52;++n) a.readyAt[n]=ClockU(a.form)==n?a.activeUntil:0;
        }
        if(key=="stop"){awZones.resize(0);DropPets(0);}
        Tell(p,"已执行 "+key);return;
    }
    Tell(p,"!ult unlock [#编号] / resetcd [all] / test / stop 全服清场");
}

void StartU(CBasePlayer@ p,Profile@ d,int power)
{
    int j=d.form,t=d.tier;
    d.fragU=0;d.roundsU=0;d.startU=g_Engine.time;d.procU=0;d.pulseU=0;
    d.originU=p.Center();
    if(t==0){ BeginPower(p,d,power);return; }
    if(j==26 && t==2) Aid(p,d,true);
    if(j==20)
    {
        Vector f,r,u;
        g_EngineFuncs.AngleVectors(p.pev.v_angle,f,r,u);
        int count=t==1?5:1;
        d.roundsU=count;
        int spawned=0;
        for(int i=0;i<count;++i)
        {
            Vector pos=p.GetGunPosition()+f*32+r*(t==1?float(i-2)*16:0);
            TraceResult tr;
            g_Utility.TraceLine(p.GetGunPosition(),pos,dont_ignore_monsters,p.edict(),tr);
            if(tr.flFraction>=1 && MakePet(p,pos,f*380,true,false)) ++spawned;
        }
        d.roundsU=0;
        if(spawned==0)
        {
            CancelAbility(p,d);d.readyAt[ClockU(j)]=0;
            Tell(p,"召唤失败，检查空间或数量上限。未消耗冷却。");
        }
    }
}
void KillU(CBasePlayer@ p,Profile@ d,Strike@ s)
{
    int j=d.form,t=d.tier;
    ++d.fragU;
    if(j==2 && t>0)
    {
        float extra=t==1?Low(0.3f,15-d.extender):Low(d.startU+60,g_Engine.time+10)-d.activeUntil;
        extra=High(0,extra);
        d.extender+=extra;d.activeUntil+=extra;d.readyAt[ClockU(j)]+=extra;
        if(t==2) Heal(p,20,20);
    }
    if(j==0 && t==2) Heal(p,100,100);
    if(j==0 && t==1 && d.roundsU>0) --d.roundsU;
    if(j==21 && t==1) Heal(p,50,0);
    if(j==20 && t==1) Heal(p,25,25);
    if(j==9 && t==2) Heal(p,20,10);
    if(j==5 && t==2) d.readyAt[ClockU(5)]=High(d.activeUntil,d.readyAt[ClockU(5)]-0.5f);
    CBaseEntity@ e=s.victim.GetEntity();
    if(e is null || s.extra || t==0) return;
    if((j==5 || j==8 || j==14) && t==2 && d.fragU%10==0)
        Zone(p,d,j,e.Center(),550,1800,0.2f,1,0.2f,0);
    if(j==9 || j==13 || j==17 || j==18 || j==19 || j==22 || j==24 || j==27)
        Zone(p,d,j,e.Center(),300,250,0.1f,1,0.1f,j==22?5:0);
}
void ImpactU(CBasePlayer@ p,Profile@ d,DamageInfo@ hit,CBaseEntity@ e)
{
    int j=d.form,t=d.tier;
    float now=g_Engine.time;
    if(j==2 && t==1) hit.flDamage*=3;
    if(j==2 && t==2) hit.flDamage*=1+0.2f*d.fragU;
    if(j==3) hit.flDamage*=t==2?6:5;
    if(j==1 && t==2) hit.flDamage=hit.flDamage*30+PercentBase(e)*0.30f;
    if(j==6 && t==1 && p.pev.velocity.Length()>40) hit.flDamage*=5;
    if(j==8 && t==2) hit.flDamage*=2.5f;
    if(j==14 && t==2 || j==16 && t==2) hit.flDamage*=11;
    if(j==12 && t==2) hit.flDamage*=5;
    if(j==11 && t==2) hit.flDamage*=6;
    if(j==21 && t==1) hit.flDamage*=1+Low(4,d.fragU*0.2f);
    if(j==24 && t==2) hit.flDamage*=1+Low(10,d.fragU*0.5f);
    if(j==9 && t==2) hit.flDamage+=PercentBase(e)*0.02f;
    if(j==5 && t>0) hit.flDamage*=t==2?2:1.5f;
    if(now<d.procU) return;
    d.procU=now+0.14f;
    Vector pt=e.Center();
    if(j==4 && t==0)
    {
        int a=d.roundsU;
        if(a==2 || a==4 || a==6) Zone(p,d,j,pt,600,400,0,1,a==6?12:4,a==6?20:16,e);
        if(a==3 || a==5) Zone(p,d,j,pt,380,500,0,a==5?5:1,0.2f,a==5?4:0);
    }
    if(t==0) return;
    if(j==1 && t==1) Zone(p,d,j,pt,500,hit.flDamage*8,0,1,0.1f,0);
    if(j==0 && t==1 && d.roundsU<5)
    {
        ++d.roundsU;hit.flDamage*=8;
        Vector f,r,u;
        g_EngineFuncs.AngleVectors(p.pev.v_angle,f,r,u);
        p.pev.velocity=p.pev.velocity+f*320;
    }
    if(j==4 && t==1) Zone(p,d,j,pt,850,900,0,1,20,20,e);
    if(j==7 && t==1) Zone(p,d,j,pt,350,hit.flDamage,0,1,3,16);
    if(j==8 && ++d.roundsU%5==0) Zone(p,d,j,pt,420,420,0.15f,1,0.1f,0);
    if(j==9 && t==1) Zone(p,d,j,pt,250,90,0,5,0.3f,0);
    if((j==9 && t==2) || j==10 || j==11 || j==12 || j==16)
    {
        Vector f,r,u;
        g_EngineFuncs.AngleVectors(p.pev.v_angle,f,r,u);
        Zone(p,d,j,pt,170,180,0.1f,1,0.1f,0);
        d.originU=pt;
    }
    if(j==13 || j==14 || j==23) Zone(p,d,j,pt,t==1?400:630,j==14?550:300,0,j==14 && t==2?10:3,0.5f,1);
    if(j==15) Zone(p,d,j,pt,t==1?600:1000,150,0,10,0.5f,4);
    if(j==22) Zone(p,d,j,pt,400,50,0,5,1,5);
    if(j==24) Zone(p,d,j,pt,400,450,1,1,0.1f,0);
    if(j==27) Zone(p,d,j,pt,320,120,0,6,0.4f,0);
}
void TickU(CBasePlayer@ p,Profile@ d,float now)
{
    int j=d.form,t=d.tier;
    const float step=lagU>=10?1.0f:0.5f;
    d.pulseU=now+step;
    const float buffEnd=now+step+0.15f;
    const int healScale=lagU>=10?2:1;
    if(j!=d.uid && j!=26 && j!=23 && j!=25 && j!=18) return;
    if(j==26 && t>0 || j==11 && t==1)
    {
        if(FxOn(d,FX_RUN) && now>=d.visual.nextZone)
        {
            d.visual.nextZone=now+1.0f;
            FxRing(p,d,p.pev.origin-Vector(0,0,23),fxPalette[fxHues[j*3+t]],1000,3);
        }
        for(int i=1;i<=g_Engine.maxClients;++i)
        {
            CBasePlayer@ q=g_PlayerFuncs.FindPlayerByIndex(i);
            Profile@ ally=profiles[i];
            if(q is null || ally is null || !q.IsAlive() || !q.IsConnected() || (q.Center()-p.Center()).Length()>1000) continue;
            if(j==11){ally.fortU=buffEnd;continue;}
            ally.boostU=buffEnd;
            float beforeAid=q.pev.health+q.pev.armorvalue;
            Heal(q,(t==1?25:50)*healScale,(t==1?25:50)*healScale,false);
            int gain=int(q.pev.health+q.pev.armorvalue-beforeAid);
            if(gain>0)
            {
                d.visual.care+=gain;
                if(FxOn(d,FX_RUN) && d.visual.nextSkill<=now && OpenPath(p,p.GetGunPosition(),q.Center()))
                    FxSkill(p,d,26,q.Center());
            }
            if(t==2)
            {
                ally.guardU=buffEnd;
                if(now-d.startU<step) ally.lastStandU=d.activeUntil;
            }
        }
        return;
    }
    if(t==0 && j!=17) return;
    Vector src=p.GetGunPosition(),f,r,u;
    g_EngineFuncs.AngleVectors(p.pev.v_angle,f,r,u);
    if(t>0 && (j==12 || j==16 || j==10 || j==9) && (p.pev.button&IN_ATTACK)!=0)
        Cleave(p,d,j,src,f,2000,j==12 && t==2?150:38,t==1?240:640,5);
    if(!p.IsAlive()) return;
    if(j==0 && t==2) Zone(p,d,j,src,420,450,0,1,12,16);
    if(j==2 || j==5 || j==6 || j==7 || j==8)
    {
        int cap=j==2?(t==1?5:8):j==5?(t==1?3:10):j==6?6:j==7?12:5;
        if(t==2 || j==2 || j==5) Zone(p,d,j,src,1350,180,0,1,cap,16);
    }
    if(j==4 && t==2) {d.pulseU=now+(lagU>=10?0.6f:0.2f);Zone(p,d,j,src,1600,1100,0,1,3,20);}
    if(j==10 && t==2 || j==11 && t==2 || j==13 || j==14 && t==1)
        Zone(p,d,j,src,1500,j==11?700:390,0,1,j==13 && t==2?9:j==11?10:5,16);
    if(j==12 && t==1 || j==16)
        Zone(p,d,j,d.originU,t==2?480:300,t==2?1200:300,0,1,6,16);
    if(j==15 && t==2)
    {
        TraceResult tr;
        g_Utility.TraceLine(src,src+f*1600,dont_ignore_monsters,p.edict(),tr);
        Vector pos=tr.vecEndPos-f*6;
        Zone(p,d,j,pos,1000,120,0,1,12,19);
        Zone(p,d,j,pos,1000,100,0,1,0.1f,4);
    }
    if(j==17) Zone(p,d,j,src,1200,t==2?Low(2000,(now-d.startU)*100):180,0,1,t==0?5:t==1?12:20,t==0?17:t==1?16:18);
    if(j==18) Zone(p,d,j,src,1000,t==2?500:300,0,1,t==2?25:5,t==2?17:16);
    if(j==19){Zone(p,d,j,src,1300,180,0,1,t==1?3:15,16);Heal(p,15,10,false);}
    if(j==21) Zone(p,d,j,src,600,t==2?800:250,0,1,t==2?8:1,t==2?16:20);
    if(j==22 && t==2) Zone(p,d,j,src,1000,150,0,1,15,19);
    if(j==23 && t==2) Zone(p,d,j,src,1400,950,0,1,4,16);
    if(j==24) Zone(p,d,j,src,600,t==1?450:500+50*d.fragU,0,1,t==1?2:5,16);
    if(j==25) Zone(p,d,j,d.originU,t==1?1400:800,t==1?600:750,0,1,t==1?2:12,t==1?16:21);
    if(j==27 && t==2) Zone(p,d,j,src,750,700,0,1,12,16);
}
