// Included by WeaponMastery only. No hooks, timers, entity creation or damage calls.
// All network ornaments pass through FxPermit. The native combat code never waits on it.
const int FX_HIT=1, FX_DIGITS=2, FX_FINISH=4, FX_HEAD=8, FX_START=16, FX_RUN=32,
    FX_STREAK=64, FX_ELITE=128, FX_PASSIVE=256, FX_TEAM=512, FX_READY=1024,
    FX_STILL=2048, FX_CARD=4096, FX_SCORE=8192, FX_MYTH=16384, FX_MILE=32768,
    FX_RECORD=65536, FX_SOUND=131072, FX_SHAKE=262144;
const int FX_BASE=259583; // bits 0..17 except teammate effects and steady mode
const array<int> fxUnlock={0,10000,30000,50000,100000,200000};
const array<string> fxSkinNames={"彩虹渐变","黄金圣光","紫色虚空","雷霆闪电","赤红炼狱","黑山神话"};
const array<string> fxGrades={"D","C","B","A","S","SS","SSS","EX"};
const array<string> fxMilestones={"初学者","熟练者","武器专家","传奇兵器","神话兵器","黑山禁忌"};
const array<int> fxThresholds={100,1000,5000,10000,100000,1000000};
const array<string> fxLabels={"命中反馈","伤害数字","击杀特效","爆头特效","大招激活","持续特效",
    "连杀庆祝","品质特效","被动状态","队友庆祝","就绪提醒","低闪烁","战斗结算","战斗评分",
    "神话终结","武器里程碑","纪录提醒","技能提示音","电影震动"};
const array<string> fxPreset={"性能","标准","华丽","电影"};
const array<int> fxLimits={10,12,6,8};

class FxFight
{
    int lastGun=-1, xpCursor=0;
    int count=0, heads=0, elite=0, myth=0, gun=-1, changes=0, skills=0;
    int hp=0, ap=0, xp=0, ax=0, peak=0, multi=0;
    float start=0, last=0, window=0, damage=0;
    array<int> byGun(28,0);
}

class FxState
{
    int mode=1, mask=FX_BASE, color=0, rev=0;
    bool dirty=false, warn=false;
    array<int> kills(28,0);
    int best=0, topMulti=0, single=0, dps=0, fastest=0;

    FxFight@ fight=FxFight();
    string card, banner, numbers, action, milestone, sentAction;
    float actionAt=0;
    float bannerEnd=0, digitEnd=0, nextDigits=0, nextHelp=0;
    int previousBest=0;
    int priority=0, tickPriority=0, queued=-1, queuedGun=-1, quality=0;
    Vector point, lockAt;
    float nextMark=0, nextKill=0, nextHit=0, nextSkill=0, nextZone=0, nextLock=0, nextRing=0;
    float nextAudio=0, nextParty=0, mythAt=0;
    int mythStep=0, seq=0, rank=0, lastShot=0, revives=0, care=0, pierce=0, splash=0;
    int bonusCD=0, lastActive=0, tag=0, tagCount=0;
    float tagUntil=0, statAt=0, nextDamage=0, queuedTime=0;
    int range=0, beam=0, petRank=0, fields=0, burn=0, clouds=0, queuedSkill=-1;
    bool queuedHead=false, queuedFull=false;
    array<Vector> positions(6);
    array<int> popFlags(6,0);
    Vector mythPoint;
    array<bool> armed(28,false);
    float second=0, sum=0, batch=0;
    int batchGun=-1;
    array<int> bucket(6,0), weight(6,0);
    array<float> values(6,0);
    float overflow=0;
    array<Strike@> pending;
    int quota=0, epoch=-1;
    array<int> costs(4,0);
}

string FxPath(Profile@ d,int bank)
{
    return "scripts/plugins/store/wfx1_"+d.key+(bank==0?"_a.txt":"_b.txt");
}
void FxLoad(Profile@ d,int bank)
{
    FxState@ x=d.visual;
    string row=ReadLineFrom(FxPath(d,bank));
    array<string>@ v=row.Split("|");
    if(v.length()!=39 || v[0]!="F1" || v[38]!="END") return;
    array<int> a(38,0);
    for(int i=1;i<=37;++i)
    {
        a[i]=Number(v[i],999999999);
        if(a[i]<0) return;
    }
    if(a[1]<=x.rev || a[2]>3 || a[3]>524287 || a[4]>5) return;
    x.rev=a[1]; x.mode=a[2]; x.mask=a[3]; x.color=a[4];
    x.best=a[5]; x.topMulti=a[6]; x.single=a[7]; x.dps=a[8]; x.fastest=a[9];
    for(int j=0;j<28;++j) x.kills[j]=a[10+j];
}
void FxSave(Profile@ d)
{
    FxState@ x=d.visual;
    if(!x.dirty || d.key.IsEmpty() || x.rev>=999999999) return;
    int rev=x.rev+1;
    string path=FxPath(d,rev%2);
    string row="F1|"+rev+"|"+x.mode+"|"+x.mask+"|"+x.color+"|"+x.best+"|"+x.topMulti+"|"+x.single+"|"+x.dps+"|"+x.fastest;
    for(int i=0;i<28;++i) row+="|"+x.kills[i];
    row+="|END";
    File@ f=g_FileSystem.OpenFile(path,OpenFile::WRITE);
    if(f !is null && f.IsOpen())
    {
        f.Write(row+"\n"); f.Close();
        if(ReadLineFrom(path)==row){x.rev=rev; x.dirty=false; x.warn=false; return;}
    }
    if(!x.warn) g_Game.AlertMessage(at_console,"[WeaponMastery] wfx1 write failed, previous bank retained.\n");
    x.warn=true;
}

int FxKV(CBaseEntity@ e,const string& in key)
{
    CustomKeyvalues@ v=e.GetCustomKeyvalues();
    return v !is null && v.HasKeyvalue(key)?v.GetKeyvalue(key).GetInteger():0;
}

bool FxOn(Profile@ d,int bit)
{
    return d !is null && d.fx && (d.visual.mask & bit)!=0;
}
int FxSkin(Profile@ d,int j)
{
    if(Rank(d,j)!=5) return 0;
    int n=d.visual.color;
    if((d.visual.mask & FX_STILL)!=0 && (n==0 || d.ax[j]-10000<fxUnlock[n])) return 6; // static RGB substitute
    return d.ax[j]-10000>=fxUnlock[n]?n:0;
}
string FxShort(float n)
{
    if(n<1000) return ""+int(n);
    if(n<10000) return ""+int(n/1000)+","+(""+(1000+int(n)%1000)).SubString(1);
    float base=n>=1000000000.0f?1000000000.0f:(n>=1000000?1000000.0f:1000.0f);
    return ""+int(n/base)+"."+int(n/base*10)%10+(base>10000000?"B":(base>10000?"M":"K"));
}
int FxCount(float value) { return value>=999999936.0f?999999999:int(High(0,value)); }
string FxMulti(int n)
{
    if(n>=50) return "地图清洁工";
    if(n>=30) return "战场清道夫";
    if(n>=20) return "毁灭性打击";
    if(n>=10) return "瞬间清场";
    if(n>=8) return "疯狂杀戮";
    if(n>=5) return "五杀";
    return n>=3?"三杀":(n>=2?"双杀":"");
}
string FxGrade(FxFight@ a)
{
    float elapsed=High(1,a.last-a.start);
    float score=a.count+Low(20,a.count/elapsed*3)+Low(10,a.heads)+a.elite*2+a.myth*6+
        Low(15,a.peak)+Low(10,a.changes*2+a.skills*2)+Low(10,elapsed/6);
    int n=score>=400?7:score>=220?6:score>=140?5:score>=90?4:score>=65?3:score>=40?2:score>=20?1:0;
    return fxGrades[n];
}
void FxNote(Profile@ d,const string& in s,int priority,float life=1.3f)
{
    if(!d.fx || !d.feed || fxQuiet || fxLag>=3 || s.IsEmpty()) return;
    FxState@ x=d.visual;
    if(g_Engine.time<x.bannerEnd && priority<x.priority) return;
    x.banner=s; x.bannerEnd=g_Engine.time+life; x.priority=priority;
    if(s!=x.action && (s!=x.sentAction || g_Engine.time>=x.actionAt)) x.action=s;
    d.nextFeed=0; if(d.chain==0) d.refresh=0;
}
void FxRecord(Profile@ d,const string& in title,int value,int old)
{
    d.visual.dirty=true;
    if(!FxOn(d,FX_RECORD) || value<=old || old==0 || d.visual.statAt>g_Engine.time) return;
    d.visual.statAt=g_Engine.time+5;
    FxNote(d,"新纪录 "+title+" "+FxShort(old)+" -> "+FxShort(value)+" (+"+FxCount(100.0f*(value-old)/old)+"%)",2);
}

// Map-local packet budget. A multisegment shape costs one slot per segment and recipient.
int fxSecond=-1, fxUsed=0, fxDropped=0, fxBytes=0, fxLimit=48, fxLag=0;
int fxPrev=0, fxPrevDrop=0, fxPrevBytes=0;
float fxRecover=0;
bool fxQuiet=false;
void FxClock(float now)
{
    int pressure=lagU>=10?3:(lagU>=6?2:(lagU>0?1:0));
    if(pressure>=fxLag){fxLag=pressure; fxRecover=now+2;}
    else if(now>=fxRecover){--fxLag; fxRecover=now+2;}
    if(fxSecond==int(now)) return;
    int active=0;
    for(int id=1;id<=g_Engine.maxClients;++id)
        if(profiles[id] !is null && profiles[id].fx && profiles[id].visual.lastActive>=int(now)-1) ++active;
    fxLimit=active>0?int(Low(48,High(5,160/active))):48;
    fxPrev=fxUsed; fxPrevDrop=fxDropped; fxPrevBytes=fxBytes;
    fxUsed=0; fxDropped=0; fxBytes=0; fxSecond=int(now);
}
bool FxPermit(Profile@ d,int kind,bool key=false,int bytes=26)
{
    if(d is null || !d.fx || fxQuiet || fxLag>=3 || kind<0 || kind>=4) return false;
    if(fxSecond!=int(g_Engine.time)) FxClock(g_Engine.time);
    FxState@ x=d.visual;
    x.lastActive=int(g_Engine.time);
    if(x.epoch!=fxSecond)
    {
        x.epoch=fxSecond; x.quota=0;
        for(int i=0;i<4;++i) x.costs[i]=0;
    }
    int cap=fxLimits[kind];
    if(!key && (fxLag>0 || x.mode==0)) cap=cap/2;
    if(fxUsed>=(key?160:144) || x.quota>=(key?fxLimit:fxLimit-2) ||
        x.costs[kind]>=cap || (fxLag>=2 && !key))
    { ++fxDropped; return false; }
    ++x.costs[kind]; ++x.quota; ++fxUsed; fxBytes+=bytes;
    return true;
}
const array<Vector> fxPalette={
    Vector(230,235,255),Vector(255,58,54),Vector(255,198,45),Vector(55,184,255),
    Vector(188,77,255),Vector(50,255,130),Vector(255,110,30),Vector(40,255,255),
    Vector(175,20,45),Vector(190,200,215),Vector(250,100,185),Vector(160,255,50)
};
Vector FxTint(Profile@ d,int j,int base)
{
    int rank=Rank(d,j);
    if(rank<5) return fxPalette[rank==4?2:(rank==3?4:(rank==2?3:(rank==1?5:base)))];
    int style=FxSkin(d,j);
    if(style!=0) return fxPalette[style==1?2:style==2?4:style==3?7:style==4?1:style==5?6:0];
    int phase=int(g_Engine.time*240)%1080;
    return Vector(Rainbow(phase),Rainbow((phase+720)%1080),Rainbow((phase+360)%1080));
}
void FxBeam(CBasePlayer@ p,Profile@ d,const Vector& in a,const Vector& in b,
    const Vector& in col,int kind,int width=5,int noise=0,bool ring=false,bool key=false)
{
    if(awBeam<=0 || (p.pev.flags & FL_FAKECLIENT)!=0 || !FxPermit(d,kind,key)) return;
    NetworkMessage msg(MSG_ONE_UNRELIABLE,NetworkMessages::SVC_TEMPENTITY,p.edict());
    msg.WriteByte(ring?TE_BEAMCYLINDER:TE_BEAMPOINTS);
    msg.WriteCoord(a.x); msg.WriteCoord(a.y); msg.WriteCoord(a.z);
    msg.WriteCoord(b.x); msg.WriteCoord(b.y); msg.WriteCoord(b.z);
    msg.WriteShort(awBeam); msg.WriteByte(0); msg.WriteByte(0);
    msg.WriteByte(ring?4:(key?3:2)); msg.WriteByte(width); msg.WriteByte(noise);
    msg.WriteByte(int(col.x)); msg.WriteByte(int(col.y)); msg.WriteByte(int(col.z));
    msg.WriteByte(FxOn(d,FX_STILL)?86:(key?205:155)); msg.WriteByte(0); msg.End();
}
void FxRing(CBasePlayer@ p,Profile@ d,const Vector& in pt,const Vector& in color,float size,int kind,bool key=false)
{
    // TE_BEAMCYLINDER expands over its lifetime. Radius is cosmetic, never a damage test.
    FxBeam(p,d,pt,pt+Vector(0,0,Low(1800,size*2.5f)),color,kind,9,0,true,key);
}
// 0 slash, 1 lightning, 2 cross, 3 ring, 4 brackets, 5 fan, 6 ray,
// 7 implosion, 8 rising embers, 9 pillar, 10 net, 11 rain, 12 trail,
// 13 wave, 14 shield, 15 dual beam, 16 orbit, 17 radial spokes.
const array<int> fxEnds={0,1,2,3,2,4,12,0,4,5,17,13,6,17,3,7,1,8,1,17,0,7,3,13,17,2,8,8};
const array<int> fxColors={2,3,0,2,8,3,7,4,1,6,6,9,0,3,6,4,2,3,7,5,1,4,5,6,1,1,5,6};
// Each weapon has three shape/tint pairs in uNames order. Keep the rows aligned.
const array<int> fxForms={
    0,12,7,  1,13,3,   12,15,17, 7,9,13,   2,10,4,   4,10,5,   4,12,1,
    4,15,16, 4,12,9,   3,5,13,   14,6,5,   14,3,15,  6,4,15,   3,11,11,
    12,5,13, 12,16,7,  6,15,9,   6,10,17,  1,11,10,  12,8,10,  9,3,13,
    7,12,10, 3,10,13,  3,17,9,   4,3,10,   16,6,2,   9,14,13,  5,8,16
};
const array<int> fxHues={
    2,7,2,  3,6,0,  7,1,10, 4,1,2,  8,2,1, 3,7,1,  7,7,3,
    4,4,4,  1,6,1,  2,6,0,  9,6,2,  7,3,1, 1,3,4,  3,7,2,
    6,6,2,  4,4,4,  2,7,3,  3,7,0,  7,3,7, 5,2,5,  5,4,2,
    4,1,4,  5,11,5, 6,6,1,  1,1,6,  1,1,1, 5,3,2,  6,6,2
};
void FxShape(CBasePlayer@ p,Profile@ d,int code,const Vector& in pt,const Vector& in c,
    int kind,float size,bool key=false)
{
    if(!d.fx || fxQuiet || fxLag>=3 || (fxLag>=2 && !key)) return;
    Vector r,f,u;
    g_EngineFuncs.AngleVectors(Vector(0,p.pev.v_angle.y,0),f,r,u);
    int count=d.visual.mode==0 || FxOn(d,FX_STILL)?1:(d.visual.mode==1?2:d.visual.mode+1);
    Vector up=u*size, side=r*size, forward=f*size;
    if(code==3 || code==13 || code==14 || code==16)
    {
        FxRing(p,d,pt,c,size,kind,key);
        if(code==3 || count<2) return;
        if(code==13) FxRing(p,d,pt+up*0.12f,c,size*0.56f,kind,key);
        if(code==14) FxRing(p,d,pt+up*0.7f,c,size*0.8f,kind,key);
        if(code==16) FxBeam(p,d,pt-side,pt+side+up*0.2f,c,kind,5,0,false,key);
        return;
    }
    if(code==1 || code==9)
    {
        FxBeam(p,d,pt+up*4,pt,c,kind,code==9?18:7,code==1?36:0,false,key);
        if(count>=2) FxRing(p,d,pt,c,size,kind,key);
        return;
    }
    if(code==6 || code==12 || code==15)
    {
        Vector src=p.GetGunPosition();
        Vector delta=pt-src;
        if(delta.Length()<16) {src=pt-up;delta=up;}
        if(code==12) src=pt-delta*0.26f;
        FxBeam(p,d,src+r*3,pt,c,kind,code==6?9:4,0,false,key);
        if(code==15 && count>=2) FxBeam(p,d,src-r*3,pt+u*3,fxPalette[3],kind,5,0,false,key);
        return;
    }
    if(code==0 || code==2 || code==4)
    {
        if(code==4)
        {
            FxBeam(p,d,pt-side+up,pt-side,c,kind,5,0,false,key);
            FxBeam(p,d,pt+side+up,pt+side,c,kind,5,0,false,key);
            return;
        }
        Vector v=code==0?up*0.45f:up;
        FxBeam(p,d,pt-side-v,pt+side+v,c,kind,7,0,false,key);
        if(count>=2) FxBeam(p,d,pt+side-v,pt-side+v,c,kind,4,0,false,key);
        return;
    }
    for(int i=0;i<count;++i)
    {
        Vector v=i==0?side:i==1?side*(-1):i==2?forward:forward*(-1);
        Vector a=pt, b=pt+v+up*0.4f;
        if(code==5){a=pt-forward; b=pt+v*0.5f;}
        if(code==7){a=pt+v+up; b=pt;}
        if(code==8){a=pt+v*0.35f; b=a+up;}
        if(code==10){a=pt+v; b=pt+up*0.5f;}
        if(code==11){a=pt+v+up*3; b=pt+v*0.25f;}
        FxBeam(p,d,a,b,c,kind,5,code==10?25:0,false,key);
    }
}
void FxSound(CBasePlayer@ p,Profile@ d,int pitch)
{
    if(!FxOn(d,FX_SOUND) || fxQuiet || g_Engine.time<d.visual.nextAudio || FxKV(p,"$i_sfx_mute")!=0 || !FxPermit(d,3,true,32)) return;
    d.visual.nextAudio=g_Engine.time+1;
    g_SoundSystem.PlaySound(p.edict(),CHAN_ITEM,"buttons/bell1.wav",0.24f,ATTN_NONE,0,pitch,p.entindex(),true,p.pev.origin);
}
void FxSkill(CBasePlayer@ p,Profile@ d,int j,const Vector& in pt,bool start=false)
{
    if(!LiveU(d,j) || !FxOn(d,start?FX_START:FX_RUN) || fxQuiet) return;
    FxState@ x=d.visual;
    float now=g_Engine.time;
    if(!start && (now<x.nextSkill || (d.uid!=j && j!=26 && j!=23 && j!=25 && j!=18) || j==20)) return;
    if(!start && j<=1 && (d.modeFX&2)!=0) return;
    x.nextSkill=now+(x.mode==0?0.8f:(x.mode==1?0.34f:0.22f));
    int n=j*3+d.tier;
    Vector c=fxPalette[fxHues[n]];
    if((j==2 && d.tier==2) || (j==0 && Rank(d,j)==5)) c=FxTint(d,j,10);
    if(start)
    {
        FxSound(p,d,115);
        FxNote(d,uNames[n]+" 已激活",3);
        FxRing(p,d,p.pev.origin+Vector(0,0,-18),c,90,3,true);
        if(d.tier==2 && x.mode>=2) FxShape(p,d,8,p.Center(),c,3,40,true);
        return;
    }
    if(j==0 && d.tier<2) {FxShape(p,d,0,pt,c,3,d.tier==0?26:42);return;}
    if((d.modeFX&1)!=0 && (fxForms[n]==6 || fxForms[n]==12 || fxForms[n]==15)) return;
    if(j==4 && d.tier==0)
    {
        int shot=d.roundsU;
        FxShape(p,d,shot==6?13:shot==5?7:shot==3?3:shot==1?2:10,pt,c,3,shot==6?52:18);
        return;
    }
    if(j==8 && d.tier==2 && d.fragU%10!=0) {FxShape(p,d,4,pt,c,3,12);return;}
    FxShape(p,d,fxForms[n],pt,c,3,fxForms[n]==4?9:(d.tier==2?40:26));
}
void FxLock(CBasePlayer@ p,Profile@ d,const Vector& in pos)
{
    if(!FxOn(d,FX_RUN) || d.visual.nextLock>g_Engine.time || !LiveU(d,d.uid)) return;
    d.visual.nextLock=g_Engine.time+0.20f;
    FxShape(p,d,4,pos,fxPalette[fxColors[d.uid]],3,8);
}
void FxBlast(CBasePlayer@ p,Profile@ d,const Vector& in center,float radius,int j)
{
    if(!FxOn(d,FX_HIT) || g_Engine.time<d.visual.nextRing) return;
    d.visual.nextRing=g_Engine.time+0.21f;
    FxRing(p,d,center,fxPalette[j==13?3:6],radius,1);
}

// Keep a bounded list of unresolved health samples. The next hit on the same
// entity closes the previous sample before changing attacker, even for NPC damage.
void FxObserve(Profile@ d,Strike@ s,CBaseEntity@ m,int bits)
{
    if(d is null || !((s.uid>=0 && s.uid<GUNS) || (s.uid<0 && s.skill>=0)) || m.pev.health<=0) return;
    CBaseMonster@ mob=cast<CBaseMonster@>(m);
    s.head=!s.extra && !d.internalHit && ((bits & DMG_BULLET)!=0 || s.uid==4) && mob !is null && mob.m_LastHitGroup==1;
    s.direct=!s.extra && !d.internalHit && (bits & DMG_BLAST)==0;
    s.before=m.pev.health;
    if(s.rarity>0) s.block=FxKV(m,"$i_lf_block");
    s.full=m.pev.max_health>0 && s.before>=m.pev.max_health;
    s.at=m.Center();
    s.life=d.token;
    s.seq=d.visual.seq;
    if(d.visual.pending.length()<48) d.visual.pending.insertLast(s);
    else
    {
        // Compact once on saturation; never clear a newer attack on the same slot.
        for(int i=int(d.visual.pending.length())-1;i>=0;--i)
            if(d.visual.pending[i].settled) d.visual.pending.removeAt(i);
        if(d.visual.pending.length()<48) d.visual.pending.insertLast(s);
    }
}
void FxDps(Profile@ d,float now)
{
    FxState@ x=d.visual;
    if(now<x.second+1) return;
    int amount=FxCount(x.sum);
    if(amount>x.dps){FxRecord(d,"秒伤",amount,x.dps); x.dps=amount;}
    x.second=now; x.sum=0;
}
void FxBucket(FxState@ x,int id,Strike@ s,float amount,bool lethal)
{
    int w=s.rarity*4+(s.head?2:0)+(amount>=500?1:0);
    int k=0;
    for(int i=0;i<6;++i)
    {
        if(x.bucket[i]==id){ k=i; break; }
        if(x.bucket[i]==0 || x.weight[i]<x.weight[k] ||
           (x.weight[i]==x.weight[k] && x.values[i]<x.values[k])) k=i;
    }
    if(x.bucket[k]!=id)
    {
        if(x.bucket[k]!=0 && (x.weight[k]>w || (x.weight[k]==w && x.values[k]>=amount)))
        {x.overflow+=amount;return;}
        x.overflow+=x.values[k]; x.values[k]=0; x.bucket[k]=id; x.weight[k]=0;
        x.popFlags[k]=0;
    }
    x.values[k]+=amount; x.positions[k]=s.at;
    if(w>x.weight[k]) x.weight[k]=w;
    if(lethal) x.popFlags[k]|=SdivEmit::DMG_KILL;
    if(s.head) x.popFlags[k]|=SdivEmit::DMG_HEADSHOT;
    if(x.values[k]>=150) x.popFlags[k]|=SdivEmit::DMG_HEAVY;
}
void FxSettle(Strike@ s,bool killed=false)
{
    if(s is null || s.before<=0 || s.settled) return;
    s.settled=true;
    CBaseEntity@ m=s.victim.GetEntity();
    CBasePlayer@ p=cast<CBasePlayer@>(s.attacker.GetEntity());
    if(m is null || p is null || !p.IsConnected() || !p.IsAlive()) return;
    Profile@ d=profiles[p.entindex()];
    if(d is null || d.token!=s.life) return;
    float now=g_Engine.time;
    if(!killed && (now-s.time>0.40f || !m.IsAlive())) return;
    float amount=s.before-(killed?0.0f:High(0,m.pev.health));
    FxState@ x=d.visual;
    if(s.rarity>0 && !killed && FxOn(d,FX_HIT) && now>=x.nextHit)
    {
        int block=FxKV(m,"$i_lf_block");
        if(block!=s.block)
        {
            x.nextHit=now+0.18f;
            int type=block%10;
            FxNote(d,type==1?"绝对防御":type==2?"能量吸收":type==3?"抗性抵挡":"不屈锁血",2,0.6f);
            FxShape(p,d,type==3?17:14,s.at,fxPalette[type==3?9:7],1,15);
        }
    }
    if(amount<=0) return;
    FxDps(d,s.time);
    x.sum+=amount;
    if(x.fight.count==0 || s.time-x.fight.last<CHAIN_TIME) x.fight.damage+=amount;
    else x.nextDamage+=amount;
    // Only group direct pellets/penetration in a known firing scope, never separate
    // projectiles that happen to land in the same frame or a delayed health sample.
    if(s.direct && (killed || now==s.time))
    {
        if(s.seq>0 && (s.uid==9 || s.uid==12 || s.uid==4 || s.uid==2 || s.uid==3))
        {
            if(x.batchGun!=s.uid || x.lastShot!=s.seq){x.batch=0;x.batchGun=s.uid;x.lastShot=s.seq;}
            x.batch+=amount;
        }
        else x.batch=amount;
        int value=FxCount(x.batch);
        if(value>x.single){FxRecord(d,"单击",value,x.single);x.single=value;}
    }
    if(!d.fx || fxQuiet || fxLag>=3) return;
    if(killed && s.uid==4 && LiveU(d,4) && d.tier==0 && d.roundsU==6 && FxOn(d,FX_RUN))
        FxShape(p,d,13,s.at,fxPalette[8],3,52,true);
    if(FxOn(d,FX_DIGITS)) FxBucket(x,m.entindex(),s,amount,killed);
    if(killed) return;
    if(now>=x.nextHit && (FxOn(d,FX_HIT) || (s.head && FxOn(d,FX_HEAD))))
    {
        bool head=s.head && FxOn(d,FX_HEAD);
        x.nextHit=now+(x.mode==0?0.32f:0.12f);
        FxShape(p,d,head?2:0,s.at,fxPalette[head?1:0],1,head?8:4);
        if(head) FxNote(d,"爆头",1,0.38f);
    }
    if(s.uid>=0 && LiveU(d,s.uid)) FxSkill(p,d,s.uid,s.at);
    else if(!s.extra && s.uid>=0 && Rank(d,s.uid)>0 && s.uid>=2 && s.uid<=12 && s.uid!=9)
        Trail(p,d,p.GetGunPosition(),s.at,s.uid);
}
void FxAfter(int index,CBasePlayer@ p)
{
    if(index<1 || index>=int(hits.length())) return;
    Strike@ s=hits[index];
    if(s !is null && !s.settled && s.time==g_Engine.time && s.attacker.GetEntity() is p)
        FxSettle(s);
}
void FxFlushHits(Profile@ d)
{
    FxState@ x=d.visual;
    for(uint i=0;i<x.pending.length();++i) FxSettle(x.pending[i]);
    x.pending.resize(0);
}
void FxDigits(CBasePlayer@ p,Profile@ d,float now)
{
    FxState@ x=d.visual;
    if(now<x.nextDigits) return;
    x.nextDigits=now+(x.mode==0?0.4f:0.20f);
    bool show=FxOn(d,FX_DIGITS) && !fxQuiet && fxLag<3;
    bool enhanced=show && SdivEmit::IsActive(p);
    float total=x.overflow;
    int pick=-1;
    for(int i=0;i<6;++i)
    {
        if(x.bucket[i]==0) continue;
        total+=x.values[i];
        if(pick<0 || x.weight[i]>x.weight[pick] || (x.weight[i]==x.weight[pick] && x.values[i]>x.values[pick])) pick=i;
    }
    if(show && total>=1 && pick>=0)
    {
        if(enhanced)
        {
            // Reserve the highest priority pop. Collapse the rest on lower presets.
            int count=0;
            for(int turn=0;turn<=6;++turn)
            {
                int i=turn==0?pick:turn-1;
                if((turn>0 && i==pick) || x.bucket[i]==0) continue;
                if((x.mode<2 || fxLag>0) && count>0) break;
                if(!FxPermit(d,1,false,64)) break;
                int amount=FxCount(x.mode<2 || fxLag>0?total:x.values[i]+(turn==0?x.overflow:0));
                SdivEmit::SendDamagePop(p,x.positions[i]+Vector(0,0,12),amount,x.popFlags[i]);
                ++count;
            }
        }
        else
        {
            x.numbers="实扣 "+FxShort(total);
            if(x.mode>=2 && total>x.values[pick]) x.numbers+="  主目标 "+FxShort(x.values[pick]);
            x.digitEnd=now+0.5f; d.refresh=0;
        }
    }
    for(int i=0;i<6;++i) {x.bucket[i]=0; x.values[i]=0; x.weight[i]=0;}
    x.overflow=0;
}
void FxCloseMulti(Profile@ d)
{
    FxFight@ a=d.visual.fight;
    int n=a.multi;
    a.multi=0;
    if(n<2) return;
    if(n>a.peak) a.peak=n;
    if(n>d.visual.topMulti)
    {
        FxRecord(d,"多杀",n,d.visual.topMulti);
        d.visual.topMulti=n;
    }
    if(FxOn(d,FX_STREAK))
    {
        string multi=FxMulti(n)+" x"+n;
        if(d.visual.priority==6 && g_Engine.time<d.visual.bannerEnd)
            FxNote(d,multi+" "+SdivEmit::TruncateUtf8(d.visual.banner,78),6);
        else FxNote(d,multi,4);
    }
}
void FxXP(CBasePlayer@ p,FxFight@ a)
{
    // XP owns this monotonically increasing counter, including resets on map change.
    int value=FxKV(p,"$i_pxp_fx");
    int gain=value-a.xpCursor;
    if(gain<0) gain+=1000000000;
    if(gain>0 && gain<500000000) a.xp=FxCount(float(a.xp)+gain);
    a.xpCursor=value;
}
void FxEndFight(CBasePlayer@ p,Profile@ d,bool show)
{
    FxState@ x=d.visual;
    FxFight@ a=x.fight;
    FxCloseMulti(d);
    FxXP(p,a);
    if(a.count>0)
    {
        string title=a.gun<0?"通用":tags[a.gun];
        string grade=FxOn(d,FX_SCORE)?" "+FxGrade(a):"";
        x.card=title+grade+" "+a.count+"杀 "+int(a.last-a.start)+"秒 峰值"+a.peak+"杀 伤害"+FxShort(a.damage)
            +"\n爆头"+a.heads+" 精英及以上"+a.elite+" 神话"+a.myth+" XP+"+a.xp+" 觉醒+"+a.ax+" 回复"+a.hp+"/"+a.ap;
        if(show && !fxQuiet && a.count>=20 && FxOn(d,FX_CARD) && d.feed)
        {
            if(SdivEmit::IsActive(p))
            {
                string s="结算 "+title+grade+" "+a.count+"杀 伤害"+FxShort(a.damage)+"  !record";
                if(FxPermit(d,3,true,144)) SdivEmit::SendAction(p,"bonus",s);
            }
            else
            {
                string titleEn=a.gun<0?"All":tags[a.gun];
                string sEn="Summary "+titleEn+grade+" "+a.count+"K DMG "+FxShort(a.damage)+"  !record";
                HUDTextParams h;
                h.channel=FEED_CHANNEL; h.x=-1.0f; h.y=0.70f; h.effect=0;
                h.r1=255;h.g1=220;h.b1=90;h.holdTime=2.5f;h.fadeoutTime=0.15f;
                g_PlayerFuncs.HudMessage(p,h,sEn);
            }
        }
    }
    @x.fight=FxFight();
    x.fight.damage=x.nextDamage; x.nextDamage=0; x.action=""; x.bannerEnd=0; x.bonusCD=0;
}
void FxKill(CBasePlayer@ p,Profile@ d,CBaseMonster@ m,Strike@ s,int hp,int ap,int award,float cd)
{
    float now=g_Engine.time;
    FxState@ x=d.visual;
    if(x.fight.count>0 && now-x.fight.last>=CHAIN_TIME) FxEndFight(p,d,false);
    FxFight@ a=x.fight;
    if(a.multi>0 && now-a.window>=1) FxCloseMulti(d);
    if(a.multi==0) a.window=now;
    if(a.count==0){a.start=now;x.previousBest=x.best;a.xpCursor=FxKV(p,"$i_pxp_fx");}
    ++a.multi; ++a.count; a.last=now;
    if(a.multi>a.peak) a.peak=a.multi;
    if(s.head) ++a.heads;
    int j=s.uid;
    int q=s.rarity>=0 && s.rarity<=6?s.rarity:0;
    if(q>0) ++a.elite;
    if(q==5) ++a.myth;
    a.hp+=int(High(0,hp)); a.ap+=int(High(0,ap)); a.ax+=award;
    if(d.feed && cd>0 && FxOn(d,FX_PASSIVE)) x.bonusCD+=int(cd*10+0.5f);
    if(a.count>x.best)
    {
        if(x.previousBest>0 && a.count==x.previousBest+1) FxRecord(d,"连杀",a.count,x.previousBest);
        x.best=a.count; x.dirty=true;
    }
    if(j>=0 && j<GUNS)
    {
        if(a.lastGun>=0 && j!=a.lastGun) ++a.changes;
        a.lastGun=j;
        ++a.byGun[j];
        if(a.gun<0 || a.byGun[j]>a.byGun[a.gun]) a.gun=j;
        if(x.kills[j]<999999999) ++x.kills[j];
        x.dirty=true;
        if(FxOn(d,FX_MILE)) for(int k=0;k<6;++k)
            if(x.kills[j]==fxThresholds[k]) x.milestone=tags[j]+" "+fxMilestones[k]+" "+x.kills[j]+"杀";
    }
    if(q==5)
    {
        int stamp=FxKV(m,"$i_lf_fxspawn");
        int elapsed=int(now*1000)-stamp;
        if(stamp>0 && elapsed>0 && elapsed<999999999 && (x.fastest==0 || elapsed<x.fastest))
        {x.fastest=elapsed;x.dirty=true;}
    }
    if(!d.fx || fxQuiet || fxLag>=3) return;
    int priority=q*4+(s.head?2:0)+(s.full?1:0);
    if((q>0 && FxOn(d,FX_ELITE)) || FxOn(d,FX_FINISH) || (s.head && FxOn(d,FX_HEAD)) || (j>=0 && LiveU(d,j) && FxOn(d,FX_RUN)))
    {
        if(priority>x.queued)
        {
            x.queued=priority; x.queuedGun=j; x.quality=q; x.point=m.Center();
            x.queuedHead=s.head; x.queuedFull=s.full; x.queuedTime=now;
            x.queuedSkill=(j>=0 && LiveU(d,j))?3*j+d.tier:-1;
        }
    }
    if(q>=3 && FxOn(d,FX_ELITE) && (priority>x.tickPriority || now>x.bannerEnd))
    {
        x.tickPriority=priority;
        string label=q==6?"世界BOSS":QUALITY[q];
        FxNote(d,"讨伐 "+label+(award>0?" 觉醒+"+award:""),6,1.6f);
    }
    else if(s.head && FxOn(d,FX_HEAD)) FxNote(d,"爆头击杀",1,0.6f);
    else if(j==4 && s.direct && FxOn(d,FX_FINISH)) FxNote(d,"左轮处决",1,0.6f);
    else if(s.full && FxOn(d,FX_FINISH)) FxNote(d,"一击毙命",1,0.6f);
    int step=SdivEmit::FxTier(a.count);
    if(step>0 && step>SdivEmit::FxTier(a.count-1) && FxOn(d,FX_STREAK))
    {
        x.rank=step;
        FxNote(d,SdivEmit::FxTitle(a.count)+" "+a.count+"连杀",3);
    }
}

void FxCelebration(CBasePlayer@ p,Profile@ d,int q,const Vector& in pt)
{
    if(q<1 || q>6 || !FxOn(d,FX_ELITE)) return;
    int hue=q==1?5:q==2?3:q==3?4:q==4?6:1;
    if(q>=5 && FxOn(d,FX_MYTH) && d.visual.mode>0 && fxLag==0 && !FxOn(d,FX_STILL))
    {
        d.visual.mythStep=1; d.visual.mythAt=g_Engine.time+0.18f; d.visual.mythPoint=pt;
        FxShape(p,d,7,pt,fxPalette[2],2,45,true);
    }
    else FxShape(p,d,q>=4?9:q==1?3:13,pt,fxPalette[hue],2,24+6*q,true);
    if(q!=6 || fxLag>0) return;
    // Only this rare event fans out. Opt-in belongs to the viewer, never the shooter.
    for(int i=1;i<=g_Engine.maxClients;++i)
    {
        Profile@ v=profiles[i];
        if(!FxOn(v,FX_TEAM) || v.visual.mode<2 || i==p.entindex()) continue;
        CBasePlayer@ other=g_PlayerFuncs.FindPlayerByIndex(i);
        if(other is null || !other.IsConnected() || !other.IsAlive() || (other.Center()-pt).Length()>1100) continue;
        if(OpenPath(other,other.GetGunPosition(),pt)) FxRing(other,v,pt,fxPalette[2],90,2,true);
    }
}
void FxShowKill(CBasePlayer@ p,Profile@ d,float now)
{
    FxState@ x=d.visual;
    if(!d.fx || fxQuiet || fxLag>=3) {x.queued=-1;x.mythStep=0;x.rank=0;return;}
    if(x.rank>0)
    {
        if(FxOn(d,FX_STREAK) && now>=x.nextParty)
        {
            int level=x.rank;
            x.nextParty=now+0.8f;
            FxShape(p,d,level>=10?13:level==6 || level==7?1:3,p.pev.origin-Vector(0,0,22),
                fxPalette[level>=8?1:level>=5?2:level>=3?4:0],3,32+level*5,true);
        }
        x.rank=0;
    }
    if(x.mythStep>0 && now>=x.mythAt)
    {
        if(FxOn(d,FX_ELITE) && FxOn(d,FX_MYTH) && fxLag==0 && now<x.mythAt+0.45f)
        {
            int k=x.mythStep++;
            FxShape(p,d,k==1?3:k==2?9:13,x.mythPoint,fxPalette[k==2?2:1],2,k==3?140:65,true);
            x.mythAt=now+0.18f;
            if(k==3) x.mythStep=0;
        }
        else x.mythStep=0;
    }
    if(x.queued<0) return;
    x.queued=-1;
    if(now-x.queuedTime>0.46f) return;
    int q=x.quality, j=x.queuedGun;
    if(q==0 && (now<x.nextKill || x.mode==0 || fxLag>=2)) return;
    x.nextKill=now+(x.mode==1?0.30f:0.17f);
    Vector pt=x.point;
    if((p.Center()-pt).Length()>2600 || !OpenPath(p,p.GetGunPosition(),pt)) return;
    if(q>0) FxCelebration(p,d,q,pt);
    if(q>=4 && FxOn(d,FX_ELITE)) return;
    if(x.queuedSkill>=0 && j>=0 && x.queuedSkill==3*j+d.tier && LiveU(d,j) && FxOn(d,FX_RUN))
        FxSkill(p,d,j,pt);
    if(x.queuedHead && FxOn(d,FX_HEAD)) FxShape(p,d,2,pt,fxPalette[1],2,10);
    else if(j>=0 && FxOn(d,FX_FINISH))
    {
        int form=Rank(d,j)>=3 || x.mode>=2?fxEnds[j]:(x.queuedFull?2:0);
        if(j<2 && (d.modeFX&2)!=0) return;
        if(form==6 && (d.modeFX&1)!=0) form=0;
        FxShape(p,d,form,pt,fxPalette[fxColors[j]],2,Rank(d,j)>=4?26:15);
    }
}
void FxFrame(CBasePlayer@ p,Profile@ d,float now)
{
    FxState@ x=d.visual;
    FxFlushHits(d); FxDps(d,now); FxDigits(p,d,now);
    if(x.fight.count>0)
    {
        FxXP(p,x.fight);
        if(now-x.fight.window>=1 && x.fight.multi>0) FxCloseMulti(d);
    }
    FxShowKill(p,d,now);
    if(!x.milestone.IsEmpty())
    {
        if(!fxQuiet && FxOn(d,FX_MILE)) Tell(p,x.milestone);
        x.milestone="";
    }
    int j=d.uid;
    if(j>=0 && j<GUNS && x.armed[j] && now>=d.readyAt[ClockU(j)] && d.ability==0)
    {
        x.armed[j]=false;
        if(FxOn(d,FX_READY) && !fxQuiet && LimitU(d,j)>=0)
        {
            FxNote(d,"[R] "+uNames[3*j+PickU(d,j)]+" 已就绪",3);
            FxSound(p,d,95);
            d.refresh=0;
        }
    }
    if(!x.action.IsEmpty())
    {
        if(d.feed && d.fx && !fxQuiet && SdivEmit::IsActive(p) && FxPermit(d,3,true,144))
        {
            SdivEmit::SendAction(p,"bonus",x.action);
            x.sentAction=x.action; x.actionAt=now+0.55f;
        }
        x.action="";
    }
}
void FxReset(CBasePlayer@ p,Profile@ d)
{
    FxState@ x=d.visual;
    if(x.fight.count>0) FxEndFight(p,d,false);
    @x.fight=FxFight();
    x.pending.resize(0); x.nextDamage=0; x.queued=-1; x.mythStep=0; x.rank=0;
    x.action=""; x.bannerEnd=0; x.digitEnd=0; x.overflow=0; x.bonusCD=0;
    x.pierce=0; x.splash=0; x.beam=0; x.fields=0; x.burn=0; x.clouds=0;
    x.sum=0; x.batch=0; x.batchGun=-1; x.tagUntil=0; x.tagCount=0;
    for(int i=0;i<6;++i){x.bucket[i]=0;x.values[i]=0;x.weight[i]=0;}
    for(int i=0;i<28;++i) x.armed[i]=false;
}
void FxCast(CBasePlayer@ p,Profile@ d)
{
    int j=d.form;
    if(j<0 || j>=GUNS) return;
    d.visual.armed[j]=true;
    ++d.visual.fight.skills;
    FxSkill(p,d,j,p.Center(),true);
    if(d.visual.mode==3 && FxOn(d,FX_START) && FxOn(d,FX_SHAKE) && !FxOn(d,FX_STILL)
        && fxLag==0 && FxPermit(d,3,true,8))
    {
        NetworkMessage m(MSG_ONE_UNRELIABLE,NetworkMessages::ScreenShake,p.edict());
        m.WriteShort(1536); m.WriteShort(640); m.WriteShort(4096); m.End();
    }
}
int FxStacks(Profile@ d,float now)
{
    int stacks=GlockStacks(d,now);
    if(Rank(d,2)>=3) stacks=stacks*5/3;
    if(Rank(d,2)>=1) stacks+=(stacks/10)*10;
    return stacks;
}
string FxHint(CBasePlayer@ p,Profile@ d,int j)
{
    if(j<0 || !FxOn(d,FX_PASSIVE) || fxQuiet) return "";
    float now=g_Engine.time;
    int rank=Rank(d,j);
    FxState@ x=d.visual;
    bool live=LiveU(d,j);
    if(live && d.activeUntil-now<=3) return "即将结束 "+TimeLeft(d.activeUntil)+"秒";
    if(j==0 && live && d.tier==1) return "拔刀余量 "+(5-d.roundsU)+"/5";
    if(j==0 && rank>=2) return rank==5?"剑气 "+(live?9:5)+"线":"剑气 "+d.shots[0]%3+"/3";
    if(j==1 && rank==5) return (p.pev.button & IN_ATTACK2)!=0?"重击强化":"右键重击";
    if(j==2) return "续杀 "+GlockStacks(d,now)+"层 +"+FxStacks(d,now)*3+"% 吸血"+(live && d.tier==1?100:rank>=2?40:20)+"%";
    if(j==3 && rank==5) return "强化弹 "+d.shots[j]%5+"/5";
    if(j==4 && live && d.tier==0)
    {
        int next=d.roundsU+1;
        return "余弹 "+(7-next)+" 下发 "+(next==6?"处决":next==5?"聚怪":next==3?"爆炸":next==1?"贯穿":"弹射");
    }
    if(j==4 && rank>=4) return "第六弹 "+d.shots[j]%6+"/6";
    if((j==5 || j==7 && rank>=4 || j==17) && now-d.focusAt<=1 && d.focus.IsValid())
    {
        float duration=High(0,d.focusAt-d.streakStart);
        float bonus=j==5?Low(rank>=3?5:3,duration*2):Low(j==7?3:rank>=4?10:5,duration);
        return "持续倍率 "+int(100+bonus*100)+"%";
    }
    if(j==6 && rank>=2) return (p.pev.velocity.Length()>40?"移动射击 ":"静止 ")+
        string(rank>=3 && (p.pev.flags & FL_ONGROUND)==0?"空中强化":"");
    if(j==8)
    {
        int n=rank>=2?2:3;
        string s="回榴弹 "+d.rifleKills+"/"+n+" 右"+d.explosiveKills+"/"+n;
        if(live && (d.tier>0 || rank==5))
        { int gate=d.tier==0?8:5; s+=" 自动"+d.shots[8]%gate+"/"+gate; }
        return s;
    }
    if(j==9) return "穿甲 "+(rank==5?24:rank>=1?16:Pellets(d.lv[4]))+"丸"+(live && d.tier==2?" x2":"");
    GunState@ st=slots[p.entindex()];
    if(j==10 && st !is null) return "预热 "+st.burst+"/80 射速 "+(100+5*st.burst)+"%"+(rank==5 && st.burst>=80?" 三倍":"");
    if(j==11) return live && d.tier==0?"重装减伤 80%":rank==5?"开火减伤 70%":"旋转预热";
    if(j==12) return x.pierce>0?"上次命中 "+x.pierce+" 距离 "+x.range:"";
    if(j==13) return "半径 "+int(BoltRadius(d.lv[7])*ReachScale(d,j))+" 溅射 "+x.splash;
    if(j==14 && rank==5) return "核爆 "+d.shots[j]%5+"/5";
    if(j==15 && rank==5) return "黑洞 "+d.shots[j]%3+"/3";
    if(j==16) return (p.pev.button & IN_ATTACK2)!=0?"蓄力中":"光束额外命中 "+x.beam;
    if(j==18 && rank==5) return "雷霆 "+d.shots[j]%10+"/10";
    if(j==20) return x.petRank>0?"最高品质 "+QUALITY[x.petRank]:"普通召唤";
    if(j==21 && live && d.tier==1) return "吞噬 "+int(Low(20,d.fragU))+"/20";
    if(j==23) return "回手雷 "+d.shots[j]%3+"/3";
    if(j==24 && live && d.tier==0) return "爆破标记 "+d.marks+"/15 "+(x.nextMark>now?""+TimeLeft(x.nextMark)+"秒":"");
    if(j==25) return "防御区 "+x.fields;
    if(j==27 && x.burn>0) return "最高灼烧 "+x.burn+"层";
    if(j==22 && x.clouds>0) return "毒云 "+x.clouds+" 区";
    if(j==26) return "治疗 "+x.care+" 救援 "+x.revives;
    if((j==19 || j==22 || j==27) && x.tag==j && now<x.tagUntil)
        return (j==19?"追击命中 ":j==22?"感染命中 ":"灼烧命中 ")+string("")+x.tagCount;
    return "";
}

// Reuse UltSelect's deferred EHandle + menu generation check. At most seven rows.
const array<int> fxPages={0,1,2,3,19,20, -1, 4,5,6,7,8,9,-1, 10,11,12,13,14,15,-1, 16,17,18,21,22,23,-1};
void FxMenu(CBasePlayer@ p,Profile@ d,CTextMenu@ m,int page,int choice)
{
    FxState@ x=d.visual;
    if(page<0 || page>3) return;
    if(choice==6) page=(page+1)%4;
    else if(choice>=0 && choice<6)
    {
        int k=fxPages[page*7+choice];
        if(k<19) x.mask^=1<<k;
        else if(k==19 || k==20 || k==21){d.modeFX^=1<<(k-19);d.dirtyU=true;}
        else if(k==22){x.mode=(x.mode+1)%4; d.fx=true; d.dirty=true;}
        else if(k==23)
        {
            x.color=(x.color+1)%6;
            if(x.color>0) Tell(p,fxSkinNames[x.color]+" 需要五觉后 +"+fxUnlock[x.color]+" 点，未达标的武器自动回退。");
        }
        d.refresh=0; x.dirty=true;
    }
    d.menuGun=-2-page;
    m.SetTitle("战斗特效 "+(page+1)+"/4 "+(d.fx?"[开]":"[关]")+(fxLag>0 || fxQuiet?" 限流":"")+"  !aw fx 总开关");
    for(int i=0;i<6;++i)
    {
        int k=fxPages[page*7+i];
        if(k<19) m.AddItem(((x.mask & (1<<k))!=0?"[开] ":"[关] ")+fxLabels[k]);
        else if(k<=21) m.AddItem(string((d.modeFX & (1<<(k-19)))==0?"[开] ":"[关] ")+(k==19?"彩色弹道":k==20?"近战刀光":"枪口闪光"));
        else if(k==22) m.AddItem("档位 ["+fxPreset[x.mode]+"] 点击切换");
        else m.AddItem("外观 ["+fxSkinNames[x.color]+"] 点击切换");
    }
    m.AddItem(page==3?"返回首页":"下一页");
}
void FxCommand(CBasePlayer@ p,const CCommand@ cmd)
{
    if(p is null || !p.IsConnected()) return;
    Profile@ d=PlayerData(p);
    if(d is null) return;
    FxState@ x=d.visual;
    if(g_Engine.time<x.nextHelp) return;
    x.nextHelp=g_Engine.time+0.25f;
    int id=p.entindex();
    string key=cmd.ArgC()>1?cmd[1]:"";
    if(cmd[0]=="!record")
    {
        if(key=="" && IsIn4UltActive(p))
        {
            SyncIn4WmSnapshot(p,d);
            CustomKeyvalues@ kv=p.GetCustomKeyvalues();
            if(kv !is null)
            {
                d.in4WmOpenSeq=(d.in4WmOpenSeq>=200000000)?1:(d.in4WmOpenSeq+1);
                kv.SetKeyvalue("$i_wm_open_wm_seq",(d.in4WmOpenSeq<<2)|2);
            }
            return;
        }
        x.nextHelp=g_Engine.time+1;
        Tell(p,"最高连杀 "+x.best+" 多杀 "+x.topMulti+" 单击 "+FxShort(x.single)+" 秒伤 "+FxShort(x.dps)+" 神话 "+(x.fastest>0?""+x.fastest+"ms":"暂无"));
        int j=EquippedId(p);
        if(j>=0)
        {
            string title="成长中";
            for(int k=0;k<6;++k) if(x.kills[j]>=fxThresholds[k]) title=fxMilestones[k];
            Tell(p,tags[j]+" 累计 "+x.kills[j]+"杀 "+title+" 觉醒额外 "+int(High(0,d.ax[j]-10000)));
        }
        if(!x.card.IsEmpty()) Tell(p,"上轮 "+x.card);
        return;
    }
    if(key=="stats" || key=="pause" || key=="resume")
    {
        if(g_PlayerFuncs.AdminLevel(p)<ADMIN_YES) return;
        if(key!="stats") fxQuiet=key=="pause";
        Tell(p,"装饰 "+(fxQuiet?"暂停":"启用")+" 降级 "+fxLag+"/3 上秒消息 "+fxPrev+"/160 预算字节 "+fxPrevBytes+" 丢弃 "+fxPrevDrop+" 单人额度 "+fxLimit);
        return;
    }
    if(key=="off" || key=="on" || key=="reset")
    {
        if(key=="reset"){x.mask=FX_BASE; x.mode=1; x.color=0; d.modeFX=0; d.dirtyU=true;}
        d.fx=key!="off"; d.dirty=true; x.dirty=true; d.refresh=0;
        Tell(p,d.fx?"个人特效开启":"个人特效关闭");
        return;
    }
    if(key=="" && IsIn4UltActive(p))
    {
        SyncIn4WmSnapshot(p,d);
        CustomKeyvalues@ kv=p.GetCustomKeyvalues();
        if(kv !is null)
        {
            d.in4WmOpenSeq=(d.in4WmOpenSeq>=200000000)?1:(d.in4WmOpenSeq+1);
            kv.SetKeyvalue("$i_wm_open_wm_seq",(d.in4WmOpenSeq<<2)|1);
        }
        return;
    }
    int page=Number(key,4);
    int seq=++awSeq[id];
    g_Scheduler.SetTimeout("UltMenu",0.06f,EHandle(p),seq,-1,page>0?-1-page:-2);
}
