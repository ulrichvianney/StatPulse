"""Extension du modèle Dixon-Coles avec les absences (blessures, suspensions).

Deux couches, cumulables :
- « count » : nombre d'absents confirmés de l'équipe, en écart à sa normale
  (moyenne de ses 10 matchs précédents) : capte les absences inhabituelles ;
  même chose pour les joueurs incertains.
- « players » : un effet par joueur absent (sur l'attaque de son équipe et sur
  les buts encaissés), fortement régularisé : la valeur du joueur est apprise
  à partir des matchs où il manquait.

Point-in-time : la normale d'une équipe n'utilise que ses matchs précédents, et
les effets joueurs ne sont appris que sur les matchs antérieurs à la date de
réentraînement.
"""
import numpy as np
import pandas as pd
from scipy import sparse
from model import DixonColes


def add_absence_dev(df, window=10):
    """Écart du nombre d'absents à la normale récente de l'équipe (0 si inconnu)."""
    df = df.copy()
    long = pd.concat([
        pd.DataFrame({"idx": df.index, "date": df.date, "team": df.home, "miss": df.home_miss, "quest": df.home_quest, "side": "home"}),
        pd.DataFrame({"idx": df.index, "date": df.date, "team": df.away, "miss": df.away_miss, "quest": df.away_quest, "side": "away"}),
    ]).dropna(subset=["miss"]).sort_values(["team", "date"])
    for c in ["miss", "quest"]:
        prev = long.groupby("team")[c].transform(lambda s: s.shift(1).rolling(window, min_periods=3).mean())
        long[f"{c}_dev"] = (long[c] - prev).fillna(0)
    for side in ["home", "away"]:
        part = long[long.side == side].set_index("idx")
        for c in ["miss_dev", "quest_dev"]:
            df[f"{side}_{c}"] = part[c].reindex(df.index).fillna(0.0)
    return df


class DixonColesAbs(DixonColes):
    def __init__(self, count=True, players=False, count_scale=1.0, player_scale=0.3,
                 missing=None, **kw):
        super().__init__(**kw)
        self.use_count, self.use_players = count, players
        self.count_scale, self.player_scale = count_scale, player_scale
        self.missing = missing or {}  # index de match -> (ids absents domicile, ids absents extérieur)

    def _extra(self, df):
        n = len(df)
        blocks = []
        if self.use_count:
            # ligne « buts de l'équipe X » : absences de X (attaque), absences de l'adversaire (défense)
            att = np.concatenate([df.home_miss_dev.values, df.away_miss_dev.values])
            dfn = np.concatenate([df.away_miss_dev.values, df.home_miss_dev.values])
            qa = np.concatenate([df.home_quest_dev.values, df.away_quest_dev.values])
            qd = np.concatenate([df.away_quest_dev.values, df.home_quest_dev.values])
            blocks.append(sparse.csr_matrix(np.column_stack([att, dfn, qa, qd]) * self.count_scale))
        if self.use_players:
            P = len(self.players)
            ra, ca, rd, cd = [], [], [], []
            for k, idx in enumerate(df.index):
                mh, ma = self.missing.get(idx, ((), ()))
                for rowpos, own, opp in ((k, mh, ma), (k + n, ma, mh)):
                    for p in own:
                        j = self.pidx.get(p)
                        if j is not None:
                            ra.append(rowpos); ca.append(j)
                    for p in opp:
                        j = self.pidx.get(p)
                        if j is not None:
                            rd.append(rowpos); cd.append(j)
            Pa = sparse.csr_matrix((np.full(len(ra), self.player_scale), (ra, ca)), shape=(2 * n, P))
            Pd = sparse.csr_matrix((np.full(len(rd), self.player_scale), (rd, cd)), shape=(2 * n, P))
            blocks += [Pa, Pd]
        return blocks

    def _design(self, df):
        base = super()._design(df)
        return sparse.hstack([base] + self._extra(df)).tocsr()

    def fit(self, hist, asof):
        if self.use_players:
            h = hist[(hist.date < asof) & (hist.date >= asof - pd.Timedelta(days=self.window))]
            ids = set()
            for idx in h.index:
                mh, ma = self.missing.get(idx, ((), ()))
                ids.update(mh); ids.update(ma)
            self.players = sorted(ids)
            self.pidx = {p: i for i, p in enumerate(self.players)}
        return super().fit(hist, asof)

    def player_effects(self):
        T, C = len(self.teams), len(self.comps)
        off = 2 * T + C + 2 + C + (4 if self.use_count else 0)
        P = len(self.players)
        c = self.glm.coef_
        return pd.DataFrame({"attaque": c[off:off + P] * self.player_scale,
                             "defense": c[off + P:off + 2 * P] * self.player_scale}, index=self.players)
