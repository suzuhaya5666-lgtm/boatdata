import numpy as np
from scipy.optimize import minimize
from sklearn.metrics import roc_auc_score
z=np.load("sn.npz",allow_pickle=True)
dates,V,Y,F,TGS,MOVES,codes=z["dates"],z["V"],z["Y"],z["F"],z["TGS"],z["MOVES"],z["codes"]
n=len(Y); NM=len(MOVES); NV=len(codes); OTH=26
J=8
G=np.zeros((n,NM,J),np.float32)
for m,(b,t,o) in enumerate(MOVES):
    if t<b:
        G[:,m,0]=F[:,b,0]; G[:,m,1]=TGS[:,b,t-1]; G[:,m,2]=F[:,t:b,7].mean(1)
    if t==6:
        G[:,m,3]=F[:,b,2]; G[:,m,4]=F[:,b,3]; G[:,m,5]=F[:,b,4]; G[:,m,6]=F[:,b,5]; G[:,m,7]=(F[:,b,3]+F[:,b,4])*F[:,b,6]
mo=MOVES[:,2]
cut=int(n*.6); tr=np.arange(cut); te=np.arange(cut,n)
def unpack(w): return w[:NM], w[NM:NM+NV], w[NM+NV:NM+NV+J], w[-1]
def probs(w,idx,useG=True):
    a,g,bta,ao=unpack(w)
    U=a[None,:]+g[V[idx]][:,None]+((G[idx]@bta) if useG else 0)
    allU=np.concatenate([np.zeros((len(idx),1)),U,np.full((len(idx),1),ao)],1)
    mx=allU.max(1,keepdims=True); E=np.exp(allU-mx); return E/E.sum(1,keepdims=True)
def lossgrad(w,idx,useG=True,l2=1e-4):
    P=probs(w,idx,useG); y=Y[idx]
    pm=P[:,1:1+NM]; pw=P[:,0]; po=P[:,-1]
    obs=np.zeros_like(pm); grp=mo[None,:]==y[:,None]
    Po=(pm*grp).sum(1); isw=y==0; iso=y==OTH
    Pobs=np.where(isw,pw,np.where(iso,po,Po))
    obs=np.where(grp,pm/np.maximum(Po,1e-300)[:,None],0)
    R=obs-pm
    L=-np.log(np.maximum(Pobs,1e-300)).mean()
    ga=-R.sum(0)/len(idx)
    gg=-np.bincount(V[idx],weights=R.sum(1),minlength=NV)/len(idx)
    gb=(-(R[:,:,None]*G[idx]).sum((0,1))/len(idx)) if useG else np.zeros(J)
    go=-((iso.astype(float))-po).mean()
    gr=np.concatenate([ga,gg,gb,[go]])
    return L+l2*(w**2).sum(), gr+2*l2*w
def fit(idx,useG):
    w0=np.zeros(NM+NV+J+1)
    r=minimize(lambda w: lossgrad(w,idx,useG),w0,jac=True,method="L-BFGS-B",options={"maxiter":500})
    return r.x
res={}
for useG,lab in [(False,"場と号艇の動きだけ"),(True,"＋選手の材料")]:
    w=fit(tr,useG); P=probs(w,te,useG)
    y=Y[te]
    def pobs(P):
        pm=P[:,1:1+NM]; grp=mo[None,:]==y[:,None]
        return np.where(y==0,P[:,0],np.where(y==OTH,P[:,-1],(pm*grp).sum(1)))
    ll=np.log(pobs(P)).mean()
    # 並びごとの確率にまとめて、1番目の候補が当たる割合
    PO=np.zeros((len(te),27)); PO[:,0]=P[:,0]; PO[:,-1]=P[:,-1]
    for m,o in enumerate(mo): PO[:,o]+=P[:,1+m]
    top=PO[:,:26].argmax(1); acc=(top==y).mean()
    auc=roc_auc_score(y!=0,1-P[:,0])
    nonw=y!=0
    acc_nw=(top[nonw]==y[nonw]).mean(); top3=np.argsort(-PO[:,:26],1)[:,:3]; in3=np.array([y[i] in top3[i] for i in range(len(y))])
    print(f"{lab}: 対数尤度 {ll:.4f}  1番手の並びが当たる {acc*100:.1f}%  枠なりかの当て分けAUC {auc:.3f}  枠なりでないレースで1番手が当たる {acc_nw*100:.1f}%・上位3つに入る {in3[nonw].mean()*100:.1f}%")
    res[lab]=w
w=res["＋選手の材料"]; print("材料の係数[する側の率,行き先,される側の外に出る率,自分の大外率,新人50,50〜100,100〜200,新しさ×走数]",np.round(unpack(w)[2],3))
np.save("sn_w.npy",w)
