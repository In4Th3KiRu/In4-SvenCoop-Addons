void DisableAutoSurvival()
{
    g_EngineFuncs.ServerCommand("mp_survival_starton 0\n");
    g_EngineFuncs.ServerCommand("mp_survival_voteallow 1\n");

    if (g_SurvivalMode.IsEnabled() || g_SurvivalMode.IsActive())
    {
        g_EngineFuncs.ServerCommand("toggle_survival_mode\n");
    }
}

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("Custom");
    g_Module.ScriptInfo.SetContactInfo("Sven Co-op Disable Auto Survival Mode");
}

void MapStart()
{
    g_EngineFuncs.ServerCommand("mp_survival_starton 0\n");
    g_EngineFuncs.ServerCommand("mp_survival_voteallow 1\n");
    g_Scheduler.SetTimeout("DisableAutoSurvival", 2.0f);
}
