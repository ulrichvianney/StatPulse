"""Métriques du backtest : log loss, Brier, RPS, calibration, value bets / CLV."""
import json
import numpy as np
import pandas as pd

t = pd.read_pickle("predictions.pkl")
IDX = {"H": 0, "D": 1, "A": 2}
MODELS = {"A": "Modèle buts seuls", "B": "Modèle buts + tirs cadrés", "C": "Combiné B + Elo recalibré", "elo": "Elo",
          "freq": "Fréquences historiques", "mkto": "Marché (ouverture)", "mkt": "Marché (clôture)"}


def P(d, m):
    return d[[f"{m}_p_h", f"{m}_p_d", f"{m}_p_a"]].values


def metrics(d, m):
    p = P(d, m)
    y = d.res.map(IDX).values
    o = np.zeros_like(p)
    o[np.arange(len(y)), y] = 1
    ll = -np.log(np.clip(p[np.arange(len(y)), y], 1e-12, None)).mean()
    brier = ((p - o) ** 2).sum(1).mean()
    rps = (((p.cumsum(1) - o.cumsum(1))[:, :2]) ** 2).sum(1).mean() / 2
    return ll, brier, rps


def boot_diff(d, m1, m2, n=2000, seed=1):
    """Intervalle à 95 % de l'écart de log loss m1 - m2 (bootstrap par match)."""
    y = d.res.map(IDX).values
    l1 = -np.log(P(d, m1)[np.arange(len(y)), y])
    l2 = -np.log(P(d, m2)[np.arange(len(y)), y])
    diff = l1 - l2
    rng = np.random.default_rng(seed)
    b = [diff[rng.integers(0, len(diff), len(diff))].mean() for _ in range(n)]
    return diff.mean(), np.percentile(b, 2.5), np.percentile(b, 97.5)


out = {}
dom = t[t.domestic & t.close_h.notna() & t.open_h.notna()]
eur = t[~t.domestic]
out["n_dom"], out["n_eur"] = len(dom), len(eur)

out["dom"] = {MODELS[m]: metrics(dom, m) for m in MODELS}
out["eur"] = {MODELS[m]: metrics(eur, m) for m in ["A", "B", "C", "elo", "freq"]}
out["diff_B_mkt"] = boot_diff(dom, "B", "mkt")
out["diff_B_mkto"] = boot_diff(dom, "B", "mkto")
out["diff_B_elo"] = boot_diff(dom, "B", "elo")
out["diff_B_A"] = boot_diff(dom, "B", "A")
out["diff_C_mkt"] = boot_diff(dom, "C", "mkt")
out["diff_C_elo"] = boot_diff(dom, "C", "elo")
out["diff_C_B"] = boot_diff(dom, "C", "B")
out["diff_B_elo_eur"] = boot_diff(eur, "B", "elo")

# par compétition (modèle B vs marché clôture)
per = []
for c, g in dom.groupby("comp"):
    per.append(dict(comp=c, n=len(g), C=metrics(g, "C")[0], B=metrics(g, "B")[0], elo=metrics(g, "elo")[0],
                    mkt=metrics(g, "mkt")[0]))
for c, g in eur.groupby("comp"):
    per.append(dict(comp=c, n=len(g), C=metrics(g, "C")[0], B=metrics(g, "B")[0], elo=metrics(g, "elo")[0], mkt=None))
out["per_comp"] = per

# par saison
out["per_season"] = [dict(season=s, n=len(g), C=metrics(g, "C")[0], B=metrics(g, "B")[0], mkt=metrics(g, "mkt")[0],
                          elo=metrics(g, "elo")[0]) for s, g in dom.groupby("season")]

# calibration (modèle C, toutes issues 1N2 confondues, championnats + coupes)
allp = np.concatenate([P(t, "C").ravel()])
y = t.res.map(IDX).values
o = np.zeros((len(y), 3))
o[np.arange(len(y)), y] = 1
bins = np.linspace(0, 1, 11)
cal = []
for lo, hi in zip(bins[:-1], bins[1:]):
    msk = (allp >= lo) & (allp < hi)
    if msk.sum() >= 30:
        cal.append(dict(bin=f"{int(lo*100)}-{int(hi*100)} %", n=int(msk.sum()),
                        predit=float(allp[msk].mean()), observe=float(o.ravel()[msk].mean())))
out["calibration"] = cal
w = np.array([c["n"] for c in cal])
out["cal_err"] = float(np.average([abs(c["predit"] - c["observe"]) for c in cal], weights=w))

# Over/Under 2.5
ou = t[t.domestic & t.mkt_p_ov.notna()]
yo = ((ou.hg + ou.ag) > 2).astype(int).values
def ll_bin(p):
    p = np.clip(p, 1e-9, 1 - 1e-9)
    return float(-(yo * np.log(p) + (1 - yo) * np.log(1 - p)).mean())

out["ou"] = dict(n=len(ou), B=ll_bin(ou.B_p_ov.values), A=ll_bin(ou.A_p_ov.values),
                 mkt=ll_bin(ou.mkt_p_ov.values), const=ll_bin(np.full(len(yo), yo.mean())))

# Value bets : mise théorique à la cote d'ouverture quand l'écart modèle > seuil,
# CLV = cote obtenue / cote « juste » de clôture - 1.
vb = []
fair_close = 1 / P(dom, "mkt")
open_odds = dom[["open_h", "open_d", "open_a"]].values
pm = P(dom, "C")
won = np.zeros_like(pm)
won[np.arange(len(dom)), dom.res.map(IDX).values] = 1
for thr in [0.0, 0.02, 0.04, 0.06]:
    edge = pm * open_odds - 1
    sel = edge > thr
    clv = (open_odds / fair_close - 1)[sel]
    pnl = (won * open_odds - 1)[sel]
    rng = np.random.default_rng(2)
    bs = [pnl[rng.integers(0, len(pnl), len(pnl))].mean() for _ in range(2000)]
    bc = [clv[rng.integers(0, len(clv), len(clv))].mean() for _ in range(2000)]
    vb.append(dict(seuil=thr, n=int(sel.sum()), clv=float(clv.mean()),
                   clv_lo=float(np.percentile(bc, 2.5)), clv_hi=float(np.percentile(bc, 97.5)),
                   roi=float(pnl.mean()), roi_lo=float(np.percentile(bs, 2.5)),
                   roi_hi=float(np.percentile(bs, 97.5))))
out["value"] = vb
out["pinnacle_share"] = float(dom.pin_close_h.notna().mean())

json.dump(out, open("results.json", "w"), indent=1, default=float, ensure_ascii=False)
for k, v in out.items():
    print(k, v if not isinstance(v, list) else "")
    if isinstance(v, list):
        print(pd.DataFrame(v).round(4).to_string())
