"""Modèle de buts : Dixon-Coles pondéré dans le temps (portage de `model.py` du prototype).

Mathématiques inchangées : régression de Poisson régularisée (attaque et défense par équipe,
avantage du terrain par compétition, effet « promu », niveau de buts par compétition),
pondération exponentielle par l'ancienneté, correction Dixon-Coles des petits scores.
Variante « tirs cadrés » : la cible mélange buts réels et proxy d'xG tiré des tirs cadrés.
Extension absences (portage de `model_abs.py` et `exp_weighted.py`) : variables en écart à la
normale récente de l'équipe, ajoutées à la matrice de régression.

pandas est utilisé en interne seulement ; l'interface publique passe par `engine.predictor`.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import minimize_scalar
from scipy.stats import poisson
from sklearn.linear_model import PoissonRegressor

from statpulse_engine.config import GoalModelConfig

MAXG = 10
GOALS_PER_SOT = 0.31  # buts moyens par tir cadré, estimé sur 2015-2022 (prototype)

COUNT_COLUMNS = ["miss_dev", "quest_dev"]
WEIGHTED_FEATURES = ["abs_gk", "abs_def", "abs_mid", "abs_att", "abs_ga"]
WEIGHTED_COLUMNS = [f"{f}_dev" for f in WEIGHTED_FEATURES]


def tau(x: Any, y: Any, lh: Any, la: Any, rho: float) -> Any:
    """Facteur de correction Dixon-Coles pour les scores 0-0, 1-0, 0-1, 1-1."""
    t = np.ones_like(lh)
    t = np.where((x == 0) & (y == 0), 1 - lh * la * rho, t)
    t = np.where((x == 0) & (y == 1), 1 + lh * rho, t)
    t = np.where((x == 1) & (y == 0), 1 + la * rho, t)
    t = np.where((x == 1) & (y == 1), 1 - rho, t)
    return t


def score_matrix(lh: float, la: float, rho: float) -> Any:
    g = np.arange(MAXG + 1)
    m = np.outer(poisson.pmf(g, lh), poisson.pmf(g, la))
    m[0, 0] *= 1 - lh * la * rho
    m[0, 1] *= 1 + lh * rho
    m[1, 0] *= 1 + la * rho
    m[1, 1] *= 1 - rho
    return m / m.sum()


def markets(lh: float, la: float, rho: float) -> dict[str, float]:
    """Probabilités 1N2, Over 2.5, BTTS à partir d'une même matrice de scores."""
    m = score_matrix(lh, la, rho)
    i, j = np.indices(m.shape)
    return {
        "p_h": float(m[i > j].sum()),
        "p_d": float(m[i == j].sum()),
        "p_a": float(m[i < j].sum()),
        "p_ov": float(m[(i + j) > 2].sum()),
        "p_btts": float(m[(i > 0) & (j > 0)].sum()),
        "xg_h": float(lh),
        "xg_a": float(la),
    }


def most_likely_score(lh: float, la: float, rho: float) -> tuple[tuple[int, int], float]:
    """Score exact le plus probable et sa probabilité."""
    m = score_matrix(lh, la, rho)
    flat = int(np.argmax(m))
    i, j = np.unravel_index(flat, m.shape)
    return (int(i), int(j)), float(m[i, j])


def add_promoted(df: Any) -> Any:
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


def add_absence_dev(df: Any, window: int = 10, count: bool = True, weighted: bool = True) -> Any:
    """Écart des variables d'absences à la normale récente de l'équipe (0 si inconnu).

    Portage de `model_abs.add_absence_dev` (absents comptés) et de `player_weights.add_dev`
    (absents pondérés). La normale d'une équipe n'utilise que ses matchs précédents.
    """
    df = df.copy()
    if count:
        df = _add_dev(df, {"miss": "miss", "quest": "quest"}, window, first="miss")
    if weighted:
        df = _add_dev(df, {f: f for f in WEIGHTED_FEATURES}, window, first=WEIGHTED_FEATURES[0])
    return df


def _add_dev(df: Any, columns: dict[str, str], window: int, first: str) -> Any:
    parts = []
    for side in ("home", "away"):
        p = pd.DataFrame({"idx": df.index, "date": df.date, "team": df[side], "side": side})
        for key, col in columns.items():
            p[key] = df[f"{side}_{col}"].values
        parts.append(p)
    long = pd.concat(parts).dropna(subset=[first]).sort_values(["team", "date"])
    for key in columns:
        prev = long.groupby("team")[key].transform(
            lambda s: s.shift(1).rolling(window, min_periods=3).mean()
        )
        long[f"{key}_dev"] = (long[key] - prev).fillna(0.0)
    for side in ("home", "away"):
        part = long[long.side == side].set_index("idx")
        for key in columns:
            df[f"{side}_{key}_dev"] = part[f"{key}_dev"].reindex(df.index).fillna(0.0)
    return df


class DixonColes:
    def __init__(
        self,
        config: GoalModelConfig,
        *,
        count: bool = False,
        weighted: bool = False,
        count_scale: float = 1.0,
    ) -> None:
        self.config = config
        self.half_life = config.half_life
        self.alpha = config.alpha
        self.window = config.window_days
        self.sot_weight = config.sot_weight
        self.use_count = count
        self.use_weighted = weighted
        self.count_scale = count_scale
        self.rho: float | None = None
        self.teams: Any = None
        self.tidx: Any = None
        self.comps: Any = None
        self.cidx: Any = None
        self.glm: Any = None

    def _design(self, df: Any) -> Any:
        n = len(df)
        rows_home = np.arange(n)
        att = np.concatenate([df.home.map(self.tidx).values, df.away.map(self.tidx).values])
        dfn = np.concatenate([df.away.map(self.tidx).values, df.home.map(self.tidx).values])
        n_teams = len(self.teams)
        known = ~(np.isnan(att.astype(float)) | np.isnan(dfn.astype(float)))
        r = np.arange(2 * n)
        xa = sparse.csr_matrix(
            (np.ones(known.sum()), (r[known], att[known].astype(int))), shape=(2 * n, n_teams)
        )
        xd = sparse.csr_matrix(
            (np.ones(known.sum()), (r[known], dfn[known].astype(int))), shape=(2 * n, n_teams)
        )
        # avantage du terrain par compétition (équipe à domicile, hors terrain neutre)
        comp = df.comp.map(self.cidx).fillna(-1).astype(int).values
        home_flag = (~df.neutral.values) & (comp >= 0)
        xh = sparse.csr_matrix(
            (np.ones(home_flag.sum()), (rows_home[home_flag], comp[home_flag])),
            shape=(2 * n, len(self.comps)),
        )
        # promu : attaque de l'équipe promue / défense adverse face à un promu
        ph = df.home_promoted.values.astype(float)
        pa = df.away_promoted.values.astype(float)
        xp = sparse.csr_matrix(
            np.column_stack([np.concatenate([ph, pa]), np.concatenate([pa, ph])])
        )
        # niveau de buts par compétition (intercept par compétition)
        xc = sparse.csr_matrix(
            (np.ones(2 * n), (r, np.concatenate([comp, comp]).clip(0))),
            shape=(2 * n, len(self.comps)),
        )
        blocks = [xa, xd, xh, xp, xc, *self._extra(df)]
        return sparse.hstack(blocks).tocsr()

    def _extra(self, d: Any) -> list[Any]:
        blocks = []
        if self.use_count:
            # ligne « buts de l'équipe X » : absences de X (attaque), de l'adversaire (défense)
            att = np.concatenate([d.home_miss_dev.values, d.away_miss_dev.values])
            dfn = np.concatenate([d.away_miss_dev.values, d.home_miss_dev.values])
            qa = np.concatenate([d.home_quest_dev.values, d.away_quest_dev.values])
            qd = np.concatenate([d.away_quest_dev.values, d.home_quest_dev.values])
            blocks.append(sparse.csr_matrix(np.column_stack([att, dfn, qa, qd]) * self.count_scale))
        if self.use_weighted:
            own = np.column_stack(
                [
                    np.concatenate([d[f"home_{f}"].values, d[f"away_{f}"].values])
                    for f in WEIGHTED_COLUMNS
                ]
            )
            opp = np.column_stack(
                [
                    np.concatenate([d[f"away_{f}"].values, d[f"home_{f}"].values])
                    for f in WEIGHTED_COLUMNS
                ]
            )
            blocks.append(sparse.csr_matrix(np.hstack([own, opp])))
        return blocks

    def fit(self, hist: Any, asof: pd.Timestamp) -> DixonColes:
        h = hist[(hist.date < asof) & (hist.date >= asof - pd.Timedelta(days=self.window))]
        self.teams = pd.Index(sorted(set(h.home) | set(h.away)))
        self.tidx = pd.Series(np.arange(len(self.teams)), index=self.teams)
        self.comps = pd.Index(sorted(h.comp.unique()))
        self.cidx = pd.Series(np.arange(len(self.comps)), index=self.comps)
        x = self._design(h)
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
        self.glm.fit(x, y, sample_weight=sw / sw.mean())
        self.rho = self._fit_rho(h, wt)
        return self

    def _fit_rho(self, h: Any, wt: Any) -> float:
        lam = self.glm.predict(self._design(h))
        n = len(h)
        lh, la = lam[:n], lam[n:]
        x, y = h.hg.values, h.ag.values

        def nll(rho: float) -> float:
            t = tau(x, y, lh, la, rho)
            return float(-(wt * np.log(np.clip(t, 1e-9, None))).sum())

        return float(minimize_scalar(nll, bounds=(-0.25, 0.1), method="bounded").x)

    def expected_goals(self, fixtures: Any, coef: Any = None) -> tuple[Any, Any]:
        """Buts attendus (domicile, extérieur) ; `coef` remplace les coefficients (explications)."""
        x = self._design(fixtures)
        lam = self.glm.predict(x) if coef is None else np.exp(x @ coef)
        n = len(fixtures)
        return lam[:n], lam[n:]

    def coefficients(self) -> Any:
        """Copie des coefficients de la régression (attaque, défense, puis le reste)."""
        return np.array(self.glm.coef_, dtype=float)

    def attack_index(self, team: str) -> int | None:
        return int(self.tidx[team]) if team in self.tidx.index else None

    def defense_index(self, team: str) -> int | None:
        i = self.attack_index(team)
        return None if i is None else len(self.teams) + i

    def league_average(self) -> tuple[float, float]:
        """Attaque et défense moyennes des équipes du modèle : la valeur « neutre »."""
        t = len(self.teams)
        c = self.glm.coef_
        return float(np.mean(c[:t])), float(np.mean(c[t : 2 * t]))

    def predict(self, fixtures: Any, coef: Any = None) -> Any:
        assert self.rho is not None
        lh, la = self.expected_goals(fixtures, coef)
        out = [markets(float(a), float(b), self.rho) for a, b in zip(lh, la, strict=True)]
        return pd.DataFrame(out, index=fixtures.index)
