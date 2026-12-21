"""進入の読み: レースごとに、選手の材料(その日より前)と実際の並び。全24場"""
import collections, os, sys, json
import numpy as np
REPO="/home/claude/suzuhaya5666-lgtm/boatdata"; sys.path.insert(0, os.path.join(REPO,"scripts")); os.chdir(REPO)
import model as m, gzip
_bc={}
def bday(day):
    if day in _bc: return _bc[day]
    d={}
    for sub in ("before_other","before_past"):
        p=os.path.join("data",sub,f"{day:%Y}",f"{day:%Y%m%d}.json.gz")
        if os.path.exists(p): d.update(json.load(gzip.open(p,"rt",encoding="utf-8")))
    bd=os.path.join("/home/claude/boatdata/data/before",f"{day:%Y%m%d}")
    if os.path.isdir(bd):
        for fn in os.listdir(bd):
            try: d.setdefault(fn[:-5], json.load(open(os.path.join(bd,fn))))
            except Exception: pass
    _bc.clear(); _bc[day]=d; return d
races=sorted(((d,c,r,[e for e in r["entries"].values() if m.started(e)]) for d,c,r in m.load_races()), key=lambda x:(x[0],x[1],int(x[2]["no"])))
BASE=[1,2,3,4,5,6]
ORD={}; MOVES=[]
for b in BASE:
    for t in BASE:
        if t==b: continue
        o=[x for x in BASE if x!=b]; o.insert(t-1,b); o=tuple(o)
        ORD.setdefault(o,len(ORD)+1); MOVES.append((b,t,ORD[o]))
NALT=len(ORD)+2   # 0 枠なり, 1..25, 最後 それ以外
IN=collections.defaultdict(lambda: np.zeros(2))     # (選手,号艇) [回数, 枠より内]
INA=collections.defaultdict(lambda: np.zeros(2))    # 選手 全号艇
TG=collections.defaultdict(lambda: np.zeros(7))     # 選手 内に入ったときのコース
OUT6=collections.defaultdict(lambda: np.zeros(2))   # 選手 1〜5号艇で [回数, 6コース]
DS=collections.defaultdict(lambda: np.zeros(2))     # 選手 外に内へ入られたとき [回数, 外へ出た]
TJ=collections.defaultdict(lambda: np.zeros(2))     # 選手 展示 [回数, チルト+1.0以上]
OUTB=collections.defaultdict(lambda: np.zeros(2))   # (選手,号艇) [回数, 枠より外]
gIN=np.zeros((7,2)); gTJ=np.zeros(2); gOB=np.zeros((7,2)); gTG=np.zeros((7,7)); gO6=np.zeros(2); gDS=np.zeros(2)
mx=0; rows=[]
codes=sorted({c for _,c,_,_ in races}); ci={c:i for i,c in enumerate(codes)}
lg=lambda p: np.log(p/(1-p))
for d,code,r,ents in races:
    bs={e["boat"]:e for e in ents}
    if sorted(bs)!=BASE or any(not e.get("course") for e in ents): continue
    for e in ents: mx=max(mx,int(e["regno"]))
    order=tuple(b for b,_ in sorted(((b,bs[b]["course"]) for b in BASE), key=lambda x:x[1]))
    y=0 if order==tuple(BASE) else ORD.get(order,NALT-1)
    bb=bday(d).get(f"{code}_{int(r['no']):02d}") or {}
    tl={b:(bb.get('entries') or {}).get(str(b),{}).get('tilt') for b in BASE}
    st=bb.get('start') or []
    EO=tuple(x['boat'] for x in sorted(st,key=lambda x:x['course'])) if len(st)==6 else None
    F=np.zeros((7,11))
    for b in BASE:
        rg=bs[b]["regno"]; A=INA[rg]; a=IN[(rg,b)]
        gp=(gIN[b,1]+1)/(gIN[b,0]+2)
        pin=(a[1]+10*((A[1]+5*gp)/(A[0]+5)))/(a[0]+10)
        tg=(TG[rg][1:]+3*(gTG[b,1:]+0.1)/(gTG[b,1:].sum()+0.6))/(TG[rg][1:].sum()+3)
        o6=OUT6[rg]; g6=(gO6[1]+1)/(gO6[0]+2); p6=(o6[1]+5*g6)/(o6[0]+5)
        ds=DS[rg]; gd=(gDS[1]+1)/(gDS[0]+2); pds=(ds[1]+10*gd)/(ds[0]+10)
        age=mx-int(rg)
        F[b]=[lg(min(max(pin,1e-4),1-1e-4)), 0, lg(min(max(p6,1e-4),1-1e-4)), float(age<50), float(50<=age<100), float(100<=age<200), np.log1p(o6[0]), lg(min(max(pds,1e-4),1-1e-4)), 0, 0, 0]
        F[b,1]=0
        tj=TJ[rg]; gt=(gTJ[1]+1)/(gTJ[0]+2); F[b,9]=lg(min(max((tj[1]+10*gt)/(tj[0]+10),1e-4),1-1e-4))
        ob=OUTB[(rg,b)]; go=(gOB[b,1]+1)/(gOB[b,0]+2); F[b,10]=lg(min(max((ob[1]+10*go)/(ob[0]+10),1e-4),1-1e-4))
        if b>=2: F[b,8]=1
        # 行き先の割合は別に持つ
        rows_tg=tg
        F_tg=np.log(tg)
        if b==1: TGS=np.zeros((7,6))
        TGS[b]=F_tg
    E=-1; TJE=0
    if EO is not None:
        E=0 if EO==tuple(BASE) else ORD.get(EO,NALT-1)
        for (mb,mt,mo_) in MOVES:
            if mo_==E and mt>mb and tl.get(mb) is not None and float(tl[mb])>=1: TJE=1
    rows.append((d.isoformat(),ci[code],y,F,TGS.copy(),int(r["no"]),E,TJE))
    # 数える
    for b in BASE:
        rg=bs[b]["regno"]; c=bs[b]["course"]
        x=np.array([1, c<b],float); IN[(rg,b)]+=x; INA[rg]+=x; gIN[b]+=x
        if c<b: TG[rg][c]+=1; gTG[b,c]+=1
        if b<=5: x=np.array([1,c==6],float); OUT6[rg]+=x; gO6+=x
        if b<=5: x=np.array([1,c>b],float); OUTB[(rg,b)]+=x; gOB[b]+=x
        if tl.get(b) is not None: x=np.array([1,float(tl[b])>=1],float); TJ[rg]+=x; gTJ+=x
        if b<=4 and any(bs[o]["course"]<=b for o in range(b+1,7)):
            x=np.array([1,c>b],float); DS[rg]+=x; gDS+=x
dates=np.array([r[0] for r in rows]); V=np.array([r[1] for r in rows]); Y=np.array([r[2] for r in rows])
F=np.stack([r[3] for r in rows]); TGS=np.stack([r[4] for r in rows])
NOS=np.array([r[5] for r in rows]); EX=np.array([r[6] for r in rows]); TJE=np.array([r[7] for r in rows]); np.savez_compressed("/home/claude/work/sn.npz",EX=EX,TJE=TJE,nos=NOS,dates=dates,V=V,Y=Y,F=F,TGS=TGS,MOVES=np.array(MOVES),codes=np.array(codes))
print(len(rows), np.bincount(Y,minlength=NALT)[:5], "それ以外", (Y==NALT-1).sum())
