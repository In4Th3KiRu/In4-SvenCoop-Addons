CScheduledFunction@ g_AnnounceTimer = null;
int g_TipIndex = 0;

const array<string> g_Tips = {
    "[提示] !xp 转生/技能  !buy 武器商店  !ult 大招选择(双击R释放)  !aw 觉醒进度  !wm 武器专精\n",
    "[提示] !rtd 免费幸运骰子  !sfx 击杀音效  !nv 或双击F 夜视仪  !hpbar 血条开关  !event 当前事件\n",
    "[提示] !s 存点  !p 传送  !goto 传队友  !bhop 连跳开关  rtv 投票换图  !sdiv 全境2桥接开关\n",
    "[提示] 【可选】安装MetaHook与SvenDivision以获得最佳游戏体验\n"
};

void BroadcastTip()
{
    if (g_Tips.length() == 0) return;
    g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, g_Tips[g_TipIndex % g_Tips.length()]);
    g_TipIndex = (g_TipIndex + 1) % int(g_Tips.length());
}

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("In4_Server");
    g_Module.ScriptInfo.SetContactInfo("Sven Co-op Auto Announce Plugin (80s rotating tips)");
    @g_AnnounceTimer = g_Scheduler.SetInterval("BroadcastTip", 80.0f, g_Scheduler.REPEAT_INFINITE_TIMES);
}

void PluginExit()
{
    if (g_AnnounceTimer !is null)
    {
        g_Scheduler.RemoveTimer(g_AnnounceTimer);
        @g_AnnounceTimer = null;
    }
}
