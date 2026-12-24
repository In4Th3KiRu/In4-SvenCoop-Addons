// Include only. A packed expiry (tenths) and stage keep stalled producers fail-open.
float FarmRecovery(CBasePlayer@ p)
{
    CustomKeyvalues@ kv=p.GetCustomKeyvalues();
    if(kv is null || !kv.HasKeyvalue("$i_lf_pressure")) return 1.0f;
    int v=kv.GetKeyvalue("$i_lf_pressure").GetInteger();
    int dt=v/10-int(g_Engine.time*10), n=v%10;
    if(dt<=0 || dt>30 || n<1 || n>3) return 1.0f;
    return 1.0f-0.1f*n;
}
