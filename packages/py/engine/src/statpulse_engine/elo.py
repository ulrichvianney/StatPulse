"""Elo et conversion Elo -> 1N2 (portage de `model.Elo` du prototype)."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from statpulse_engine.config import EloConfig


class Elo:
    """Elo classique (multiplicateur d'écart de buts), converti en 1N2 par régression
    logistique multinomiale ajustée sur l'historique."""

    def __init__(self, config: EloConfig | None = None) -> None:
        self.config = config or EloConfig()
        self.k = self.config.k
        self.home = self.config.home_advantage
        self.carry = self.config.carry
        self.ratings: dict[str, float] = {}
        self.last_season: dict[str, str] = {}
        self.lr: Any = None

    def run(self, df: Any) -> Any:
        """Écart Elo avant chaque match (domicile + avantage - extérieur), dans l'ordre de `df`.

        Laisse dans `self.ratings` / `self.last_season` l'état après le dernier match.
        """
        r: dict[str, float] = {}
        pre = np.zeros(len(df))
        last_season: dict[str, str] = {}
        for i, row in enumerate(df.itertuples()):
            for t in (row.home, row.away):
                if t not in r:
                    # (le prototype lit `home_promoted` pour les deux équipes : conservé tel quel)
                    r[t] = (
                        1450.0 if row.domestic and getattr(row, "home_promoted", False) else 1500.0
                    )
                if row.domestic and last_season.get(t) not in (None, row.season):
                    r[t] = 1500 + self.carry * (r[t] - 1500)  # retour partiel à la moyenne
                if row.domestic:
                    last_season[t] = row.season
            hadv = 0 if row.neutral else self.home
            d = r[row.home] + hadv - r[row.away]
            pre[i] = d
            e = 1 / (1 + 10 ** (-d / 400))
            s = 1.0 if row.hg > row.ag else 0.5 if row.hg == row.ag else 0.0
            gd = abs(row.hg - row.ag)
            mult = 1 if gd <= 1 else 1.5 if gd == 2 else (11 + gd) / 8
            delta = self.k * mult * (s - e)
            r[row.home] += delta
            r[row.away] -= delta
        self.ratings, self.last_season = r, last_season
        return pre

    def diff_for(self, fixtures: Any) -> Any:
        """Écart Elo avant chaque match à venir, d'après l'état laissé par `run` (sans le modifier).

        Chaque match est évalué indépendamment : les résultats des autres matchs de la liste
        ne sont pas connus à `as_of`.
        """
        out = np.zeros(len(fixtures))
        for i, row in enumerate(fixtures.itertuples()):
            vals = []
            for t in (row.home, row.away):
                v = self.ratings.get(t)
                if v is None:
                    v = 1450.0 if row.domestic and getattr(row, "home_promoted", False) else 1500.0
                elif row.domestic and self.last_season.get(t) not in (None, row.season):
                    v = 1500 + self.carry * (v - 1500)
                vals.append(v)
            hadv = 0 if row.neutral else self.home
            out[i] = vals[0] + hadv - vals[1]
        return out

    def fit_map(self, diff: Any, result: Any) -> Elo:
        self.lr = LogisticRegression(alpha=1e-6, max_iter=1000)  # alpha = 1/C, C = 1e6
        self.lr.fit(diff.reshape(-1, 1) / 100, result)
        return self

    def proba(self, diff: Any) -> Any:
        p = self.lr.predict_proba(np.asarray(diff).reshape(-1, 1) / 100)
        cls = list(self.lr.classes_)
        return pd.DataFrame(
            {"p_h": p[:, cls.index("H")], "p_d": p[:, cls.index("D")], "p_a": p[:, cls.index("A")]}
        )
