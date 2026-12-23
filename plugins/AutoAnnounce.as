CScheduledFunction@ g_AnnounceTimer = null;

void BroadcastTip()
{
    g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, "[提示] 输入rtv可投票换图  输入!buy打开购买菜单  输入!s保存当前位置  输入!p传送回上次保存位置\n");
}

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("Custom");
    g_Module.ScriptInfo.SetContactInfo("Sven Co-op Auto Announce Plugin");
    @g_AnnounceTimer = g_Scheduler.SetInterval("BroadcastTip", 180.0f, g_Scheduler.REPEAT_INFINITE_TIMES);
}

void PluginExit()
{
    if (g_AnnounceTimer !is null)
    {
        g_Scheduler.RemoveTimer(g_AnnounceTimer);
        @g_AnnounceTimer = null;
    }
}
