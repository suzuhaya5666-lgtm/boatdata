import numpy as np
from scipy.optimize import minimize
from sklearn.metrics import roc_auc_score
from sklearn.linear_model import LogisticRegression
z=np.load("sn.npz",allow_pickle=True)
dates,V,Y,F,TGS,MOVES,codes,EX,TJE=z["dates"],z["V"],z["Y"],z["F"],z["TGS"],z["MOVES"],z["codes"],z["EX"],z["TJE"]
n=len(Y); NM=len(MOVES); NV=len(codes); OTH=26
def buildG(J):
    G=np.zeros((n,NM,J),np.float32)
    for m,(b,t,o) in enumerate(MOVES):
        if t<b: G[:,m,0]=F[:,b,0]; G[:,m,1]=TGS[:,b,t-1]; G[:,m,2]=F[:,t:b,7].mean(1)
        if t==6: G[:,m,3]=F[:,b,2]; G[:,m,4]=F[:,b,3]; G[:,m,5]=F[:,b,4]; G[:,m,6]=F[:,b,5]; G[:,m,7]=(F[:,b,3]+F[:,b,4])*F[:,b,6]
        if J>8 and t>b: G[:,m,8]=F[:,b,9]; G[:,m,9]=F[:,b,10]
    return G
mo=MOVES[:,2]
cut=int(n*.6); tr=np.arange(cut); te=np.arange(cut,n)
def mk(G,J):
    def unpack(w): return w[:NM], w[NM:NM+NV], w[NM+NV:NM+NV+J], w[-1]
    def probs(w,idx):
        a,g,bta,ao=unpack(w)
        U=a[None,:]+g[V[idx]][:,None]+G[idx]@bta
        allU=np.concatenate([np.zeros((len(idx),1)),U,np.full((len(idx),1),ao)],1)
        E=np.exp(allU-allU.max(1,keepdims=True)); return E/E.sum(1,keepdims=True)
    def lossgrad(w,idx,l2=1e-4):
        P=probs(w,idx); y=Y[idx]; pm=P[:,1:1+NM]; po=P[:,-1]
        grp=mo[None,:]==y[:,None]; Po=(pm*grp).sum(1); isw=y==0; iso=y==OTH
        Pobs=np.where(isw,P[:,0],np.where(iso,po,Po))
        R=np.where(grp,pm/np.maximum(Po,1e-300)[:,None],0)-pm
        L=-np.log(np.maximum(Pobs,1e-300)).mean()
        gr=np.concatenate([-R.sum(0)/len(idx),-np.bincount(V[idx],weights=R.sum(1),minlength=NV)/len(idx),-(R[:,:,None]*G[idx]).sum((0,1))/len(idx),[-(iso.astype(float)-po).mean()]])
        return L+l2*(w**2).sum(), gr+2*l2*w
    def fit(idx):
        return minimize(lambda w: lossgrad(w,idx),np.zeros(NM+NV+J+1),jac=True,method="L-BFGS-B",options={"maxiter":600}).x
    return unpack,probs,fit
def orders(P,idx):
    PO=np.zeros((len(idx),27)); PO[:,0]=P[:,0]; PO[:,-1]=P[:,-1]
    for m,o in enumerate(mo): PO[:,o]+=P[:,1+m]
    return PO
out={}
for J in (8,10):
    G=buildG(J); unpack,probs,fit=mk(G,J)
    w=fit(tr); PO=orders(probs(w,te),te); y=Y[te]
    ll=np.log(np.maximum(PO[np.arange(len(te)),y],1e-300)).mean()
    top3=np.argsort(-PO[:,:26],1)[:,:3]; nw=y!=0
    print(f"材料{J}: 展示前 対数尤度 {ll:.4f} AUC {roc_auc_score(y!=0,1-PO[:,0]):.3f} 1番手 {(PO[:,:26].argmax(1)==y).mean()*100:.1f}% 枠なりでない上位3つ {np.mean([y[i] in top3[i] for i in np.where(nw)[0]])*100:.1f}%")
    out[J]=(w,unpack,probs,fit,G)
# 展示との合わせ方(材料10、展示のある全レース。古い6割で決めて新しい4割)
w,unpack,probs,fit,G=out[10]
idx=np.where(EX>=0)[0]; PO=orders(probs(w,idx),idx); E=EX[idx]; y=Y[idx]; t=TJE[idx]
pe=PO[np.arange(len(idx)),E]
def post(q):
    o=PO.copy(); o[np.arange(len(idx)),E]=0; o=o/o.sum(1,keepdims=True)*(1-q)[:,None]; o[np.arange(len(idx)),E]+=q; return o
trm=idx<cut; tem=~trm
for lab,X in [("今の形(展示が枠なりか・確率)",np.c_[E==0,np.log(np.maximum(pe,1e-4)),np.log(np.maximum(1-pe,1e-4))]),("＋展示で外付けした艇のチルト+1.0以上",np.c_[E==0,np.log(np.maximum(pe,1e-4)),np.log(np.maximum(1-pe,1e-4)),t])]:
    lr=LogisticRegression(C=1,max_iter=2000).fit(X[trm],(E==y)[trm]); q=lr.predict_proba(X)[:,1]; pp=post(q)
    print(f"{lab}: 展示のある検証 {tem.sum()}R 本番の並びの対数 展示どおり {np.log(np.where(E==y,0.97,0.03/26))[tem].mean():.3f} → 合わせる {np.log(np.maximum(pp[np.arange(len(idx)),y],1e-4))[tem].mean():.3f}  係数{np.round(np.r_[lr.intercept_,lr.coef_[0]],3)}")
np.save("sn_w2.npy",fit(np.arange(n)))
import json
lr=LogisticRegression(C=1,max_iter=2000).fit(np.c_[E==0,np.log(np.maximum(pe,1e-4)),np.log(np.maximum(1-pe,1e-4)),t],(E==y))
json.dump([float(lr.intercept_[0])]+lr.coef_[0].round(4).tolist(),open("sn_q2.json","w"))
print("展示どおり",(E==y).mean().round(3),"展示で外付け・チルト跳ね",t.sum(),"そのうち本番も同じ",(E==y)[t==1].mean().round(3))
