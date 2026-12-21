import numpy as np, json
exec(open("sn_exh.py").read().replace('print(','(lambda *a,**k:None)('))
# 全期間で決め直す
wall=fit(np.arange(n),True)
a,g,bta,ao=unpack(wall)
lr=LogisticRegression(C=1).fit(X,(E==y))
out={"note":"進入の読み(work/sn_*.py)。2023/11〜の全24場で決めた固定の値","moves":[[int(b),int(t),int(o)] for b,t,o in MOVES],
     "a":np.round(a,4).tolist(),"g":{str(c):round(float(g[i]),4) for i,c in enumerate(codes)},"b":np.round(bta,4).tolist(),"ao":round(float(ao),4),
     "q":[round(float(lr.intercept_[0]),4)]+np.round(lr.coef_[0],4).tolist()}
json.dump(out,open("shinnyu_model.json","w"),ensure_ascii=False)
print(out["b"],out["q"])
