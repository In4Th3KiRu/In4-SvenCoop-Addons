// BuyMenu 2.5 | Sven Co-op 5.x | 持久化商店 + 兼容 PXP3/PXP4/PXP5(pxp5_) + 觉醒护甲上限联动 + 导演事件/MVP赏金
// 文件路径: /path/to/svends/svencoop/scripts/plugins/BuyMenu.as
// default_plugins.txt: "plugin" { "name" "BuyMenu" "script" "BuyMenu" "adminlevel" "ADMIN_NO" }
// 存档文件: scripts/plugins/store/buy1_<SteamID>_a.txt 与 _b.txt (双槽防损坏轮换，换图/掉线/重启永久保存)
// 玩家指令: !buy 打开菜单 | !buy <关键词/all> 快捷购买 | !rebuy 重买上次 | !money 查余额
// 管理员指令: !money set <金额> | !money add <金额>
// HUD 显示: 使用 Sven Co-op 独立数字通道 HudNumDisplay(channel=0) + cs_dollar.spr，与文字通道 1~4 零冲突

const int    START_MONEY      = 200000;     // 新玩家首次进服初始资金: $200,000
const int    MAX_MONEY        = 999999999;  // 资金上限 (9位数，安全防溢出)
const int    KILL_REWARD      = 30;         // 每击杀 1 只敌对怪基础奖励 $30（赏金猎人 ×3 = $90）
const int    BOUNTY_BIT       = 128;        // PlayerXP 转生技能 bit 7: 赏金猎人
const uint8  MONEY_HUD_CH     = 0;          // 独立数字 HUD 通道 0（不占用文字通道 1~4）
const string DOLLAR_SPRITE    = "cs_dollar.spr";
const string DOLLAR_PRECACHE  = "sprites/cs_dollar.spr";
const float  SAVE_INTERVAL    = 15.0f;

class ShopItem
{
    string id;
    string name;
    string entity;
    int    price;
    int    category; // 0=主战枪械, 1=重火力/特殊, 2=补给/装备
    string ammoName;
    int    ammoAmt;

    ShopItem(const string& in _id, const string& in _name, const string& in _ent,
             int _price, int _cat, const string& in _ammo = "", int _amt = 0)
    {
        id = _id; name = _name; entity = _ent;
        price = _price; category = _cat;
        ammoName = _ammo; ammoAmt = _amt;
    }
}

class Wallet
{
    string key;
    int    money = START_MONEY;
    int    revision = 0;
    bool   dirty = false;
    bool   warned = false;
    bool   hudInit = false;
    string lastBuyId = "";
    // 联动 PlayerXP 转生技能「赏金猎人」与护甲上限等级（只读同步）
    bool   hasBounty = false;
    float  maxArmor = 100.0f;
    int    pxpRev = 0;
    float  nextBountySync = 0.0f;
    // In4Bridge v1 图形化商店状态同步（纯 $i_* 整型 IPC）
    int    in4ReqSeq = 0;
    int    in4AckSeq = 0;
    int    in4OpenSeq = 0;
    float  nextIn4Sync = 0.0f;
    int    menuLang = 0; // 0=自动(无MetaHook弹英文), 1=中文, 2=英文
}

array<ShopItem@> g_items;
array<ShopItem@> g_csoItems;
array<ShopItem@> g_ins2Items;
array<Wallet@>   g_wallets(33);
array<EHandle>   g_recentKilled(32);
uint             g_recentCursor = 0;

CTextMenu@ g_menuRoot   = null;
CTextMenu@ g_menuGuns   = null;
CTextMenu@ g_menuHeavy  = null;
CTextMenu@ g_menuGear   = null;
CTextMenu@ g_menuCso1   = null;
CTextMenu@ g_menuCso2   = null;
CTextMenu@ g_menuIns2   = null;
CTextMenu@ g_menuMod    = null;
CTextMenu@ g_menuRootEn  = null;
CTextMenu@ g_menuGunsEn  = null;
CTextMenu@ g_menuHeavyEn = null;
CTextMenu@ g_menuGearEn  = null;
CTextMenu@ g_menuCso1En  = null;
CTextMenu@ g_menuCso2En  = null;
CTextMenu@ g_menuIns2En  = null;
CTextMenu@ g_menuModEn   = null;
CScheduledFunction@ g_saveTimer  = null;
CScheduledFunction@ g_bonusTimer = null;
CScheduledFunction@ g_in4Timer   = null;
CScheduledFunction@ g_webAdminTimer = null;
const string WEB_BUY_ADMIN_FILE = "scripts/plugins/store/web_buy_admin.txt";
const string WEB_EVENT_RATES_FILE = "scripts/plugins/store/web_event_rates.cfg";
bool g_eventGoldEnabled = false;
int g_eventGoldMult = 2;
int g_eventRatesTick = 0;

void LoadEventGoldRates()
{
    File@ f = g_FileSystem.OpenFile(WEB_EVENT_RATES_FILE, OpenFile::READ);
    if (f is null || !f.IsOpen())
    {
        g_eventGoldEnabled = false;
        g_eventGoldMult = 2;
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
        g_eventGoldEnabled = (atoi(parts[3]) != 0);
        int gm = atoi(parts[4]);
        if (gm < 1) gm = 1;
        if (gm > 10) gm = 10;
        g_eventGoldMult = gm;
    }
}
string g_lastBuyAdminId = "";

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("BuyMenu 2.5 - Persistent Economy + PXP5/Awaken Armor + Event/MVP Bonus");

    InitShopItems();

    g_Hooks.RegisterHook(Hooks::Player::ClientPutInServer,  @OnJoin);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect,   @OnLeave);
    g_Hooks.RegisterHook(Hooks::Player::PlayerSpawn,        @OnSpawn);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay,          @OnChat);
    g_Hooks.RegisterHook(Hooks::Monster::MonsterKilled,     @OnMonsterKilled);
    g_Hooks.RegisterHook(Hooks::Game::MapChange,            @OnMapChange);
}

void PluginExit()
{
    Cleanup();
}

void Cleanup()
{
    if (g_saveTimer !is null && !g_saveTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_saveTimer);
    @g_saveTimer = null;

    if (g_bonusTimer !is null && !g_bonusTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_bonusTimer);
    @g_bonusTimer = null;

    if (g_in4Timer !is null && !g_in4Timer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_in4Timer);
    @g_in4Timer = null;

    if (g_webAdminTimer !is null && !g_webAdminTimer.HasBeenRemoved())
        g_Scheduler.RemoveTimer(g_webAdminTimer);
    @g_webAdminTimer = null;

    SaveAll();
    for (uint i = 1; i < g_wallets.length(); ++i)
        @g_wallets[i] = null;

    for (uint i = 0; i < g_recentKilled.length(); ++i)
        g_recentKilled[i] = EHandle();

    UnregisterMenu(g_menuRoot);  @g_menuRoot  = null;
    UnregisterMenu(g_menuGuns);  @g_menuGuns  = null;
    UnregisterMenu(g_menuHeavy); @g_menuHeavy = null;
    UnregisterMenu(g_menuGear);  @g_menuGear  = null;
    UnregisterMenu(g_menuCso1);  @g_menuCso1  = null;
    UnregisterMenu(g_menuCso2);  @g_menuCso2  = null;
    UnregisterMenu(g_menuIns2);  @g_menuIns2  = null;
    UnregisterMenu(g_menuMod);   @g_menuMod   = null;
    UnregisterMenu(g_menuRootEn);  @g_menuRootEn  = null;
    UnregisterMenu(g_menuGunsEn);  @g_menuGunsEn  = null;
    UnregisterMenu(g_menuHeavyEn); @g_menuHeavyEn = null;
    UnregisterMenu(g_menuGearEn);  @g_menuGearEn  = null;
    UnregisterMenu(g_menuCso1En);  @g_menuCso1En  = null;
    UnregisterMenu(g_menuCso2En);  @g_menuCso2En  = null;
    UnregisterMenu(g_menuIns2En);  @g_menuIns2En  = null;
    UnregisterMenu(g_menuModEn);   @g_menuModEn   = null;
}

void UnregisterMenu(CTextMenu@ m)
{
    if (m !is null) m.Unregister();
}

HookReturnCode OnMapChange(const string& in nextMap)
{
    Cleanup();
    return HOOK_CONTINUE;
}

void MapInit()
{
    Cleanup();
    g_recentCursor = 0;

    g_Game.PrecacheModel(DOLLAR_PRECACHE);
    g_Game.PrecacheGeneric(DOLLAR_PRECACHE);
    g_SoundSystem.PrecacheSound("items/gunpickup2.wav");
    g_SoundSystem.PrecacheSound("buttons/button10.wav");

    BuildMenus();
    @g_saveTimer  = g_Scheduler.SetInterval("SaveAll",           SAVE_INTERVAL, g_Scheduler.REPEAT_INFINITE_TIMES);
    @g_bonusTimer = g_Scheduler.SetInterval("PollPendingGold",   1.0f,          g_Scheduler.REPEAT_INFINITE_TIMES);
    @g_in4Timer   = g_Scheduler.SetInterval("PollIn4BuyRequests",0.1f,          g_Scheduler.REPEAT_INFINITE_TIMES);
    @g_webAdminTimer = g_Scheduler.SetInterval("PollWebBuyAdmin",0.5f,          g_Scheduler.REPEAT_INFINITE_TIMES);
    LoadEventGoldRates();
}

void PollWebBuyAdmin()
{
    g_eventRatesTick = (g_eventRatesTick + 1) % 4;
    if (g_eventRatesTick == 0) LoadEventGoldRates();

    File@ f = g_FileSystem.OpenFile(WEB_BUY_ADMIN_FILE, OpenFile::READ);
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

    File@ cf = g_FileSystem.OpenFile(WEB_BUY_ADMIN_FILE, OpenFile::WRITE);
    if (cf !is null && cf.IsOpen()) cf.Close();

    for (uint i = 0; i < lines.length(); ++i)
    {
        array<string>@ parts = lines[i].Split("|");
        if (parts.length() < 3) continue;
        string op = parts[0];
        string rid = parts[1];
        if (rid.IsEmpty() || rid == g_lastBuyAdminId) continue;
        g_lastBuyAdminId = rid;

        if (op == "ALL_ADD")
        {
            int amt = ParseInt(parts[2], MAX_MONEY);
            if (amt <= 0) continue;
            int cnt = 0;
            for (int j = 1; j <= g_Engine.maxClients; ++j)
            {
                CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
                if (q is null || !q.IsConnected()) continue;
                Wallet@ w = GetWallet(q);
                if (w is null) continue;
                w.money = (w.money <= MAX_MONEY - amt) ? (w.money + amt) : MAX_MONEY;
                w.dirty = true;
                SaveWallet(w);
                SyncIn4BuySnapshot(q, w);
                ShowMoneyHUD(q, w, true);
                ++cnt;
            }
            g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[管理台] 管理员向全服 " + cnt + " 名在线玩家发放红包 +$" + amt + "！\n");
            continue;
        }
        if (parts.length() < 4) continue;
        string targetSid = parts[2];
        int val = ParseInt(parts[3], MAX_MONEY);
        if (val < 0) continue;
        for (int j = 1; j <= g_Engine.maxClients; ++j)
        {
            CBasePlayer@ q = g_PlayerFuncs.FindPlayerByIndex(j);
            if (q is null || !q.IsConnected()) continue;
            if (g_EngineFuncs.GetPlayerAuthId(q.edict()) != targetSid) continue;
            Wallet@ w = GetWallet(q);
            if (w is null) break;
            if (op == "SET") w.money = val;
            else if (op == "ADD") w.money = (w.money <= MAX_MONEY - val) ? (w.money + val) : MAX_MONEY;
            else break;
            w.dirty = true;
            SaveWallet(w);
            SyncIn4BuySnapshot(q, w);
            ShowMoneyHUD(q, w, true);
            Tell(q, "管理员已将你的金币余额调整为: $" + w.money);
            break;
        }
    }
}

void InitShopItems()
{
    g_items.resize(0);
    // === 分类 0: 常规主战枪械（物价已统一上调 10 倍）===
    g_items.insertLast(ShopItem("glock",   "格洛克手枪 (Glock)",     "weapon_9mmhandgun",   200, 0, "9mm",        100));
    g_items.insertLast(ShopItem("357",     "左轮手枪 (.357)",        "weapon_357",          450, 0, "357",         36));
    g_items.insertLast(ShopItem("eagle",   "沙漠之鹰 (Eagle)",       "weapon_eagle",        500, 0, "357",         36));
    g_items.insertLast(ShopItem("mp5",     "MP5 冲锋枪",             "weapon_9mmAR",        450, 0, "9mm",        150));
    g_items.insertLast(ShopItem("uzi",     "双持 UZI 冲锋枪",        "weapon_uziakimbo",    550, 0, "9mm",        150));
    g_items.insertLast(ShopItem("shotgun", "SPAS-12 霰弹枪",         "weapon_shotgun",      550, 0, "buckshot",    64));
    g_items.insertLast(ShopItem("m16",     "M16 突击步枪+榴弹",      "weapon_m16",          700, 0, "556",        200));
    g_items.insertLast(ShopItem("sniper",  "M40A1 连发狙击枪",       "weapon_sniperrifle",  850, 0, "m40a1",       40));
    g_items.insertLast(ShopItem("crossbow","爆炸十字弩",             "weapon_crossbow",     750, 0, "bolts",       40));

    // === 分类 1: 重火力 / 能量 / 特殊武器 ===
    g_items.insertLast(ShopItem("m249",     "M249 轻机枪",            "weapon_m249",        1100, 1, "556",        200));
    g_items.insertLast(ShopItem("minigun",  "转轮加特林机枪",         "weapon_minigun",     1500, 1, "556",        300));
    g_items.insertLast(ShopItem("rpg",      "RPG 火箭筒",             "weapon_rpg",         1200, 1, "rockets",     10));
    g_items.insertLast(ShopItem("gauss",    "高斯粒子炮",             "weapon_gauss",       1100, 1, "uranium",    100));
    g_items.insertLast(ShopItem("egon",     "胶子光束炮",             "weapon_egon",        1300, 1, "uranium",    100));
    g_items.insertLast(ShopItem("hornet",   "蜂巢枪 (Hornet)",        "weapon_hornetgun",    850, 1, "Hornets",     16));
    g_items.insertLast(ShopItem("shock",    "电击步枪",               "weapon_shockrifle",   900, 1, "",             0));
    g_items.insertLast(ShopItem("spore",    "孢子发射器",             "weapon_sporelauncher",950, 1, "sporeclip",   25));
    g_items.insertLast(ShopItem("displacer","传送粒子炮",             "weapon_displacer",   1400, 1, "uranium",    100));
    g_items.insertLast(ShopItem("snark",    "蛇鲨虫群 (Snark)",       "weapon_snark",        600, 1, "Snarks",      15));

    // === 分类 2: 补给 / 装备 / 套装 ===
    g_items.insertLast(ShopItem("all",      "[高火力神装] 热门核心套装",     "__ALL__",            3000, 2));
    g_items.insertLast(ShopItem("full",     "[全图鉴满配] 购买全部武器装备", "__FULL__",          10000, 2));
    g_items.insertLast(ShopItem("ammo",     "全弹药一键补满",         "__AMMO__",            300, 2));
    g_items.insertLast(ShopItem("medkit",   "医疗包 + 瞬间满血",      "__HEAL__",            350, 2));
    g_items.insertLast(ShopItem("armor",    "HEV 护甲一键补满",       "__ARMOR__",           350, 2));
    g_items.insertLast(ShopItem("longjump", "长跳模块 (LongJump)",    "item_longjump",       400, 2));
    g_items.insertLast(ShopItem("grapple",  "藤壶钩爪 (Grapple)",     "weapon_grapple",      450, 2));
    g_items.insertLast(ShopItem("grenade",  "手雷 + 榴弹 + 炸弹绊雷", "__GRENADE__",         550, 2));
    g_items.insertLast(ShopItem("crowbar",  "撬棍 + 管钳近战套装",    "__MELEE__",           250, 2));

    // === 独立 CSO 军械库 (不改动 g_items，保证 In4Bridge/shop_v1.json 1:1 契约兼容) ===
    g_csoItems.resize(0);
    g_csoItems.insertLast(ShopItem("dualsword",   "幻影双剑 (DualSword)", "weapon_dualsword",   3600, 10));
    g_csoItems.insertLast(ShopItem("thanatos9",   "冥王镰刀 (Thanatos9)", "weapon_thanatos9",   3000, 10));
    g_csoItems.insertLast(ShopItem("janus9",      "雅努斯战镰 (Janus9)",  "weapon_janus9",      2800, 10));
    g_csoItems.insertLast(ShopItem("desperado",   "蟒蛇双枪 (Desperado)", "weapon_desperado",   2600, 10, "357",      36));
    g_csoItems.insertLast(ShopItem("bloodhunter", "猩红猎手 (BloodHunt)", "weapon_bloodhunter", 3200, 10, "357",      36));
    g_csoItems.insertLast(ShopItem("gunkata",     "枪斗术双枪 (GunKata)", "weapon_gunkata",     3400, 10, "9mm",     150));
    g_csoItems.insertLast(ShopItem("skull11",     "骸骨连喷 (Skull11)",   "weapon_skull11",     2800, 10, "buckshot", 64));
    g_csoItems.insertLast(ShopItem("volcano",     "火山喷 (Volcano)",     "weapon_volcano",     3000, 10, "buckshot", 64));
    g_csoItems.insertLast(ShopItem("crow3",       "乌鸦冲锋枪 (Crow3)",   "weapon_crow3",       2200, 11, "9mm",     150));
    g_csoItems.insertLast(ShopItem("ethereal",    "星际重炮 (Ethereal)",  "weapon_ethereal",    2900, 11, "uranium", 100));
    g_csoItems.insertLast(ShopItem("plasmagun",   "等离子步枪 (Plasma)",  "weapon_plasmagun",   3100, 11, "uranium", 100));
    g_csoItems.insertLast(ShopItem("augex",       "烈焰AUG (BurningAUG)", "weapon_augex",       2800, 11, "556",     200));
    g_csoItems.insertLast(ShopItem("buffak",      "圣帝AK (PaladinAK)",   "weapon_buffak",      3500, 11, "556",     200));
    g_csoItems.insertLast(ShopItem("svdex",       "英雄SVD (SVDEX)",      "weapon_svdex",       3200, 11, "m40a1",    40));
    g_csoItems.insertLast(ShopItem("aeolis",      "火神机枪 (Aeolis)",    "weapon_aeolis",      3400, 11, "556",     200));
    g_csoItems.insertLast(ShopItem("m134hero",    "英雄加特林 (M134H)",   "weapon_m134hero",    3800, 11, "556",     300));
    g_csoItems.insertLast(ShopItem("csoall",      "[CSO全套] 16把神器",   "__CSO_ALL__",       15000, 11));

    // === 独立 INS2 战术军械库 (统一索引 46..48，匹配 shop_v1.json 48 项) ===
    g_ins2Items.resize(0);
    g_ins2Items.insertLast(ShopItem("ins2mp5sd",     "MP5SD 消音冲锋枪",          "weapon_ins2mp5sd",     2300, 12, "9mm",      150));
    g_ins2Items.insertLast(ShopItem("ins2saiga12",   "赛加 Saiga-12 连喷",        "weapon_ins2saiga12",   2900, 12, "buckshot",  64));
    g_ins2Items.insertLast(ShopItem("ins2pzschreck", "铁拳火箭筒 (Panzerschreck)","weapon_ins2pzschreck", 3500, 12, "rockets",   10));
}

string ItemNameEn(const string& in id)
{
    if (id == "glock")     return "Glock 9mm";
    if (id == "357")       return ".357 Revolver";
    if (id == "eagle")     return "Desert Eagle";
    if (id == "mp5")       return "MP5 SMG";
    if (id == "uzi")       return "Dual UZI";
    if (id == "shotgun")   return "SPAS-12 Shotgun";
    if (id == "m16")       return "M16 + Grenade";
    if (id == "sniper")    return "M40A1 Sniper";
    if (id == "crossbow")  return "Explosive Crossbow";
    if (id == "m249")      return "M249 SAW";
    if (id == "minigun")   return "Minigun";
    if (id == "rpg")       return "RPG Launcher";
    if (id == "gauss")     return "Gauss Cannon";
    if (id == "egon")      return "Egon Gluon Gun";
    if (id == "hornet")    return "Hornet Gun";
    if (id == "shock")     return "Shock Rifle";
    if (id == "spore")     return "Spore Launcher";
    if (id == "displacer") return "Displacer Cannon";
    if (id == "snark")     return "Snarks";
    if (id == "all")       return "[Core Pack] Top Guns";
    if (id == "full")      return "[Full Pack] All Weapons";
    if (id == "ammo")      return "Refill All Ammo";
    if (id == "medkit")    return "Medkit + Full HP";
    if (id == "armor")     return "Refill Full Armor";
    if (id == "longjump")  return "LongJump Module";
    if (id == "grapple")   return "Barnacle Grapple";
    if (id == "grenade")   return "Grenades & Satchels";
    if (id == "crowbar")   return "Crowbar + Wrench";
    if (id == "dualsword")   return "Dual Sword Phantom";
    if (id == "thanatos9")   return "THANATOS-9 Scythe";
    if (id == "janus9")      return "JANUS-9 Axe";
    if (id == "desperado")   return "Python Desperado";
    if (id == "bloodhunter") return "Crimson Hunter DE";
    if (id == "gunkata")     return "GunKata Dual Beretta";
    if (id == "skull11")     return "SKULL-11 Shotgun";
    if (id == "volcano")     return "Volcano Shotgun";
    if (id == "crow3")       return "CROW-3 SMG";
    if (id == "ethereal")    return "Ethereal Rifle";
    if (id == "plasmagun")   return "Plasma Gun";
    if (id == "augex")       return "Burning AUG";
    if (id == "buffak")      return "AK-47 Paladin";
    if (id == "svdex")       return "SVD Custom (SVDEX)";
    if (id == "aeolis")      return "Aeolis MG/Flamer";
    if (id == "m134hero")    return "M134 Vulcan Hero";
    if (id == "csoall")        return "[CSO Pack] All 16";
    if (id == "ins2mp5sd")     return "MP5SD Suppressed SMG";
    if (id == "ins2saiga12")   return "Saiga-12 Auto Shotgun";
    if (id == "ins2pzschreck") return "Panzerschreck AT";
    return id;
}

void BuildMenus()
{
    // 彩色可读性优化: \y亮黄标题/价格  \w纯白物品名  \r亮红高光套餐  \d暗灰提示
    @g_menuRoot = CTextMenu(@RootMenuCallback);
    g_menuRoot.SetTitle("\\y=== 黑山军火商店 (!buy) ===\\w\n\\d选择分类或输入 !buy 武器名:\\w\n");
    g_menuRoot.AddItem("\\w主战枪械 \\d(手枪/冲锋/喷/M16/狙/弩)\\w", null);
    g_menuRoot.AddItem("\\w重火力特殊 \\d(机枪/RPG/能量/蛇鲨)\\w", null);
    g_menuRoot.AddItem("\\r[第三方军械库] CSO(16) & INS2(3)\\w", null);
    g_menuRoot.AddItem("\\w补给与装备 \\d(弹/血/甲/雷/长跳)\\w", null);
    g_menuRoot.AddItem("\\r[高火力神装] 核心套装 \\y($3000)\\w", null);
    g_menuRoot.AddItem("\\r[全图鉴满配] 全部武器 \\y($10000)\\w", null);
    g_menuRoot.AddItem("\\y一键重买上次装备 (!rebuy)\\w", null);
    g_menuRoot.AddItem("\\d查询金币余额 (!money)\\w", null);
    g_menuRoot.AddItem("\\y[免费] 幸运骰子 (!rtd)\\w", null);
    g_menuRoot.Register();

    @g_menuGuns = CTextMenu(@SubMenuCallback);
    g_menuGuns.SetTitle("\\y=== 主战枪械 ===\\w\n");
    for (uint i = 0; i < g_items.length(); ++i)
    {
        if (g_items[i].category == 0)
            g_menuGuns.AddItem("\\w" + g_items[i].name + "  \\y$" + g_items[i].price + "\\w", null);
    }
    g_menuGuns.Register();

    @g_menuHeavy = CTextMenu(@SubMenuCallback);
    g_menuHeavy.SetTitle("\\y=== 重火力与特殊武器 ===\\w\n");
    for (uint i = 0; i < g_items.length(); ++i)
    {
        if (g_items[i].category == 1)
            g_menuHeavy.AddItem("\\w" + g_items[i].name + "  \\y$" + g_items[i].price + "\\w", null);
    }
    g_menuHeavy.Register();

    @g_menuGear = CTextMenu(@SubMenuCallback);
    g_menuGear.SetTitle("\\y=== 补给与装备 ===\\w\n");
    for (uint i = 0; i < g_items.length(); ++i)
    {
        if (g_items[i].category == 2)
        {
            string prefix = (g_items[i].id == "all" || g_items[i].id == "full") ? "\\r" : "\\w";
            g_menuGear.AddItem(prefix + g_items[i].name + "  \\y$" + g_items[i].price + "\\w", null);
        }
    }
    g_menuGear.Register();

    // Pure ASCII English menus for vanilla clients without MetaHook UTF-8 fonts
    @g_menuRootEn = CTextMenu(@RootMenuCallback);
    g_menuRootEn.SetTitle("=== Black Mesa Shop (!buy) ===\nQuick: !buy full / all | !buy cn\n");
    g_menuRootEn.AddItem("Primary Guns", null);
    g_menuRootEn.AddItem("Heavy & Special Weapons", null);
    g_menuRootEn.AddItem("[Mod Weapons] CSO (16) & INS2 (3)", null);
    g_menuRootEn.AddItem("Gear, Ammo & Packs", null);
    g_menuRootEn.AddItem("[Core Pack] Top Guns ($3000)", null);
    g_menuRootEn.AddItem("[Full Pack] All Weapons ($10000)", null);
    g_menuRootEn.AddItem("Rebuy Last Item (!rebuy)", null);
    g_menuRootEn.AddItem("Check Balance (!money)", null);
    g_menuRootEn.AddItem("[Free] Roll The Dice (!rtd)", null);
    g_menuRootEn.Register();

    @g_menuGunsEn = CTextMenu(@SubMenuCallback);
    g_menuGunsEn.SetTitle("=== Primary Guns ===\n");
    for (uint i = 0; i < g_items.length(); ++i)
    {
        if (g_items[i].category == 0)
            g_menuGunsEn.AddItem(ItemNameEn(g_items[i].id) + "  $" + g_items[i].price, null);
    }
    g_menuGunsEn.Register();

    @g_menuHeavyEn = CTextMenu(@SubMenuCallback);
    g_menuHeavyEn.SetTitle("=== Heavy & Special ===\n");
    for (uint i = 0; i < g_items.length(); ++i)
    {
        if (g_items[i].category == 1)
            g_menuHeavyEn.AddItem(ItemNameEn(g_items[i].id) + "  $" + g_items[i].price, null);
    }
    g_menuHeavyEn.Register();

    @g_menuGearEn = CTextMenu(@SubMenuCallback);
    g_menuGearEn.SetTitle("=== Gear, Ammo & Packs ===\n");
    for (uint i = 0; i < g_items.length(); ++i)
    {
        if (g_items[i].category == 2)
            g_menuGearEn.AddItem(ItemNameEn(g_items[i].id) + "  $" + g_items[i].price, null);
    }
    g_menuGearEn.Register();

    @g_menuCso1 = CTextMenu(@CsoMenuCallback);
    g_menuCso1.SetTitle("\\y=== CSO军械库 1/2 (!cso) ===\\w\n");
    for (uint i = 0; i < g_csoItems.length(); ++i)
        if (g_csoItems[i].category == 10)
            g_menuCso1.AddItem("\\w" + g_csoItems[i].name + " \\y$" + g_csoItems[i].price + "\\w", null);
    g_menuCso1.AddItem("\\y下一页 (步枪/狙/机枪/全套)\\w", null);
    g_menuCso1.Register();

    @g_menuCso2 = CTextMenu(@CsoMenuCallback);
    g_menuCso2.SetTitle("\\y=== CSO军械库 2/2 (!cso/!ins2) ===\\w\n");
    for (uint i = 0; i < g_csoItems.length(); ++i)
        if (g_csoItems[i].category == 11)
        {
            string pf = (g_csoItems[i].id == "csoall") ? "\\r" : "\\w";
            g_menuCso2.AddItem(pf + g_csoItems[i].name + " \\y$" + g_csoItems[i].price + "\\w", null);
        }
    g_menuCso2.Register();

    @g_menuCso1En = CTextMenu(@CsoMenuCallback);
    g_menuCso1En.SetTitle("=== CSO Armory 1/2 (!cso) ===\n");
    for (uint i = 0; i < g_csoItems.length(); ++i)
        if (g_csoItems[i].category == 10)
            g_menuCso1En.AddItem(ItemNameEn(g_csoItems[i].id) + "  $" + g_csoItems[i].price, null);
    g_menuCso1En.AddItem("Next Page (Rifle/MG/Pack)", null);
    g_menuCso1En.Register();

    @g_menuCso2En = CTextMenu(@CsoMenuCallback);
    g_menuCso2En.SetTitle("=== CSO Armory 2/2 (!cso) ===\n");
    for (uint i = 0; i < g_csoItems.length(); ++i)
        if (g_csoItems[i].category == 11)
            g_menuCso2En.AddItem(ItemNameEn(g_csoItems[i].id) + "  $" + g_csoItems[i].price, null);
    g_menuCso2En.Register();

    @g_menuIns2 = CTextMenu(@Ins2MenuCallback);
    g_menuIns2.SetTitle("\\y=== INS2战术军械库 (!ins2) ===\\w\n");
    for (uint i = 0; i < g_ins2Items.length(); ++i)
        g_menuIns2.AddItem("\\w" + g_ins2Items[i].name + " \\y$" + g_ins2Items[i].price + "\\w", null);
    g_menuIns2.AddItem("\\y前往 CSO 军械库 (!cso)\\w", null);
    g_menuIns2.Register();

    @g_menuIns2En = CTextMenu(@Ins2MenuCallback);
    g_menuIns2En.SetTitle("=== INS2 Armory (!ins2) ===\n");
    for (uint i = 0; i < g_ins2Items.length(); ++i)
        g_menuIns2En.AddItem(ItemNameEn(g_ins2Items[i].id) + "  $" + g_ins2Items[i].price, null);
    g_menuIns2En.AddItem("Open CSO Armory (!cso)", null);
    g_menuIns2En.Register();

    @g_menuMod = CTextMenu(@ModMenuCallback);
    g_menuMod.SetTitle("\\y=== 第三方军械库 (CSO / INS2) ===\\w\n");
    g_menuMod.AddItem("\\rCSO 军械库 \\d(16把神器 + 全套, !cso)\\w", null);
    g_menuMod.AddItem("\\yINS2 战术军械库 \\d(3把战术枪, !ins2)\\w", null);
    g_menuMod.AddItem("\\d返回主商店 (!buy)\\w", null);
    g_menuMod.Register();

    @g_menuModEn = CTextMenu(@ModMenuCallback);
    g_menuModEn.SetTitle("=== Mod Weapons (CSO & INS2) ===\n");
    g_menuModEn.AddItem("CSO Armory (16 Weapons + Pack, !cso)", null);
    g_menuModEn.AddItem("INS2 Tactical Armory (3 Weapons, !ins2)", null);
    g_menuModEn.AddItem("Back to Main Shop (!buy)", null);
    g_menuModEn.Register();
}

// ==================== 工具与双槽持久化存档 ====================

void Tell(CBasePlayer@ p, const string& in msg)
{
    g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[商店] " + msg + "\n");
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
    return "scripts/plugins/store/buy1_" + key + (bank == 0 ? "_a.txt" : "_b.txt");
}

void LoadBank(Wallet@ w, int bank)
{
    string row = ReadFirstLine(SavePath(w.key, bank));
    if (row.IsEmpty()) return;
    array<string>@ f = row.Split("|");
    if (f.length() != 4 || f[0] != "BUY1" || f[3] != "END") return;
    int rev = ParseInt(f[1], 999999999);
    if (rev <= w.revision) return;
    int bal = ParseInt(f[2], MAX_MONEY);
    if (bal < 0) return;

    w.revision = rev;
    w.money = bal;
}

bool SaveWallet(Wallet@ w)
{
    if (w is null || !w.dirty) return true;
    if (w.key.IsEmpty()) return false;
    const int rev = w.revision + 1;
    string path = SavePath(w.key, rev % 2);
    string row = "BUY1|" + rev + "|" + w.money + "|END";
    File@ f = g_FileSystem.OpenFile(path, OpenFile::WRITE);
    if (f !is null && f.IsOpen())
    {
        f.Write(row + "\n");
        f.Close();
        if (ReadFirstLine(path) == row)
        {
            w.revision = rev;
            w.dirty = false;
            w.warned = false;
            return true;
        }
    }
    if (!w.warned)
        g_Game.AlertMessage(at_console, "[BuyMenu] Save failed for " + w.key + "\n");
    w.warned = true;
    return false;
}

void SaveAll()
{
    for (uint i = 1; i < g_wallets.length(); ++i)
        SaveWallet(g_wallets[i]);
}

// 只读同步 PlayerXP 存档（优先读新 pxp5_，为空回退 pxp1_），兼容 PXP3/PXP4/PXP5
void LoadPXPBankForBounty(Wallet@ w, int bank, bool legacy=false)
{
    string suf = (bank == 0 ? "_a.txt" : "_b.txt");
    string row = ReadFirstLine("scripts/plugins/store/" + (legacy ? "pxp1_" : "pxp5_") + w.key + suf);
    if (row.IsEmpty()) return;
    array<string>@ f = row.Split("|");
    bool isV3 = (f.length() == 11 && f[0] == "PXP3" && f[10] == "END");
    bool isV4 = (f.length() == 14 && f[0] == "PXP4" && f[13] == "END");
    bool isV5 = (f.length() == 15 && f[0] == "PXP5" && f[14] == "END");
    if (!isV3 && !isV4 && !isV5) return;
    int rev = ParseInt(f[1], 999999999);
    if (rev <= w.pxpRev) return;
    int unlocked = ParseInt(f[8], 999999);
    int enabled  = ParseInt(f[9], 999999);
    if (unlocked < 0 || enabled < 0) return;
    int apTier = (isV4 || isV5) ? ParseInt(f[11], 8) : 0;
    if (apTier < 0 || (isV5 && ParseInt(f[13],2)<0)) return;
    if (ParseInt(f[2],999999)<0 || ParseInt(f[3],999999999)<1 || ParseInt(f[7],999999)<0) return;
    for(int i=4;i<7;++i) if(ParseInt(f[i],999999999)<0) return;
    if((isV4 || isV5) && (ParseInt(f[10],8)<0 || ParseInt(f[12],10)<0)) return;
    w.pxpRev = rev;
    w.hasBounty = ((unlocked & enabled & BOUNTY_BIT) != 0);
    w.maxArmor  = 100.0f + float(apTier * 25);
}

float GetWorldGoldMult()
{
    float baseMult = 1.0f;
    if (g_eventGoldEnabled && g_eventGoldMult > 1)
        baseMult = float(g_eventGoldMult);
    CBaseEntity@ w = g_EntityFuncs.FindEntityByClassname(null, "worldspawn");
    if (w is null) return baseMult;
    CustomKeyvalues@ kv = w.GetCustomKeyvalues();
    if (kv is null || !kv.HasKeyvalue("$f_sfe_gold_mult")) return baseMult;
    float m = kv.GetKeyvalue("$f_sfe_gold_mult").GetFloat();
    return (m > 0.1f) ? (baseMult * m) : baseMult;
}

void PollPendingGold()
{
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        if (p is null || !p.IsConnected()) continue;
        CustomKeyvalues@ kv = p.GetCustomKeyvalues();
        if (kv is null || !kv.HasKeyvalue("$i_sfe_gold")) continue;
        int bonus = kv.GetKeyvalue("$i_sfe_gold").GetInteger();
        if (bonus <= 0) continue;
        kv.SetKeyvalue("$i_sfe_gold", 0);

        Wallet@ w = GetWallet(p);
        if (w is null) continue;
        if (w.money <= MAX_MONEY - bonus) w.money += bonus;
        else w.money = MAX_MONEY;
        w.dirty = true;
        SaveWallet(w);
        ShowMoneyHUD(p, w, false);
    }
}

void SyncBounty(Wallet@ w, bool force)
{
    if (w is null || w.key.IsEmpty()) return;
    if (!force && g_Engine.time < w.nextBountySync) return;
    w.nextBountySync = g_Engine.time + 10.0f;
    int previousRev=w.pxpRev;
    w.pxpRev=0;
    LoadPXPBankForBounty(w, 0);
    LoadPXPBankForBounty(w, 1);
    // Compare revisions only within a format. A failed bank must not hide its sibling.
    if(w.pxpRev==0)
    {
        LoadPXPBankForBounty(w, 0, true);
        LoadPXPBankForBounty(w, 1, true);
    }
    if(w.pxpRev==0) w.pxpRev=previousRev;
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

Wallet@ GetWallet(CBasePlayer@ p)
{
    if (p is null) return null;
    const int id = p.entindex();
    if (id < 1 || id >= int(g_wallets.length())) return null;
    if (g_wallets[id] !is null) return g_wallets[id];

    string key = SteamKey(p);
    if (key.IsEmpty()) return null;

    Wallet@ w = Wallet();
    w.key = key;
    LoadBank(w, 0);
    LoadBank(w, 1);
    SyncBounty(w, true);
    if (w.revision == 0)
    {
        // 首次进服新玩家：发放初始资金并立即存盘
        w.money = START_MONEY;
        w.dirty = true;
        SaveWallet(w);
    }
    @g_wallets[id] = w;
    return w;
}

// ==================== 右下角 CS 1.6 风格金币 HUD（独立数字通道 0） ====================

void ShowMoneyHUD(CBasePlayer@ p, Wallet@ w, bool forceCreate = false)
{
    if (p is null || w is null || !p.IsConnected()) return;

    if (!w.hudInit || forceCreate)
    {
        HUDNumDisplayParams params;
        params.channel    = MONEY_HUD_CH;
        params.flags      = HUD_ELEM_DEFAULT_ALPHA;
        params.value      = float(w.money);
        params.x          = -0.008f;  // 与右下角弹药数右侧齐平
        params.y          = 0.908f;   // 紧贴右下角弹药数正上方（CS 1.6 间距）
        params.color1     = RGBA_SVENCOOP; // Sven Co-op 原生 HUD 蓝紫发光配色
        params.color2     = RGBA_SVENCOOP;
        params.defdigits  = 1;
        params.maxdigits  = 9;
        params.spritename = DOLLAR_SPRITE;
        g_PlayerFuncs.HudNumDisplay(p, params);
        w.hudInit = true;
    }
    else
    {
        g_PlayerFuncs.HudUpdateNum(p, MONEY_HUD_CH, float(w.money));
    }
    SyncIn4BuySnapshot(p, w);
}

// ==================== In4Bridge v1 纯整型 IPC（无 $s_*，保留 CTextMenu 双轨回退） ====================

bool IsIn4Active(CBasePlayer@ p)
{
    if (p is null || !p.IsConnected() || (p.pev.flags & FL_FAKECLIENT) != 0)
        return false;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null || !kv.HasKeyvalue("$i_in4_active"))
        return false;
    return kv.GetKeyvalue("$i_in4_active").GetInteger() != 0;
}

bool HasMetaHookClient(CBasePlayer@ p)
{
    if (p is null || !p.IsConnected()) return false;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return false;
    if (kv.HasKeyvalue("$i_in4_active") && kv.GetKeyvalue("$i_in4_active").GetInteger() != 0)
        return true;
    if (kv.HasKeyvalue("$i_sdiv_active") && kv.GetKeyvalue("$i_sdiv_active").GetInteger() != 0)
        return true;
    return false;
}

bool UseEnglishMenu(CBasePlayer@ p)
{
    if (p is null) return false;
    Wallet@ w = GetWallet(p);
    if (w !is null)
    {
        if (w.menuLang == 1) return false;
        if (w.menuLang == 2) return true;
    }
    return !HasMetaHookClient(p);
}

ShopItem@ GetUnifiedShopItem(int idx)
{
    if (idx >= 1 && idx <= int(g_items.length()))
        return g_items[idx - 1];
    int csoBase = int(g_items.length());
    if (idx > csoBase && idx <= csoBase + int(g_csoItems.length()))
        return g_csoItems[idx - csoBase - 1];
    int insBase = csoBase + int(g_csoItems.length());
    if (idx > insBase && idx <= insBase + int(g_ins2Items.length()))
        return g_ins2Items[idx - insBase - 1];
    return null;
}

int ItemIndexById(const string& in id)
{
    if (id.IsEmpty()) return 0;
    for (uint i = 0; i < g_items.length(); ++i)
        if (g_items[i].id == id) return int(i + 1);
    int csoBase = int(g_items.length());
    for (uint i = 0; i < g_csoItems.length(); ++i)
        if (g_csoItems[i].id == id) return csoBase + int(i + 1);
    int insBase = csoBase + int(g_csoItems.length());
    for (uint i = 0; i < g_ins2Items.length(); ++i)
        if (g_ins2Items[i].id == id) return insBase + int(i + 1);
    return 0;
}

int EffectiveMaxArmor(CBasePlayer@ p, Wallet@ w)
{
    float targetAp = (w !is null && w.maxArmor > 100.0f) ? w.maxArmor : 100.0f;
    if (p !is null)
    {
        CustomKeyvalues@ pkv = p.GetCustomKeyvalues();
        if (pkv !is null && pkv.HasKeyvalue("$f_pxp_max_ap"))
        {
            float liveAp = pkv.GetKeyvalue("$f_pxp_max_ap").GetFloat();
            if (liveAp > targetAp) targetAp = liveAp;
        }
    }
    return int(targetAp + 0.5f);
}

void SyncIn4BuySnapshot(CBasePlayer@ p, Wallet@ w)
{
    if (p is null || w is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    int lastIdx = ItemIndexById(w.lastBuyId);
    int flags = (w.hasBounty ? 1 : 0) | (lastIdx > 0 ? 2 : 0);
    kv.SetKeyvalue("$i_buy_money", w.money);
    kv.SetKeyvalue("$i_buy_flags", flags);
    kv.SetKeyvalue("$i_buy_ap",    EffectiveMaxArmor(p, w));
    kv.SetKeyvalue("$i_buy_last",  lastIdx);
}

void PushIn4BuyAck(CBasePlayer@ p, Wallet@ w, int code, int itemIdx)
{
    if (p is null || w is null) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv is null) return;
    w.in4AckSeq = (w.in4AckSeq % 255) + 1;
    int safeCode = (code < 0) ? 0 : ((code > 255) ? 255 : code);
    int safeIdx  = (itemIdx < 0) ? 0 : ((itemIdx > 255) ? 255 : itemIdx);
    int packed = (w.in4AckSeq & 0xFF) | (safeCode << 8) | (safeIdx << 16);
    kv.SetKeyvalue("$i_buy_ack", packed);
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

void PollIn4BuyRequests()
{
    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ p = g_PlayerFuncs.FindPlayerByIndex(i);
        bool active = IsIn4Active(p);
        bool inspect = IsIn4Inspect(p);
        if (!active && !inspect) continue;
        Wallet@ w = GetWallet(p);
        if (w is null) continue;

        if (w.nextIn4Sync > g_Engine.time + 2.0f) w.nextIn4Sync = 0.0f;
        if (g_Engine.time >= w.nextIn4Sync)
        {
            w.nextIn4Sync = g_Engine.time + 0.35f;
            SyncBounty(w, false);
            SyncIn4BuySnapshot(p, w);
        }

        if (!active) continue;

        CustomKeyvalues@ kv = p.GetCustomKeyvalues();
        if (kv is null || !kv.HasKeyvalue("$i_in4_buy_seq") || !kv.HasKeyvalue("$i_in4_buy_req"))
            continue;

        int seq = kv.GetKeyvalue("$i_in4_buy_seq").GetInteger();
        if (seq <= 0 || seq == w.in4ReqSeq) continue;
        w.in4ReqSeq = seq;

        int req = kv.GetKeyvalue("$i_in4_buy_req").GetInteger();
        kv.SetKeyvalue("$i_in4_buy_req", 0);

        if (req == 98)
        {
            if (w.lastBuyId.IsEmpty())
                PushIn4BuyAck(p, w, 7, 98); // NO_LAST
            else
                ExecuteBuyInternal(p, w.lastBuyId, 98, true);
        }
        else if (req == 99)
        {
            kv.SetKeyvalue("$i_sfe_rtd_req", 1);
            PushIn4BuyAck(p, w, 6, 99); // RTD_TRIGGERED
        }
        else
        {
            ShopItem@ reqItem = GetUnifiedShopItem(req);
            if (reqItem !is null)
                ExecuteBuyInternal(p, reqItem.id, req, true);
            else
                PushIn4BuyAck(p, w, 4, req); // INVALID_ITEM
        }
    }
}

void InitPlayerHUDDelayed(EHandle hPlr)
{
    if (!hPlr.IsValid()) return;
    CBasePlayer@ p = cast<CBasePlayer@>(hPlr.GetEntity());
    if (p is null || !p.IsConnected()) return;
    Wallet@ w = GetWallet(p);
    if (w !is null) ShowMoneyHUD(p, w, true);
}

HookReturnCode OnJoin(CBasePlayer@ p)
{
    if (p !is null)
    {
        const int id = p.entindex();
        if (id >= 1 && id < int(g_wallets.length()))
        {
            SaveWallet(g_wallets[id]);
            @g_wallets[id] = null;
        }
        GetWallet(p);
        g_Scheduler.SetTimeout("InitPlayerHUDDelayed", 1.0f, EHandle(p));
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnSpawn(CBasePlayer@ p)
{
    if (p !is null && p.IsConnected())
        g_Scheduler.SetTimeout("InitPlayerHUDDelayed", 0.3f, EHandle(p));
    return HOOK_CONTINUE;
}

HookReturnCode OnLeave(CBasePlayer@ p)
{
    if (p !is null)
    {
        const int id = p.entindex();
        if (id >= 1 && id < int(g_wallets.length()))
        {
            SaveWallet(g_wallets[id]);
            @g_wallets[id] = null;
        }
    }
    return HOOK_CONTINUE;
}

// ==================== 杀怪 +30 金币 ====================

HookReturnCode OnMonsterKilled(CBaseMonster@ m, CBaseEntity@ attacker, int gib)
{
    if (m is null || m.IsPlayer()) return HOOK_CONTINUE;
    CBasePlayer@ p = cast<CBasePlayer@>(attacker);
    if (p is null || !p.IsConnected() || m.IsPlayerAlly() || m.IRelationship(p, true) <= 0)
        return HOOK_CONTINUE;

    CBaseEntity@ victim = m;
    for (uint i = 0; i < g_recentKilled.length(); ++i)
        if (g_recentKilled[i].GetEntity() is victim) return HOOK_CONTINUE;
    g_recentKilled[g_recentCursor % g_recentKilled.length()] = EHandle(m);
    ++g_recentCursor;

    Wallet@ w = GetWallet(p);
    if (w is null) return HOOK_CONTINUE;

    SyncBounty(w, false);
    int reward = w.hasBounty ? (KILL_REWARD * 3) : KILL_REWARD;
    float evMult = GetWorldGoldMult();
    if (evMult > 1.05f) reward = int(float(reward) * evMult + 0.5f);
    if (w.hasBounty)
    {
        int rank = DetectLightFarmRank(m);
        int extra = (rank == 6) ? 30000 : ((rank == 5) ? 10000 : ((rank == 4) ? 3000 : ((rank == 3) ? 1200 : ((rank == 2) ? 500 : ((rank == 1) ? 200 : 0)))));
        if (extra > 0)
        {
            reward += extra;
            if (rank >= 3)
            {
                string qName = (rank == 6) ? "世界BOSS" : ((rank == 5) ? "神话" : ((rank == 4) ? "传说" : "史诗"));
                Tell(p, "赏金猎人触发！击杀" + qName + "精英额外悬赏 +$" + extra + "！");
            }
        }
    }

    if (w.money <= MAX_MONEY - reward)
        w.money += reward;
    else
        w.money = MAX_MONEY;
    w.dirty = true;

    ShowMoneyHUD(p, w, false);
    return HOOK_CONTINUE;
}

// ==================== 购买与发装备逻辑 ====================

ShopItem@ FindItem(const string& in key)
{
    string q = key;
    q.ToLowercase();
    for (uint i = 0; i < g_items.length(); ++i)
    {
        if (g_items[i].id == q) return g_items[i];
    }
    for (uint i = 0; i < g_csoItems.length(); ++i)
    {
        if (g_csoItems[i].id == q) return g_csoItems[i];
    }
    for (uint i = 0; i < g_ins2Items.length(); ++i)
    {
        if (g_ins2Items[i].id == q) return g_ins2Items[i];
    }
    for (uint i = 0; i < g_items.length(); ++i)
    {
        string lowName = g_items[i].name;
        lowName.ToLowercase();
        string lowEn = ItemNameEn(g_items[i].id);
        lowEn.ToLowercase();
        if (g_items[i].id.Find(q) != String::INVALID_INDEX || lowName.Find(q) != String::INVALID_INDEX || lowEn.Find(q) != String::INVALID_INDEX)
            return g_items[i];
    }
    for (uint i = 0; i < g_csoItems.length(); ++i)
    {
        string lowName = g_csoItems[i].name;
        lowName.ToLowercase();
        string lowEn = ItemNameEn(g_csoItems[i].id);
        lowEn.ToLowercase();
        if (g_csoItems[i].id.Find(q) != String::INVALID_INDEX || lowName.Find(q) != String::INVALID_INDEX || lowEn.Find(q) != String::INVALID_INDEX)
            return g_csoItems[i];
    }
    for (uint i = 0; i < g_ins2Items.length(); ++i)
    {
        string lowName = g_ins2Items[i].name;
        lowName.ToLowercase();
        string lowEn = ItemNameEn(g_ins2Items[i].id);
        lowEn.ToLowercase();
        if (g_ins2Items[i].id.Find(q) != String::INVALID_INDEX || lowName.Find(q) != String::INVALID_INDEX || lowEn.Find(q) != String::INVALID_INDEX)
            return g_ins2Items[i];
    }
    return null;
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

void GiveShopItem(CBasePlayer@ p, Wallet@ w, ShopItem@ it)
{
    float targetAp = (w !is null && w.maxArmor > 100.0f) ? w.maxArmor : 100.0f;
    CustomKeyvalues@ pkv = p.GetCustomKeyvalues();
    if (pkv !is null && pkv.HasKeyvalue("$f_pxp_max_ap"))
    {
        float liveAp = pkv.GetKeyvalue("$f_pxp_max_ap").GetFloat();
        if (liveAp > targetAp) targetAp = liveAp;
    }
    if (it.entity == "__AMMO__")
    {
        RefillAllAmmo(p);
    }
    else if (it.entity == "__HEAL__")
    {
        p.GiveNamedItem("weapon_medkit");
        p.pev.health = (p.pev.max_health > 0.0f) ? p.pev.max_health : 100.0f;
    }
    else if (it.entity == "__ARMOR__")
    {
        if (p.pev.armorvalue < targetAp) p.pev.armorvalue = targetAp;
    }
    else if (it.entity == "__GRENADE__")
    {
        p.GiveNamedItem("weapon_handgrenade");
        p.GiveNamedItem("weapon_satchel");
        p.GiveNamedItem("weapon_tripmine");
        array<string> expAmmos = { "Hand Grenade", "ARgrenades", "Satchel Charge", "Trip Mine" };
        for (uint i = 0; i < expAmmos.length(); ++i)
        {
            int idx = g_PlayerFuncs.GetAmmoIndex(expAmmos[i]);
            if (idx >= 0) p.m_rgAmmo(idx, p.GetMaxAmmo(idx) > 0 ? p.GetMaxAmmo(idx) : 10);
        }
    }
    else if (it.entity == "__MELEE__")
    {
        p.GiveNamedItem("weapon_crowbar");
        p.GiveNamedItem("weapon_pipewrench");
    }
    else if (it.entity == "__ALL__")
    {
        // 高火力热门核心神装 ($3000)
        array<string> pack = {
            "weapon_crowbar", "weapon_357", "weapon_eagle", "weapon_shotgun",
            "weapon_m16", "weapon_m249", "weapon_sniperrifle", "weapon_crossbow",
            "weapon_rpg", "weapon_gauss", "weapon_egon", "weapon_snark",
            "weapon_medkit", "item_longjump"
        };
        for (uint i = 0; i < pack.length(); ++i)
            p.GiveNamedItem(pack[i]);
        RefillAllAmmo(p);
        p.pev.health = (p.pev.max_health > 0.0f) ? p.pev.max_health : 100.0f;
        if (p.pev.armorvalue < targetAp) p.pev.armorvalue = targetAp;
    }
    else if (it.entity == "__CSO_ALL__")
    {
        for (uint i = 0; i < g_csoItems.length(); ++i)
            if (g_csoItems[i].entity != "__CSO_ALL__")
                p.GiveNamedItem(g_csoItems[i].entity);
        RefillAllAmmo(p);
    }
    else if (it.entity == "__FULL__")
    {
        // 全游戏全部 27 件官方武器 + 投掷物 + 医疗/钩爪/长跳 + 满血满甲满弹 ($10000)
        array<string> pack = {
            "weapon_crowbar", "weapon_pipewrench", "weapon_grapple", "weapon_medkit",
            "weapon_9mmhandgun", "weapon_357", "weapon_eagle",
            "weapon_9mmAR", "weapon_uziakimbo", "weapon_m16",
            "weapon_shotgun", "weapon_sniperrifle", "weapon_crossbow",
            "weapon_m249", "weapon_minigun", "weapon_rpg",
            "weapon_gauss", "weapon_egon", "weapon_hornetgun",
            "weapon_shockrifle", "weapon_sporelauncher", "weapon_displacer",
            "weapon_handgrenade", "weapon_satchel", "weapon_tripmine", "weapon_snark",
            "item_longjump"
        };
        for (uint i = 0; i < pack.length(); ++i)
            p.GiveNamedItem(pack[i]);
        RefillAllAmmo(p);
        p.pev.health = (p.pev.max_health > 0.0f) ? p.pev.max_health : 100.0f;
        if (p.pev.armorvalue < targetAp) p.pev.armorvalue = targetAp;
    }
    else
    {
        p.GiveNamedItem(it.entity);
        if (!it.ammoName.IsEmpty() && it.ammoAmt > 0)
        {
            int idx = g_PlayerFuncs.GetAmmoIndex(it.ammoName);
            if (idx >= 0)
            {
                int cur = p.m_rgAmmo(idx);
                int mx = p.GetMaxAmmo(idx);
                int target = cur + it.ammoAmt;
                if (mx > 0 && target > mx) target = mx;
                p.m_rgAmmo(idx, target);
            }
        }
    }
}

void ExecuteBuy(CBasePlayer@ p, const string& in itemId)
{
    ExecuteBuyInternal(p, itemId, 0, false);
}

void ExecuteBuyInternal(CBasePlayer@ p, const string& in itemId, int reqIdx, bool fromIn4)
{
    if (p is null || !p.IsConnected()) return;
    Wallet@ w = GetWallet(p);
    if (!p.IsAlive())
    {
        Tell(p, "死亡状态下无法购买装备，请复活后再买！");
        if (fromIn4 && w !is null) PushIn4BuyAck(p, w, 2, reqIdx);
        return;
    }

    ShopItem@ it = FindItem(itemId);
    if (it is null)
    {
        Tell(p, "未找到商品 \"" + itemId + "\"，输入 !buy 打开商店菜单。");
        if (fromIn4 && w !is null) PushIn4BuyAck(p, w, 4, reqIdx);
        return;
    }

    if (w is null)
    {
        Tell(p, "尚未取得有效 SteamID，暂时无法消费。");
        return;
    }

    int ackIdx = (reqIdx > 0) ? reqIdx : ItemIndexById(it.id);
    SyncBounty(w, true);
    int finalPrice = w.hasBounty ? ((it.price * 80) / 100) : it.price;

    if (w.money < finalPrice)
    {
        g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_ITEM, "buttons/button10.wav", 0.75f, ATTN_NORM, 0, PITCH_NORM);
        if (UseEnglishMenu(p))
            g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[Shop] Not enough gold for " + ItemNameEn(it.id) + " (need $" + finalPrice + ", have $" + w.money + ").\n");
        else
            Tell(p, "金币不足！购买 " + it.name + " 需要 $" + finalPrice + "，你当前仅有 $" + w.money + "。");
        SyncIn4BuySnapshot(p, w);
        if (fromIn4) PushIn4BuyAck(p, w, 1, ackIdx);
        return;
    }

    w.money -= finalPrice;
    w.lastBuyId = it.id;
    w.dirty = true;
    SaveWallet(w); // 消费后立即双槽落盘，防退服刷钱

    GiveShopItem(p, w, it);
    ShowMoneyHUD(p, w, false);
    if (fromIn4) PushIn4BuyAck(p, w, 0, ackIdx);
    g_SoundSystem.EmitSoundDyn(p.edict(), CHAN_ITEM, "items/gunpickup2.wav", 0.80f, ATTN_NORM, 0, PITCH_NORM);
    if (UseEnglishMenu(p))
    {
        string discEn = w.hasBounty ? " [20% off]" : "";
        g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[Shop] Bought " + ItemNameEn(it.id) + discEn + " (-$" + finalPrice + ") | Balance: $" + w.money + "\n");
    }
    else
    {
        string disc = w.hasBounty ? " [赏金8折]" : "";
        Tell(p, "已购买 " + it.name + disc + " (-$" + finalPrice + ")，剩余金币: $" + w.money);
    }
}

// ==================== 静态菜单回调（延迟调度防崩服） ====================

void OpenMenuDelayed(EHandle hPlr, int menuId)
{
    if (!hPlr.IsValid()) return;
    CBasePlayer@ p = cast<CBasePlayer@>(hPlr.GetEntity());
    if (p is null || !p.IsConnected()) return;

    if (menuId == 0 && g_menuRoot !is null)         g_menuRoot.Open(25, 0, p);
    else if (menuId == 1 && g_menuGuns !is null)    g_menuGuns.Open(25, 0, p);
    else if (menuId == 2 && g_menuHeavy !is null)   g_menuHeavy.Open(25, 0, p);
    else if (menuId == 3 && g_menuGear !is null)    g_menuGear.Open(25, 0, p);
    else if (menuId == 4 && g_menuCso1 !is null)    g_menuCso1.Open(25, 0, p);
    else if (menuId == 5 && g_menuCso2 !is null)    g_menuCso2.Open(25, 0, p);
    else if (menuId == 6 && g_menuIns2 !is null)    g_menuIns2.Open(25, 0, p);
    else if (menuId == 7 && g_menuMod !is null)     g_menuMod.Open(25, 0, p);
    else if (menuId == 10 && g_menuRootEn !is null) g_menuRootEn.Open(25, 0, p);
    else if (menuId == 11 && g_menuGunsEn !is null) g_menuGunsEn.Open(25, 0, p);
    else if (menuId == 12 && g_menuHeavyEn !is null) g_menuHeavyEn.Open(25, 0, p);
    else if (menuId == 13 && g_menuGearEn !is null) g_menuGearEn.Open(25, 0, p);
    else if (menuId == 14 && g_menuCso1En !is null) g_menuCso1En.Open(25, 0, p);
    else if (menuId == 15 && g_menuCso2En !is null) g_menuCso2En.Open(25, 0, p);
    else if (menuId == 16 && g_menuIns2En !is null) g_menuIns2En.Open(25, 0, p);
    else if (menuId == 17 && g_menuModEn !is null)  g_menuModEn.Open(25, 0, p);
}

void DelayedBuy(EHandle hPlr, string itemId)
{
    if (!hPlr.IsValid()) return;
    CBasePlayer@ p = cast<CBasePlayer@>(hPlr.GetEntity());
    if (p !is null) ExecuteBuy(p, itemId);
}

void DelayedRtd(EHandle hPlr)
{
    if (!hPlr.IsValid()) return;
    CBasePlayer@ p = cast<CBasePlayer@>(hPlr.GetEntity());
    if (p is null || !p.IsConnected()) return;
    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
    if (kv !is null) kv.SetKeyvalue("$i_sfe_rtd_req", 1); // 通知 RollTheDice 执行免费摇骰子
}

void RootMenuCallback(CTextMenu@ pMenu, CBasePlayer@ pPlayer, int iSlot, const CTextMenuItem@ pItem)
{
    if (pPlayer is null || pItem is null) return;
    EHandle hp(pPlayer);
    bool isEn = (pMenu is g_menuRootEn);
    int baseId = isEn ? 10 : 0;
    string label = pItem.m_szName;
    if (label.Find("主战枪械") != String::INVALID_INDEX || label.Find("Primary Guns") != String::INVALID_INDEX)
        g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, hp, baseId + 1);
    else if (label.Find("重火力特殊") != String::INVALID_INDEX || label.Find("Heavy & Special") != String::INVALID_INDEX)
        g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, hp, baseId + 2);
    else if (label.Find("第三方军械库") != String::INVALID_INDEX || label.Find("[Mod Weapons]") != String::INVALID_INDEX)
        g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, hp, baseId + 7);
    else if (label.Find("补给与装备") != String::INVALID_INDEX || label.Find("Gear, Ammo") != String::INVALID_INDEX)
        g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, hp, baseId + 3);
    else if (label.Find("核心套装") != String::INVALID_INDEX || label.Find("[Core Pack]") != String::INVALID_INDEX)
        g_Scheduler.SetTimeout("DelayedBuy", 0.05f, hp, "all");
    else if (label.Find("全图鉴满配") != String::INVALID_INDEX || label.Find("[Full Pack]") != String::INVALID_INDEX)
        g_Scheduler.SetTimeout("DelayedBuy", 0.05f, hp, "full");
    else if (label.Find("!rebuy") != String::INVALID_INDEX)
    {
        Wallet@ w = GetWallet(pPlayer);
        if (w !is null && !w.lastBuyId.IsEmpty())
            g_Scheduler.SetTimeout("DelayedBuy", 0.05f, hp, w.lastBuyId);
        else if (isEn)
            g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[Shop] No previous purchase yet. Try !buy full or !buy all.\n");
        else
            Tell(pPlayer, "你还没有购买记录，请先购买任意物品。");
    }
    else if (label.Find("!money") != String::INVALID_INDEX)
    {
        Wallet@ w = GetWallet(pPlayer);
        if (w !is null)
        {
            SyncBounty(w, true);
            if (isEn)
            {
                string bTagEn = w.hasBounty ? " | Bounty Hunter ON (3x gold + 20% off)" : "";
                g_PlayerFuncs.ClientPrint(pPlayer, HUD_PRINTTALK, "[Shop] Balance: $" + w.money + bTagEn + "\n");
            }
            else
            {
                string bTag = w.hasBounty ? " | 赏金猎人已启用(3倍杀怪金+商店8折)" : "";
                Tell(pPlayer, "当前账户余额: $" + w.money + "（基础杀怪 +$" + KILL_REWARD + "，永久存档" + bTag + "）");
            }
        }
    }
    else if (label.Find("!rtd") != String::INVALID_INDEX)
    {
        g_Scheduler.SetTimeout("DelayedRtd", 0.05f, hp);
    }
}

void ModMenuCallback(CTextMenu@ pMenu, CBasePlayer@ pPlayer, int iSlot, const CTextMenuItem@ pItem)
{
    if (pPlayer is null || pItem is null) return;
    EHandle hp(pPlayer);
    bool isEn = (pMenu is g_menuModEn);
    int baseId = isEn ? 10 : 0;
    if (iSlot == 1)      g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, hp, baseId + 4);
    else if (iSlot == 2) g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, hp, baseId + 6);
    else if (iSlot == 3) g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, hp, baseId + 0);
}

void CsoMenuCallback(CTextMenu@ pMenu, CBasePlayer@ pPlayer, int iSlot, const CTextMenuItem@ pItem)
{
    if (pPlayer is null || pItem is null) return;
    string label = pItem.m_szName;
    if (label.Find("下一页") != String::INVALID_INDEX || label.Find("Next Page") != String::INVALID_INDEX)
    {
        bool isEn = (pMenu is g_menuCso1En || pMenu is g_menuCso2En);
        g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, EHandle(pPlayer), isEn ? 15 : 5);
        return;
    }
    for (uint i = 0; i < g_csoItems.length(); ++i)
    {
        if (label.Find(g_csoItems[i].name) != String::INVALID_INDEX || label.Find(ItemNameEn(g_csoItems[i].id)) != String::INVALID_INDEX)
        {
            g_Scheduler.SetTimeout("DelayedBuy", 0.05f, EHandle(pPlayer), g_csoItems[i].id);
            return;
        }
    }
}

void Ins2MenuCallback(CTextMenu@ pMenu, CBasePlayer@ pPlayer, int iSlot, const CTextMenuItem@ pItem)
{
    if (pPlayer is null || pItem is null) return;
    string label = pItem.m_szName;
    if (label.Find("CSO") != String::INVALID_INDEX)
    {
        bool isEn = (pMenu is g_menuIns2En);
        g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, EHandle(pPlayer), isEn ? 14 : 4);
        return;
    }
    for (uint i = 0; i < g_ins2Items.length(); ++i)
    {
        if (label.Find(g_ins2Items[i].name) != String::INVALID_INDEX || label.Find(ItemNameEn(g_ins2Items[i].id)) != String::INVALID_INDEX)
        {
            g_Scheduler.SetTimeout("DelayedBuy", 0.05f, EHandle(pPlayer), g_ins2Items[i].id);
            return;
        }
    }
}

void SubMenuCallback(CTextMenu@ pMenu, CBasePlayer@ pPlayer, int iSlot, const CTextMenuItem@ pItem)
{
    if (pPlayer is null || pItem is null) return;
    string label = pItem.m_szName;
    for (uint i = 0; i < g_items.length(); ++i)
    {
        if (label.Find(g_items[i].name) != String::INVALID_INDEX || label.Find(ItemNameEn(g_items[i].id)) != String::INVALID_INDEX)
        {
            g_Scheduler.SetTimeout("DelayedBuy", 0.05f, EHandle(pPlayer), g_items[i].id);
            return;
        }
    }
}

// ==================== 聊天指令 ====================

HookReturnCode OnChat(SayParameters@ args)
{
    const CCommand@ cmd = args.GetArguments();
    if (cmd.ArgC() < 1) return HOOK_CONTINUE;

    string head = cmd[0];
    head.ToLowercase();

    if (head != "!buy" && head != "/buy" && head != "!cso" && head != "/cso" && head != ".cso"
        && head != "!ins2" && head != "/ins2" && head != ".ins2"
        && head != "!rebuy" && head != "/rebuy" && head != "!money" && head != "/money")
        return HOOK_CONTINUE;

    args.ShouldHide = true;
    CBasePlayer@ p = args.GetPlayer();
    if (p is null || !p.IsConnected()) return HOOK_HANDLED;

    if (head == "!ins2" || head == "/ins2" || head == ".ins2")
    {
        if (cmd.ArgC() == 1)
            g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, EHandle(p), UseEnglishMenu(p) ? 16 : 6);
        else
        {
            string arg1 = cmd[1];
            arg1.ToLowercase();
            if (arg1 == "cn" || arg1 == "zh")
            {
                Wallet@ w = GetWallet(p);
                if (w !is null) w.menuLang = 1;
                g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, EHandle(p), 6);
            }
            else if (arg1 == "en")
            {
                Wallet@ w = GetWallet(p);
                if (w !is null) w.menuLang = 2;
                g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, EHandle(p), 16);
            }
            else g_Scheduler.SetTimeout("DelayedBuy", 0.05f, EHandle(p), cmd[1]);
        }
        return HOOK_HANDLED;
    }

    if (head == "!cso" || head == "/cso" || head == ".cso")
    {
        if (cmd.ArgC() == 1)
            g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, EHandle(p), UseEnglishMenu(p) ? 14 : 4);
        else
        {
            string arg1 = cmd[1];
            arg1.ToLowercase();
            if (arg1 == "2") g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, EHandle(p), UseEnglishMenu(p) ? 15 : 5);
            else if (arg1 == "cn" || arg1 == "zh")
            {
                Wallet@ w = GetWallet(p);
                if (w !is null) w.menuLang = 1;
                g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, EHandle(p), 4);
            }
            else if (arg1 == "en")
            {
                Wallet@ w = GetWallet(p);
                if (w !is null) w.menuLang = 2;
                g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, EHandle(p), 14);
            }
            else g_Scheduler.SetTimeout("DelayedBuy", 0.05f, EHandle(p), cmd[1]);
        }
        return HOOK_HANDLED;
    }

    if (head == "!buy" || head == "/buy")
    {
        if (cmd.ArgC() == 1)
        {
            if (IsIn4Active(p))
            {
                Wallet@ w = GetWallet(p);
                if (w !is null)
                {
                    SyncBounty(w, true);
                    SyncIn4BuySnapshot(p, w);
                    CustomKeyvalues@ kv = p.GetCustomKeyvalues();
                    if (kv !is null)
                    {
                        w.in4OpenSeq = (w.in4OpenSeq >= 999999999) ? 1 : (w.in4OpenSeq + 1);
                        kv.SetKeyvalue("$i_buy_open_seq", w.in4OpenSeq);
                    }
                    return HOOK_HANDLED;
                }
            }
            g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, EHandle(p), UseEnglishMenu(p) ? 10 : 0);
        }
        else
        {
            string arg1 = cmd[1];
            arg1.ToLowercase();
            if (arg1 == "cn" || arg1 == "zh")
            {
                Wallet@ w = GetWallet(p);
                if (w !is null) w.menuLang = 1;
                g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, EHandle(p), 0);
            }
            else if (arg1 == "en")
            {
                Wallet@ w = GetWallet(p);
                if (w !is null) w.menuLang = 2;
                g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, EHandle(p), 10);
            }
            else if (arg1 == "fallback" || arg1 == "menu" || arg1 == "classic")
                g_Scheduler.SetTimeout("OpenMenuDelayed", 0.05f, EHandle(p), UseEnglishMenu(p) ? 10 : 0);
            else
                g_Scheduler.SetTimeout("DelayedBuy", 0.05f, EHandle(p), cmd[1]);
        }
        return HOOK_HANDLED;
    }

    if (head == "!rebuy" || head == "/rebuy")
    {
        Wallet@ w = GetWallet(p);
        if (w !is null && !w.lastBuyId.IsEmpty())
            g_Scheduler.SetTimeout("DelayedBuy", 0.05f, EHandle(p), w.lastBuyId);
        else
            Tell(p, "你还没有上次购买记录，请先用 !buy 购买。");
        return HOOK_HANDLED;
    }

    // !money / 管理员 !money set <金额> / !money add <金额>
    Wallet@ w = GetWallet(p);
    if (w is null)
    {
        Tell(p, "尚未取得有效 SteamID，无法读取余额。");
        return HOOK_HANDLED;
    }

    if (cmd.ArgC() >= 3)
    {
        string sub = cmd[1];
        sub.ToLowercase();
        if (sub == "set" || sub == "add")
        {
            if (g_PlayerFuncs.AdminLevel(p) < ADMIN_YES)
            {
                Tell(p, "仅管理员可使用 !money set / !money add。");
                return HOOK_HANDLED;
            }
            int val = ParseInt(cmd[2], MAX_MONEY);
            if (val < 0)
            {
                Tell(p, "金额必须为 0 ~ " + MAX_MONEY + " 的整数。");
                return HOOK_HANDLED;
            }
            if (sub == "set") w.money = val;
            else w.money = (w.money <= MAX_MONEY - val) ? (w.money + val) : MAX_MONEY;
            w.dirty = true;
            SaveWallet(w);
            ShowMoneyHUD(p, w, true);
            Tell(p, "余额已更新为: $" + w.money + " 并已保存。");
            return HOOK_HANDLED;
        }
    }

    SyncBounty(w, true);
    ShowMoneyHUD(p, w, true);
    string bTag = w.hasBounty ? " | 赏金猎人已启用(3倍杀怪金+商店8折)" : "";
    Tell(p, "当前金币余额: $" + w.money + "（基础杀怪 +$" + KILL_REWARD + "，跨图/重连永久保留" + bTag + "）");
    return HOOK_HANDLED;
}
