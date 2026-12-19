"""Backtest du modèle B avec / sans absences, sur les matchs couverts par API-Sports."""
import json, sys, warnings
import numpy as np, pandas as pd
warnings.filterwarnings("ignore")
from model import Elo, add_promoted, result_label
from model_abs import DixonColesAbs, add_absence_dev
import absences

B = dict(half_life=200, alpha=1e-3, sot_weight=0.5)
df = add_promoted(pd.read_pickle("matches.pkl"))
df, team_map, stats = absences.absence_features(df)
df = add_absence_dev(df)
df["res"] = result_label(df)

# joueurs absents (confirmés) par match et par côté
fid2idx, _, fx = absences.link(df)
inj = absences.api_injuries()
inj = inj[inj.type == "Missing Fixture"]
by = inj.groupby(["fid", "team_api_id"]).player_id.apply(tuple).to_dict()
fxi = fx.set_index("fid")
missing = {}
for fid, idx in fid2idx.items():
    r = fxi.loc[fid]
    missing[idx] = (by.get((fid, r.home_api_id), ()), by.get((fid, r.away_api_id), ()))

elo = Elo(); df["elo_diff"] = elo.run(df)
warm = df[(df.date >= "2016-07-01") & (df.date < "2022-07-01")]
elo.fit_map(warm.elo_diff.values, warm.res.values)
ep = json.load(open("ensemble_params.json"))

def run(start, end, variants):
    test = df[(df.date >= start) & (df.date < end) & df.home_miss.notna()]
    mondays = pd.date_range(test.date.min() - pd.Timedelta(days=7), test.date.max() + pd.Timedelta(days=7), freq="W-MON")
    out = {k: [] for k in variants}
    for a, b in zip(mondays[:-1], mondays[1:]):
        fxs = test[(test.date >= a) & (test.date < b)]
        if len(fxs) == 0: continue
        for k, kw in variants.items():
            m = DixonColesAbs(missing=missing, **kw, **B).fit(df, a)
            out[k].append(m.predict(fxs)[["p_h", "p_d", "p_a"]])
    res = test[["comp", "season", "res", "elo_diff", "close_h", "close_d", "close_a"]].copy()
    e = elo.proba(res.elo_diff.values).values
    y = res.res.map({"H": 0, "D": 1, "A": 2}).values
    scores = {}
    for k in variants:
        p = pd.concat(out[k]).loc[res.index].values
        l = ep["w"] * np.log(p) + (1 - ep["w"]) * np.log(e)
        l = l / ep["temp"]; l[:, 1] += ep["dbias"]
        q = np.exp(l - l.max(1, keepdims=True)); q /= q.sum(1, keepdims=True)
        scores[k] = -np.log(q[np.arange(len(y)), y])
        res[[f"{k}_h", f"{k}_d", f"{k}_a"]] = q
    return res, scores

if __name__ == "__main__":
    mode = sys.argv[1]
    if mode == "tune":
        V = {"base": dict(count=False, players=False)}
        for cs in [0.5, 1.0, 2.0]:
            V[f"count_{cs}"] = dict(count=True, players=False, count_scale=cs)
        for ps in [0.1, 0.2, 0.4]:
            V[f"players_{ps}"] = dict(count=False, players=True, player_scale=ps)
        res, sc = run("2023-07-01", "2024-07-01", V)
        base = sc["base"]
        for k, v in sc.items():
            print(f"{k:14s} n={len(v)} logloss={v.mean():.5f} écart vs base={v.mean()-base.mean():+.5f}")

def boot(d, n=3000, seed=4):
    rng = np.random.default_rng(seed)
    b = [d[rng.integers(0, len(d), len(d))].mean() for _ in range(n)]
    return d.mean(), np.percentile(b, 2.5), np.percentile(b, 97.5)

if __name__ == "__main__" and sys.argv[1] == "test":
    V = {"base": dict(count=False, players=False),
         "count": dict(count=True, players=False, count_scale=1.0),
         "both": dict(count=True, players=True, count_scale=1.0, player_scale=0.1)}
    res, sc = run("2024-07-01", "2025-07-01", V)
    from model import devig
    y = res.res.map({"H": 0, "D": 1, "A": 2}).values
    ok = res.close_h.notna().values
    mk = devig(res.close_h, res.close_d, res.close_a)
    mkt = -np.log(mk[np.arange(len(y)), y])
    out = {"n": int(len(y)), "n_odds": int(ok.sum())}
    for k in V:
        out[k] = float(sc[k].mean()); out[k + "_odds"] = float(sc[k][ok].mean())
        if k != "base":
            out["diff_" + k] = boot(sc[k] - sc["base"])
    out["mkt_odds"] = float(mkt[ok].mean())
    out["gap_base_mkt"] = boot(sc["base"][ok] - mkt[ok]); out["gap_both_mkt"] = boot(sc["both"][ok] - mkt[ok])
    for k, v in out.items(): print(k, v)
    import json; json.dump(out, open("results_absences.json", "w"), default=float, indent=1)
    res.to_pickle("predictions_absences.pkl")
