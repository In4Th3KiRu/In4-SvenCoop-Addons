#include "FarmRecovery"
#include "SdivEmit"

// PlayerXP 4.2 | Sven Co-op 5.x | 无限等级 + 300级转生 + 血甲上限强化(最高300) + 11大转生技能 + 转生称号光环
// 文件路径: /path/to/svends/svencoop/scripts/plugins/PlayerXP.as
// default_plugins.txt: "plugin" { "name" "PlayerXP" "script" "PlayerXP" "adminlevel" "ADMIN_NO" }
// 玩家指令: !xp 打开菜单 | !xp shop 技能商店 | !xp stat 血甲强化 | !xp aura 称号光环 | !xp stats | !xp hud | !xp log | !xp top
// 管理员指令: !xp set <等级> [转生次数] | !xp add <经验> | !xp coin <数量>
// 存档文件: scripts/plugins/store/pxp5_<SteamID>_a.txt 与 _b.txt (双槽防损坏轮换)
// HUD 通道: 1 (左上角等级与经验条) / 2 (下方6条最近击杀)，与 WeaponMastery (通道3/4) 零冲突

const int   PRESTIGE_STEP   = 300;        // 每升 300 级可转生一次 (301 级转生 -> P1 LVL. 01)
const float CHAIN_TIME      = 10.0f;      // 与 WeaponMastery 3.1 完全同步的 10 秒连杀窗口
const float PRESTIGE_BONUS  = 0.15f;      // 每转生 1 次永久全额经验 +15%
const float HEADSHOT_MULT   = 1.35f;      // 爆头击杀 1.35x 经验
const float MELEE_MULT      = 1.25f;      // 近战击杀 1.25x 经验
const float WM_LV_BONUS     = 0.005f;     // WeaponMastery 专精联动: 每级 +0.5% 经验 (满级100级 +50%)
const float FUNNEL_TICK     = 0.20f;      // 漏斗蓄水池每 0.20 秒匀速向经验条 & Tab 得分注入一次
const int   POOL_MAX        = 999999999;  // 蓄水池上限 (9位数，安全防 int32 溢出且完美兼容存档校验)
const int   KILL_XP_SOFTCAP = 500000;     // 单只怪极限软顶防异常数值溢出
const float SCORE_MAX       = 32000.0f;   // GoldSrc 计分板 short 上限为 32767，锁 32000 防溢出变负数
const float SCORE_KILL_CAP  = 600.0f;     // 单只怪最多贡献 600 连杀额外得分（防瞬间顶满计分板）
const float SCORE_DIRECT    = 15.0f;      // 单杀得分前 15 分立刻到账，超出部分进入得分漏斗匀速注入
const int   MAX_RECENT_LOG  = 6;          // 左上角经验条下方显示最近 6 条击杀
const float LOG_TIMEOUT     = 10.0f;      // 10 秒无击杀自动隐藏近期击杀列表，保持画面清爽
const int   HUD_CH_LEVEL    = 1;          // 通道 1: 左上角等级 + 经验条 + 近期击杀明细（腾出通道 2 给 ServerFunEvents 右侧输出榜）
const float HUD_Y_LEVEL     = 0.14f;      // 下移避开游戏本体左上角死亡播报
const float HUD_TICK        = 0.10f;      // 支持 10 连杀以上同步 10Hz 丝滑彩虹变色
const float SAVE_TICK       = 15.0f;      // 缩短为每 15 秒自动双槽落盘，含漏斗蓄水池与转生技能
const int   WM_SKILLS       = 18;

// ==================== 血甲上限强化(最高300) + 11 大转生币永久独特技能 ====================
const int MAX_STAT_TIER = 8; // 每档 +25% 基础上限 (+25)，8 档满级 = 300 血 / 300 甲

const int SK_DEFY      = 0;  // bit 1:    玩家不屈（免死锁血 + 2.5s无敌 + 击退 + 回50%最大生命，CD 45s）
const int SK_REGEN     = 1;  // bit 2:    纳米再生（脱战5s后每秒自动回复5%最大生命与护甲，直达300上限）
const int SK_RESIST    = 2;  // bit 4:    异常抗性+无摔伤（免疫摔伤，火/毒/酸/电/溺-70%，爆炸-35%）
const int SK_DJUMP     = 3;  // bit 8:    空中二段跳（空中再按空格触发，不干扰连跳）
const int SK_MAGNET    = 4;  // bit 16:   战利品磁铁（安全吸取260单位内视线可达的地面补给，不碰机关）
const int SK_LIGHTNING = 5;  // bit 32:   连锁闪电（每6s击杀爆出蓝色闪电链弹射4怪）
const int SK_ANGEL     = 6;  // bit 64:   战地天使（每25s自动原地复活380单位内倒地队友）
const int SK_BOUNTY    = 7;  // bit 128:  赏金猎人（杀怪金币×3 + 精英悬赏 + 商店8折）
const int SK_EMP       = 8;  // bit 256:  殉道者EMP（倒地瞬间爆出350单位蓝色冲击波击退并重创周围敌怪）
const int SK_MEDIC     = 9;  // bit 512:  战地军需官（每8s自动给300单位内队友回血+15并补充当前武器备弹）
const int SK_LOWGRAV   = 10; // bit 1024: 轻量化低重力（个人独立0.72x低重力，可随时开关，不影响队友）
const int SKILL_COUNT  = 11;

const array<string> SKILL_BRIEF = {
    "免死+击退+回血",
    "脱战每秒回血甲",
    "免摔+元素爆炸减伤",
    "空中再按空格",
    "吸视野内补给",
    "杀怪爆闪电弹4怪",
    "自动拉起倒地队友",
    "3倍金币+商店8折",
    "倒地冲击波炸怪",
    "给队友回血补弹",
    "0.72x个人低重力"
};

const array<string> SKILL_NAMES = {
    "玩家不屈 (免死锁血+击退+回50%血)",
    "纳米再生 (脱战5秒每秒回5%血与甲)",
    "异常抗性 (免疫摔伤·元素-70%·爆炸-35%)",
    "空中二段跳 (空中再按空格二段跃起)",
    "战利品磁铁 (安全吸附视野内地面补给)",
    "连锁闪电 (每6秒击杀爆闪电链弹4怪)",
    "战地天使 (每25秒自动原地拉起倒地队友)",
    "赏金猎人 (杀怪3倍金币+精英悬赏+商店8折)",
    "殉道者EMP (倒地自爆冲击波震飞并重创敌怪)",
    "战地军需官 (每8秒给身边队友回血+补弹药)",
    "轻量化低重力 (个人0.72倍低重力立体机动)"
};

const array<string> SKILL_SHORT = {
    "玩家不屈", "纳米再生", "异常抗性", "空中二段跳",
    "战利品磁铁", "连锁闪电", "战地天使", "赏金猎人",
    "殉道者EMP", "战地军需官", "轻量化低重力"
};

const array<string> AURA_NAMES = {
    "关闭人物光环",
    "淡金战神光环",
    "冰蓝星辉光环",
    "翡翠幻影光环",
    "紫罗兰暗影光环",
    "圣白炽光光环", "人物RGB光环"
};

class XPProfile
{
    string key;
    int prestige = 0;
    int level = 1;
    int xp = 0;
    int pool = 0;           // 持久化经验漏斗蓄水池（掉线/换图永久保存，一滴不丢）
    int totalKills = 0;
    int coins = 0;          // 转生币（每转生1次+1，老存档自动按当前转生数补发）
    int unlockedMask = 0;   // 已解锁技能位掩码 (bit 0..10)
    int enabledMask = 0;    // 已启用技能位掩码 (可自由开关)
    int hpTier = 0;         // 血量上限强化档位 (0..8 -> 100..300)
    int apTier = 0;         // 护甲上限强化档位 (0..8 -> 100..300)
    int gearStyle=1; // 0 off, 1 awakening, 2 RGB at awakening 5
    int collection=0;
    float previewUntil=0;
    int seenStyle=-1;
    int seenGear=-1;
    float nextTint=0;
    float retryLayer=0;
    bool bodyOwned=false;
    int oldFx=0;
    float oldAmt=0;
    Vector oldColor;
    Vector lastTint;
    bool waitingTint=false;
    float resumeTint=0;
    int auraStyle = 0;      // 人物外观光环 (0=关, 1=淡金, 2=冰蓝, 3=翡翠, 4=紫罗兰, 5=圣白)
    bool showTag = true;    // 聊天转生尊贵前缀开关
    int in4XpReqSeq = 0, in4XpAckSeq = 0, in4XpOpenSeq = 0;
    float in4XpNextSync = 0.0f;
    int revision = 0;
    bool dirty = false;
    bool warned = false;

    // 联动 WeaponMastery 存档（只读缓存）
    array<int> wmLv(WM_SKILLS, 0);
    int wmRev = 0;
    float nextWmSync = 0.0f;

    // 会话状态（与 WeaponMastery 3.2 同步的连杀窗口与彩虹相位）
    int chain = 0;
    int bestChain = 0;
    float lastKillTime = -100.0f;
    float rgbStart = 0.0f;
    bool showBar = true;
    bool showLog = true;
    bool logVisible = false;
    float nextHudRefresh = 0.0f;
    float nextPoolDrain = 0.0f;
    float nextBurstSave = 0.0f;
    float nextLevelSfx = 0.0f;
    float scorePool = 0.0f; // 本图 Tab 计分板连杀得分漏斗池（每图重置，安全防 32767 溢出）

    // 转生技能运行时状态
    float rookieReady=0, rookieUntil=0;
    float defyReadyAt = 0.0f;
    float defyInvulnUntil = 0.0f;
    float lightningReadyAt = 0.0f;
    float angelReadyAt = 0.0f;
    float lastHurtTime = -100.0f;
    float nextRegenTick = 0.0f;
    float nextMedicTick = 0.0f;
    float nextAuraTick = 0.0f;
    bool  jumpHeld = false;
    bool  doubleJumped = false;
    int   airTicks = 0;

    array<string> recentKills;
    // ProjectSvenDivision Open Bridge v1 节流与状态缓存
    bool  sdivWasActive = false;
    int   sdivKillSeq   = 0;
    int   sdivLastLv    = 0;
    int   sdivLastXP    = -1;
    int   sdivLastPres  = -1;
    float sdivNextDmgAt = 0.0f;
    float sdivNextHitAt = 0.0f;
    float sdivNextHudAt = 0.0f;
}

class HitRecord
{
    EHandle victim;
    EHandle attacker;
    float   time;
    string  weaponCls;
    string  inflictorCls;
    int     dmgBits;
    int     hitgroup;
    int     eliteRank;
    float   maxHp;
    bool    counted = false;
}

array<XPProfile@> g_profiles(33);
array<HitRecord@> g_hits;
array<EHandle>    g_recentKilled(32);
uint              g_recentCursor = 0;

CScheduledFunction@ g_hudTimer  = null;
CScheduledFunction@ g_saveTimer = null;
CScheduledFunction@ g_webAdminTimer = null;
const string WEB_PXP_ADMIN_FILE = "scripts/plugins/store/web_pxp_admin.txt";
const string WEB_EVENT_RATES_FILE = "scripts/plugins/store/web_event_rates.cfg";
const string NO_XP_FUNNEL_FILE = "scripts/plugins/store/pxp_no_funnel.txt";
CCVar@ g_cvarXpFunnel = null;
bool g_noXpFunnelFile = false;
bool g_eventXpEnabled = false;
int g_eventXpMult = 2;
int g_eventRatesTick = 0;

void LoadXpFunnelFlag()
{
    File@ f = g_FileSystem.OpenFile(NO_XP_FUNNEL_FILE, OpenFile::READ);
    if (f is null || !f.IsOpen())
    {
        g_noXpFunnelFile = false;
        return;
    }
    string line;
    f.ReadLine(line);
    f.Close();
    line.Trim();
    g_noXpFunnelFile = (line != "0");
}

bool IsXpFunnelEnabled()
{
    if (g_noXpFunnelFile) return false;
    if (g_cvarXpFunnel !is null && g_cvarXpFunnel.GetInt() == 0) return false;
    return true;
}

void LoadEventXpRates()
{
    File@ f = g_FileSystem.OpenFile(WEB_EVENT_RATES_FILE, OpenFile::READ);
    if (f is null || !f.IsOpen())
    {
        g_eventXpEnabled = false;
        g_eventXpMult = 2;
        return;
    }
    string line;
    f.ReadLine(line);
    f.Close();
    line.Trim();
    if (line.IsEmpty()) return;
    array<string>@ parts = line.Split("|");
    if (parts.length() >= 5 && parts[0] == "RATES1")
    {
        g_eventXpEnabled = (atoi(parts[1]) != 0);
        int xm = atoi(parts[2]);
        if (xm < 1) xm = 1;
        if (xm > 10) xm = 10;
        g_eventXpMult = xm;
    }
}
string g_lastPxpAdminId = "";
CTextMenu@          g_mainMenu  = null;
CTextMenu@          g_presMenu  = null;
CTextMenu@          g_miscMenu  = null;
array<CTextMenu@>   g_plrMenus(33); // 每位玩家独立动态子菜单（实时显示已解锁/未解锁/开/关）
int                 g_beamSpr   = 0;
bool                g_internalZap = false;

const int DYN_MENU_SHOP = 1;
const int DYN_MENU_TOG  = 2;
const int DYN_MENU_STAT = 3;
const int DYN_MENU_COS  = 4;

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("PlayerXP 4.2 - Prestige Stats (300 HP/AP) + 11 Skills + Titles/Auras");

    @g_cvarXpFunnel = CCVar("xp_funnel", 1, "Enable XP funnel pool (1=on, 0=instant XP)", ConCommandFlag::AdminOnly);
    LoadXpFunnelFlag();

    g_Hooks.RegisterHook(Hooks::Player::ClientPutInServer,     @OnJoin);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect,      @OnLeave);
    g_Hooks.RegisterHook(Hooks::Player::PlayerKilled,          @OnPlayerDeath);
    g_Hooks.RegisterHook(Hooks::Player::PlayerSpawn,           @OnPlayerSpawn);
    g_Hooks.RegisterHook(Hooks::Player::PlayerEnteredObserver, @OnPlayerResetChain);
    g_Hooks.RegisterHook(Hooks::Player::PlayerPreThink,        @OnPlayerPreThink);
    g_Hooks.RegisterHook(Hooks::Player::PlayerTakeDamage,      @OnPlayerTakeDamage);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay,             @OnChat);
    g_Hooks.RegisterHook(Hooks::Monster::MonsterTakeDamage,    @OnMonsterDamage);
    g_Hooks.RegisterHook(Hooks::Monster::MonsterKilled,        @OnMonsterKilled);
    g_Hooks.RegisterHook(Hooks::Game::MapChange,               @OnMapChange);
}

void PluginExit()
{
    CleanupAll();
}

void CleanupAll()
{
    if (g_hudTimer !is null && !g_hudTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_hudTimer);
    @g_hudTimer = null;

    if (g_saveTimer !is null && !g_saveTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_saveTimer);
    @g_saveTimer = null;

    if (g_webAdminTimer !is null && !g_webAdminTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_webAdminTimer);
    @g_webAdminTimer = null;

    SaveAll();
    for(int j=1;j<=32;++j) DropTint(j,true);
    for (int i = 1; i < int(g_profiles.length()); ++i)
        @g_profiles[i] = null;

    g_hits.resize(0);
    for (uint i = 0; i < g_recentKilled.length(); ++i)
        g_recentKilled[i] = EHandle();

    if (g_mainMenu !is null) { g_mainMenu.Unregister(); @g_mainMenu = null; }
    if (g_presMenu !is null) { g_presMenu.Unregister(); @g_presMenu = null; }
    if (g_miscMenu !is null) { g_miscMenu.Unregister(); @g_miscMenu = null; }
    for (uint i = 0; i < g_plrMenus.length(); ++i)
    {
        if (g_plrMenus[i] !is null) { g_plrMenus[i].Unregister(); @g_plrMenus[i] = null; }
    }
}

HookReturnCode OnMapChange(const string& in nextMap)
{
    CleanupAll();
    return HOOK_CONTINUE;
}

void MapInit()
{
    CleanupAll();
    g_hits.resize(g_Engine.maxEntities);
    g_recentCursor = 0;

    g_beamSpr = g_Game.PrecacheModel("sprites/laserbeam.spr");
    g_SoundSystem.PrecacheSound("buttons/blip1.wav");
    g_SoundSystem.PrecacheSound("buttons/blip2.wav");
    g_SoundSystem.PrecacheSound("buttons/bell1.wav");
    g_SoundSystem.PrecacheSound("items/medshot4.wav");
    g_SoundSystem.PrecacheSound("weapons/electro4.wav");

    BuildMenus();

    @g_hudTimer  = g_Scheduler.SetInterval("HudTick",  HUD_TICK,  g_Scheduler.REPEAT_INFINITE_TIMES);
    @g_saveTimer = g_Scheduler.SetInterval("SaveAll",  SAVE_TICK, g_Scheduler.REPEAT_INFINITE_TIMES);
    @g_webAdminTimer = g_Scheduler.SetInterval("PollWebPxpAdmin", 0.5f, g_Scheduler.REPEAT_INFINITE_TIMES);
    LoadEventXpRates();
    LoadXpFunnelFlag();
}

void PollWebPxpAdmin()
{
    g_eventRatesTick = (g_eventRatesTick + 1) % 4;
    if (g_eventRatesTick == 0) LoadEventXpRates();

    File@ f = g_FileSystem.OpenFile(WEB_PXP_ADMIN_FILE, OpenFile::READ);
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

    File@ cf = g_FileSystem.OpenFile(WEB_PXP_ADMIN_FILE, OpenFile::WRITE);
    if (cf !is null && cf.IsOpen()) cf.Close();

    for (uint i = 0; i < lines.length(); ++i)
    {
        array<string>@ parts = lines[i].Split("|");
        if (parts.length() < 3) continue;
        string op = parts[0];
        string rid = parts[1];
        string targetSid = parts[2];
        if (rid.IsEmpty() || targetSid.IsEmpty() || rid == g_lastPxpAdminId) continue;
        g_lastPxpAdminId = rid;

        for (int j = 1; j <= g_Engine.maxClients; ++j)
        {
            CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
            if (q is null || !q.IsConnected()) continue;
            if (g_EngineFuncs.GetPlayerAuthId(q.edict()) != targetSid) continue;
            XPProfile@ d = GetProfile(q);
            if (d is null) break;

            if (op == "RESET")
            {
                d.prestige = 0;
                d.level = 1;
                d.xp = 0;
                d.pool = 0;
                d.coins = 0;
                d.unlockedMask = 0;
                d.enabledMask = 0;
                d.hpTier = 0;
                d.apTier = 0;
                d.dirty = true;
                SaveProfile(d);
                SyncIn4XpSnapshot(q, d);
                DrawPlayerHUD(q, d);
                Tell(q, "管理员已重置你的等级、转生、技能与转生币数据。");
            }
            else if (op == "SET" && parts.length() >= 5)
            {
                int lv = ParseInt(parts[3], 99999999);
                int pr = ParseInt(parts[4], 999999);
                if (lv < 1) lv = 1;
                if (pr < 0) pr = 0;
                d.level = lv;
                d.prestige = pr;
                d.xp = 0;
                d.dirty = true;
                SaveProfile(d);
                SyncIn4XpSnapshot(q, d);
                DrawPlayerHUD(q, d);
                Tell(q, "管理员已将你的等级调整为 " + FormatLevelTag(d.prestige, d.level) + "。");
            }
            else if (op == "ADDXP" && parts.length() >= 4)
            {
                int amt = ParseInt(parts[3], 99999999);
                if (amt > 0)
                {
                    GrantXP(q, d, amt, false);
                    SaveProfile(d);
                    SyncIn4XpSnapshot(q, d);
                    DrawPlayerHUD(q, d);
                    Tell(q, "管理员已向你发放 " + amt + " XP。");
                }
            }
            else if (op == "COIN" && parts.length() >= 4)
            {
                int amt = atoi(parts[3]);
                int nextCoins = d.coins + amt;
                if (nextCoins < 0) nextCoins = 0;
                if (nextCoins > 999999) nextCoins = 999999;
                d.coins = nextCoins;
                d.dirty = true;
                SaveProfile(d);
                SyncIn4XpSnapshot(q, d);
                DrawPlayerHUD(q, d);
                Tell(q, "管理员已调整你的转生币，当前可用: " + d.coins + " 枚。");
            }
            else if (op == "COIN_SET" && parts.length() >= 4)
            {
                int nextCoins = atoi(parts[3]);
                if (nextCoins < 0) nextCoins = 0;
                if (nextCoins > 999999) nextCoins = 999999;
                d.coins = nextCoins;
                d.dirty = true;
                SaveProfile(d);
                SyncIn4XpSnapshot(q, d);
                DrawPlayerHUD(q, d);
                Tell(q, "管理员已将你的转生币设为: " + d.coins + " 枚。");
            }
            break;
        }
    }
}

void BuildMenus()
{
    // 静态主菜单（1页7项，Open(25,0,p) 100%秒开）+ 动态子菜单（实时显示已解锁/未解锁/开/关）
    @g_mainMenu = CTextMenu(@MainMenuCallback);
    g_mainMenu.SetTitle("\\y=== 玩家等级与转生系统 (!xp) ===\\w\n");
    g_mainMenu.AddItem("\\w查看我的等级、血甲上限与转生币", null);
    g_mainMenu.AddItem("\\y转生晋阶 \\d(301级起 · 得1币+15%经验)\\w", null);
    g_mainMenu.AddItem("\\r血量与护甲上限强化 \\d(1币+25%，最高300)\\w", null);
    g_mainMenu.AddItem("\\r转生币技能商店 \\d(11项独特技能 · 1币/项)\\w", null);
    g_mainMenu.AddItem("\\w已解锁技能独立开关 \\d(实时显示开/关)\\w", null);
    g_mainMenu.AddItem("\\y转生尊贵称号与光环 \\d(头衔/5色光环)\\w", null);
    g_mainMenu.AddItem("\\w排行榜与HUD开关 \\d(等级榜/经验条/日志)\\w", null);
    g_mainMenu.Register();

    @g_presMenu = CTextMenu(@PrestigeMenuCallback);
    g_presMenu.SetTitle("\\y=== 确认转生 (扣300级 · 转生+1 · 得1币) ===\\w\n");
    g_presMenu.AddItem("\\r确认转生！\\w(永久经验+15%，获赠1转生币)", null);
    g_presMenu.AddItem("\\y返回 !xp 主菜单\\w", null);
    g_presMenu.Register();

    @g_miscMenu = CTextMenu(@MiscMenuCallback);
    g_miscMenu.SetTitle("\\y=== 排行榜与 HUD 开关 ===\\w\n");
    g_miscMenu.AddItem("\\w查看本服在线玩家等级榜", null);
    g_miscMenu.AddItem("\\w开关左上角等级/经验条 (!xp hud)", null);
    g_miscMenu.AddItem("\\w开关下方6条击杀记录 (!xp log)", null);
    g_miscMenu.AddItem("\\y返回 !xp 主菜单\\w", null);
    g_miscMenu.Register();
}

// ==================== 工具函数 ====================

void Tell(CBasePlayer@ p, const string& in s)
{
    g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[等级] " + s + "\n");
}

int ParseInt(const string& in s, int maxVal)
{
    if (s.Length() == 0 || s.Length() > 9) return -1;
    int n = atoi(s);
    if (n < 0 || n > maxVal || s != "" + n) return -1;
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
            if (ParseInt(fields[i].SubString(j, 1), 9) < 0) return "";
    }
    if (fields[1] != "0" && fields[1] != "1") return "";
    return fields[0] + "_" + fields[1] + "_" + fields[2];
}

// 等级成长曲线（无等级上限，超过1000级每级经验封顶20000防止整数溢出）
int NeedXP(int lv)
{
    if (lv < 1) lv = 1;
    // 分段非线性升级曲线：前100级好升(总27万) -> 101~300二次方爬升(转生总1,710万)
    // -> 301~1000陡峭防攒级惩罚(301->600难16.7倍) -> 1000+线性拉高至5,000万封顶防int32溢出
    if (lv <= 100) return 300 + (lv - 1) * 50;
    if (lv <= 300)
    {
        int x = lv - 100;
        return 5250 + x * 250 + x * x * 4;
    }
    if (lv <= 1000)
    {
        int x = lv - 300;
        return 215250 + x * 2500 + x * x * 12;
    }
    int x = lv - 1000;
    const int cap = 50000000;
    if (x >= (cap - 7845250) / 20000) return cap;
    return 7845250 + x * 20000;
}

string FormatLevelTag(int prestige, int lv)
{
    string lvStr = (lv < 10) ? ("0" + lv) : ("" + lv);
    if (prestige > 0)
        return "P" + prestige + " LVL. " + lvStr;
    return "LVL. " + lvStr;
}

int LiveChain(XPProfile@ d)
{
    if (d is null) return 0;
    if (g_Engine.time - d.lastKillTime >= CHAIN_TIME) return 0;
    return d.chain;
}

// 纯 AngelScript 实现高精度 log2，零外部符号依赖
float Log2Approx(float x)
{
    if (x <= 1.0f) return 0.0f;
    float res = 0.0f;
    while (x >= 2.0f)
    {
        x *= 0.5f;
        res += 1.0f;
    }
    float f = x - 1.0f;
    return res + f * (1.4427f - 0.4427f * f);
}

// 永不封顶「分段指数起飞 + 高段对数漏斗收敛」连杀倍率曲线
// 10杀≈2.0x | 50杀≈8.5x | 100杀≈15.7x | 200杀=30.0x | 500杀≈65.5x | 1000杀≈89.0x (永无硬顶)
float StreakMultiplier(int chain)
{
    if (chain <= 1) return 1.0f;
    if (chain <= 50)
    {
        float c = float(chain - 1);
        return 1.0f + 0.10f * c + 0.00108f * c * c;
    }
    if (chain <= 200)
    {
        return 8.5f + float(chain - 50) * 0.14333f;
    }
    return 30.0f + 22.0f * Log2Approx(1.0f + float(chain - 200) / 150.0f);
}

string FormatMult(float m)
{
    int tenths = int(m * 10.0f + 0.5f);
    return "" + (tenths / 10) + "." + (tenths % 10);
}

// ==================== 存档系统（双槽防损坏） + WeaponMastery 只读联动 ====================

string ReadFirstLine(const string& in path)
{
    File@ f = g_FileSystem.OpenFile(path, OpenFile::READ);
    if (f is null || !f.IsOpen()) return "";
    string row;
    if (!f.EOFReached()) f.ReadLine(row);
    f.Close();
    row.Trim();
    return row;
}

string SavePath(const string& in key, int bank)
{
    return "scripts/plugins/store/pxp5_" + key + (bank == 0 ? "_a.txt" : "_b.txt");
}

void LoadBank(XPProfile@ d, int bank, bool legacy=false)
{
    string path = legacy ? "scripts/plugins/store/pxp1_"+d.key+(bank==0?"_a.txt":"_b.txt") : SavePath(d.key,bank);
    string row = ReadFirstLine(path);
    if (row.IsEmpty()) return;
    array<string>@ f = row.Split("|");
    bool isV1 = (f.length() == 7  && f[0] == "PXP1" && f[6] == "END");
    bool isV2 = (f.length() == 8  && f[0] == "PXP2" && f[7] == "END");
    bool isV3 = (f.length() == 11 && f[0] == "PXP3" && f[10] == "END");
    bool isV5 = f.length()==15 && f[0]=="PXP5" && f[14]=="END";
    bool isV4 = isV5 || (f.length() == 14 && f[0] == "PXP4" && f[13] == "END");
    if (!isV1 && !isV2 && !isV3 && !isV4) return;

    int rev  = ParseInt(f[1], 999999999);
    if (rev <= d.revision) return;
    int pres = ParseInt(f[2], 999999);
    int lv   = ParseInt(f[3], 999999999);
    int xp   = ParseInt(f[4], 999999999);
    int tk   = ParseInt(f[5], 999999999);
    int pl   = (isV2 || isV3 || isV4) ? ParseInt(f[6], POOL_MAX) : 0;
    int cn   = (isV3 || isV4) ? ParseInt(f[7], 999999) : pres; // 老存档自动按已有转生数补发转生币！
    int um   = (isV3 || isV4) ? ParseInt(f[8], 999999) : 0;
    int em   = (isV3 || isV4) ? ParseInt(f[9], 999999) : 0;
    int hpt  = isV4 ? ParseInt(f[10], MAX_STAT_TIER) : 0;
    int apt  = isV4 ? ParseInt(f[11], MAX_STAT_TIER) : 0;
    int aura = isV4 ? ParseInt(f[12], 10) : 0;
    if (pres < 0 || lv < 1 || xp < 0 || tk < 0 || pl < 0 || cn < 0 || um < 0 || em < 0 || hpt < 0 || apt < 0 || aura < 0) return;

    // 若从旧版 PXP3 升级且解锁过旧 bit 1(泰坦体质)，自动无损折算成 4档血+2档甲
    if (isV3 && (um & 2) != 0)
    {
        if (hpt < 4) hpt = 4;
        if (apt < 2) apt = 2;
        um &= ~2;
        em &= ~2;
        d.dirty = true;
    }

    int gear=isV5?ParseInt(f[13],2):1;
    if(gear<0) return;
    d.gearStyle=gear;
    d.revision     = rev;
    d.prestige     = pres;
    d.level        = lv;
    d.xp           = xp;
    d.totalKills   = tk;
    d.pool         = pl;
    d.coins        = cn;
    d.unlockedMask = um;
    d.enabledMask  = em;
    d.hpTier       = hpt;
    d.apTier       = apt;
    d.auraStyle    = (aura < int(AURA_NAMES.length())) ? aura : 0;
    if (!isV4 && pres > 0) d.dirty = true; // 升级落盘为 PXP5
}

bool SaveProfile(XPProfile@ d)
{
    if (d is null || !d.dirty) return true;
    if (d.key.IsEmpty()) return false;
    const int rev = d.revision + 1;
    string path = SavePath(d.key, rev % 2);
    string row = "PXP5|" + rev + "|" + d.prestige + "|" + d.level + "|" + d.xp
        + "|" + d.totalKills + "|" + d.pool + "|" + d.coins + "|" + d.unlockedMask + "|" + d.enabledMask
        + "|" + d.hpTier + "|" + d.apTier + "|" + d.auraStyle + "|" + d.gearStyle + "|END";
    File@ f = g_FileSystem.OpenFile(path, OpenFile::WRITE);
    if (f !is null && f.IsOpen())
    {
        f.Write(row + "\n");
        f.Close();
        if (ReadFirstLine(path) == row)
        {
            d.revision = rev;
            d.dirty = false;
            d.warned = false;
            return true;
        }
    }
    if (!d.warned)
        g_Game.AlertMessage(at_console, "[PlayerXP] Save failed for " + d.key + "\n");
    d.warned = true;
    return false;
}

void SaveAll()
{
    for (uint i = 1; i < g_profiles.length(); ++i)
        SaveProfile(g_profiles[i]);
}

// WM3: revision + 18 pairs + 28 awakening counters + 3 options + END.
// Commit only a completely validated bank. WM1 and WM2 have separate sizes.
void ReadWMRow(XPProfile@ d,const string& in row,bool modern)
{
    if(row.IsEmpty()) return;
    array<string>@ f=row.Split("|");
    int count=int(f.length());
    if(count<3 || f[count-1]!="END") return;
    int stored=0;
    if(modern && count==70 && f[0]=="WM3") stored=18;
    if(!modern && count==25 && f[0]=="WM2") stored=11;
    if(!modern && count==23 && f[0]=="WM1") stored=10;
    if(stored==0) return;
    int rev=ParseInt(f[1],999999999);
    if(rev<=d.wmRev) return;
    array<int> levels(WM_SKILLS,0);
    bool complete=true;
    for(int i=0;i<stored;++i)
    {
        int lv=ParseInt(f[2+2*i],100);
        if(lv<0) return;
        int cap=lv==100?0:2+(lv/10)*2;
        if(ParseInt(f[3+2*i],cap)<0) return;
        levels[i]=lv;
        if(lv!=100) complete=false;
    }
    if(stored==10 && complete) levels[10]=100;
    if(modern)
    {
        for(int i=38;i<66;++i) if(ParseInt(f[i],999999999)<0) return;
        if(ParseInt(f[66],3)<1 || ParseInt(f[67],1)<0 || ParseInt(f[68],1)<0) return;
    }
    d.wmLv=levels;
    d.wmRev=rev;
}

void LoadWMBank(XPProfile@ d,int bank,bool modern)
{
    string prefix=modern?"wm3_":"wm1_";
    string path="scripts/plugins/store/"+prefix+d.key+(bank==0?"_a.txt":"_b.txt");
    ReadWMRow(d,ReadFirstLine(path),modern);
}

void SyncWM(XPProfile@ d,bool force)
{
    if(d is null || d.key.IsEmpty()) return;
    if(!force && g_Engine.time<d.nextWmSync) return;
    d.nextWmSync=g_Engine.time+30;
    int last=d.wmRev;
    d.wmRev=0;
    LoadWMBank(d,0,true);
    LoadWMBank(d,1,true);
    if(d.wmRev==0)
    {
        LoadWMBank(d,0,false);
        LoadWMBank(d,1,false);
    }
    if(d.wmRev==0) d.wmRev=last;
}

int LiveWM(CBaseEntity@ victim,CBasePlayer@ p,HitRecord@ hit)
{
    if(hit is null || hit.time!=g_Engine.time) return -1;
    CustomKeyvalues@ kv=victim.GetCustomKeyvalues();
    if(kv is null || !kv.HasKeyvalue("$i_wmx_sample") || !kv.HasKeyvalue("$i_wmx_owner")
        || !kv.HasKeyvalue("$f_wmx_time")) return -1;
    if(kv.GetKeyvalue("$i_wmx_owner").GetInteger()!=p.entindex()
        || kv.GetKeyvalue("$f_wmx_time").GetFloat()!=hit.time) return -1;
    int value=kv.GetKeyvalue("$i_wmx_sample").GetInteger();
    if(value==-2) return -2; // identified as an unclassified source
    return value>=0 && value<WM_SKILLS*101?value:-1;
}

XPProfile@ GetProfile(CBasePlayer@ p)
{
    if (p is null) return null;
    const int id = p.entindex();
    if (id < 1 || id >= int(g_profiles.length())) return null;
    if (g_profiles[id] !is null) return g_profiles[id];

    string key = SteamKey(p);
    if (key.IsEmpty()) return null;

    XPProfile@ d = XPProfile();
    d.key = key;
    LoadBank(d, 0);
    LoadBank(d, 1);
    // Compare revisions only within a format. A failed bank must not hide its sibling.
    if(d.revision==0)
    {
        LoadBank(d, 0, true);
        LoadBank(d, 1, true);
    }
    @g_profiles[id] = d;
    return d;
}

void ClearSlot(int id)
{
    if (id < 1 || id >= int(g_profiles.length())) return;
    DropTint(id,true);
    SaveProfile(g_profiles[id]);
    @g_profiles[id] = null;
    if (id < int(g_plrMenus.length()) && g_plrMenus[id] !is null)
    {
        g_plrMenus[id].Unregister();
        @g_plrMenus[id] = null;
    }
}

HookReturnCode OnJoin(CBasePlayer@ p)
{
    if (p !is null)
    {
        ClearSlot(p.entindex());
        GetProfile(p);
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnLeave(CBasePlayer@ p)
{
    if (p !is null) ClearSlot(p.entindex());
    return HOOK_CONTINUE;
}

bool HasSkill(XPProfile@ d, int sk)
{
    if (d is null || sk < 0 || sk >= SKILL_COUNT) return false;
    int bit = 1 << sk;
    return (d.unlockedMask & d.enabledMask & bit) != 0;
}

float GetMaxHP(XPProfile@ d)
{
    if (d is null) return 100.0f;
    return 100.0f + float(d.hpTier * 25) + (d.collection>=1?20:0) + (d.collection>=15?100:0);
}

float GetMaxAP(XPProfile@ d)
{
    if (d is null) return 100.0f;
    return 100.0f + float(d.apTier * 25) + (d.collection>=3?30:0) + (d.collection>=15?100:0);
}

string PrestigeChatTitle(int prestige)
{
    if (prestige >= 20) return "[P" + prestige + " 神话]";
    if (prestige >= 10) return "[P" + prestige + " 传说]";
    if (prestige >= 5)  return "[P" + prestige + " 战神]";
    if (prestige >= 3)  return "[P" + prestige + " 精英]";
    if (prestige >= 1)  return "[P" + prestige + " 新星]";
    return "";
}

// Only XP owns appearance. The weapon script publishes integers, never player render fields.
array<EHandle> selfLayer(33), tintOwner(33);
int XPValue(CBasePlayer@ p,const string& in key)
{
    CustomKeyvalues@ kv=p.GetCustomKeyvalues();
    return kv !is null && kv.HasKeyvalue(key)?kv.GetKeyvalue(key).GetInteger():0;
}
int Wheel(int x)
{
    if(x<180) return 255;
    if(x<360) return 435-x;
    if(x<720) return 75;
    if(x<900) return x-645;
    return 255;
}
Vector TintColor(int code)
{
    if(code==9) return Vector(255,198,45);
    if(code==10) return Vector(188,77,255);
    if(code==11) return Vector(40,255,255);
    if(code==12) return Vector(255,58,54);
    if(code==13) return Vector(255,110,30);
    if(code==14) return Vector(230,235,255);
    if(code==1) return Vector(255,200,60);
    if(code==2) return Vector(70,200,255);
    if(code==3) return Vector(60,240,140);
    if(code==4) return Vector(190,90,255);
    if(code==5) return Vector(235,245,255);
    int x=int(g_Engine.time*240)%1080;
    if(code==7) return Vector(195,70+Wheel(x)/3,255);
    if(code==8) return Vector(255,200+Wheel(x)/5,Wheel(x)-60);
    return Vector(Wheel(x),Wheel((x+720)%1080),Wheel((x+360)%1080));
}
bool MatchesBody(CBasePlayer@ p,XPProfile@ d)
{
    return d.bodyOwned && p.pev.renderfx==kRenderFxGlowShell && p.pev.renderamt==4
        && (p.pev.rendercolor-d.lastTint).Length()<0.1f;
}
bool ExternalTint(CBasePlayer@ p,XPProfile@ d)
{
    // Other plugins and map effects take precedence even when shell thickness matches.
    if(p.pev.rendermode!=0 || (p.pev.effects & EF_NODRAW)!=0) return true;
    if(MatchesBody(p,d)) return false;
    return p.pev.renderfx!=kRenderFxNone;
}
void RestoreBody(CBasePlayer@ p,XPProfile@ d)
{
    if(!d.bodyOwned) return;
    if(MatchesBody(p,d) && p.pev.rendermode==0 && (p.pev.effects & EF_NODRAW)==0)
    {
        p.pev.renderfx=d.oldFx;
        p.pev.renderamt=d.oldAmt;
        p.pev.rendercolor=d.oldColor;
    }
    d.bodyOwned=false;
}
void DropTint(int id,bool body)
{
    if(id<1 || id>32) return;
    CBaseEntity@ layer=selfLayer[id].GetEntity();
    selfLayer[id]=EHandle();
    if(layer !is null) g_EntityFuncs.Remove(layer);
    XPProfile@ d=g_profiles[id];
    if(d is null) return;
    d.seenGear=-1;
    d.retryLayer=0;
    if(!body) return;
    d.waitingTint=false; d.resumeTint=0;
    CBasePlayer@ p=cast<CBasePlayer@>(tintOwner[id].GetEntity());
    if(p !is null) RestoreBody(p,d);
    tintOwner[id]=EHandle();
    d.bodyOwned=false;
    d.seenStyle=-1;
}
int GearTint(CBasePlayer@ p,XPProfile@ d)
{
    if(!p.IsAlive()) return 0;
    if(g_Engine.time<d.previewUntil && p.m_hActiveItem.IsValid()) return 6;
    if(d.gearStyle==0) return 0;
    CBaseEntity@ w=p.m_hActiveItem.GetEntity();
    if(w is null || XPValue(p,"$i_wma_entity")!=w.entindex()
        || XPValue(p,"$i_wma_until")<=int(g_Engine.time*10)) return 0;
    CustomKeyvalues@ mark=w.GetCustomKeyvalues();
    if(mark is null || !mark.HasKeyvalue("$i_wma_owner") || mark.GetKeyvalue("$i_wma_owner").GetInteger()!=p.entindex()) return 0;
    int n=XPValue(p,"$i_wma_rank");
    if(n==5)
    {
        int skin=XPValue(p,"$i_wma_skin");
        if(d.gearStyle==1 && skin>=1 && skin<=6) return skin+8;
        return 6;
    }
    if(d.gearStyle==2) return 0;
    if(n==4) return 8;
    if(n==3) return 7;
    if(n==2) return 2;
    return n==1?3:0;
}
void ApplyAura(CBasePlayer@ p,XPProfile@ d)
{
    if(p is null || !p.IsConnected() || !p.IsAlive() || d is null) return;
    int id=p.entindex();
    if(id<1 || id>32) return;
    if(ExternalTint(p,d))
    {
        if(selfLayer[id].IsValid()) DropTint(id,false);
        d.waitingTint=true;
        d.resumeTint=g_Engine.time+0.35f;
        d.seenStyle=-1;
        return;
    }
    if(d.waitingTint)
    {
        if(g_Engine.time<d.resumeTint) return;
        d.waitingTint=false;
        if(!MatchesBody(p,d)) d.bodyOwned=false;
    }
    if(d.bodyOwned && !MatchesBody(p,d))
    {
        d.bodyOwned=false;
        d.seenStyle=-1;
    }
    int body=d.prestige>0?d.auraStyle:0;
    int gear=GearTint(p,d);
    if(body==0) RestoreBody(p,d);
    else if(body!=d.seenStyle || body==6)
    {
        if(!d.bodyOwned)
        {
            tintOwner[id]=EHandle(p);
            d.oldFx=p.pev.renderfx;
            d.oldAmt=p.pev.renderamt;
            d.oldColor=p.pev.rendercolor;
            d.bodyOwned=true;
        }
        p.pev.renderfx=kRenderFxGlowShell;
        p.pev.renderamt=4;
        d.lastTint=TintColor(body);
        p.pev.rendercolor=d.lastTint;
    }
    d.seenStyle=body;
    if(gear==0 && body==0)
    {
        if(selfLayer[id].IsValid()) DropTint(id,false);
        return;
    }
    // Individual override for the owner's camera only. Never put weapon RGB on the global player.
    CBaseEntity@ layer=selfLayer[id].GetEntity();
    string name="__pxp41_self_"+id;
    if(layer is null)
    {
        if(g_Engine.time<d.retryLayer || g_EngineFuncs.NumberOfEntities()+2>=g_Engine.maxEntities*0.8f)
        {RestoreBody(p,d); d.seenStyle=-1;return;}
        d.retryLayer=g_Engine.time+2;
        dictionary keys;
        keys["target"]=name;
        keys["spawnflags"]="68"; // activator as viewer, preserve render mode
        @layer=g_EntityFuncs.CreateEntity("env_render_individual",keys,true);
        if(layer is null){RestoreBody(p,d);d.seenStyle=-1;return;}
        selfLayer[id]=EHandle(layer);
        d.seenGear=-1;
    }
    if(gear==d.seenGear && (gear<6 || gear>=9)) return;
    layer.pev.renderfx=gear==0?kRenderFxNone:kRenderFxGlowShell;
    layer.pev.renderamt=gear==0?255:4;
    layer.pev.rendercolor=gear==0?g_vecZero:TintColor(gear);
    // Resolve a unique target only during the synchronous Use, never across a timer.
    string_t old=p.pev.targetname;
    p.pev.targetname=layer.pev.target;
    layer.Use(p,p,USE_ON,0.0f);
    p.pev.targetname=old;
    d.seenGear=gear;
}
string GearLabel(XPProfile@ d)
{
    return d.gearStyle==1?"按觉醒品质":(d.gearStyle==2?"仅五觉RGB":"关");
}

void ApplyPlayerPassives(CBasePlayer@ p, XPProfile@ d, bool refillOnSpawn)
{
    if (p is null || d is null || !p.IsConnected() || !p.IsAlive()) return;
    d.collection=XPValue(p,"$i_wma_until")>int(g_Engine.time*10)?XPValue(p,"$i_wma_total"):0;
    float maxH = GetMaxHP(d);
    float maxA = GetMaxAP(d);
    p.pev.max_health = maxH;
    if (refillOnSpawn)
    {
        if (p.pev.health < maxH) p.pev.health = maxH;
        if (p.pev.armorvalue < maxA) p.pev.armorvalue = maxA;
    }
    else
    {
        if (p.pev.health > maxH) p.pev.health = maxH;
    }

    bool lowG = HasSkill(d, SK_LOWGRAV);
    p.pev.gravity = lowG ? 0.72f : 1.0f;

    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv !is null)
    {
        kv.SetKeyvalue("$f_pxp_max_ap", maxA);
        kv.SetKeyvalue("$i_pxp_lowgrav", lowG ? 1 : 0);
    }

    ApplyAura(p, d);
}

void DelayedApplySpawnSkills(EHandle hPlr)
{
    if (!hPlr.IsValid()) return;
    CBasePlayer@ p = cast<CBasePlayer@>(hPlr.GetEntity());
    if (p is null || !p.IsConnected() || !p.IsAlive()) return;
    XPProfile@ d = GetProfile(p);
    if (d !is null) ApplyPlayerPassives(p, d, true);
}

HookReturnCode OnPlayerSpawn(CBasePlayer@ p)
{
    OnPlayerResetChain(p);
    if (p !is null && p.IsConnected())
        g_Scheduler.SetTimeout("DelayedApplySpawnSkills", 0.15f, EHandle(p));
    return HOOK_CONTINUE;
}

HookReturnCode OnPlayerResetChain(CBasePlayer@ p)
{
    if (p is null) return HOOK_CONTINUE;
    const int id = p.entindex();
    if (id >= 1 && id < int(g_profiles.length()) && g_profiles[id] !is null)
    {
        DropTint(id,true);
        g_profiles[id].rookieUntil=0;
        g_profiles[id].previewUntil=0;
        g_profiles[id].chain = 0;
        g_profiles[id].doubleJumped = false;
        g_profiles[id].airTicks = 0;
        g_profiles[id].nextHudRefresh = 0.0f;
    }
    return HOOK_CONTINUE;
}

// ==================== 转生技能特效与核心逻辑 ====================

void DrawBeamPoints(const Vector& in a, const Vector& in b, int r, int g, int bl, int width, int lifeTenths, int noise)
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
    m.WriteByte(220);
    m.WriteByte(0);
    m.End();
}

void DrawJumpRing(const Vector& in center, int r, int g, int bl)
{
    if (g_beamSpr <= 0) return;
    NetworkMessage m(MSG_PVS, NetworkMessages::SVC_TEMPENTITY, center);
    m.WriteByte(TE_BEAMCYLINDER);
    m.WriteCoord(center.x); m.WriteCoord(center.y); m.WriteCoord(center.z);
    m.WriteCoord(center.x); m.WriteCoord(center.y); m.WriteCoord(center.z + 52.0f);
    m.WriteShort(g_beamSpr);
    m.WriteByte(0);
    m.WriteByte(0);
    m.WriteByte(3);
    m.WriteByte(8);
    m.WriteByte(0);
    m.WriteByte(r); m.WriteByte(g); m.WriteByte(bl);
    m.WriteByte(200);
    m.WriteByte(0);
    m.End();
}

// 1) 空中二段跳（仅上升沿触发，与 FastMove 按住空格连跳完全兼容不误触）
HookReturnCode OnPlayerPreThink(CBasePlayer@ p, uint& out flags)
{
    if (p is null || !p.IsConnected() || !p.IsAlive()) return HOOK_CONTINUE;
    XPProfile@ d = GetProfile(p);
    if (d is null || !HasSkill(d, SK_DJUMP)) return HOOK_CONTINUE;

    const bool onGround = (p.pev.flags & FL_ONGROUND) != 0 || p.pev.waterlevel >= 2 || p.pev.movetype == MOVETYPE_FLY;
    const bool jumpDown = (p.pev.button & IN_JUMP) != 0;
    const bool jumpPressed = jumpDown && !d.jumpHeld;
    d.jumpHeld = jumpDown;

    if (onGround)
    {
        d.doubleJumped = false;
        d.airTicks = 0;
        return HOOK_CONTINUE;
    }

    ++d.airTicks;
    if (jumpPressed && !d.doubleJumped && d.airTicks >= 2)
    {
        d.doubleJumped = true;
        p.pev.velocity.z = 320.0f;
        DrawJumpRing(p.pev.origin + Vector(0, 0, -28.0f), 190, 235, 255);
        g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_BODY, "buttons/blip1.wav", 0.55f, ATTN_NORM, 0, 145);
    }
    return HOOK_CONTINUE;
}

// 2) 玩家不屈（免死锁血+击退） & 3) 异常抗性+无摔伤
// Conservative lethal estimate. Do not force a healthy armored rookie to 1 HP.
bool RookieSave(CBasePlayer@ p,XPProfile@ d,float now,DamageInfo@ info)
{
    if(now<d.rookieUntil){info.flDamage=0;return false;}
    if(now<d.rookieReady || p.pev.max_health<=0) return false;
    float loss=info.flDamage-2.0f*p.pev.armorvalue;
    if(loss<info.flDamage*0.20f) loss=info.flDamage*0.20f;
    if(loss<p.pev.health) return false;
    info.flDamage=0; p.pev.health=1;
    d.rookieUntil=now+2; d.rookieReady=now+90;
    return true;
}

HookReturnCode OnPlayerTakeDamage(DamageInfo@ info)
{
    CBasePlayer@ p = cast<CBasePlayer@>(info.pVictim);
    if (p is null || !p.IsConnected() || !p.IsAlive() || info.flDamage <= 0.0f) return HOOK_CONTINUE;

    XPProfile@ d = GetProfile(p);
    if (d is null) return HOOK_CONTINUE;

    // RollTheDice 自爆必死：跳过不屈无敌窗口、异常抗性、新手保护与不屈免死（不消耗不屈冷却）
    if (XPValue(p, "$i_sfe_true_kill") != 0)
        return HOOK_CONTINUE;

    const float now = g_Engine.time;
    d.lastHurtTime = now;

    // 处于玩家不屈 2.5 秒无敌窗口
    if (now < d.defyInvulnUntil)
    {
        info.flDamage = 0.0f;
        return HOOK_CONTINUE;
    }

    // 异常抗性 + 无摔伤
    if (HasSkill(d, SK_RESIST))
    {
        if ((info.bitsDamageType & DMG_FALL) != 0)
        {
            info.flDamage = 0.0f;
            return HOOK_CONTINUE;
        }
        const int elemMask = DMG_BURN | DMG_SLOWBURN | DMG_POISON | DMG_ACID | DMG_RADIATION | DMG_DROWN | DMG_SHOCK | 65536;
        if ((info.bitsDamageType & elemMask) != 0)
            info.flDamage *= 0.30f;
        else if ((info.bitsDamageType & DMG_BLAST) != 0)
            info.flDamage *= 0.65f;
    }

    // Farm marks only direct hostile hits. Owning Defy replaces rookie protection even on cooldown.
    int marked=XPValue(p,"$i_lf_rookie");
    if(marked>0)
    {
        p.GetCustomKeyvalues().SetKeyvalue("$i_lf_rookie",0);
        if(info.pAttacker !is null && info.pAttacker.entindex()==marked && !HasSkill(d,SK_DEFY)
            && RookieSave(p,d,now,info))
            Tell(p,"新手保护触发，2 秒内免疫常规怪物攻击，冷却 90 秒。");
    }
    // 玩家不屈：拦截致命伤害，锁 1 血 + 2.5s 无敌 + 击退周围怪 + 瞬间回 50% 生命 (CD 45s)
    if (HasSkill(d, SK_DEFY) && now >= d.defyReadyAt)
    {
        // 估算护甲吸收后的真实掉血，若可能致命则触发不屈
        float estHpLoss = (p.pev.armorvalue > 0.0f) ? (info.flDamage * 0.45f) : info.flDamage;
        if (estHpLoss >= p.pev.health - 1.0f || info.flDamage >= p.pev.health * 1.6f)
        {
            info.flDamage = 0.0f;
            d.defyInvulnUntil = now + 2.5f;
            d.defyReadyAt = now + 45.0f;
            float maxH = (p.pev.max_health > 0.0f) ? p.pev.max_health : 100.0f;
            float healTo = maxH * 0.50f;
            if (p.pev.health < healTo) p.pev.health = healTo;

            // 击退周围 220 单位贴脸敌怪
            CBaseEntity@ mob = null;
            while ((@mob = g_EntityFuncs.FindEntityInSphere(mob, p.pev.origin, 220.0f)) !is null)
            {
                if (mob.IsMonster() && !mob.IsPlayer() && mob.IsAlive() && !mob.IsPlayerAlly())
                {
                    Vector push = mob.pev.origin - p.pev.origin;
                    push.z = 0.0f;
                    float len = push.Length();
                    if (len > 1.0f) push = push * (420.0f / len);
                    push.z = 220.0f;
                    mob.pev.velocity = mob.pev.velocity + push;
                }
            }
            DrawJumpRing(p.pev.origin, 255, 210, 70);
            g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_STATIC, "buttons/bell1.wav", 0.85f, ATTN_NORM, 0, 125);
            Tell(p, "【玩家不屈】触发免死！获得 2.5 秒无敌并震退贴脸敌人（CD 45秒）");
        }
    }

    return HOOK_CONTINUE;
}

// 4) 战利品磁铁（严格白名单 + 排除地图机关 + 视线检测 + 原生 Touch，100%防卡墙/不破坏机关）
bool IsSafeMagnetPickup(const string& in cls, CBasePlayer@ p, XPProfile@ d)
{
    if (cls == "item_healthkit")
        return p.pev.health < ((p.pev.max_health > 0.0f) ? p.pev.max_health : 100.0f);
    if (cls == "item_battery")
        return p.pev.armorvalue < 100.0f;
    return cls == "ammo_9mmclip" || cls == "ammo_9mmAR" || cls == "ammo_9mmbox"
        || cls == "ammo_357" || cls == "ammo_buckshot" || cls == "ammo_556"
        || cls == "ammo_762" || cls == "ammo_crossbow" || cls == "ammo_rpgclip"
        || cls == "ammo_gaussclip" || cls == "ammo_ARgrenades" || cls == "ammo_spore";
}

void RunLootMagnet(CBasePlayer@ p, XPProfile@ d)
{
    if (!p.IsAlive() || !HasSkill(d, SK_MAGNET)) return;
    int pulled = 0;
    CBaseEntity@ e = null;
    while (pulled < 4 && (@e = g_EntityFuncs.FindEntityInSphere(e, p.pev.origin, 260.0f)) !is null)
    {
        if (e is p || e.IsMonster() || e.IsPlayer() || e.pev.owner !is null) continue;
        if ((e.pev.effects & EF_NODRAW) != 0 || e.pev.solid == SOLID_NOT) continue;
        // 严格排除一切带 targetname / target 的地图触发机关物品
        if (string(e.pev.targetname) != "" || string(e.pev.target) != "") continue;

        string cls = e.GetClassname();
        if (!IsSafeMagnetPickup(cls, p, d)) continue;

        // 严格视线检测，绝不穿墙吸取锁门/玻璃后的补给
        TraceResult tr;
        Vector itemPos = e.Center();
        g_Utility.TraceLine(p.EyePosition(), itemPos, ignore_monsters, p.edict(), tr);
        if (tr.fStartSolid != 0 || tr.flFraction < 0.98f) continue;

        // 100% 纯原生 Touch：绝不移动/删除地图实体，弹药已满时引擎自动保留原地，刷新点照常重生
        EHandle hItem(e);
        e.Touch(p);
        CBaseEntity@ after = hItem.GetEntity();
        bool consumed = (after is null) || ((after.pev.effects & EF_NODRAW) != 0) || (after.pev.solid == SOLID_NOT);
        if (consumed)
        {
            DrawBeamPoints(itemPos, p.Center(), 100, 210, 255, 8, 2, 0);
            ++pulled;
        }
    }
}

// 5) 战地天使（每25s自动原地复活 380 单位内倒地队友）
void RunFieldAngel(CBasePlayer@ p, XPProfile@ d, float now)
{
    if (!p.IsAlive() || !HasSkill(d, SK_ANGEL) || now < d.angelReadyAt) return;
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(i);
        if (q is null || q is p || !q.IsConnected() || q.IsAlive()) continue;
        if (q.pev.deadflag == 0) continue;
        if ((q.pev.origin - p.pev.origin).Length() > 380.0f) continue;

        Vector targetPos = q.pev.origin;
        DrawBeamPoints(p.Center(), targetPos + Vector(0, 0, 24.0f), 80, 255, 140, 18, 6, 12);
        q.GetObserver().RemoveDeadBody();
        q.Revive();
        XPProfile@ qd = GetProfile(q);
        float reviveHp = (qd !is null) ? GetMaxHP(qd) : 100.0f;
        q.pev.max_health = reviveHp;
        q.pev.health = reviveHp;
        g_SoundSystem.EmitSoundDyn(q.edict(), CHAN_STATIC, "items/medshot4.wav", 0.90f, ATTN_NORM, 0, PITCH_NORM);
        d.angelReadyAt = now + 25.0f;

        Tell(p, "【战地天使】已自动原地复活队友 " + string(q.pev.netname) + "！（CD 25秒）");
        Tell(q, "你已被 " + string(p.pev.netname) + " 的【战地天使】光环原地拉起！");
        return;
    }
}

// 6) 连锁闪电（每6s击杀爆出蓝色闪电链弹射周围最多4只敌怪）
void TriggerChainLightning(CBasePlayer@ p, XPProfile@ d, CBaseEntity@ originMob)
{
    if (g_internalZap || p is null || d is null || originMob is null) return;
    if (!p.IsAlive() || !HasSkill(d, SK_LIGHTNING)) return;
    const float now = g_Engine.time;
    if (now < d.lightningReadyAt) return;

    Vector center = originMob.Center();
    array<EHandle> targets;
    CBaseEntity@ e = null;
    while (targets.length() < 4 && (@e = g_EntityFuncs.FindEntityInSphere(e, center, 280.0f)) !is null)
    {
        if (e is originMob || e.IsPlayer() || !e.IsMonster() || !e.IsAlive()) continue;
        if (e.IsPlayerAlly() || e.IRelationship(p, true) <= 0) continue;
        targets.insertLast(EHandle(e));
    }
    if (targets.length() == 0) return;

    d.lightningReadyAt = now + 6.0f;
    g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_BODY, "weapons/electro4.wav", 0.70f, ATTN_NORM, 0, 115);

    g_internalZap = true;
    p.GetCustomKeyvalues().SetKeyvalue("$f_pxp_proc", g_Engine.time); // 技能伤害：WeaponMastery 不归属到手持武器
    Vector prevPos = center;
    for (uint i = 0; i < targets.length(); ++i)
    {
        CBaseEntity@ t = targets[i].GetEntity();
        if (t is null || !t.IsAlive()) continue;
        Vector nextPos = t.Center();
        DrawBeamPoints(prevPos, nextPos, 90, 185, 255, 22, 4, 35);
        float maxH = (t.pev.max_health > t.pev.health) ? t.pev.max_health : t.pev.health;
        float zapDmg = maxH * 0.20f;
        if (zapDmg < 60.0f) zapDmg = 60.0f;
        if (zapDmg > 400.0f) zapDmg = 400.0f;
        t.TakeDamage(p.pev, p.pev, zapDmg, DMG_SHOCK);
        prevPos = nextPos;
    }
    g_internalZap = false;
    p.GetCustomKeyvalues().SetKeyvalue("$f_pxp_proc", 0.0f);
}

// 7) 纳米再生（脱战 5 秒后每秒恢复 5% 最大血量与护甲，直达最高 300 上限）
void RunNanoRegen(CBasePlayer@ p, XPProfile@ d, float now)
{
    if (!p.IsAlive() || !HasSkill(d, SK_REGEN)) return;
    if (now - d.lastHurtTime < 5.0f) return;
    float maxH = GetMaxHP(d);
    float maxA = GetMaxAP(d);
    if (p.pev.health < maxH)
    {
        float nh = p.pev.health + maxH * 0.05f;
        p.pev.health = (nh > maxH) ? maxH : nh;
    }
    if (p.pev.armorvalue < maxA)
    {
        float na = p.pev.armorvalue + maxA * 0.05f;
        p.pev.armorvalue = (na > maxA) ? maxA : na;
    }
}

// 8) 战地军需官（每 8 秒给 300 单位内所有存活队友回血 +15 并补充当前手持武器备弹）
void RunFieldQuartermaster(CBasePlayer@ p, XPProfile@ d, float now)
{
    if (!p.IsAlive() || !HasSkill(d, SK_MEDIC)) return;
    int helped = 0;
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(i);
        if (q is null || q is p || !q.IsConnected() || !q.IsAlive()) continue;
        if ((q.pev.origin - p.pev.origin).Length() > 300.0f) continue;

        float qMaxH = (q.pev.max_health > 0.0f) ? q.pev.max_health : 100.0f;
        if (q.pev.health < qMaxH)
            q.pev.health = (q.pev.health + 15.0f > qMaxH) ? qMaxH : (q.pev.health + 15.0f);

        CBasePlayerWeapon@ wep = cast<CBasePlayerWeapon@>(q.m_hActiveItem.GetEntity());
        if (wep !is null && wep.m_iPrimaryAmmoType >= 0)
        {
            int ammoIdx = wep.m_iPrimaryAmmoType;
            int mx = q.GetMaxAmmo(ammoIdx);
            if (mx > 0)
            {
                int cur = q.m_rgAmmo(ammoIdx);
                int add = mx * 15 / 100;
                if (add < 5) add = 5;
                if (cur < mx)
                    q.m_rgAmmo(ammoIdx, (cur + add > mx) ? mx : (cur + add));
            }
        }
        ++helped;
    }
    if (helped > 0)
    {
        DrawJumpRing(p.pev.origin, 80, 255, 130);
        g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_BODY, "buttons/blip1.wav", 0.35f, ATTN_NORM, 0, 120);
    }
}

// 9) 殉道者 EMP（倒地瞬间爆出 350 单位蓝色电磁冲击波，击退并重创周围敌怪）
void TriggerMartyrEMP(CBasePlayer@ p, XPProfile@ d)
{
    if (g_internalZap || p is null || d is null || !HasSkill(d, SK_EMP)) return;
    Vector origin = p.pev.origin;
    DrawJumpRing(origin, 70, 180, 255);
    DrawJumpRing(origin + Vector(0, 0, 24.0f), 140, 225, 255);
    g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_STATIC, "weapons/electro4.wav", 0.90f, ATTN_NORM, 0, 95);

    g_internalZap = true;
    p.GetCustomKeyvalues().SetKeyvalue("$f_pxp_proc", g_Engine.time); // 技能伤害：WeaponMastery 不归属到手持武器
    int hits = 0;
    CBaseEntity@ mob = null;
    while ((@mob = g_EntityFuncs.FindEntityInSphere(mob, origin, 350.0f)) !is null)
    {
        if (mob.IsMonster() && !mob.IsPlayer() && mob.IsAlive() && !mob.IsPlayerAlly())
        {
            Vector push = mob.pev.origin - origin;
            push.z = 0.0f;
            float len = push.Length();
            if (len > 1.0f) push = push * (480.0f / len);
            push.z = 260.0f;
            mob.pev.velocity = mob.pev.velocity + push;

            float maxH = (mob.pev.max_health > mob.pev.health) ? mob.pev.max_health : mob.pev.health;
            float dmg = maxH * 0.25f;
            if (dmg < 80.0f) dmg = 80.0f;
            if (dmg > 500.0f) dmg = 500.0f;
            mob.TakeDamage(p.pev, p.pev, dmg, DMG_SHOCK);
            ++hits;
        }
    }
    g_internalZap = false;
    p.GetCustomKeyvalues().SetKeyvalue("$f_pxp_proc", 0.0f);
    if (hits > 0)
        Tell(p, "【殉道者EMP】倒地自爆冲击波震飞并重创了周围 " + hits + " 只敌怪！");
}

HookReturnCode OnPlayerDeath(CBasePlayer@ p, CBaseEntity@ attacker, int gib)
{
    if (p !is null)
    {
        XPProfile@ d = GetProfile(p);
        if (d !is null) TriggerMartyrEMP(p, d);
    }
    return OnPlayerResetChain(p);
}

// ==================== 武器/怪物名称与联动识别 ====================

int WeaponSkillID(const string& in name)
{
    if (name == "weapon_crowbar" || name == "weapon_pipewrench"
        || name == "weapon_dualsword" || name == "ef_dualsword"
        || name == "weapon_thanatos9" || name == "weapon_janus9" || name == "cso_aoetrigger") return 0;
    if (name == "weapon_9mmhandgun" || name == "weapon_glock" || name == "weapon_357" || name == "weapon_eagle"
        || name == "weapon_desperado" || name == "weapon_bloodhunter" || name == "bloodgrenade" || name == "bloodhunter_effect"
        || name == "weapon_gunkata" || name == "ef_gunkata" || name == "ef_gunkatablast" || name == "ef_gunkatashadow" || name == "ef_gunkataweapon") return 1;
    if (name == "weapon_9mmAR" || name == "weapon_9mmar" || name == "weapon_mp5"
        || name == "weapon_uzi" || name == "weapon_uziakimbo" || name == "weapon_crow3" || name == "weapon_ins2mp5sd") return 2;
    if (name == "weapon_m16" || name == "weapon_augex" || name == "augex_grenade"
        || name == "weapon_buffak" || name == "csoproj_buffak") return 3;
    if (name == "weapon_shotgun" || name == "weapon_skull11" || name == "skull11_yeetmag" || name == "weapon_volcano"
        || name == "weapon_ins2saiga12") return 4;
    if (name == "weapon_m249" || name == "weapon_minigun" || name == "weapon_aeolis"
        || name == "csoproj_flame" || name == "cso_dotent" || name == "weapon_m134hero") return 5;
    if (name == "weapon_sniperrifle" || name == "weapon_svdex" || name == "svd_rocket") return 6;
    if (name == "weapon_crossbow") return 7;
    if (name == "weapon_rpg" || name == "weapon_displacer" || name == "weapon_ins2pzschreck" || name == "proj_ins2pzschreck") return 8;
    if (name == "weapon_gauss" || name == "weapon_egon" || name == "weapon_shockrifle" || name == "weapon_hornetgun"
        || name == "weapon_ethereal" || name == "weapon_plasmagun" || name == "plasmaball") return 9;
    if (name == "weapon_snark" || name=="weapon_snarks") return 10;
    if(name=="weapon_saw") return 5;
    if(name=="weapon_grapple") return 11;
    if(name=="weapon_sporelauncher") return 12;
    if(name=="weapon_handgrenade") return 13;
    if(name=="weapon_satchel") return 14;
    if(name=="weapon_tripmine") return 15;
    if(name=="weapon_medkit") return 16;
    if(name=="weapon_flamethrower") return 17;
    return -1;
}

string WeaponShortName(const string& in cls)
{
    if (cls == "weapon_crowbar") return "撬棍";
    if (cls == "weapon_pipewrench") return "扳手";
    if (cls == "weapon_9mmhandgun" || cls == "weapon_glock") return "格洛克";
    if (cls == "weapon_357") return "左轮";
    if (cls == "weapon_eagle") return "沙鹰";
    if (cls == "weapon_9mmAR" || cls == "weapon_9mmar" || cls == "weapon_mp5") return "MP5";
    if (cls == "weapon_uzi") return "UZI";
    if (cls == "weapon_uziakimbo") return "双持UZI";
    if (cls == "weapon_m16") return "M16";
    if (cls == "weapon_shotgun") return "霰弹枪";
    if (cls == "weapon_m249") return "M249";
    if (cls == "weapon_minigun") return "加特林";
    if (cls == "weapon_sniperrifle") return "狙击枪";
    if (cls == "weapon_crossbow") return "弩";
    if (cls == "weapon_rpg") return "RPG";
    if (cls == "weapon_gauss") return "高斯炮";
    if (cls == "weapon_egon") return "胶子炮";
    if (cls == "weapon_shockrifle") return "电击枪";
    if (cls == "weapon_hornetgun") return "蜂巢枪";
    if (cls == "weapon_sporelauncher") return "孢子炮";
    if (cls == "weapon_handgrenade") return "手雷";
    if (cls == "weapon_satchel") return "遥控炸弹";
    if (cls == "weapon_tripmine") return "绊雷";
    if (cls == "weapon_snark") return "蛇鲨";
    if (cls == "weapon_displacer") return "传送炮";
    if (cls == "weapon_grapple") return "钩爪";
    if (cls == "weapon_dualsword" || cls == "ef_dualsword") return "幻影双剑";
    if (cls == "weapon_thanatos9") return "冥王镰刀";
    if (cls == "weapon_janus9" || cls == "cso_aoetrigger") return "雅努斯战镰";
    if (cls == "weapon_desperado") return "蟒蛇双枪";
    if (cls == "weapon_bloodhunter" || cls == "bloodgrenade" || cls == "bloodhunter_effect") return "猩红猎手";
    if (cls == "weapon_gunkata" || cls == "ef_gunkata" || cls == "ef_gunkatablast" || cls == "ef_gunkatashadow" || cls == "ef_gunkataweapon") return "枪斗术双枪";
    if (cls == "weapon_skull11" || cls == "skull11_yeetmag") return "骸骨连喷";
    if (cls == "weapon_volcano") return "火山喷";
    if (cls == "weapon_crow3") return "乌鸦冲锋枪";
    if (cls == "weapon_ethereal") return "星际重炮";
    if (cls == "weapon_plasmagun" || cls == "plasmaball") return "等离子步枪";
    if (cls == "weapon_augex" || cls == "augex_grenade") return "烈焰AUG";
    if (cls == "weapon_buffak" || cls == "csoproj_buffak") return "圣帝AK";
    if (cls == "weapon_svdex" || cls == "svd_rocket") return "英雄SVD";
    if (cls == "weapon_aeolis" || cls == "csoproj_flame" || cls == "cso_dotent") return "火神机枪";
    if (cls == "weapon_m134hero") return "英雄加特林";
    if (cls == "weapon_ins2mp5sd") return "MP5SD消音";
    if (cls == "weapon_ins2saiga12") return "赛加12连喷";
    if (cls == "weapon_ins2pzschreck" || cls == "proj_ins2pzschreck") return "铁拳火箭筒";
    return "";
}

string MobDisplayName(const string& in cls, int eliteRank)
{
    string n = "";
    if (cls == "monster_zombie") n = "僵尸";
    else if (cls == "monster_zombie_barney") n = "保安僵尸";
    else if (cls == "monster_zombie_soldier") n = "士兵僵尸";
    else if (cls == "monster_headcrab") n = "猎头蟹";
    else if (cls == "monster_babycrab") n = "幼体猎头蟹";
    else if (cls == "monster_houndeye") n = "猎犬";
    else if (cls == "monster_alien_slave") n = "弗地冈人";
    else if (cls == "monster_human_grunt" || cls == "monster_human_grunt_ally") n = "陆战队员";
    else if (cls == "monster_hwgrunt") n = "重装机枪兵";
    else if (cls == "monster_human_assassin") n = "女刺客";
    else if (cls == "monster_male_assassin") n = "男刺客";
    else if (cls == "monster_alien_grunt") n = "异形步兵";
    else if (cls == "monster_alien_controller") n = "异形控制者";
    else if (cls == "monster_shocktrooper") n = "电击兵";
    else if (cls == "monster_pitdrone") n = "坑道兽";
    else if (cls == "monster_bullchicken") n = "牛鱿";
    else if (cls == "monster_gonome") n = "变异僵尸";
    else if (cls == "monster_gargantua") n = "巨兽";
    else if (cls == "monster_babygarg") n = "幼年巨兽";
    else if (cls == "monster_barnacle") n = "藤壶怪";
    else if (cls == "monster_ichthyosaur") n = "鱼龙";
    else if (cls == "monster_apache") n = "武装直升机";
    else if (cls == "monster_osprey") n = "鱼鹰运输机";
    else if (cls == "monster_turret" || cls == "monster_miniturret" || cls == "monster_sentry") n = "机枪塔";
    else if (cls == "monster_bigmomma") n = "蟹母";
    else if (cls == "monster_nihilanth") n = "尼赫伦斯";
    else if (cls == "monster_tentacle") n = "触手怪";
    else if (cls == "monster_voltigore") n = "电弧兽";
    else if (cls == "monster_babyvoltigore") n = "幼年电弧兽";
    else if (cls == "monster_kingpin") n = "异形领主";
    else if (cls == "monster_stukabat") n = "异形蝠";
    else if (cls == "monster_pitworm" || cls == "monster_pitworm_up") n = "深渊蠕虫";
    else if (cls == "monster_geneworm") n = "基因蠕虫";
    else if (cls == "monster_robogrunt") n = "机械陆战队";
    else if (cls == "monster_bodyguard") n = "警卫";
    else if (cls.Length() > 8 && cls.SubString(0, 8) == "monster_") n = cls.SubString(8);
    else n = cls;

    if (eliteRank == 6) return "世界BOSS·" + n;
    if (eliteRank == 5) return "神话·" + n;
    if (eliteRank == 4) return "传说·" + n;
    if (eliteRank == 3) return "史诗·" + n;
    if (eliteRank == 2) return "稀有·" + n;
    if (eliteRank == 1) return "精英·" + n;
    return n;
}

string WeaponShortNameEn(const string& in cls)
{
    if (cls == "weapon_crowbar") return "Crowbar";
    if (cls == "weapon_pipewrench") return "Wrench";
    if (cls == "weapon_9mmhandgun" || cls == "weapon_glock") return "Glock";
    if (cls == "weapon_357") return "357";
    if (cls == "weapon_eagle") return "Eagle";
    if (cls == "weapon_9mmAR" || cls == "weapon_9mmar" || cls == "weapon_mp5") return "MP5";
    if (cls == "weapon_uzi") return "UZI";
    if (cls == "weapon_uziakimbo") return "DualUZI";
    if (cls == "weapon_m16") return "M16";
    if (cls == "weapon_shotgun") return "Shotgun";
    if (cls == "weapon_m249") return "M249";
    if (cls == "weapon_minigun") return "Minigun";
    if (cls == "weapon_sniperrifle") return "Sniper";
    if (cls == "weapon_crossbow") return "Crossbow";
    if (cls == "weapon_rpg") return "RPG";
    if (cls == "weapon_gauss") return "Gauss";
    if (cls == "weapon_egon") return "Egon";
    if (cls == "weapon_shockrifle") return "Shock";
    if (cls == "weapon_hornetgun") return "Hornet";
    if (cls == "weapon_sporelauncher") return "Spore";
    if (cls == "weapon_handgrenade") return "Grenade";
    if (cls == "weapon_satchel") return "Satchel";
    if (cls == "weapon_tripmine") return "Tripmine";
    if (cls == "weapon_snark") return "Snark";
    if (cls == "weapon_displacer") return "Displacer";
    if (cls == "weapon_grapple") return "Grapple";
    return "";
}

string MobDisplayNameEn(const string& in cls, int eliteRank)
{
    string n = "";
    if (cls == "monster_zombie") n = "Zombie";
    else if (cls == "monster_zombie_barney") n = "BarneyZombie";
    else if (cls == "monster_zombie_soldier") n = "SoldierZombie";
    else if (cls == "monster_headcrab") n = "Headcrab";
    else if (cls == "monster_babycrab") n = "Babycrab";
    else if (cls == "monster_houndeye") n = "Houndeye";
    else if (cls == "monster_alien_slave") n = "Vortigaunt";
    else if (cls == "monster_human_grunt" || cls == "monster_human_grunt_ally") n = "Grunt";
    else if (cls == "monster_hwgrunt") n = "HWGrunt";
    else if (cls == "monster_human_assassin") n = "Assassin";
    else if (cls == "monster_male_assassin") n = "MaleAssassin";
    else if (cls == "monster_alien_grunt") n = "AlienGrunt";
    else if (cls == "monster_alien_controller") n = "Controller";
    else if (cls == "monster_shocktrooper") n = "ShockTrooper";
    else if (cls == "monster_pitdrone") n = "PitDrone";
    else if (cls == "monster_bullchicken") n = "Bullsquid";
    else if (cls == "monster_gonome") n = "Gonome";
    else if (cls == "monster_gargantua") n = "Gargantua";
    else if (cls == "monster_babygarg") n = "BabyGarg";
    else if (cls == "monster_barnacle") n = "Barnacle";
    else if (cls == "monster_ichthyosaur") n = "Ichthyosaur";
    else if (cls == "monster_apache") n = "Apache";
    else if (cls == "monster_osprey") n = "Osprey";
    else if (cls == "monster_turret" || cls == "monster_miniturret" || cls == "monster_sentry") n = "Turret";
    else if (cls == "monster_bigmomma") n = "Gonarch";
    else if (cls == "monster_nihilanth") n = "Nihilanth";
    else if (cls == "monster_tentacle") n = "Tentacle";
    else if (cls == "monster_voltigore") n = "Voltigore";
    else if (cls == "monster_babyvoltigore") n = "BabyVoltigore";
    else if (cls == "monster_kingpin") n = "Kingpin";
    else if (cls == "monster_stukabat") n = "Stukabat";
    else if (cls == "monster_pitworm" || cls == "monster_pitworm_up") n = "PitWorm";
    else if (cls == "monster_geneworm") n = "GeneWorm";
    else if (cls == "monster_robogrunt") n = "RoboGrunt";
    else if (cls == "monster_bodyguard") n = "Bodyguard";
    else if (cls.Length() > 8 && cls.SubString(0, 8) == "monster_") n = cls.SubString(8);
    else n = cls;

    if (eliteRank == 6) return "[WORLD] " + n;
    if (eliteRank == 5) return "[MYTHIC] " + n;
    if (eliteRank == 4) return "[LEGEND] " + n;
    if (eliteRank == 3) return "[EPIC] " + n;
    if (eliteRank == 2) return "[RARE] " + n;
    if (eliteRank == 1) return "[ELITE] " + n;
    return n;
}

string KillMethodEn(HitRecord@ r, CBasePlayer@ p, int wmSkill, bool isHeadshot, bool isMelee)
{
    string inf = (r !is null) ? r.inflictorCls : "";
    string wep = (r !is null) ? r.weaponCls : "";
    int bits = (r !is null) ? r.dmgBits : 0;
    if (wep.IsEmpty() && p !is null)
    {
        CBaseEntity@ gun = p.m_hActiveItem.GetEntity();
        if (gun !is null) wep = gun.GetClassname();
    }
    if (inf == "rpg_rocket") return "RPG";
    if (inf == "crossbow_bolt") return isHeadshot ? "HS Crossbow" : "Crossbow";
    if (inf == "grenade" || inf == "monster_satchel" || inf == "monster_tripmine")
        return (inf == "grenade" && wep == "weapon_m16") ? "M16 GL" : "Blast";
    if (inf == "displacer_portal" || inf == "displacer_ball") return "Displacer";
    if (inf == "grapple_tip") return "Grapple";
    if (inf == "spore" || inf == "sporegrenade") return "Spore";
    if (inf == "shock_beam") return "Shock";
    if (inf == "hornet") return "Hornet";
    if (inf == "monster_snark" || inf == "wm_snark") return "Snark";
    if (WeaponSkillID(inf) >= 0) wep = inf;
    string wName = WeaponShortNameEn(wep);
    if (wep == "weapon_crossbow" && (bits & DMG_BLAST) != 0) return "Crossbow Blast";
    if (isMelee) return wName.IsEmpty() ? "Melee" : ("Melee " + wName);
    if (isHeadshot) return wName.IsEmpty() ? "HS" : ("HS " + wName);
    if ((bits & DMG_BLAST) != 0) return wName.IsEmpty() ? "Blast" : (wName + " Blast");
    if ((bits & DMG_ENERGYBEAM) != 0) return wName.IsEmpty() ? "Energy" : wName;
    if ((bits & (DMG_BURN | DMG_SLOWBURN)) != 0) return "Burn";
    if (wmSkill == 3 && wep == "weapon_m16") return "M16 GL";
    return wName.IsEmpty() ? "Kill" : wName;
}

string AsciiOnlyXP(const string& in s)
{
    string o = "";
    for (uint i = 0; i < s.Length(); ++i)
    {
        uint8 c = s[i];
        if (c >= 32 && c <= 126) o += s.SubString(i, 1);
    }
    return o;
}

// 优先读取 LightFarm 写入的真实品质 $i_lf_rank (1~6)，缺失时回退识别发光色:
// 1绿精英 / 2蓝稀有 / 3紫史诗 / 4橙传说 / 5粉神话 / 6红世界BOSS
int LightFarmEliteRank(CBaseEntity@ m)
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
    if (r >= 240.0f && g <= 10.0f && b <= 10.0f) return 6;               // 世界BOSS (255,0,0)
    if (r >= 240.0f && g <= 70.0f && b >= 90.0f && b <= 140.0f) return 5; // 神话 (255,45,115)
    if (r >= 240.0f && g >= 120.0f && g <= 170.0f && b <= 60.0f) return 4; // 传说 (255,145,20)
    if (r >= 170.0f && b >= 220.0f && g <= 100.0f) return 3;               // 史诗 (195,65,255)
    if (b >= 220.0f && r <= 100.0f && g >= 110.0f && g <= 180.0f) return 2;// 稀有 (45,145,255)
    if (g >= 200.0f && r <= 100.0f) return 1;                              // 精英 (45,230,125)
    return 1; // 其他发光精英默认按精英算
}

float EliteRankMultiplier(int rank)
{
    if (rank == 6) return 20.0f; // 世界BOSS 20.0x
    if (rank == 5) return 12.0f; // 神话 12.0x
    if (rank == 4) return 6.0f; // 传说 6.0x
    if (rank == 3) return 4.0f; // 史诗 4.0x
    if (rank == 2) return 2.5f; // 稀有 2.5x
    if (rank == 1) return 1.5f; // 精英 1.5x
    return 1.0f;
}

// ==================== 伤害与击杀挂钩 ====================

HookReturnCode OnMonsterDamage(DamageInfo@ hit)
{
    CBaseEntity@ m = hit.pVictim;
    if (m is null || m.IsPlayer() || !m.IsAlive() || hit.flDamage <= 0.0f) return HOOK_CONTINUE;
    const int idx = m.entindex();
    if (idx < 1 || idx >= int(g_hits.length())) return HOOK_CONTINUE;

    CBasePlayer@ p = cast<CBasePlayer@>(hit.pAttacker);
    if (p is null || !p.IsConnected() || m.IsPlayerAlly() || m.IRelationship(p, true) <= 0)
        return HOOK_CONTINUE;

    HitRecord@ r = HitRecord();
    r.victim = EHandle(m);
    r.attacker = EHandle(p);
    r.time = g_Engine.time;
    r.dmgBits = hit.bitsDamageType;
    r.eliteRank = LightFarmEliteRank(m);
    r.maxHp = (m.pev.max_health > m.pev.health) ? m.pev.max_health : m.pev.health;

    CBaseMonster@ mon = cast<CBaseMonster@>(m);
    r.hitgroup = (mon !is null) ? mon.m_LastHitGroup : 0;

    CBaseEntity@ gun = p.m_hActiveItem.GetEntity();
    r.weaponCls = (gun !is null) ? gun.GetClassname() : "";
    r.inflictorCls = (hit.pInflictor !is null) ? hit.pInflictor.GetClassname() : "";

    @g_hits[idx] = r;

    // 桥接：只对已激活 SvenDivision.dll 的攻击者发送节流后的最终伤害飘字与命中血条
    if (SdivEmit::IsActive(p))
    {
        XPProfile@ dp = GetProfile(p);
        if (dp !is null)
        {
            const float now = g_Engine.time;
            // WM 5 batches post-health samples. Fall back to legacy pops only
            // if no live WM 5 producer exists. Keep the independent target bar.
            bool feedback=XPValue(p,"$i_wma_until")>int(now*10) && XPValue(p,"$i_wma_feedback")!=0;
            if (!feedback && now >= dp.sdivNextDmgAt)
            {
                dp.sdivNextDmgAt = now + 0.06f;
                int dFlags = SdivEmit::DMG_NORMAL;
                if (r.hitgroup == 1) dFlags |= SdivEmit::DMG_HEADSHOT;
                if (hit.flDamage >= 150.0f || r.hitgroup == 1) dFlags |= SdivEmit::DMG_HEAVY;
                if (m.pev.health - hit.flDamage <= 0.0f) dFlags |= SdivEmit::DMG_KILL;
                SdivEmit::SendDamagePop(p, m.Center() + Vector(0, 0, 12.0f), int(hit.flDamage + 0.5f), dFlags);
            }
            if (now >= dp.sdivNextHitAt)
            {
                dp.sdivNextHitAt = now + 0.15f;
                int hFlags = (m.pev.health - hit.flDamage <= 0.0f) ? SdivEmit::HIT_DEAD : 0;
                string affix = (r.eliteRank == 6) ? "[世界BOSS]" : ((r.eliteRank == 5) ? "[神话]" : ((r.eliteRank == 4) ? "[传说]" : ((r.eliteRank == 3) ? "[史诗]" : ((r.eliteRank == 2) ? "[稀有]" : ((r.eliteRank == 1) ? "[精英]" : "")))));
                int curHp = int((m.pev.health > 0.0f) ? m.pev.health : 0.0f);
                int mxHp = int((r.maxHp > 0.0f) ? r.maxHp : 1.0f);
                SdivEmit::SendHit(p, 0, 1, hFlags, affix, MobDisplayName(m.GetClassname(), 0), curHp, mxHp, int(hit.flDamage + 0.5f), "");
            }
        }
    }
    return HOOK_CONTINUE;
}

void DetermineKillMethod(HitRecord@ r, CBasePlayer@ p, string& out method, int& out wmSkill, bool& out isHeadshot, bool& out isMelee)
{
    isHeadshot = false;
    isMelee = false;
    wmSkill = -1;

    string inf = (r !is null) ? r.inflictorCls : "";
    string wep = (r !is null) ? r.weaponCls : "";
    int bits = (r !is null) ? r.dmgBits : 0;
    int hg   = (r !is null) ? r.hitgroup : 0;

    if (wep.IsEmpty() && p !is null)
    {
        CBaseEntity@ gun = p.m_hActiveItem.GetEntity();
        if (gun !is null) wep = gun.GetClassname();
    }

    // 先判断明确投射物
    if (inf == "rpg_rocket")
    {
        wmSkill = 8;
        method = "RPG轰杀";
        return;
    }
    if (inf == "crossbow_bolt")
    {
        wmSkill = 7;
        method = (hg == 1) ? "爆头·弩" : "弩箭击杀";
        isHeadshot = (hg == 1);
        return;
    }
    if (inf == "grenade" || inf == "monster_satchel" || inf == "monster_tripmine")
    {
        method = (inf=="grenade" && wep == "weapon_m16") ? "M16榴弹" : "爆炸击杀";
        wmSkill=inf=="monster_satchel"?14:(inf=="monster_tripmine"?15:(wep=="weapon_m16"?3:13));
        return;
    }
    if(inf=="displacer_portal" || inf=="displacer_ball"){wmSkill=8;method="传送炮";return;}
    if(inf=="grapple_tip"){wmSkill=11;method="抓钩";return;}
    if (inf == "spore" || inf=="sporegrenade")
    {
        wmSkill=12;
        method = "孢子炮";
        return;
    }
    if (inf == "shock_beam")
    {
        wmSkill = 9;
        method = "电击枪";
        return;
    }
    if (inf == "hornet")
    {
        wmSkill = 9;
        method = "蜂巢枪";
        return;
    }
    if (inf == "monster_snark" || inf=="wm_snark")
    {
        wmSkill = 10;
        method = "蛇鲨咬杀";
        return;
    }

    if(WeaponSkillID(inf)>=0) wep=inf;
    wmSkill = WeaponSkillID(wep);
    string wName = WeaponShortName(wep);

    // WeaponMastery 2.0 爆炸弩（直接主射 DMG_BLAST）
    if (wep == "weapon_crossbow" && (bits & DMG_BLAST) != 0)
    {
        method = "弩箭爆炸";
        return;
    }

    if ((bits & DMG_CLUB) != 0 || wmSkill == 0)
    {
        isMelee = true;
        method = "近战·" + (wName.IsEmpty() ? "处决" : wName);
        return;
    }

    if (hg == 1 && (bits & DMG_BULLET) != 0)
    {
        isHeadshot = true;
        method = "爆头·" + (wName.IsEmpty() ? "射杀" : wName);
        return;
    }

    if ((bits & DMG_BLAST) != 0)
    {
        method = wName.IsEmpty() ? "爆炸击杀" : (wName + "爆炸");
        return;
    }
    if ((bits & DMG_ENERGYBEAM) != 0)
    {
        method = wName.IsEmpty() ? "能量击杀" : wName;
        return;
    }
    if ((bits & (DMG_BURN | DMG_SLOWBURN)) != 0)
    {
        method = "灼烧击杀";
        return;
    }

    method = wName.IsEmpty() ? "击杀" : wName;
}

void GrantXP(CBasePlayer@ p, XPProfile@ d, int amount, bool silentLevelChat)
{
    if (p is null || d is null || amount <= 0) return;
    d.xp += amount;
    d.dirty = true;

    int leveled = 0;
    while (d.xp >= NeedXP(d.level))
    {
        d.xp -= NeedXP(d.level);
        ++d.level;
        ++leveled;
    }

    if (leveled > 0)
    {
        if (g_Engine.time >= d.nextLevelSfx)
        {
            d.nextLevelSfx = g_Engine.time + 0.35f;
            g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_STATIC, "buttons/blip2.wav", 0.45f, ATTN_NORM, 0, 115);
        }
        if (!silentLevelChat)
        {
            string tag = FormatLevelTag(d.prestige, d.level);
            if (d.level >= PRESTIGE_STEP + 1 && d.level - leveled < PRESTIGE_STEP + 1)
                Tell(p, "恭喜升至 " + tag + "！已满足转生条件，输入 !xp 可执行转生！");
            else if (leveled >= 2 || (d.level % 5 == 0))
                Tell(p, "等级提升至 " + tag + "！（本级需 " + NeedXP(d.level) + " XP）");
        }
    }
    d.nextHudRefresh = 0.0f;
}

// 漏斗分流：基础部分立刻到账，超额爆发经验进入持久化漏斗蓄水池匀速释放
void AddXPWithFunnel(CBasePlayer@ p, XPProfile@ d, int totalGained)
{
    if (p is null || d is null || totalGained <= 0) return;

    if (!IsXpFunnelEnabled())
    {
        GrantXP(p, d, totalGained, false);
        if (totalGained >= 5000 && g_Engine.time >= d.nextBurstSave)
        {
            d.nextBurstSave = g_Engine.time + 3.0f;
            SaveProfile(d);
        }
        return;
    }

    int directCap = NeedXP(d.level) / 2;
    if (directCap < 200) directCap = 200;

    int direct = (totalGained <= directCap) ? totalGained : directCap;
    int overflow = totalGained - direct;

    GrantXP(p, d, direct, false);

    if (overflow > 0)
    {
        if (d.pool > POOL_MAX - overflow) d.pool = POOL_MAX;
        else d.pool += overflow;
        d.dirty = true;

        // 大额经验爆发时每 3 秒自动立即落盘一次，防止突发断电/掉线丢池子经验
        if (totalGained >= 5000 && g_Engine.time >= d.nextBurstSave)
        {
            d.nextBurstSave = g_Engine.time + 3.0f;
            SaveProfile(d);
        }
    }
}

// Tab 计分板安全加分（防 GoldSrc 16位 short 超过 32767 翻转成负数）
void AddFragsSafe(CBasePlayer@ p, float add)
{
    if (p is null || add <= 0.0f) return;
    if (p.pev.frags >= SCORE_MAX) return;
    float next = p.pev.frags + add;
    p.pev.frags = (next > SCORE_MAX) ? SCORE_MAX : next;
}

// 得分漏斗分流：基础部分立刻上 Tab 计分板，超额连杀得分进入得分漏斗匀速增长
void AddScoreWithFunnel(CBasePlayer@ p, XPProfile@ d, float totalScore)
{
    if (p is null || d is null || totalScore <= 0.0f) return;
    if (p.pev.frags >= SCORE_MAX) { d.scorePool = 0.0f; return; }

    float direct = (totalScore <= SCORE_DIRECT) ? totalScore : SCORE_DIRECT;
    float overflow = totalScore - direct;
    AddFragsSafe(p, direct);

    if (overflow > 0.0f)
    {
        d.scorePool += overflow;
        float maxRemaining = SCORE_MAX - p.pev.frags;
        if (d.scorePool > maxRemaining) d.scorePool = (maxRemaining > 0.0f) ? maxRemaining : 0.0f;
    }
}

// 漏斗匀速向经验条 & Tab 计分板注入（防瞬间跳千级、防得分爆表）
void DrainPool(CBasePlayer@ p, XPProfile@ d)
{
    if (p is null || d is null) return;

    if (d.pool > 0)
    {
        if (!IsXpFunnelEnabled())
        {
            int flush = d.pool;
            d.pool = 0;
            GrantXP(p, d, flush, false);
            d.dirty = true;
        }
        else
        {
            const int need = NeedXP(d.level);
            int pour = int(float(need) * 0.12f);
            if (d.pool > need * 100) pour = int(float(need) * 0.50f);
            else if (d.pool > need * 20) pour = int(float(need) * 0.25f);
            if (pour < 50) pour = 50;
            if (pour > d.pool) pour = d.pool;

            d.pool -= pour;
            GrantXP(p, d, pour, false);
            d.dirty = true;
        }
    }

    if (d.scorePool > 0.0f)
    {
        if (p.pev.frags >= SCORE_MAX)
        {
            d.scorePool = 0.0f;
            return;
        }
        // 每 0.2s 匀速注入 2~8 分（每秒 10~40 分），蓄水池大时平滑加速
        float sPour = 2.0f;
        if (d.scorePool > 400.0f) sPour = 8.0f;
        else if (d.scorePool > 120.0f) sPour = 4.0f;
        if (sPour > d.scorePool) sPour = d.scorePool;

        d.scorePool -= sPour;
        AddFragsSafe(p, sPour);
    }
}

HookReturnCode OnMonsterKilled(CBaseMonster@ m, CBaseEntity@ attacker, int gib)
{
    if (m is null || m.IsPlayer()) return HOOK_CONTINUE;
    CBasePlayer@ p = cast<CBasePlayer@>(attacker);
    if (p is null || !p.IsConnected() || m.IsPlayerAlly() || m.IRelationship(p, true) <= 0)
        return HOOK_CONTINUE;

    CBaseEntity@ victim = m;
    // 防止碎尸多次回调重复发经验
    for (uint i = 0; i < g_recentKilled.length(); ++i)
        if (g_recentKilled[i].GetEntity() is victim) return HOOK_CONTINUE;
    g_recentKilled[g_recentCursor % g_recentKilled.length()] = EHandle(m);
    ++g_recentCursor;

    XPProfile@ d = GetProfile(p);
    if (d is null) return HOOK_CONTINUE;


    HitRecord@ r = null;
    const int idx = m.entindex();
    if (idx >= 1 && idx < int(g_hits.length()))
    {
        HitRecord@ cand = g_hits[idx];
        if (cand !is null && !cand.counted && cand.victim.GetEntity() is victim
            && cand.attacker.GetEntity() is attacker && g_Engine.time - cand.time <= 0.5f)
        {
            @r = cand;
            r.counted = true;
        }
    }

    // 同步连杀计数（10 秒窗口，与 WeaponMastery 2.2 一致）
    if (p.IsAlive())
    {
        if (g_Engine.time - d.lastKillTime >= CHAIN_TIME) d.chain = 0;
        d.lastKillTime = g_Engine.time;
        ++d.chain;
        if (d.chain % 10 == 0) d.rgbStart = g_Engine.time;
        if (d.chain > d.bestChain) d.bestChain = d.chain;
    }

    const int eliteRank = (r !is null) ? r.eliteRank : LightFarmEliteRank(m);
    float maxHp = (r !is null && r.maxHp > 0.0f) ? r.maxHp : m.pev.max_health;
    if (maxHp <= 0.0f) maxHp = 60.0f;

    // 基础经验按怪物血量自动适配全部官方/三部曲/第三方图怪物
    int baseXP = 15 + int(maxHp * 0.25f);
    if (baseXP < 15) baseXP = 15;
    if (baseXP > 600) baseXP = 600;

    string method;
    int wmSkill = -1;
    bool isHeadshot = false;
    bool isMelee = false;
    DetermineKillMethod(r, p, method, wmSkill, isHeadshot, isMelee);
    int sample=LiveWM(victim,p,r);
    int mastery=0;
    if(sample>=0)
    {
        int actual=sample/101;
        if(actual!=wmSkill)
        {
            isHeadshot=false;
            isMelee=actual==0;
            method=actual==3?"M16榴弹":(actual==13?"手雷击杀":"专精击杀");
        }
        wmSkill=actual;
        mastery=sample%101;
    }
    else if(sample==-1 && wmSkill>=0 && wmSkill<WM_SKILLS)
    {
        SyncWM(d,false);
        mastery=d.wmLv[wmSkill];
    }

    float mult = StreakMultiplier(d.chain);
    if (eliteRank > 0) mult *= EliteRankMultiplier(eliteRank);
    if (isHeadshot) mult *= HEADSHOT_MULT;
    else if (isMelee) mult *= MELEE_MULT;

    if(mastery>0) mult*=1.0f+float(mastery)*WM_LV_BONUS;

    // 转生永久经验加成
    if (d.prestige > 0)
        mult *= (1.0f + float(d.prestige) * PRESTIGE_BONUS);

    // 联动 ServerFunEvents 导演事件「双倍经验狂欢」
    CBaseEntity@ ws = g_EntityFuncs.FindEntityByClassname(null, "worldspawn");
    if (ws !is null)
    {
        CustomKeyvalues@ wkv = ws.GetCustomKeyvalues();
        if (wkv !is null && wkv.HasKeyvalue("$f_sfe_xp_mult"))
        {
            float evMult = wkv.GetKeyvalue("$f_sfe_xp_mult").GetFloat();
            if (evMult > 1.05f) mult *= evMult;
        }
    }

    // 联动网页后台「经验/金币活动倍率」（整数倍，默认 2 倍）
    if (g_eventXpEnabled && g_eventXpMult > 1)
        mult *= float(g_eventXpMult);

    float rawGained = float(baseXP) * mult + 0.5f;
    int gained = (rawGained >= float(KILL_XP_SOFTCAP)) ? KILL_XP_SOFTCAP : int(rawGained);
    if (gained < 1) gained = 1;

    ++d.totalKills;
    int oldPool=d.pool, fxDirect=NeedXP(d.level)/2;
    AddXPWithFunnel(p, d, gained);
    if(p.IsAlive() && XPValue(p,"$i_wma_feedback")!=0 && XPValue(p,"$i_wma_until")>int(g_Engine.time*10))
    {
        // Include the amount actually admitted to the funnel. No new reward.
        int paid=gained;
        int direct=fxDirect;
        if(direct<200) direct=200;
        if(d.pool==POOL_MAX && gained>direct) paid=direct+(d.pool-oldPool);
        int old=XPValue(p,"$i_pxp_fx");
        if(old>=0 && old<=POOL_MAX) p.GetCustomKeyvalues().SetKeyvalue("$i_pxp_fx",(old+paid)%1000000000);
    }

    // 若玩家强化了护甲上限(>100)，击杀敌怪自动微回 +3 护甲直达当前护甲上限(最高300)
    if (d.apTier > 0 && p.IsAlive())
    {
        float maxA = GetMaxAP(d);
        float reward=3.0f*FarmRecovery(p);
        if (p.pev.armorvalue < maxA)
            p.pev.armorvalue = (p.pev.armorvalue + reward > maxA) ? maxA : (p.pev.armorvalue + reward);
    }

    // Tab 计分板连杀额外得分：沿用同一套「指数+对数」连杀倍率与漏斗匀速释放机制
    if (d.chain >= 2 || eliteRank > 0)
    {
        float baseScore = 0.8f + maxHp / 180.0f;
        if (baseScore > 5.0f) baseScore = 5.0f;
        float sMult = StreakMultiplier(d.chain);
        if (eliteRank > 0) sMult *= EliteRankMultiplier(eliteRank);
        if (isHeadshot) sMult *= 1.25f;
        // 减去 1.0 倍基础分（引擎原版已发），只追加连杀/精英额外增益分
        float bonusScore = baseScore * (sMult - 1.0f);
        if (bonusScore > SCORE_KILL_CAP) bonusScore = SCORE_KILL_CAP;
        if (bonusScore > 0.0f) AddScoreWithFunnel(p, d, bonusScore);
    }

    // 记录最近 6 条击杀明细（纯 ASCII 供原版 HudMessage 通道 1 渲染，避免无 MetaHook 问号）
    string mobName = MobDisplayName(m.GetClassname(), eliteRank);
    string mobNameEn = AsciiOnlyXP(MobDisplayNameEn(m.GetClassname(), eliteRank));
    string methodEn = KillMethodEn(r, p, wmSkill, isHeadshot, isMelee);
    if (sample >= 0 && method == "M16榴弹") methodEn = "M16 GL";
    else if (sample >= 0 && method == "手雷击杀") methodEn = "Grenade";
    else if (sample >= 0 && method == "专精击杀") methodEn = "Mastery";
    string entry = mobNameEn + " [" + methodEn + "] +" + gained + " XP";
    if (d.chain >= 2)
        entry += " (x" + FormatMult(StreakMultiplier(d.chain)) + ")";

    d.recentKills.insertAt(0, entry);
    if (int(d.recentKills.length()) > MAX_RECENT_LOG)
        d.recentKills.resize(MAX_RECENT_LOG);

    // 桥接：发送连杀击杀明细 KILL 与实时 XP 增量
    if (SdivEmit::IsActive(p))
    {
        ++d.sdivKillSeq;
        string tags = method;
        if (isHeadshot) tags += "/爆头";
        else if (isMelee) tags += "/近战";
        if (eliteRank > 0) tags += "/精英" + eliteRank;
        SdivEmit::SendKill(p, d.sdivKillSeq, mobName, tags, gained);
    }

    // 触发转生技能「连锁闪电」
    TriggerChainLightning(p, d, m);

    // 立即刷新 HUD
    DrawPlayerHUD(p, d);
    return HOOK_CONTINUE;
}

// ==================== 左上角 HUD 渲染（通道 1 + 通道 2 · 与 WeaponMastery 2.2 彩虹联动） ====================

int Rainbow(int x)
{
    if (x < 180) return 255;
    if (x < 360) return 435 - x;
    if (x < 720) return 75;
    if (x < 900) return x - 645;
    return 255;
}

void DrawPlayerHUD(CBasePlayer@ p, XPProfile@ d)
{
    if (p is null || d is null || !p.IsConnected()) return;

    const int chain = LiveChain(d);
    if (chain == 0 && d.chain > 0) d.chain = 0;

    // 桥接模式：装有 SvenDivision.dll 的玩家跳过文字通道 1（仅首次切换时清屏一次），改走结构化 XP/STK 包
    const bool sdivOn = SdivEmit::IsActive(p);
    if (sdivOn)
    {
        if (!d.sdivWasActive)
        {
            ClearHudChannel(p, HUD_CH_LEVEL);
            d.sdivWasActive = true;
            d.sdivNextHudAt = 0.0f;
            d.sdivLastLv = d.level;
            d.sdivLastXP = d.xp;
            d.sdivLastPres = d.prestige;
        }
        const float now = g_Engine.time;
        if (now >= d.sdivNextHudAt)
        {
            d.sdivNextHudAt = now + 0.25f;
            const int need = NeedXP(d.level);
            int delta = (d.sdivLastXP >= 0 && d.xp > d.sdivLastXP && d.level == d.sdivLastLv) ? (d.xp - d.sdivLastXP) : 0;
            int lvUp = (d.sdivLastLv > 0 && d.level > d.sdivLastLv && d.prestige == d.sdivLastPres) ? (d.level - d.sdivLastLv) : 0;
            string badge = (d.level >= PRESTIGE_STEP + 1) ? "可转生!xp" : ((d.prestige > 0) ? ("+" + (d.prestige * 15) + "%XP") : "");
            if (d.pool > 0) badge = (badge.IsEmpty() ? "" : badge + " ") + "漏斗+" + d.pool;
            SdivEmit::SendXp(p, d.prestige, d.level, d.xp, need, delta, lvUp, badge);
            d.sdivLastLv = d.level;
            d.sdivLastXP = d.xp;
            d.sdivLastPres = d.prestige;

            if (chain >= 1)
            {
                float remain = CHAIN_TIME - (now - d.lastKillTime);
                if (remain < 0.0f) remain = 0.0f;
                int tier = (chain >= 50) ? 4 : ((chain >= 25) ? 3 : ((chain >= 10) ? 2 : ((chain >= 3) ? 1 : 0)));
                string tName = SdivEmit::FxTitle(chain);
                if(XPValue(p,"$i_wma_until")>int(now*10) && XPValue(p,"$i_wma_feedback")!=0 && XPValue(p,"$i_wma_streak")==0)
                    tName="";
                SdivEmit::SendStreak(p, chain, tier, tName, remain, CHAIN_TIME, 0, StreakMultiplier(chain), chain >= 10 && !tName.IsEmpty());
            }
        }
        d.nextHudRefresh = g_Engine.time + 0.25f;
        return;
    }
    if (d.sdivWasActive) d.sdivWasActive = false;

    // 计算与 WeaponMastery 2.2 完全同频的 10 连杀彩虹 RGB
    uint8 rbR = 255, rbG = 255, rbB = 255;
    if (chain >= 10)
    {
        int raw = int((g_Engine.time - d.rgbStart) * 240.0f) + 90 * (chain / 10);
        int phase = raw % 1080;
        if (phase < 0) phase += 1080;
        rbR = uint8(Rainbow(phase));
        rbG = uint8(Rainbow((phase + 720) % 1080));
        rbB = uint8(Rainbow((phase + 360) % 1080));
    }

    // 通道 1: 左上角等级 + 经验条 + 近期击杀明细（合并至单通道，腾出通道 2 给右侧输出榜）
    const bool showFreshLog = d.showLog && d.recentKills.length() > 0 && (g_Engine.time - d.lastKillTime < LOG_TIMEOUT);
    string hudMsg = "";
    if (d.showBar)
    {
        const int need = NeedXP(d.level);
        int pct = (need > 0) ? int(double(d.xp) * 100.0 / double(need)) : 0;
        if (pct < 0) pct = 0;
        if (pct > 100) pct = 100;

        const int BAR_LEN = 20;
        int filled = (pct * BAR_LEN) / 100;
        string bar = "[";
        for (int i = 0; i < BAR_LEN; ++i)
            bar += (i < filled) ? "=" : "-";
        bar += "]";

        string line1 = FormatLevelTag(d.prestige, d.level)
            + "  (" + d.xp + "/" + need + " XP | " + pct + "%)";
        if (d.level >= PRESTIGE_STEP + 1)
            line1 += "  [Prestige !xp]";
        else if (d.coins > 0)
            line1 += "  [Coin:" + d.coins + " !xp]";

        string line2 = bar;
        if (d.pool > 0)
            line2 += "  Pool +" + d.pool;
        if (chain >= 2)
            line2 += "  Chain " + chain + " (x" + FormatMult(StreakMultiplier(chain)) + ")";
        else if (d.pool == 0 && d.prestige > 0)
            line2 += "  Pres XP +" + (d.prestige * 15) + "%";

        hudMsg = line1 + "\n" + line2;
    }

    if (showFreshLog)
    {
        string logBlock = "Recent Kills:";
        for (uint i = 0; i < d.recentKills.length(); ++i)
        {
            string entry = "\n" + d.recentKills[i];
            if (hudMsg.Length() + logBlock.Length() + entry.Length() + 2 > 450) break;
            logBlock += entry;
        }
        hudMsg += (hudMsg.IsEmpty() ? "" : "\n\n") + logBlock;
    }

    if (!hudMsg.IsEmpty())
    {
        HUDTextParams h1;
        h1.channel = HUD_CH_LEVEL;
        h1.x = 0.015f;
        h1.y = HUD_Y_LEVEL;
        h1.effect = 0;
        if (chain >= 10)
        {
            h1.r1 = rbR; h1.g1 = rbG; h1.b1 = rbB; // 10 连杀：与 WeaponMastery 同频彩虹流光
        }
        else if (chain >= 3)
        {
            h1.r1 = 255; h1.g1 = 205; h1.b1 = 65;  // 3~9 连杀：与 WeaponMastery 同步流光金
        }
        else if (d.showBar && d.level >= PRESTIGE_STEP + 1)
        {
            h1.r1 = 255; h1.g1 = 215; h1.b1 = 70;  // 满301可转生：金色醒目
        }
        else if (d.showBar && d.prestige > 0)
        {
            h1.r1 = 130; h1.g1 = 240; h1.b1 = 185; // 已转生：翡翠青
        }
        else if (d.showBar)
        {
            h1.r1 = 120; h1.g1 = 225; h1.b1 = 255; // 默认：战术亮蓝
        }
        else
        {
            h1.r1 = 235; h1.g1 = 240; h1.b1 = 245; // 仅击杀记录：清亮白
        }
        h1.fadeinTime  = 0.0f;
        h1.holdTime    = (chain >= 10) ? 0.40f : 1.2f;
        h1.fadeoutTime = (chain >= 10) ? 0.08f : 0.15f;
        g_PlayerFuncs.HudMessage(p, h1, hudMsg);
        d.logVisible = showFreshLog;
    }
    else if (d.logVisible)
    {
        ClearHudChannel(p, HUD_CH_LEVEL);
        d.logVisible = false;
    }

    d.nextHudRefresh = g_Engine.time + (chain >= 10 ? 0.10f : 0.50f);
}

void ClearHudChannel(CBasePlayer@ p, int channel)
{
    HUDTextParams h;
    h.channel = channel;
    h.x = 0.015f;
    h.y = HUD_Y_LEVEL;
    h.effect = 0;
    h.r1 = 255; h.g1 = 255; h.b1 = 255;
    h.fadeinTime = 0.0f;
    h.holdTime = 0.1f;
    h.fadeoutTime = 0.0f;
    g_PlayerFuncs.HudMessage(p, h, " ");
}

void SyncIn4XpSnapshot(CBasePlayer@ p, XPProfile@ d)
{
    if (p is null || d is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int flags = (d.showTag ? 1 : 0) | (d.showBar ? 2 : 0) | (d.showLog ? 4 : 0);
    kv.SetKeyvalue("$i_pxp_pres",  d.prestige);
    kv.SetKeyvalue("$i_pxp_lv",    d.level);
    kv.SetKeyvalue("$i_pxp_xp",    d.xp);
    kv.SetKeyvalue("$i_pxp_need",  NeedXP(d.level));
    kv.SetKeyvalue("$i_pxp_pool",  d.pool);
    kv.SetKeyvalue("$i_pxp_coins", d.coins);
    kv.SetKeyvalue("$i_pxp_kills", d.totalKills);
    kv.SetKeyvalue("$i_pxp_umsk",  d.unlockedMask);
    kv.SetKeyvalue("$i_pxp_emsk",  d.enabledMask);
    kv.SetKeyvalue("$i_pxp_hp",    d.hpTier);
    kv.SetKeyvalue("$i_pxp_ap",    d.apTier);
    kv.SetKeyvalue("$i_pxp_flags", flags);
    kv.SetKeyvalue("$i_pxp_aura",  d.auraStyle);
    kv.SetKeyvalue("$i_pxp_gear",  d.gearStyle);
}

void PushIn4XpAck(CBasePlayer@ p, XPProfile@ d, int code, int val)
{
    if (p is null || d is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    d.in4XpAckSeq = (d.in4XpAckSeq % 255) + 1;
    kv.SetKeyvalue("$i_pxp_ack", (d.in4XpAckSeq & 0xFF) | ((code & 0xFF) << 8) | ((val & 0xFF) << 16));
}

void In4XpPollPlayer(CBasePlayer@ p, XPProfile@ d, float now)
{
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    bool in4On = (kv.HasKeyvalue("$i_in4_active") && kv.GetKeyvalue("$i_in4_active").GetInteger() != 0);
    bool inspectOn = (kv.HasKeyvalue("$i_in4_inspect") && kv.GetKeyvalue("$i_in4_inspect").GetInteger() > 0);
    if (!in4On && !inspectOn) return;
    if (d.in4XpNextSync > now + 2.0f) d.in4XpNextSync = 0.0f;
    if (now >= d.in4XpNextSync)
    {
        d.in4XpNextSync = now + 0.35f;
        SyncIn4XpSnapshot(p, d);
    }
    if (!in4On) return;
    if (!kv.HasKeyvalue("$i_in4_xp_seq") || !kv.HasKeyvalue("$i_in4_xp_req")) return;
    int seq = kv.GetKeyvalue("$i_in4_xp_seq").GetInteger();
    if (seq <= 0 || seq == d.in4XpReqSeq) return;
    d.in4XpReqSeq = seq;
    int req = kv.GetKeyvalue("$i_in4_xp_req").GetInteger();
    kv.SetKeyvalue("$i_in4_xp_req", 0);
    int act = req & 0xF;
    int arg = (req >> 8) & 0xF;

    if (act == 1)
    {
        if (d.level < PRESTIGE_STEP + 1) { PushIn4XpAck(p, d, 1, 0); return; }
        DoPrestige(p, d);
        SyncIn4XpSnapshot(p, d);
        PushIn4XpAck(p, d, 0, d.prestige);
    }
    else if (act == 2)
    {
        if (d.hpTier >= MAX_STAT_TIER) PushIn4XpAck(p, d, 7, 0);
        else if (d.coins < 1) PushIn4XpAck(p, d, 6, 0);
        else
        {
            --d.coins; ++d.hpTier; d.dirty = true; SaveProfile(d);
            ApplyPlayerPassives(p, d, false);
            if (p.IsAlive()) { float mh = GetMaxHP(d); p.pev.health = (p.pev.health + 25.0f > mh) ? mh : (p.pev.health + 25.0f); }
            g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_STATIC, "buttons/bell1.wav", 0.80f, ATTN_NORM, 0, 120);
            DrawPlayerHUD(p, d); SyncIn4XpSnapshot(p, d); PushIn4XpAck(p, d, 2, d.hpTier);
        }
    }
    else if (act == 3)
    {
        if (d.apTier >= MAX_STAT_TIER) PushIn4XpAck(p, d, 7, 1);
        else if (d.coins < 1) PushIn4XpAck(p, d, 6, 0);
        else
        {
            --d.coins; ++d.apTier; d.dirty = true; SaveProfile(d);
            ApplyPlayerPassives(p, d, false);
            if (p.IsAlive()) { float ma = GetMaxAP(d); p.pev.armorvalue = (p.pev.armorvalue + 25.0f > ma) ? ma : (p.pev.armorvalue + 25.0f); }
            g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_STATIC, "buttons/bell1.wav", 0.80f, ATTN_NORM, 0, 125);
            DrawPlayerHUD(p, d); SyncIn4XpSnapshot(p, d); PushIn4XpAck(p, d, 3, d.apTier);
        }
    }
    else if (act == 4 && arg >= 0 && arg < SKILL_COUNT)
    {
        int bit = 1 << arg;
        if ((d.unlockedMask & bit) != 0) PushIn4XpAck(p, d, 5, arg);
        else if (d.coins < 1) PushIn4XpAck(p, d, 6, arg);
        else
        {
            --d.coins; d.unlockedMask |= bit; d.enabledMask |= bit; d.dirty = true; SaveProfile(d);
            if (arg == SK_LOWGRAV) ApplyPlayerPassives(p, d, false);
            g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_STATIC, "buttons/bell1.wav", 0.85f, ATTN_NORM, 0, 115);
            DrawPlayerHUD(p, d); SyncIn4XpSnapshot(p, d); PushIn4XpAck(p, d, 4, arg);
        }
    }
    else if (act == 5 && arg >= 0 && arg < SKILL_COUNT)
    {
        int bit = 1 << arg;
        if ((d.unlockedMask & bit) == 0) PushIn4XpAck(p, d, 10, arg);
        else
        {
            d.enabledMask ^= bit; d.dirty = true; SaveProfile(d);
            if (arg == SK_LOWGRAV) ApplyPlayerPassives(p, d, false);
            SyncIn4XpSnapshot(p, d); PushIn4XpAck(p, d, 5, arg);
        }
    }
    else if (act == 6)
    {
        if (d.prestige < 1) { PushIn4XpAck(p, d, 8, 0); return; }
        d.showTag = !d.showTag; SyncIn4XpSnapshot(p, d); PushIn4XpAck(p, d, 9, 0);
    }
    else if (act == 7)
    {
        d.showBar = !d.showBar;
        if (!d.showBar && !d.showLog) ClearHudChannel(p, HUD_CH_LEVEL); else DrawPlayerHUD(p, d);
        SyncIn4XpSnapshot(p, d); PushIn4XpAck(p, d, 9, 1);
    }
    else if (act == 8)
    {
        d.showLog = !d.showLog;
        if (!d.showBar && !d.showLog) ClearHudChannel(p, HUD_CH_LEVEL); else DrawPlayerHUD(p, d);
        SyncIn4XpSnapshot(p, d); PushIn4XpAck(p, d, 9, 2);
    }
    else if (act == 9 && arg >= 0 && arg <= 2)
    {
        d.gearStyle = arg; d.dirty = true; SaveProfile(d);
        SyncIn4XpSnapshot(p, d); PushIn4XpAck(p, d, 9, 3);
    }
    else if (act == 10 && arg >= 0 && arg <= 6)
    {
        if (arg > 0 && d.prestige < 1) { PushIn4XpAck(p, d, 8, 1); return; }
        d.auraStyle = arg; d.dirty = true; SaveProfile(d); d.nextTint = 0;
        SyncIn4XpSnapshot(p, d); PushIn4XpAck(p, d, 9, 4);
    }
    else
    {
        PushIn4XpAck(p, d, 10, 0);
    }
}

void HudTick()
{
    const float now = g_Engine.time;
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p is null || !p.IsConnected()) continue;
        XPProfile@ d = GetProfile(p);
        if (d is null) continue;
        if ((d.pool > 0 || d.scorePool > 0.0f) && now >= d.nextPoolDrain)
        {
            d.nextPoolDrain = now + FUNNEL_TICK;
            DrainPool(p, d);
        }
        if(p.IsAlive() && now>=d.nextTint)
        {
            d.nextTint=now+0.14f;
            int count=XPValue(p,"$i_wma_until")>int(now*10)?XPValue(p,"$i_wma_total"):0;
            if(count!=d.collection)
            {
                d.collection=count;
                p.pev.max_health=GetMaxHP(d);
                p.GetCustomKeyvalues().SetKeyvalue("$f_pxp_max_ap",GetMaxAP(d));
            }
            ApplyAura(p,d);
        }
        if (now >= d.nextAuraTick)
        {
            d.nextAuraTick = now + 0.25f;
            RunLootMagnet(p, d);
            RunFieldAngel(p, d, now);

            // 接收 ServerFunEvents 精英/Boss MVP 经验赏金
            CustomKeyvalues@ pkv = p.GetCustomKeyvalues();
            if (pkv !is null && pkv.HasKeyvalue("$i_sfe_xp"))
            {
                int addXp = pkv.GetKeyvalue("$i_sfe_xp").GetInteger();
                if (addXp > 0)
                {
                    pkv.SetKeyvalue("$i_sfe_xp", 0);
                    AddXPWithFunnel(p, d, addXp);
                }
            }
        }
        if (now >= d.nextRegenTick)
        {
            d.nextRegenTick = now + 1.0f;
            RunNanoRegen(p, d, now);
        }
        if (now >= d.nextMedicTick)
        {
            d.nextMedicTick = now + 8.0f;
            RunFieldQuartermaster(p, d, now);
        }
        if (now >= d.nextHudRefresh)
            DrawPlayerHUD(p, d);
        In4XpPollPlayer(p, d, now);
    }
}

// ==================== !xp 文字菜单（交互后保持打开，仅按 0 关闭；异步 SetTimeout 防段错误，统一 Open(45,0,p)） ====================

void OpenMainMenuDelayed(EHandle hPlr)
{
    if (!hPlr.IsValid() || g_mainMenu is null) return;
    CBasePlayer@ p = cast<CBasePlayer@>(hPlr.GetEntity());
    if (p !is null && p.IsConnected())
        g_mainMenu.Open(45, 0, p);
}

void OpenPrestigeMenuDelayed(EHandle hPlr)
{
    if (!hPlr.IsValid() || g_presMenu is null) return;
    CBasePlayer@ p = cast<CBasePlayer@>(hPlr.GetEntity());
    if (p !is null && p.IsConnected())
        g_presMenu.Open(45, 0, p);
}

void OpenMiscMenuDelayed(EHandle hPlr)
{
    if (!hPlr.IsValid() || g_miscMenu is null) return;
    CBasePlayer@ p = cast<CBasePlayer@>(hPlr.GetEntity());
    if (p !is null && p.IsConnected())
        g_miscMenu.Open(45, 0, p);
}

void OpenDynamicSubmenu(EHandle hPlr, int menuType)
{
    if (!hPlr.IsValid()) return;
    CBasePlayer@ p = cast<CBasePlayer@>(hPlr.GetEntity());
    if (p is null || !p.IsConnected()) return;
    XPProfile@ d = GetProfile(p);
    if (d is null) return;

    const int id = p.entindex();
    if (id < 1 || id >= int(g_plrMenus.length())) return;

    if (g_plrMenus[id] !is null)
    {
        g_plrMenus[id].Unregister();
        @g_plrMenus[id] = null;
    }

    CTextMenu@ m = null;
    if (menuType == DYN_MENU_SHOP)
    {
        @m = CTextMenu(@ShopMenuCallback);
        m.SetTitle("\\y=== 技能商店 (转生币: " + d.coins + " 枚 · 1币/项) ===\\w\n");
        for (int i = 0; i < SKILL_COUNT; ++i)
        {
            bool unlocked = (d.unlockedMask & (1 << i)) != 0;
            if (unlocked)
                m.AddItem("\\d[已解锁] " + SKILL_SHORT[i] + " (" + SKILL_BRIEF[i] + ")\\w", null);
            else
                m.AddItem("\\y[未解锁] \\w" + SKILL_SHORT[i] + " (" + SKILL_BRIEF[i] + ")", null);
        }
    }
    else if (menuType == DYN_MENU_TOG)
    {
        @m = CTextMenu(@ToggleMenuCallback);
        m.SetTitle("\\y=== 技能开关 (点击切换开/关) ===\\w\n");
        for (int i = 0; i < SKILL_COUNT; ++i)
        {
            int bit = 1 << i;
            bool unlocked = (d.unlockedMask & bit) != 0;
            bool enabled  = (d.enabledMask  & bit) != 0;
            if (!unlocked)
                m.AddItem("\\d[未解锁] " + SKILL_SHORT[i] + "\\w", null);
            else if (enabled)
                m.AddItem("\\y[开] \\w" + SKILL_SHORT[i] + " (" + SKILL_BRIEF[i] + ")", null);
            else
                m.AddItem("\\r[关] \\d" + SKILL_SHORT[i] + " (" + SKILL_BRIEF[i] + ")\\w", null);
        }
    }
    else if (menuType == DYN_MENU_STAT)
    {
        @m = CTextMenu(@StatMenuCallback);
        m.SetTitle("\\y=== 血甲强化 (转生币: " + d.coins + " 枚 · 1币+25) ===\\w\n");
        if (d.hpTier < MAX_STAT_TIER)
            m.AddItem("\\r强化血量上限 +25 \\y(" + int(GetMaxHP(d)) + "/300 · " + d.hpTier + "/8)\\w", null);
        else
            m.AddItem("\\d血量上限已满 (300/300 · 8/8)\\w", null);

        if (d.apTier < MAX_STAT_TIER)
            m.AddItem("\\w强化护甲上限 +25 \\y(" + int(GetMaxAP(d)) + "/300 · " + d.apTier + "/8)\\w", null);
        else
            m.AddItem("\\d护甲上限已满 (300/300 · 8/8)\\w", null);

        m.AddItem("\\w查看当前血甲上限与转生币", null);
        m.AddItem("\\y返回 !xp 主菜单\\w", null);
    }
    else if (menuType == DYN_MENU_COS)
    {
        @m = CTextMenu(@CosmeticMenuCallback);
        m.SetTitle("\\y=== 称号与光环 (再点当前光环可关) ===\\w\n");
        m.AddItem((d.showTag ? "\\y[开] \\w" : "\\r[关] \\d") + "聊天转生称号 "
            + (d.prestige > 0 ? PrestigeChatTitle(d.prestige) : "(需P1+)") + "\\w", null);
        m.AddItem("武器光环 ["+GearLabel(d)+"] 点击切换",null);
        for (int i = 1; i < int(AURA_NAMES.length()); ++i)
        {
            string tag = (d.auraStyle == i) ? "\\y[当前] \\w" : "\\w";
            m.AddItem(tag + AURA_NAMES[i], null);
        }
        m.AddItem("\\y返回 !xp 主菜单\\w", null);
    }

    if (m !is null)
    {
        m.Register();
        @g_plrMenus[id] = m;
        m.Open(45, 0, p);
    }
}

void OpenStatMenuDelayed(EHandle hPlr)     { OpenDynamicSubmenu(hPlr, DYN_MENU_STAT); }
void OpenShopMenuDelayed(EHandle hPlr)     { OpenDynamicSubmenu(hPlr, DYN_MENU_SHOP); }
void OpenToggleMenuDelayed(EHandle hPlr)   { OpenDynamicSubmenu(hPlr, DYN_MENU_TOG);  }
void OpenCosmeticMenuDelayed(EHandle hPlr) { OpenDynamicSubmenu(hPlr, DYN_MENU_COS);  }

void ShowMyStats(CBasePlayer@ p, XPProfile@ d)
{
    const int need = NeedXP(d.level);
    const int chain = LiveChain(d);
    string poolInfo = IsXpFunnelEnabled() ? (" | 漏斗池: +" + d.pool + " XP") : "";
    Tell(p, "当前等级: " + FormatLevelTag(d.prestige, d.level)
        + " | 经验: " + d.xp + "/" + need
        + poolInfo
        + " | 可用转生币: " + d.coins + " 枚");
    Tell(p, "血甲上限: " + int(GetMaxHP(d)) + " HP (" + d.hpTier + "/" + MAX_STAT_TIER + "档) / "
        + int(GetMaxAP(d)) + " AP (" + d.apTier + "/" + MAX_STAT_TIER + "档)"
        + " | 光环: " + AURA_NAMES[d.auraStyle]);
    Tell(p, "当前连杀: " + chain + " (×" + FormatMult(StreakMultiplier(chain))
        + ") | 本图最高连杀: " + d.bestChain
        + " | 转生经验加成: +" + (d.prestige * 15) + "%");
    string owned = "";
    for (int i = 0; i < SKILL_COUNT; ++i)
    {
        if ((d.unlockedMask & (1 << i)) != 0)
            owned += SKILL_SHORT[i] + ((d.enabledMask & (1 << i)) != 0 ? "(开) " : "(关) ");
    }
    Tell(p, "已解锁转生技能: " + (owned.IsEmpty() ? "暂无（输入 !xp 打开技能商店）" : owned));
    if (d.level >= PRESTIGE_STEP + 1)
        Tell(p, "已达到 301 级以上，可在 !xp 菜单转生为 " + FormatLevelTag(d.prestige + 1, d.level - PRESTIGE_STEP) + " 并获得 1 枚转生币！");
    else
        Tell(p, "距离下次转生 (301级) 还差 " + (PRESTIGE_STEP + 1 - d.level) + " 级。");
}

void ShowOnlineLeaderboard(CBasePlayer@ p)
{
    array<CBasePlayer@> list;
    array<int> score;
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(i);
        if (q is null || !q.IsConnected()) continue;
        XPProfile@ qd = GetProfile(q);
        if (qd is null) continue;
        list.insertLast(q);
        score.insertLast(qd.prestige * 1000000 + qd.level);
    }
    // 简单冒泡降序
    for (uint i = 0; i < list.length(); ++i)
    {
        for (uint j = i + 1; j < list.length(); ++j)
        {
            if (score[j] > score[i])
            {
                int ts = score[i]; score[i] = score[j]; score[j] = ts;
                CBasePlayer@ tp = list[i]; @list[i] = list[j]; @list[j] = tp;
            }
        }
    }
    Tell(p, "=== 本服在线玩家等级榜 ===");
    for (uint i = 0; i < list.length(); ++i)
    {
        XPProfile@ qd = GetProfile(list[i]);
        if (qd is null) continue;
        Tell(p, "#" + (i + 1) + " " + string(list[i].pev.netname) + " — "
            + FormatLevelTag(qd.prestige, qd.level) + " (累计击杀 " + qd.totalKills + ")");
    }
}

void DoPrestige(CBasePlayer@ p, XPProfile@ d)
{
    if (d.level < PRESTIGE_STEP + 1)
    {
        Tell(p, "需要达到 301 级才能转生（当前 " + FormatLevelTag(d.prestige, d.level)
            + "，还差 " + (PRESTIGE_STEP + 1 - d.level) + " 级）。");
        return;
    }

    d.level -= PRESTIGE_STEP;
    ++d.prestige;
    ++d.coins;
    d.dirty = true;
    SaveProfile(d);

    string newTag = FormatLevelTag(d.prestige, d.level);
    g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_STATIC, "buttons/bell1.wav", 0.85f, ATTN_NORM, 0, 100);
    g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK,
        "[等级] 恭喜 " + string(p.pev.netname) + " 成功完成转生，晋升为 " + newTag
        + "！（永久经验 +" + (d.prestige * 15) + "%，获赠 1 枚转生币）\n");
    Tell(p, "当前可用转生币: " + d.coins + " 枚，输入 !xp 打开【转生币技能商店】永久解锁独特技能！");
    DrawPlayerHUD(p, d);
}

int MatchSkillByLabel(const string& in label)
{
    for (int i = 0; i < SKILL_COUNT; ++i)
        if (label.Find(SKILL_SHORT[i]) != String::INVALID_INDEX) return i;
    return -1;
}

void StatMenuCallback(CTextMenu@ pMenu, CBasePlayer@ pPlayer, int iSlot, const CTextMenuItem@ pItem)
{
    if (pPlayer is null || pItem is null) return;
    XPProfile@ d = GetProfile(pPlayer);
    if (d is null) return;

    if (iSlot == 1)
    {
        if (d.hpTier >= MAX_STAT_TIER) Tell(pPlayer, "最大血量上限已满级（300 HP）！");
        else if (d.coins < 1) Tell(pPlayer, "转生币不足！每转生 1 次获赠 1 枚转生币（当前 0 枚）。");
        else
        {
            --d.coins;
            ++d.hpTier;
            d.dirty = true;
            SaveProfile(d);
            ApplyPlayerPassives(pPlayer, d, false);
            if (pPlayer.IsAlive())
            {
                float mh = GetMaxHP(d);
                pPlayer.pev.health = (pPlayer.pev.health + 25.0f > mh) ? mh : (pPlayer.pev.health + 25.0f);
            }
            g_SoundSystem.EmitSoundDyn(pPlayer.edict(), CHAN_STATIC, "buttons/bell1.wav", 0.80f, ATTN_NORM, 0, 120);
            Tell(pPlayer, "最大血量上限提升至 " + int(GetMaxHP(d)) + " HP（" + d.hpTier + "/" + MAX_STAT_TIER + "档）！剩余转生币: " + d.coins);
            DrawPlayerHUD(pPlayer, d);
        }
        g_Scheduler.SetTimeout("OpenStatMenuDelayed", 0.05f, EHandle(pPlayer));
    }
    else if (iSlot == 2)
    {
        if (d.apTier >= MAX_STAT_TIER) Tell(pPlayer, "最大护甲上限已满级（300 AP）！");
        else if (d.coins < 1) Tell(pPlayer, "转生币不足！每转生 1 次获赠 1 枚转生币（当前 0 枚）。");
        else
        {
            --d.coins;
            ++d.apTier;
            d.dirty = true;
            SaveProfile(d);
            ApplyPlayerPassives(pPlayer, d, false);
            if (pPlayer.IsAlive())
            {
                float ma = GetMaxAP(d);
                pPlayer.pev.armorvalue = (pPlayer.pev.armorvalue + 25.0f > ma) ? ma : (pPlayer.pev.armorvalue + 25.0f);
            }
            g_SoundSystem.EmitSoundDyn(pPlayer.edict(), CHAN_STATIC, "buttons/bell1.wav", 0.80f, ATTN_NORM, 0, 125);
            Tell(pPlayer, "最大护甲上限提升至 " + int(GetMaxAP(d)) + " AP（" + d.apTier + "/" + MAX_STAT_TIER + "档）！剩余转生币: " + d.coins);
            DrawPlayerHUD(pPlayer, d);
        }
        g_Scheduler.SetTimeout("OpenStatMenuDelayed", 0.05f, EHandle(pPlayer));
    }
    else if (iSlot == 3)
    {
        Tell(pPlayer, "当前上限: " + int(GetMaxHP(d)) + " HP (" + d.hpTier + "/8) | "
            + int(GetMaxAP(d)) + " AP (" + d.apTier + "/8) | 剩余转生币: " + d.coins + " 枚");
        g_Scheduler.SetTimeout("OpenStatMenuDelayed", 0.05f, EHandle(pPlayer));
    }
    else if (iSlot == 4)
    {
        g_Scheduler.SetTimeout("OpenMainMenuDelayed", 0.05f, EHandle(pPlayer));
    }
}

void CosmeticMenuCallback(CTextMenu@ pMenu, CBasePlayer@ pPlayer, int iSlot, const CTextMenuItem@ pItem)
{
    if (pPlayer is null || pItem is null) return;
    XPProfile@ d = GetProfile(pPlayer);
    if (d is null) return;

    string label = pItem.m_szName;
    if (label.Find("返回 !xp 主菜单") != String::INVALID_INDEX)
    {
        g_Scheduler.SetTimeout("OpenMainMenuDelayed", 0.05f, EHandle(pPlayer));
        return;
    }
    if(g_plrMenus[pPlayer.entindex()] !is pMenu) return;
    if(label.Find("武器光环")!=String::INVALID_INDEX)
    {
        d.gearStyle=(d.gearStyle+1)%3;
        d.dirty=true;
        SaveProfile(d);
        Tell(pPlayer,"武器光环 "+GearLabel(d));
        g_Scheduler.SetTimeout("OpenCosmeticMenuDelayed",0.05f,EHandle(pPlayer));
        return;
    }
    if (d.prestige < 1)
    {
        Tell(pPlayer, "完成至少 1 次转生 (P1+) 即可解锁尊贵聊天称号与 5 色外观光环！");
        g_Scheduler.SetTimeout("OpenCosmeticMenuDelayed", 0.05f, EHandle(pPlayer));
        return;
    }
    if (label.Find("聊天转生称号") != String::INVALID_INDEX)
    {
        d.showTag = !d.showTag;
        Tell(pPlayer, "聊天转生称号前缀 " + PrestigeChatTitle(d.prestige) + " 已" + (d.showTag ? "开启" : "关闭") + "。");
        g_Scheduler.SetTimeout("OpenCosmeticMenuDelayed", 0.05f, EHandle(pPlayer));
        return;
    }
    for (int i = 1; i < int(AURA_NAMES.length()); ++i)
    {
        if (label.Find(AURA_NAMES[i]) != String::INVALID_INDEX)
        {
            d.auraStyle = (d.auraStyle == i) ? 0 : i;
            d.dirty = true;
            SaveProfile(d);
            d.nextTint=0;
            Tell(pPlayer, "人物外观光环已切换为：【" + AURA_NAMES[d.auraStyle] + "】。");
            g_Scheduler.SetTimeout("OpenCosmeticMenuDelayed", 0.05f, EHandle(pPlayer));
            return;
        }
    }
}

void MiscMenuCallback(CTextMenu@ pMenu, CBasePlayer@ pPlayer, int iSlot, const CTextMenuItem@ pItem)
{
    if (pPlayer is null || pItem is null) return;
    XPProfile@ d = GetProfile(pPlayer);
    if (d is null) return;

    if (iSlot == 1)
    {
        ShowOnlineLeaderboard(pPlayer);
        g_Scheduler.SetTimeout("OpenMiscMenuDelayed", 0.05f, EHandle(pPlayer));
    }
    else if (iSlot == 2)
    {
        d.showBar = !d.showBar;
        if (!d.showBar && !d.showLog) ClearHudChannel(pPlayer, HUD_CH_LEVEL);
        else DrawPlayerHUD(pPlayer, d);
        Tell(pPlayer, d.showBar ? "左上角等级/经验条已开启。" : "左上角等级/经验条已隐藏。");
        g_Scheduler.SetTimeout("OpenMiscMenuDelayed", 0.05f, EHandle(pPlayer));
    }
    else if (iSlot == 3)
    {
        d.showLog = !d.showLog;
        if (!d.showBar && !d.showLog) ClearHudChannel(pPlayer, HUD_CH_LEVEL);
        else DrawPlayerHUD(pPlayer, d);
        Tell(pPlayer, d.showLog ? "下方 6 条击杀记录已开启。" : "下方 6 条击杀记录已隐藏。");
        g_Scheduler.SetTimeout("OpenMiscMenuDelayed", 0.05f, EHandle(pPlayer));
    }
    else if (iSlot == 4)
    {
        g_Scheduler.SetTimeout("OpenMainMenuDelayed", 0.05f, EHandle(pPlayer));
    }
}

void ShopMenuCallback(CTextMenu@ pMenu, CBasePlayer@ pPlayer, int iSlot, const CTextMenuItem@ pItem)
{
    if (pPlayer is null || pItem is null) return;
    XPProfile@ d = GetProfile(pPlayer);
    if (d is null) return;
    int sk = MatchSkillByLabel(pItem.m_szName);
    if (sk < 0) return;

    int bit = 1 << sk;
    if ((d.unlockedMask & bit) != 0)
        Tell(pPlayer, "【" + SKILL_SHORT[sk] + "】已解锁，无需重复购买（可在 !xp 技能开关中自由启停）。");
    else if (d.coins < 1)
        Tell(pPlayer, "转生币不足！每转生 1 次（301级起）可获得 1 枚转生币（当前可用 0 枚）。");
    else
    {
        --d.coins;
        d.unlockedMask |= bit;
        d.enabledMask  |= bit;
        d.dirty = true;
        SaveProfile(d);

        if (sk == SK_LOWGRAV) ApplyPlayerPassives(pPlayer, d, false);
        g_SoundSystem.EmitSoundDyn(pPlayer.edict(), CHAN_STATIC, "buttons/bell1.wav", 0.85f, ATTN_NORM, 0, 115);
        Tell(pPlayer, "恭喜永久解锁转生技能【" + SKILL_NAMES[sk] + "】！（剩余转生币: " + d.coins + " 枚）");
        DrawPlayerHUD(pPlayer, d);
    }
    g_Scheduler.SetTimeout("OpenShopMenuDelayed", 0.05f, EHandle(pPlayer));
}

void ToggleMenuCallback(CTextMenu@ pMenu, CBasePlayer@ pPlayer, int iSlot, const CTextMenuItem@ pItem)
{
    if (pPlayer is null || pItem is null) return;
    XPProfile@ d = GetProfile(pPlayer);
    if (d is null) return;
    int sk = MatchSkillByLabel(pItem.m_szName);
    if (sk < 0) return;

    int bit = 1 << sk;
    if ((d.unlockedMask & bit) == 0)
        Tell(pPlayer, "你尚未解锁【" + SKILL_SHORT[sk] + "】，请先去【转生币技能商店】花费 1 枚转生币解锁。");
    else
    {
        if ((d.enabledMask & bit) != 0) d.enabledMask &= ~bit;
        else d.enabledMask |= bit;
        d.dirty = true;
        SaveProfile(d);

        if (sk == SK_LOWGRAV) ApplyPlayerPassives(pPlayer, d, false);
        bool on = (d.enabledMask & bit) != 0;
        Tell(pPlayer, "转生技能【" + SKILL_SHORT[sk] + "】已" + (on ? "开启" : "关闭") + "。");
    }
    g_Scheduler.SetTimeout("OpenToggleMenuDelayed", 0.05f, EHandle(pPlayer));
}

void MainMenuCallback(CTextMenu@ pMenu, CBasePlayer@ pPlayer, int iSlot, const CTextMenuItem@ pItem)
{
    if (pPlayer is null || pItem is null) return;
    XPProfile@ d = GetProfile(pPlayer);
    if (d is null)
    {
        Tell(pPlayer, "尚未取得有效 SteamID，请稍后再试。");
        return;
    }

    if (iSlot == 1)
    {
        ShowMyStats(pPlayer, d);
        g_Scheduler.SetTimeout("OpenMainMenuDelayed", 0.05f, EHandle(pPlayer));
    }
    else if (iSlot == 2)
    {
        if (d.level >= PRESTIGE_STEP + 1)
            g_Scheduler.SetTimeout("OpenPrestigeMenuDelayed", 0.05f, EHandle(pPlayer));
        else
        {
            Tell(pPlayer, "需要达到 301 级才可转生（当前 " + FormatLevelTag(d.prestige, d.level)
                + "，还差 " + (PRESTIGE_STEP + 1 - d.level) + " 级）。");
            g_Scheduler.SetTimeout("OpenMainMenuDelayed", 0.05f, EHandle(pPlayer));
        }
    }
    else if (iSlot == 3)
    {
        g_Scheduler.SetTimeout("OpenStatMenuDelayed", 0.05f, EHandle(pPlayer));
    }
    else if (iSlot == 4)
    {
        g_Scheduler.SetTimeout("OpenShopMenuDelayed", 0.05f, EHandle(pPlayer));
    }
    else if (iSlot == 5)
    {
        g_Scheduler.SetTimeout("OpenToggleMenuDelayed", 0.05f, EHandle(pPlayer));
    }
    else if (iSlot == 6)
    {
        g_Scheduler.SetTimeout("OpenCosmeticMenuDelayed", 0.05f, EHandle(pPlayer));
    }
    else if (iSlot == 7)
    {
        g_Scheduler.SetTimeout("OpenMiscMenuDelayed", 0.05f, EHandle(pPlayer));
    }
}

void PrestigeMenuCallback(CTextMenu@ pMenu, CBasePlayer@ pPlayer, int iSlot, const CTextMenuItem@ pItem)
{
    if (pPlayer is null || pItem is null) return;
    XPProfile@ d = GetProfile(pPlayer);
    if (d is null) return;

    if (iSlot == 1)
    {
        DoPrestige(pPlayer, d);
        if (d.level >= PRESTIGE_STEP + 1)
            g_Scheduler.SetTimeout("OpenPrestigeMenuDelayed", 0.05f, EHandle(pPlayer));
        else
            g_Scheduler.SetTimeout("OpenMainMenuDelayed", 0.05f, EHandle(pPlayer));
    }
    else if (iSlot == 2)
        g_Scheduler.SetTimeout("OpenMainMenuDelayed", 0.05f, EHandle(pPlayer));
}

// ==================== !xp 聊天指令处理 ====================

string StripChatLineBreaks(const string& in s)
{
    uint start = 0;
    uint len = s.Length();
    while (start < len)
    {
        uint8 b = uint8(s[start]);
        if (b != 0x20 && b != 0x09 && b != 0x0A && b != 0x0D) break;
        ++start;
    }
    uint end = len;
    while (end > start)
    {
        uint8 b = uint8(s[end - 1]);
        if (b != 0x20 && b != 0x09 && b != 0x0A && b != 0x0D) break;
        --end;
    }
    string outStr = "";
    for (uint i = start; i < end; ++i)
    {
        uint8 b = uint8(s[i]);
        if (b == 0x0A || b == 0x0D) continue;
        outStr += s.SubString(i, 1);
    }
    return outStr;
}

string TruncateChatUtf8(const string& in s, uint maxBytes)
{
    uint len = s.Length();
    if (len <= maxBytes) return s;
    uint cut = maxBytes;
    while (cut > 0)
    {
        uint8 ch = uint8(s[cut]);
        if ((ch & 0xC0) != 0x80) break;
        --cut;
    }
    return s.SubString(0, cut);
}

HookReturnCode OnChat(SayParameters@ args)
{
    const CCommand@ cmd = args.GetArguments();
    string head = (cmd !is null && cmd.ArgC() >= 1) ? cmd[0] : "";
    head.ToLowercase();

    string raw = StripChatLineBreaks(args.GetCommand());
    if (raw.IsEmpty()) return HOOK_CONTINUE;
    uint8 firstByte = uint8(raw[0]);
    bool isXpCmd = (firstByte < 0x80) && (head == "!xp" || head == "/xp");

    // 普通发言时，为已转生玩家自动加上尊贵称号前缀（严格避开所有插件与投票指令，保留完整 UTF-8 中文）
    if (!isXpCmd)
    {
        if (args.ShouldHide) return HOOK_CONTINUE;
        string c0 = raw.SubString(0, 1);
        if (c0 == "!" || c0 == "/" || c0 == ".") return HOOK_CONTINUE;
        if (firstByte < 0x80 && (head == "rtv" || head == "rockthevote" || head == "nom" || head == "nominate"
            || head == "maplist" || head == "timeleft" || head == "nextmap" || head == "thetime"
            || head == "votes" || head == "ff"))
            return HOOK_CONTINUE;

        CBasePlayer@ sp = args.GetPlayer();
        if (sp is null || !sp.IsConnected()) return HOOK_CONTINUE;
        XPProfile@ sd = GetProfile(sp);
        if (sd !is null && (sd.prestige>0 || sd.collection>=27) && sd.showTag)
        {
            args.ShouldHide = true;
            string chatMsg = (sd.collection>=27?"[黑山之神] ":"")+(sd.prestige>0?PrestigeChatTitle(sd.prestige):"") + " " + string(sp.pev.netname) + ": " + raw;
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, TruncateChatUtf8(chatMsg, 180) + "\n");
            return HOOK_HANDLED;
        }
        return HOOK_CONTINUE;
    }

    args.ShouldHide = true;
    CBasePlayer@ p = args.GetPlayer();
    if (p is null || !p.IsConnected()) return HOOK_HANDLED;

    XPProfile@ d = GetProfile(p);
    if (d is null)
    {
        Tell(p, "未取得有效 SteamID，暂时无法读取等级存档。");
        return HOOK_HANDLED;
    }

    if (cmd.ArgC() == 1)
    {
        CustomKeyvalues@ kv = p.GetCustomKeyvalues();
        if (kv !is null && kv.HasKeyvalue("$i_in4_active") && kv.GetKeyvalue("$i_in4_active").GetInteger() != 0)
        {
            SyncIn4XpSnapshot(p, d);
            d.in4XpOpenSeq = (d.in4XpOpenSeq >= 999999999) ? 1 : (d.in4XpOpenSeq + 1);
            kv.SetKeyvalue("$i_pxp_open_seq", d.in4XpOpenSeq);
            return HOOK_HANDLED;
        }
        g_Scheduler.SetTimeout("OpenMainMenuDelayed", 0.05f, EHandle(p));
        return HOOK_HANDLED;
    }

    string sub = cmd[1];
    sub.ToLowercase();
    if (sub == "fallback" || sub == "menu" || sub == "classic")
    {
        g_Scheduler.SetTimeout("OpenMainMenuDelayed", 0.05f, EHandle(p));
        return HOOK_HANDLED;
    }
    if(sub=="version" || sub=="gear")
    {
        if(sub=="gear" && cmd.ArgC()==3 && cmd[2]=="test")
        {
            d.previewUntil=g_Engine.time+10;
            Tell(p,"仅本人预览武器RGB 10秒，不修改觉醒和存档。");
            return HOOK_HANDLED;
        }
        if(sub=="gear" && cmd.ArgC()==3 && (cmd[2]=="off" || cmd[2]=="auto" || cmd[2]=="rgb"))
        {
            d.previewUntil=0;
            d.gearStyle=cmd[2]=="off"?0:(cmd[2]=="auto"?1:2);
            d.dirty=true;
            SaveProfile(d);
        }
        Tell(p,"PlayerXP 4.2 | 人物 "+AURA_NAMES[d.auraStyle]+" | 武器 "+GearLabel(d)+" | 觉醒 "+XPValue(p,"$i_wma_rank")+" | !xp gear auto/rgb/off");
        return HOOK_HANDLED;
    }

    if (sub == "stats")
    {
        ShowMyStats(p, d);
        return HOOK_HANDLED;
    }
    if (sub == "top")
    {
        ShowOnlineLeaderboard(p);
        return HOOK_HANDLED;
    }
    if (sub == "hud")
    {
        d.showBar = !d.showBar;
        if (!d.showBar && !d.showLog) ClearHudChannel(p, HUD_CH_LEVEL);
        else DrawPlayerHUD(p, d);
        Tell(p, d.showBar ? "左上角等级/经验条已开启。" : "左上角等级/经验条已隐藏。");
        return HOOK_HANDLED;
    }
    if (sub == "log")
    {
        d.showLog = !d.showLog;
        if (!d.showBar && !d.showLog) ClearHudChannel(p, HUD_CH_LEVEL);
        else DrawPlayerHUD(p, d);
        Tell(p, d.showLog ? "下方 6 条击杀记录已开启。" : "下方 6 条击杀记录已隐藏。");
        return HOOK_HANDLED;
    }
    if (sub == "prestige" || sub == "rebirth")
    {
        if (d.level >= PRESTIGE_STEP + 1)
            g_Scheduler.SetTimeout("OpenPrestigeMenuDelayed", 0.05f, EHandle(p));
        else
            Tell(p, "需要达到 301 级才可转生（当前 " + FormatLevelTag(d.prestige, d.level)
                + "，还差 " + (PRESTIGE_STEP + 1 - d.level) + " 级）。");
        return HOOK_HANDLED;
    }

    if (sub == "skills" || sub == "shop")
    {
        g_Scheduler.SetTimeout("OpenShopMenuDelayed", 0.05f, EHandle(p));
        return HOOK_HANDLED;
    }
    if (sub == "stat" || sub == "statsup" || sub == "hp" || sub == "ap")
    {
        g_Scheduler.SetTimeout("OpenStatMenuDelayed", 0.05f, EHandle(p));
        return HOOK_HANDLED;
    }
    if (sub == "aura" || sub == "title" || sub == "tag")
    {
        g_Scheduler.SetTimeout("OpenCosmeticMenuDelayed", 0.05f, EHandle(p));
        return HOOK_HANDLED;
    }

    // 管理员调试指令: !xp set <等级> [转生次数] | !xp add <经验> | !xp coin <数量>
    if (sub == "set" || sub == "add" || sub == "coin")
    {
        if (g_PlayerFuncs.AdminLevel(p) < ADMIN_YES)
        {
            Tell(p, "仅管理员可使用 !xp set / !xp add / !xp coin。");
            return HOOK_HANDLED;
        }
        if (sub == "coin" && cmd.ArgC() >= 3)
        {
            int amt = ParseInt(cmd[2], 99999);
            if (amt <= 0) { Tell(p, "用法: !xp coin <正整数转生币>"); return HOOK_HANDLED; }
            d.coins += amt;
            d.dirty = true;
            SaveProfile(d);
            Tell(p, "已增加 " + amt + " 枚转生币，当前可用: " + d.coins + " 枚。");
            DrawPlayerHUD(p, d);
            return HOOK_HANDLED;
        }
        if (sub == "add" && cmd.ArgC() >= 3)
        {
            int amt = ParseInt(cmd[2], 99999999);
            if (amt <= 0) { Tell(p, "用法: !xp add <正整数经验>"); return HOOK_HANDLED; }
            GrantXP(p, d, amt, false);
            SaveProfile(d);
            Tell(p, "已增加 " + amt + " XP，当前 " + FormatLevelTag(d.prestige, d.level) + "。");
            DrawPlayerHUD(p, d);
            return HOOK_HANDLED;
        }
        if (sub == "set" && cmd.ArgC() >= 3)
        {
            int lv = ParseInt(cmd[2], 99999999);
            if (lv < 1) { Tell(p, "用法: !xp set <等级>=1 [转生次数]"); return HOOK_HANDLED; }
            int pres = d.prestige;
            if (cmd.ArgC() >= 4)
            {
                int pr = ParseInt(cmd[3], 999999);
                if (pr < 0) { Tell(p, "转生次数必须 >= 0。"); return HOOK_HANDLED; }
                pres = pr;
            }
            d.level = lv;
            d.prestige = pres;
            d.xp = 0;
            d.dirty = true;
            SaveProfile(d);
            Tell(p, "已设为 " + FormatLevelTag(d.prestige, d.level) + " 并保存。");
            DrawPlayerHUD(p, d);
            return HOOK_HANDLED;
        }
        Tell(p, "管理员用法: !xp set <等级> [转生次数] | !xp add <经验> | !xp coin <数量>");
        return HOOK_HANDLED;
    }

    g_Scheduler.SetTimeout("OpenMainMenuDelayed", 0.05f, EHandle(p));
    return HOOK_HANDLED;
}
