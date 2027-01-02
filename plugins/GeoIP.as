const string GEOIP_FILE = "scripts/plugins/store/geoip_queue.txt";
CScheduledFunction@ g_GeoTimer = null;

void CheckGeoQueue()
{
    File@ f = g_FileSystem.OpenFile(GEOIP_FILE, OpenFile::READ);
    if (f is null || !f.IsOpen())
        return;

    array<string> lines;
    while (!f.EOFReached())
    {
        string line;
        f.ReadLine(line);
        line.Trim();
        if (!line.IsEmpty())
        {
            lines.insertLast(line);
        }
    }
    f.Close();

    if (lines.length() == 0)
        return;

    File@ wf = g_FileSystem.OpenFile(GEOIP_FILE, OpenFile::WRITE);
    if (wf !is null && wf.IsOpen())
    {
        wf.Close();
    }

    for (uint i = 0; i < lines.length(); i++)
    {
        g_PlayerFuncs.ClientPrintAll(HUD_PRINTTALK, lines[i] + "\n");
    }
}

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("Custom");
    g_Module.ScriptInfo.SetContactInfo("Sven Co-op GeoIP Join Broadcast v2.0");
    @g_GeoTimer = g_Scheduler.SetInterval("CheckGeoQueue", 0.2f, g_Scheduler.REPEAT_INFINITE_TIMES);
}

void PluginExit()
{
    if (g_GeoTimer !is null)
    {
        g_Scheduler.RemoveTimer(g_GeoTimer);
        @g_GeoTimer = null;
    }
}
