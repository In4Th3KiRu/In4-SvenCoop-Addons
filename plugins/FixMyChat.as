// FixMyChat.as — Pure UTF-8 / CJK (Chinese/Japanese/Korean) chat fix for Sven Co-op 5.26
// Based on FoxPlays' FixMyChat: https://github.com/FoxPlays24/FoxPlays-SC-Plugins/tree/main/FixMyChat
// Adapted for Sven Co-op 5.26 AngelScript:
//   - Replaces missing SayParameters::GetCommand() with GetArguments() token join
//   - Respects ShouldHide set by command plugins (!xp/!buy/!sdiv/etc.)
//   - Truncates safely on UTF-8 boundaries (< 180 bytes) to respect GoldSrc SayText 192B limit
//   - Zero Metamod dependency | Pure LF | No HUD channels used

const uint FMC_MAX_MSG_BYTES = 180;
const uint FMC_DEBUG_MAX_BYTES = 32;
// Set to false after confirming pure-CJK chat behavior on your server.
const bool FMC_DEBUG = true;

void LogDebug(const string& in line)
{
    if (!FMC_DEBUG) return;
    g_Game.AlertMessage(at_logged, "[FMC] " + line + "\n");
}

string BytesToHex(const string& in s, uint maxBytes)
{
    const string hex = "0123456789ABCDEF";
    uint len = s.Length();
    uint n = (len < maxBytes) ? len : maxBytes;
    string outStr = "";
    for (uint i = 0; i < n; ++i)
    {
        if (i > 0) outStr += " ";
        uint8 b = uint8(s[i]);
        outStr += hex.SubString((b >> 4) & 0x0F, 1);
        outStr += hex.SubString(b & 0x0F, 1);
    }
    if (len > maxBytes) outStr += " ...";
    return outStr;
}

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("FoxPlays (5.26 adapted by In4_Server)");
    g_Module.ScriptInfo.SetContactInfo("https://github.com/FoxPlays24/FoxPlays-SC-Plugins/tree/main/FixMyChat");
    g_Hooks.RegisterHook(Hooks::Player::ClientSay, @ClientSay);
    g_Game.AlertMessage(at_logged, "[FixMyChat] v1.1 loaded (debug=" + (FMC_DEBUG ? "1" : "0") + ")\n");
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
    if (pParams is null)
        return HOOK_CONTINUE;

    const bool isTeam = (pParams.GetSayType() == ClientSayType::CLIENTSAY_SAYTEAM);
    const string typeTag = isTeam ? "team" : "all";
    const CCommand@ cmd = pParams.GetArguments();
    const int argc = (cmd is null) ? -1 : cmd.ArgC();
    const string msg = ExtractChatText(cmd);
    const bool hasAscii = HasPrintableASCII(msg);

    if (pParams.ShouldHide)
    {
        LogDebug("type=" + typeTag + " hide=1 argc=" + argc + " len=" + msg.Length() + " ascii=" + (hasAscii ? "1" : "0") + " action=skip_hidden");
        return HOOK_CONTINUE;
    }

    CBasePlayer@ plr = pParams.GetPlayer();
    if (plr is null || !plr.IsConnected())
    {
        LogDebug("type=" + typeTag + " hide=0 argc=" + argc + " len=" + msg.Length() + " action=skip_noplayer");
        return HOOK_CONTINUE;
    }

    if (msg.IsEmpty())
    {
        LogDebug("type=" + typeTag + " hide=0 argc=" + argc + " len=0 action=skip_empty");
        return HOOK_CONTINUE;
    }

    if (hasAscii)
    {
        LogDebug("type=" + typeTag + " hide=0 argc=" + argc + " len=" + msg.Length() + " ascii=1 action=skip_ascii hex=" + BytesToHex(msg, FMC_DEBUG_MAX_BYTES));
        return HOOK_CONTINUE;
    }

    string prefix = isTeam ? "(TEAM) " : "";
    string body = prefix + string(plr.pev.netname) + ": " + msg;
    body = TruncateUtf8(body, FMC_MAX_MSG_BYTES) + "\n";

    LogDebug("type=" + typeTag + " hide=0 argc=" + argc + " len=" + msg.Length() + " ascii=0 action=" + (isTeam ? "resend_team" : "resend_all") + " hex=" + BytesToHex(msg, FMC_DEBUG_MAX_BYTES));

    if (isTeam)
        SendTeamMessage(plr, body);
    else
        SendAllMessage(plr, body);

    return HOOK_CONTINUE;
}
