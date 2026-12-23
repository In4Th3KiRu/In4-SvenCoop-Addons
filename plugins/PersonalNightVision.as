// PersonalNightVision 2.0 | Sven Co-op 5.x | standalone AngelScript plugin
// File: svencoop/scripts/plugins/PersonalNightVision.as
// Put ONE entry inside the existing "plugins" block in svencoop/default_plugins.txt:
// "plugin" { "name" "PersonalNightVision" "script" "PersonalNightVision" "adminlevel" "ADMIN_NO" }
//
// Double-tap the flashlight key (default F / impulse 100) to toggle.
// A lone tap is consumed, so even a missed double-tap cannot flash a public light.
// !nv toggles. !nv auto / wide / clear enable the requested mode. !nv off stops.
// No screen tint, sounds, public lights, player effect flags or other plugins needed.

const int NV_AUTO = 0;
const int NV_WIDE = 1;
const int NV_CLEAR = 2;
const float NV_WINDOW = 0.38f;
const float NV_LOCKOUT = 0.22f;
const float NV_SAMPLE = 0.20f;
const int NV_DARK = 8;       // 0..255, two consecutive dark readings to enter
const int NV_LIGHT = 48;     // four consecutive bright readings to exit
const float NV_PULSE = 0.10f;
const int NV_RADIUS = 160;   // TE_DLIGHT radius byte, nominally 1600 units
const int NV_LIFE = 3;       // tenths of a second, self-expiring
const string NV_BRIGHT = "z";

class NVState
{
    bool enabled = false;
    int mode = NV_AUTO;
    float firstTap = -1.0f;
    float unlock = 0.0f;
    bool fill = false;
    int samples = 0;
    float nextSample = 0.0f;
    float nextPulse = 0.0f;
}

array<NVState@> views(33);

void PluginInit()
{
    g_Module.ScriptInfo.SetAuthor("OpenAI Codex");
    g_Module.ScriptInfo.SetContactInfo("In4_Server / PersonalNightVision");
    g_Hooks.RegisterHook(Hooks::Player::PlayerPreThink, @OnThink);
    g_Hooks.RegisterHook(Hooks::Player::ClientSay, @OnChat);
    g_Hooks.RegisterHook(Hooks::Player::PlayerKilled, @OnDeath);
    g_Hooks.RegisterHook(Hooks::Player::PlayerEnteredObserver, @Restore);
    g_Hooks.RegisterHook(Hooks::Player::PlayerSpawn, @Restore);
    g_Hooks.RegisterHook(Hooks::Player::ClientPutInServer, @ClearSlot);
    g_Hooks.RegisterHook(Hooks::Player::ClientDisconnect, @ClearSlot);
}

void MapInit()
{
    // The engine sends the next map's styles. Never write to a shared style.
    for (uint i = 0; i < views.length(); ++i) @views[i] = null;
}

bool ValidSlot(int id)
{
    return id > 0 && id < int(views.length());
}

string NormalPattern()
{
    // Override here only for maps known to replace the standard style 0 pattern.
    // if (string(g_Engine.mapname) == "custom_map") return "g";
    return "m";
}

void SendStyle(CBasePlayer@ p, bool enabled)
{
    // svc_lightstyle (12), style 0, to ONE client. Reliable on both transitions.
    NetworkMessage msg(MSG_ONE, NetworkMessages::NetworkMessageType(12), p.edict());
    msg.WriteByte(0);
    msg.WriteString(enabled ? NV_BRIGHT : NormalPattern());
    msg.End();
}

void SendFill(CBasePlayer@ p)
{
    // A short-lived local render effect. No server entity. Low RGB values
    // account for the large radius and overlap of successive light pulses.
    const Vector pos = p.EyePosition();
    NetworkMessage light(MSG_ONE_UNRELIABLE, NetworkMessages::SVC_TEMPENTITY, p.edict());
    light.WriteByte(TE_DLIGHT);
    light.WriteCoord(pos.x);
    light.WriteCoord(pos.y);
    light.WriteCoord(pos.z);
    light.WriteByte(NV_RADIUS);
    light.WriteByte(6);
    light.WriteByte(7);
    light.WriteByte(8);
    light.WriteByte(NV_LIFE);
    light.WriteByte(0);
    light.End();
}

void UpdateView(CBasePlayer@ p, NVState@ v, float now)
{
    if (v.mode == NV_AUTO && now >= v.nextSample)
    {
        v.nextSample = now + NV_SAMPLE;
        const int lum = g_EngineFuncs.GetEntityIllum(p.edict());
        // This samples the wearer, not the pixels under the crosshair.
        // Separate thresholds help avoid switching on every muzzle flash.
        const bool change = v.fill ? lum >= NV_LIGHT : lum <= NV_DARK;
        if (change) ++v.samples;
        else v.samples = 0;
        if (v.samples >= (v.fill ? 4 : 2))
        {
            v.fill = !v.fill;
            v.samples = 0;
            v.nextPulse = now;
        }
    }
    if (!v.fill || now < v.nextPulse) return;
    SendFill(p);
    v.nextPulse += NV_PULSE;
    // Skip missed pulses after a stall. Never send a burst to catch up.
    if (v.nextPulse <= now) v.nextPulse = now + NV_PULSE;
}

void Tell(CBasePlayer@ p, const string& in text)
{
    g_PlayerFuncs.ClientPrint(p, HUD_PRINTTALK, "[夜视] " + text + "\n");
}

string ModeName(int mode)
{
    if (mode == NV_WIDE) return "广域补光";
    if (mode == NV_CLEAR) return "仅场景提亮";
    return "自动补光";
}

void SwitchView(CBasePlayer@ p, NVState@ v, bool enable, int mode)
{
    const float now = g_Engine.time;
    v.firstTap = -1.0f;
    if (enable && (!p.IsAlive() || p.GetObserver().IsObserver())) return;
    if (enable && now < v.unlock) return;
    if (!enable && !v.enabled) return;
    if (enable && v.enabled && mode == v.mode) return;

    v.unlock = now + NV_LOCKOUT;
    if (v.enabled != enable) SendStyle(p, enable);
    v.enabled = enable;
    p.GetCustomKeyvalues().SetKeyvalue("$i_lf_nv",enable?1:0);
    v.mode = mode;
    v.fill = enable && mode == NV_WIDE;
    v.samples = 0;
    v.nextSample = now;
    v.nextPulse = now;
    if (enable)
    {
        UpdateView(p, v, now);
        Tell(p, "已开启 · " + ModeName(mode) + "   !nv help");
    }
    else Tell(p, "已关闭");
}

HookReturnCode OnThink(CBasePlayer@ p, uint& out flags)
{
    if (p is null) return HOOK_CONTINUE;
    const int id = p.entindex();
    if (!ValidSlot(id)) return HOOK_CONTINUE;
    const bool tap = p.pev.impulse == 100;
    NVState@ v = views[id];
    if (!tap && (v is null || !v.enabled)) return HOOK_CONTINUE;
    if (!p.IsConnected() || !p.IsAlive() || p.GetObserver().IsObserver())
        return HOOK_CONTINUE;

    const float now = g_Engine.time;
    if (tap)
    {
        // Suppress the normal flashlight on BOTH presses, even in lockout.
        p.pev.impulse = 0;
        if (v is null)
        {
            @v = NVState();
            @views[id] = v;
        }
        if (now >= v.unlock)
        {
            const float gap = now - v.firstTap;
            if (v.firstTap < 0.0f || gap > NV_WINDOW || gap < 0.0f)
                v.firstTap = now;
            else if (gap > 0.0f)
                SwitchView(p, v, !v.enabled, v.mode);
        }
    }
    if (v !is null && v.enabled && v.mode != NV_CLEAR) UpdateView(p, v, now);
    return HOOK_CONTINUE;
}

HookReturnCode OnChat(SayParameters@ args)
{
    const CCommand@ cmd = args.GetArguments();
    if (cmd.ArgC() < 1 || cmd[0] != "!nv") return HOOK_CONTINUE;
    args.ShouldHide = true;
    CBasePlayer@ p = args.GetPlayer();
    if (p is null || !p.IsConnected()) return HOOK_HANDLED;
    const int id = p.entindex();
    if (!ValidSlot(id)) return HOOK_HANDLED;
    if (views[id] is null) @views[id] = NVState();
    NVState@ v = views[id];
    string opt = "";
    if (cmd.ArgC() == 2) opt = cmd[1];
    if (cmd.ArgC() == 1) SwitchView(p, v, !v.enabled, v.mode);
    else if (opt == "off") SwitchView(p, v, false, v.mode);
    else if (opt == "auto") SwitchView(p, v, true, NV_AUTO);
    else if (opt == "wide") SwitchView(p, v, true, NV_WIDE);
    else if (opt == "clear") SwitchView(p, v, true, NV_CLEAR);
    else
    {
        Tell(p, "双击 F 或 !nv 切换，!nv off 关闭。单击不会打开手电。");
        Tell(p, "!nv auto 自动补光 | !nv wide 广域补光 | !nv clear 仅提亮");
    }
    return HOOK_HANDLED;
}

HookReturnCode ClearSlot(CBasePlayer@ p)
{
    if(p !is null) p.GetCustomKeyvalues().SetKeyvalue("$i_lf_nv",0);
    if (p !is null && ValidSlot(p.entindex())) @views[p.entindex()] = null;
    return HOOK_CONTINUE;
}

HookReturnCode Restore(CBasePlayer@ p)
{
    if (p is null) return HOOK_CONTINUE;
    p.GetCustomKeyvalues().SetKeyvalue("$i_lf_nv",0);
    const int id = p.entindex();
    if (!ValidSlot(id)) return HOOK_CONTINUE;
    NVState@ v = views[id];
    if (v !is null)
    {
        if (v.enabled && p.IsConnected()) SendStyle(p, false);
        // Keep only the user's preferred mode across respawns.
        const int mode = v.mode;
        @views[id] = NVState();
        views[id].mode = mode;
    }
    return HOOK_CONTINUE;
}

HookReturnCode OnDeath(CBasePlayer@ p, CBaseEntity@ attacker, int gib)
{
    return Restore(p);
}
