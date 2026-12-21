import numpy as np, json, os
exec(open("sn_fit.py").read().split("res={}")[0])
w=np.load("sn_w.npy"); nos=z["nos"]
BASE=[1,2,3,4,5,6]
ordid={}
for m,(b,t,o) in enumerate(MOVES):
    x=[q for q in BASE if q!=b]; x.insert(t-1,b); ordid[tuple(x)]=o
idx=[];E=[]
for i in range(n):
    if dates[i]<"2026-11-10": continue
    f=f"/home/claude/boatdata/data/before/{dates[i].replace('-','')}/{codes[V[i]]}_{nos[i]:02d}.json"
    if not os.path.exists(f): continue
    st=json.load(open(f)).get("start") or []
    if len(st)!=6: continue
    eo=tuple(s["boat"] for s in sorted(st,key=lambda s:s["course"]))
    idx.append(i); E.append(0 if eo==tuple(BASE) else ordid.get(eo,OTH))
idx=np.array(idx); E=np.array(E); y=Y[idx]
P=probs(w,idx); PO=np.zeros((len(idx),27)); PO[:,0]=P[:,0]; PO[:,-1]=P[:,-1]
for m,o in enumerate(mo): PO[:,o]+=P[:,1+m]
print("展示の進入があるレース",len(idx),"展示どおり",(E==y).mean().round(3))
# 合わせ方: 本番=展示 の確率 q(展示が枠なりか、モデルが展示の並びをどれくらい見ているかで決める)。残りはモデルの分布(展示の並びを除く)
def post(q):
    out=PO.copy(); out[np.arange(len(idx)),E]=0; out=out/out.sum(1,keepdims=True)*(1-q)[:,None]
    out[np.arange(len(idx)),E]+=q; return out
h=np.arange(len(idx))<len(idx)//2
for lab,Q in [("展示どおり(今のサイト、少しだけ外す)",np.full(len(idx),0.97)),("モデルだけ(展示を使わない)",None)]:
    PP=PO if Q is None else post(Q)
    print(f"{lab}: 1番手が当たる {(PP[:,:26].argmax(1)==y).mean()*100:.1f}%  本番の並びの確率(平均の対数) {np.log(np.maximum(PP[np.arange(len(idx)),y],1e-4)).mean():.3f}")
# q を、展示が枠なりか × モデルの「展示以外になる確率」で学ぶ(前半で決めて後半)
from sklearn.linear_model import LogisticRegression
pe=PO[np.arange(len(idx)),E]; X=np.c_[E==0, np.log(np.maximum(pe,1e-4)), np.log(np.maximum(1-pe,1e-4))]
out=np.zeros((len(idx),27))
for fi,ei in [(h,~h),(~h,h)]:
    lr=LogisticRegression(C=1).fit(X[fi],(E==y)[fi]); q=lr.predict_proba(X)[:,1]
    out[ei]=post(q)[ei]
print(f"展示＋モデル: 1番手が当たる {(out[:,:26].argmax(1)==y).mean()*100:.1f}%  本番の並びの確率(平均の対数) {np.log(np.maximum(out[np.arange(len(idx)),y],1e-4)).mean():.3f}")
ex0=E==0; ch=(E!=y)
print(f"展示が枠なりで本番が崩れた {(ex0&ch).sum()}R: 崩れた並びが上位3つに入る {np.mean([y[i] in np.argsort(-out[i,:26])[:3] for i in np.where(ex0&ch)[0]])*100:.1f}%  崩れる確率の平均 {(1-out[ex0&ch,0]).mean()*100:.1f}%（崩れなかったレースでは {(1-out[ex0&~ch,0]).mean()*100:.1f}%）")
