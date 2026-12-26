"""Modèles du prototype.

- DixonColes : Poisson pondéré dans le temps (attaque/défense par équipe, avantage du
  terrain par compétition, effet « promu »), correction Dixon-Coles des petits scores.
  Variante « tirs cadrés » : la cible mélange buts réels et un proxy d'xG basé sur les
  tirs cadrés, pour mesurer ce qu'apporte une donnée plus fine que le score.
- Elo : référence classique.
- Frequences : taux historiques domicile / nul / extérieur par compétition.
"""
import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import minimize_scalar
from scipy.stats import poisson
from sklearn.linear_model import PoissonRegressor, LogisticRegression

MAXG = 10
GOALS_PER_SOT = 0.31  # buts moyens par tir cadré, estimé sur 2015-2022 (voir tune.py)


def tau(x, y, lh, la, rho):
    """Facteur de correction Dixon-Coles pour les scores 0-0, 1-0, 0-1, 1-1."""
    t = np.ones_like(lh)
    t = np.where((x == 0) & (y == 0), 1 - lh * la * rho, t)
    t = np.where((x == 0) & (y == 1), 1 + lh * rho, t)
    t = np.where((x == 1) & (y == 0), 1 + la * rho, t)
    t = np.where((x == 1) & (y == 1), 1 - rho, t)
    return t


def score_matrix(lh, la, rho):
    g = np.arange(MAXG + 1)
    m = np.outer(poisson.pmf(g, lh), poisson.pmf(g, la))
    m[0, 0] *= 1 - lh * la * rho
    m[0, 1] *= 1 + lh * rho
    m[1, 0] *= 1 + la * rho
    m[1, 1] *= 1 - rho
    return m / m.sum()


def markets(lh, la, rho):
    """Probabilités 1N2, Over 2.5, BTTS à partir d'une même matrice de scores."""
    m = score_matrix(lh, la, rho)
    i, j = np.indices(m.shape)
    return dict(p_h=m[i > j].sum(), p_d=m[i == j].sum(), p_a=m[i < j].sum(),
                p_ov=m[(i + j) > 2].sum(), p_btts=m[(i > 0) & (j > 0)].sum(),
                xg_h=lh, xg_a=la)


class DixonColes:
    def __init__(self, half_life=240, alpha=1e-3, window_days=1100, sot_weight=0.0, rho=None):
        self.half_life, self.alpha, self.window = half_life, alpha, window_days
        self.sot_weight, self.rho = sot_weight, rho

    def _design(self, df):
        n = len(df)
        rows_home = np.arange(n)
        rows_away = np.arange(n) + n
        att = np.concatenate([df.home.map(self.tidx).values, df.away.map(self.tidx).values])
        dfn = np.concatenate([df.away.map(self.tidx).values, df.home.map(self.tidx).values])
        T = len(self.teams)
        known = ~(np.isnan(att.astype(float)) | np.isnan(dfn.astype(float)))
        r = np.arange(2 * n)
        Xa = sparse.csr_matrix((np.ones(known.sum()), (r[known], att[known].astype(int))), shape=(2 * n, T))
        Xd = sparse.csr_matrix((np.ones(known.sum()), (r[known], dfn[known].astype(int))), shape=(2 * n, T))
        # avantage du terrain par compétition (seulement pour l'équipe à domicile, hors terrain neutre)
        comp = df.comp.map(self.cidx).fillna(-1).astype(int).values
        home_flag = (~df.neutral.values) & (comp >= 0)
        Xh = sparse.csr_matrix((np.ones(home_flag.sum()), (rows_home[home_flag], comp[home_flag])),
                               shape=(2 * n, len(self.comps)))
        # promu : attaque de l'équipe promue / défense adverse face à un promu
        ph = df.home_promoted.values.astype(float)
        pa = df.away_promoted.values.astype(float)
        prom_att = np.concatenate([ph, pa])
        prom_def = np.concatenate([pa, ph])
        Xp = sparse.csr_matrix(np.column_stack([prom_att, prom_def]))
        # niveau de buts par compétition (intercept par compétition)
        Xc = sparse.csr_matrix((np.ones(2 * n), (r, np.concatenate([comp, comp]).clip(0))),
                               shape=(2 * n, len(self.comps)))
        return sparse.hstack([Xa, Xd, Xh, Xp, Xc]).tocsr()

    def fit(self, hist, asof):
        h = hist[(hist.date < asof) & (hist.date >= asof - pd.Timedelta(days=self.window))]
        self.teams = pd.Index(sorted(set(h.home) | set(h.away)))
        self.tidx = pd.Series(np.arange(len(self.teams)), index=self.teams)
        self.comps = pd.Index(sorted(h.comp.unique()))
        self.cidx = pd.Series(np.arange(len(self.comps)), index=self.comps)
        X = self._design(h)
        yh, ya = h.hg.values.astype(float), h.ag.values.astype(float)
        if self.sot_weight > 0:
            ok = h.hst.notna() & h.ast.notna()
            w = self.sot_weight
            yh = np.where(ok, (1 - w) * yh + w * GOALS_PER_SOT * h.hst.fillna(0).values, yh)
            ya = np.where(ok, (1 - w) * ya + w * GOALS_PER_SOT * h.ast.fillna(0).values, ya)
        y = np.concatenate([yh, ya])
        age = (asof - h.date).dt.days.values
        wt = np.power(0.5, age / self.half_life)
        sw = np.concatenate([wt, wt])
        self.glm = PoissonRegressor(alpha=self.alpha, fit_intercept=False, max_iter=1000, tol=1e-6)
        self.glm.fit(X, y, sample_weight=sw / sw.mean())
        if self.rho is None:
            self.rho = self._fit_rho(h, wt)
        return self

    def _fit_rho(self, h, wt):
        lam = self.glm.predict(self._design(h))
        n = len(h)
        lh, la = lam[:n], lam[n:]
        x, y = h.hg.values, h.ag.values

        def nll(rho):
            t = tau(x, y, lh, la, rho)
            return -(wt * np.log(np.clip(t, 1e-9, None))).sum()
        return minimize_scalar(nll, bounds=(-0.25, 0.1), method="bounded").x

    def predict(self, fixtures):
        lam = self.glm.predict(self._design(fixtures))
        n = len(fixtures)
        out = [markets(lh, la, self.rho) for lh, la in zip(lam[:n], lam[n:])]
        return pd.DataFrame(out, index=fixtures.index)

    def strengths(self):
        T = len(self.teams)
        c = self.glm.coef_
        return pd.DataFrame({"attaque": c[:T], "defense": c[T:2 * T]}, index=self.teams)


class Elo:
    """Elo classique (K=20, multiplicateur d'écart de buts), converti en 1N2 par
    régression logistique multinomiale ajustée sur l'historique."""

    def __init__(self, k=20, home=60, carry=0.8):
        self.k, self.home, self.carry = k, home, carry

    def run(self, df):
        r, pre = {}, np.zeros(len(df))
        last_season = {}
        for i, row in enumerate(df.itertuples()):
            for t in (row.home, row.away):
                if t not in r:
                    r[t] = 1450.0 if row.domestic and getattr(row, "home_promoted", False) else 1500.0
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
        return pre

    def fit_map(self, diff, result):
        self.lr = LogisticRegression(alpha=1e-6, max_iter=1000)  # alpha = 1/C, C = 1e6
        self.lr.fit(diff.reshape(-1, 1) / 100, result)
        return self

    def proba(self, diff):
        p = self.lr.predict_proba(np.asarray(diff).reshape(-1, 1) / 100)
        cls = list(self.lr.classes_)
        return pd.DataFrame({"p_h": p[:, cls.index("H")], "p_d": p[:, cls.index("D")],
                             "p_a": p[:, cls.index("A")]})


def add_promoted(df):
    """Marque les équipes absentes de leur championnat la saison précédente."""
    df = df.copy()
    df["home_promoted"] = False
    df["away_promoted"] = False
    dom = df[df.domestic]
    seasons = sorted(dom.season.unique())
    members = {(c, s): set(g.home) | set(g.away) for (c, s), g in dom.groupby(["comp", "season"])}
    for (c, s), g in dom.groupby(["comp", "season"]):
        i = seasons.index(s)
        if i == 0:
            continue
        prev = members.get((c, seasons[i - 1]), set())
        df.loc[g.index, "home_promoted"] = ~g.home.isin(prev)
        df.loc[g.index, "away_promoted"] = ~g.away.isin(prev)
    return df


def result_label(df):
    return np.where(df.hg > df.ag, "H", np.where(df.hg == df.ag, "D", "A"))


def devig(oh, od, oa):
    inv = np.column_stack([1 / oh, 1 / od, 1 / oa])
    return inv / inv.sum(axis=1, keepdims=True)
