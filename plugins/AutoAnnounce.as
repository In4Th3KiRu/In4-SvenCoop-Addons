CScheduledFunction@ g_AnnounceTimer = null;
int g_TipIndex = 0;
bool g_Enabled = true;
float g_IntervalSec = 80.0f;
float g_ElapsedSec = 0.0f;
string g_LastCfgRaw = "";

const string WEB_AUTO_ANN_FILE = "scripts/plugins/store/web_auto_announce.cfg";

const array<string> g_DefaultTips = {
    "[提示] !xp 转生/技能  !buy 武器商店  !ult 大招选择(双击R释放)  !aw 觉醒进度  !wm 武器专精\n",
    "[提示] !rtd 免费幸运骰子  !sfx 击杀音效  !nv 或双击F 夜视仪  !hpbar 血条开关  !event 当前事件\n",
    "[提示] !s 存点  !p 传送  !goto 传队友  !bhop 连跳开关  rtv 投票换图  !sdiv 全境2桥接开关\n",
    "[提示] 【可选】安装MetaHook与SvenDivision以获得最佳游戏体验\n",
    "[Quick Cmd] !buy full (All Weapons) | !buy all | !buy ammo | !rtd | !xp | !ult | !s / !p | rtv\n"
};

array<string> g_Tips;

void ResetDefaultTips()
{
    g_Tips.resize(0);
    for (uint i = 0; i < g_DefaultTips.length(); ++i)
        g_Tips.insertLast(g_DefaultTips[i]);
}

void ReloadAutoAnnConfig()
{
    File@ f = g_FileSystem.OpenFile(WEB_AUTO_ANN_FILE, OpenFile::READ);
    if (f is null || !f.IsOpen())
    {
        if (g_LastCfgRaw != "__MISSING__")
        {
            g_LastCfgRaw = "__MISSING__";
            g_Enabled = true;
            g_IntervalSec = 80.0f;
            ResetDefaultTips();
        }
        return;
    }

    array<string> lines;
    string raw = "";
    while (!f.EOFReached())
    {
        string line;
        f.ReadLine(line);
        line.Trim();
        if (!line.IsEmpty())
        {
            lines.insertLast(line);
            raw += line + "\n";
        }
    }
    f.Close();

    if (raw == g_LastCfgRaw) return;
    g_LastCfgRaw = raw;

    bool en = true;
    float iv = 80.0f;
    array<string> loaded;
    for (uint i = 0; i < lines.length(); ++i)
    {
        string ln = lines[i];
        if (ln.Find("ENABLED|") == 0)
        {
            en = (atoi(ln.SubString(8)) != 0);
        }
        else if (ln.Find("INTERVAL|") == 0)
        {
            int v = atoi(ln.SubString(9));
            if (v < 20) v = 20;
            if (v > 600) v = 600;
            iv = float(v);
        }
        else if (ln.Find("TIP|") == 0 && loaded.length() < 16)
        {
            string tip = ln.SubString(4);
            tip.Trim();
            if (!tip.IsEmpty())
                loaded.insertLast(tip + "\n");
        }
    }

    g_Enabled = en;
    g_IntervalSec = iv;
    if (loaded.length() > 0)
    {
        g_Tips = loaded;
    }
    else
    {
        ResetDefaultTips();
    }
    if (g_TipIndex >= int(g_Tips.length())) g_TipIndex = 0;
}

void AnnounceTick()
{
    ReloadAutoAnnConfig();
    if (!g_Enabled || g_Tips.length() == 0) return;
    g_ElapsedSec += 5.0f;
    if (g_ElapsedSec < g_IntervalSec) return;
    g_ElapsedSec = 0.0f;
    g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, g_Tips[g_TipIndex % g_Tips.length()]);
    g_TipIndex = (g_TipIndex + 1) % int(g_Tips.length());
}

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("Sven Co-op Auto Announce Plugin (hot-reload rotating tips)");
    ResetDefaultTips();
    ReloadAutoAnnConfig();
    g_ElapsedSec = g_IntervalSec - 5.0f;
    @g_AnnounceTimer = g_Scheduler.SetInterval("AnnounceTick", 5.0f, g_Scheduler.REPEAT_INFINITE_TIMES);
}

void PluginExit()
{
    if (g_AnnounceTimer !is null)
    {
        g_Scheduler.RemoveTimer(g_AnnounceTimer);
        @g_AnnounceTimer = null;
    }
}
