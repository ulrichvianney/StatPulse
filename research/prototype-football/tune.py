import time, itertools, numpy as np, pandas as pd, warnings
warnings.filterwarnings("ignore")
from model import DixonColes, add_promoted, result_label
df = add_promoted(pd.read_pickle("matches.pkl"))
tr = df[(df.date < "2022-07-01") & df.hst.notna()]
print("buts par tir cadré :", round((tr.hg.sum()+tr.ag.sum())/(tr.hst.sum()+tr.ast.sum()),3))
val = df[df.season == "2022-23"]
cuts = pd.date_range("2022-08-01", "2023-06-30", freq="MS")
def evaluate(**kw):
    preds = []
    for a, b in zip(cuts[:-1], cuts[1:]):
        fx = val[(val.date >= a) & (val.date < b)]
        if len(fx) == 0: continue
        m = DixonColes(**kw).fit(df, a)
        preds.append(m.predict(fx))
    p = pd.concat(preds); v = val.loc[p.index]; y = result_label(v)
    P = p[["p_h","p_d","p_a"]].values; idx = pd.Series(y).map({"H":0,"D":1,"A":2}).values
    return -np.log(P[np.arange(len(P)), idx]).mean()
t=time.time(); print("base", evaluate(), round(time.time()-t,1), "s")
res=[]
for hl, al, sw in itertools.product([150, 300, 500], [3e-4, 1e-3, 3e-3], [0.0, 0.5]):
    ll = evaluate(half_life=hl, alpha=al, sot_weight=sw); res.append((hl, al, sw, ll)); print(hl, al, sw, round(ll,5), flush=True)
print(sorted(res, key=lambda r: r[3])[:5])
