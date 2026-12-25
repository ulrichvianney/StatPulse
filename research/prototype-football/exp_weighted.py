"""Backtest : absences pondérées par l'importance des joueurs (saison N-1)."""
import json, sys, warnings
import numpy as np, pandas as pd
from scipy import sparse
warnings.filterwarnings("ignore")
import exp_absences as E
import absences, player_weights as PW
from model_abs import DixonColesAbs
from model import devig

df = E.df
fid2idx, _, fx = absences.link(df)
df = PW.weighted_absences(df, fid2idx, fx, absences.api_injuries())
df = PW.add_dev(df)
FEATS = [f + "_dev" for f in PW.FEATS]


class DixonColesW(DixonColesAbs):
    def __init__(self, weighted=True, **kw):
        super().__init__(**kw)
        self.weighted = weighted

    def _extra(self, d):
        blocks = super()._extra(d)
        if self.weighted:
            own = np.column_stack([np.concatenate([d[f"home_{f}"].values, d[f"away_{f}"].values]) for f in FEATS])
            opp = np.column_stack([np.concatenate([d[f"away_{f}"].values, d[f"home_{f}"].values]) for f in FEATS])
            blocks.append(sparse.csr_matrix(np.hstack([own, opp])))
        return blocks


def run(start, end, variants):
    test = df[(df.date >= start) & (df.date < end) & df.home_miss.notna()]
    mondays = pd.date_range(test.date.min() - pd.Timedelta(days=7), test.date.max() + pd.Timedelta(days=7), freq="W-MON")
    out = {k: [] for k in variants}; coefs = None
    for a, b in zip(mondays[:-1], mondays[1:]):
        fxs = test[(test.date >= a) & (test.date < b)]
        if len(fxs) == 0: continue
        for k, kw in variants.items():
            m = DixonColesW(missing=E.missing, **kw, **E.B).fit(df, a)
            out[k].append(m.predict(fxs)[["p_h", "p_d", "p_a"]])
            if k == "weighted": coefs = m.glm.coef_[-2 * len(FEATS):]
    res = test[["comp", "season", "res", "elo_diff", "close_h", "close_d", "close_a"]].copy()
    e = E.elo.proba(res.elo_diff.values).values
    y = res.res.map({"H": 0, "D": 1, "A": 2}).values
    sc = {}
    for k in variants:
        p = pd.concat(out[k]).loc[res.index].values
        l = E.ep["w"] * np.log(p) + (1 - E.ep["w"]) * np.log(e)
        l = l / E.ep["temp"]; l[:, 1] += E.ep["dbias"]
        q = np.exp(l - l.max(1, keepdims=True)); q /= q.sum(1, keepdims=True)
        sc[k] = -np.log(q[np.arange(len(y)), y])
    ok = res.close_h.notna().values
    mk = devig(res.close_h, res.close_d, res.close_a)
    mkt = -np.log(mk[np.arange(len(y)), y])
    return res, sc, mkt, ok, coefs

V = {"base": dict(count=False, players=False, weighted=False),
     "count": dict(count=True, players=False, weighted=False),
     "weighted": dict(count=False, players=False, weighted=True),
     "both": dict(count=True, players=False, weighted=True)}

if __name__ == "__main__":
    start, end, tag = sys.argv[1], sys.argv[2], sys.argv[3]
    cov = df[(df.date >= start) & (df.date < end) & df.home_miss.notna()]
    nz = ((cov[[f"home_{f}" for f in PW.FEATS]].sum(1) + cov[[f"away_{f}" for f in PW.FEATS]].sum(1)) > 0).mean()
    print(tag, "matchs:", len(cov), "part avec au moins un absent pondéré:", round(nz, 3))
    res, sc, mkt, ok, coefs = run(start, end, V)
    out = {"n": len(res), "n_odds": int(ok.sum()), "mkt": float(mkt[ok].mean())}
    for k in V:
        out[k] = float(sc[k].mean()); out[k + "_odds"] = float(sc[k][ok].mean())
        if k != "base": out["diff_" + k] = E.boot(sc[k] - sc["base"])
    out["gap_both_mkt"] = E.boot(sc["both"][ok] - mkt[ok]); out["gap_base_mkt"] = E.boot(sc["base"][ok] - mkt[ok])
    out["coefs_own"] = dict(zip(PW.FEATS, np.round(coefs[:len(FEATS)], 3))); out["coefs_opp"] = dict(zip(PW.FEATS, np.round(coefs[len(FEATS):], 3)))
    for k, v in out.items(): print(k, v)
    json.dump(out, open(f"results_weighted_{tag}.json", "w"), default=float, indent=1)
