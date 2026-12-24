// FixMyChat.as — Pure UTF-8 / CJK (Chinese/Japanese/Korean) chat fix for Sven Co-op 5.26
// Based on FoxPlays' FixMyChat: https://github.com/FoxPlays24/FoxPlays-SC-Plugins/tree/main/FixMyChat
// Adapted for Sven Co-op 5.26 AngelScript:
//   - Replaces missing SayParameters::GetCommand() with GetArguments() token join
//   - Respects ShouldHide set by command plugins (!xp/!buy/!sdiv/etc.)
//   - Truncates safely on UTF-8 boundaries (< 180 bytes) to respect GoldSrc SayText 192B limit
//   - Zero Metamod dependency | Pure LF | No HUD channels used

const uint FMC_MAX_MSG_BYTES = 180;

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("FoxPlays (5.26 adapted by In4_Server)");
    g_Module.ScriptInfo.SetContactInfo("https://github.com/FoxPlays24/FoxPlays-SC-Plugins/tree/main/FixMyChat");
    g_Hooks.RegisterHook(Hooks::Player::ClientSay, @ClientSay);
}

string TruncateUtf8(const string& in s, uint maxBytes)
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

string ExtractChatText(const CCommand@ cmd)
{
    if (cmd is null || cmd.ArgC() < 1) return "";
    string msg = "";
    for (int i = 0; i < cmd.ArgC(); ++i)
    {
        if (i > 0) msg += " ";
        msg += cmd[i];
    }
    return msg;
}

bool HasPrintableASCII(const string& in msg)
{
    if (msg.Length() == 0)
        return true;

    for (uint i = 0; i < msg.Length(); ++i)
    {
        uint8 b = uint8(msg[i]);
        if (b < 0x80 && b != 0x20)
            return true;
    }
    return false;
}

void SendTeamMessage(CBasePlayer@ sender, const string& in msg)
{
    if (sender is null || !sender.IsConnected()) return;
    g_EngineFuncs.ServerPrint(msg);

    for (int i = 1; i <= g_Engine.maxClients; ++i)
    {
        CBasePlayer@ plr = g_PlayerFuncs.FindPlayerByIndex(i);
        if (plr is null || !plr.IsConnected() || plr.Classify() != sender.Classify())
            continue;

        NetworkMessage m(MSG_ONE, NetworkMessages::SayText, plr.edict());
            m.WriteByte(sender.entindex());
            m.WriteByte(2);
            m.WriteString(msg);
        m.End();
    }
}

void SendAllMessage(CBasePlayer@ sender, const string& in msg)
{
    if (sender is null || !sender.IsConnected()) return;
    g_EngineFuncs.ServerPrint(msg);

    NetworkMessage m(MSG_ALL, NetworkMessages::SayText, null);
        m.WriteByte(sender.entindex());
        m.WriteByte(2);
        m.WriteString(msg);
    m.End();
}

HookReturnCode ClientSay(SayParameters@ pParams)
{
    if (pParams is null || pParams.ShouldHide)
        return HOOK_CONTINUE;

    CBasePlayer@ plr = pParams.GetPlayer();
    if (plr is null || !plr.IsConnected())
        return HOOK_CONTINUE;

    const string msg = ExtractChatText(pParams.GetArguments());
    if (msg.IsEmpty() || HasPrintableASCII(msg))
        return HOOK_CONTINUE;

    string prefix = (pParams.GetSayType() == ClientSayType::CLIENTSAY_SAYTEAM) ? "(TEAM) " : "";
    string body = prefix + string(plr.pev.netname) + ": " + msg;
    body = TruncateUtf8(body, FMC_MAX_MSG_BYTES) + "\n";

    if (pParams.GetSayType() == ClientSayType::CLIENTSAY_SAYTEAM)
        SendTeamMessage(plr, body);
    else
        SendAllMessage(plr, body);

    return HOOK_CONTINUE;
}
