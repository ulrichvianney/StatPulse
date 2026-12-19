"""Backtest walk-forward (usage : python backtest.py [debut fin sortie.pkl]) : réentraînement chaque lundi, prédiction des matchs de la semaine.

Aucune donnée postérieure à la date de réentraînement n'est utilisée (point-in-time).
"""
import warnings
import numpy as np
import pandas as pd
from model import DixonColes, Elo, add_promoted, result_label, devig

warnings.filterwarnings("ignore")
CONFIG_A = dict(half_life=200, alpha=3e-3, sot_weight=0.0)   # buts seuls
CONFIG_B = dict(half_life=200, alpha=1e-3, sot_weight=0.5)   # buts + tirs cadrés
import sys
TEST_START, TEST_END = (sys.argv[1], sys.argv[2]) if len(sys.argv) > 2 else ("2023-07-01", "2026-07-01")
OUT = sys.argv[3] if len(sys.argv) > 3 else "predictions.pkl"

df = add_promoted(pd.read_pickle("matches.pkl"))
df["res"] = result_label(df)

# --- Elo (calculé séquentiellement : le score avant match n'utilise que le passé)
elo = Elo()
df["elo_diff"] = elo.run(df)
warm = df[(df.date >= "2016-07-01") & (df.date < "2022-07-01")]
elo.fit_map(warm.elo_diff.values, warm.res.values)

# --- Fréquences historiques par compétition
freq = (df[df.date < "2022-07-01"].groupby("comp").res.value_counts(normalize=True)
        .unstack()[["H", "D", "A"]])

test = df[(df.date >= TEST_START) & (df.date < TEST_END)].copy()
mondays = pd.date_range(test.date.min() - pd.Timedelta(days=7), test.date.max() + pd.Timedelta(days=7),
                        freq="W-MON")
pa, pb = [], []
for a, b in zip(mondays[:-1], mondays[1:]):
    fx = test[(test.date >= a) & (test.date < b)]
    if len(fx) == 0:
        continue
    ma = DixonColes(**CONFIG_A).fit(df, a)
    mb = DixonColes(**CONFIG_B).fit(df, a)
    pa.append(ma.predict(fx))
    pb.append(mb.predict(fx))
    print(a.date(), len(fx), round(mb.rho, 3), flush=True)

A = pd.concat(pa).add_prefix("A_")
B = pd.concat(pb).add_prefix("B_")
test = test.join(A).join(B)
e = elo.proba(test.elo_diff.values)
e.index = test.index
test = test.join(e.add_prefix("elo_"))
for k in "HDA":
    test[f"freq_p_{k.lower()}"] = test.comp.map(freq[k])
mk = devig(test.close_h, test.close_d, test.close_a)
mo = devig(test.open_h, test.open_d, test.open_a)
for i, k in enumerate("hda"):
    test[f"mkt_p_{k}"] = mk[:, i]
    test[f"mkto_p_{k}"] = mo[:, i]
ou = 1 / test.close_ov / (1 / test.close_ov + 1 / test.close_un)
test["mkt_p_ov"] = ou
test.to_pickle(OUT)
print("ok", len(test))
