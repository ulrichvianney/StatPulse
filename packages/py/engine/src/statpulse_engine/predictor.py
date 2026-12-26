"""Prédicteur : entraîne les modèles à `as_of` puis pronostique des matchs (modèle C).

Point-in-time (règle 2) : seuls les matchs dont le coup d'envoi précède strictement `as_of`
entrent dans l'historique ; les autres sont écartés avant tout calcul.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from statpulse_engine.confidence import assess_confidence, confidence_caps
from statpulse_engine.config import CONFIG_C, ModelConfig
from statpulse_engine.contracts import (
    DataQuality,
    GoalModelName,
    HistoricalMatch,
    MatchPrediction,
    UpcomingFixture,
)
from statpulse_engine.elo import Elo
from statpulse_engine.ensemble import combine
from statpulse_engine.frame import build_frame, result_label, to_naive_utc
from statpulse_engine.goals import (
    DixonColes,
    add_absence_dev,
    add_promoted,
    markets,
    most_likely_score,
)


class EngineError(Exception):
    """Entrées insuffisantes ou incohérentes."""


class Predictor:
    def __init__(self, config: ModelConfig = CONFIG_C, *, use_absences: bool = False) -> None:
        self.config = config
        self.use_absences = use_absences

    def fit(self, history: Sequence[HistoricalMatch], as_of: datetime) -> FittedEngine:
        return FittedEngine(self.config, self.use_absences, history, as_of)


class FittedEngine:
    def __init__(
        self,
        config: ModelConfig,
        use_absences: bool,
        history: Sequence[HistoricalMatch],
        as_of: datetime,
    ) -> None:
        self.config = config
        self.use_absences = use_absences
        self.as_of_input = as_of
        self.as_of = to_naive_utc(as_of)
        usable = [m for m in history if to_naive_utc(m.kickoff) < self.as_of]
        if len(usable) < 2:
            raise EngineError("historique insuffisant avant as_of")
        self._history = usable
        df = add_promoted(build_frame(usable))
        df["res"] = result_label(df)
        if use_absences:
            a = config.absences
            df = add_absence_dev(df, window=a.window, count=a.count, weighted=a.weighted)
        self.frame = df
        self._goal_models: dict[GoalModelName, DixonColes] = {}
        self.elo = Elo(config.elo)
        self.elo_map_matches = 0
        self.elo_map_fallback = self._fit_elo(df)

    def _fit_elo(self, df: Any) -> bool:
        diff = self.elo.run(df)
        e = self.config.elo
        in_window = (
            (df.date >= pd.Timestamp(e.map_start)) & (df.date < pd.Timestamp(e.map_end))
        ).values
        fallback = int(in_window.sum()) < e.map_min_matches
        mask = np.ones(len(df), dtype=bool) if fallback else in_window
        if len(set(df.res.values[mask])) < 3:
            raise EngineError("historique insuffisant pour caler la conversion Elo -> 1N2")
        self.elo.fit_map(diff[mask], df.res.values[mask])
        self.elo_map_matches = int(mask.sum())
        return fallback

    def goal_model(self, name: GoalModelName) -> DixonColes:
        """Modèle de buts entraîné (A ou B), construit à la demande."""
        if name not in self._goal_models:
            cfg = (
                self.config.goals if name == self.config.goals.name else self.config.fallback_goals
            )
            absences = self.config.absences if self.use_absences else None
            model = DixonColes(
                cfg,
                count=bool(absences and absences.count),
                weighted=bool(absences and absences.weighted),
                count_scale=absences.count_scale if absences else 1.0,
            )
            self._goal_models[name] = model.fit(self.frame, self.as_of)
        return self._goal_models[name]

    def fixture_frame(self, fixtures: Sequence[UpcomingFixture]) -> Any:
        """Historique + matchs à venir, avec les variables dérivées calculées sur l'ensemble."""
        df = add_promoted(build_frame(self._history, fixtures))
        df["res"] = result_label(df)
        if self.use_absences:
            a = self.config.absences
            df = add_absence_dev(df, window=a.window, count=a.count, weighted=a.weighted)
        return df.iloc[len(self._history) :]

    def _sot_matches(self, team: str) -> int:
        window = self.config.goals.window_days
        f = self.frame
        recent = f[(f.date >= self.as_of - pd.Timedelta(days=window))]
        mine = recent[(recent.home == team) | (recent.away == team)]
        return int((mine.hst.notna() & mine.ast.notna()).sum())

    def _history_matches(self, team: str) -> int:
        window = self.config.goals.window_days
        f = self.frame
        recent = f[(f.date >= self.as_of - pd.Timedelta(days=window))]
        return int(((recent.home == team) | (recent.away == team)).sum())

    def _seasons(self, team: str) -> int:
        f = self.frame
        return int(f[(f.home == team) | (f.away == team)].season.nunique())

    def _in_previous_season(self, fixture: UpcomingFixture, team: str) -> bool | None:
        """En championnat : l'équipe a-t-elle joué cette compétition la saison précédente ?"""
        if not fixture.domestic:
            return None
        start = int(fixture.season[:4])
        previous = f"{start - 1}-{start % 100:02d}"
        f = self.frame
        prev = f[(f.comp == fixture.competition) & (f.season == previous)]
        return bool(((prev.home == team) | (prev.away == team)).any())

    def needs_fallback(self, home: str, away: str) -> bool:
        """Vrai si une des équipes a trop peu de matchs avec tirs cadrés pour utiliser B."""
        need = self.config.min_sot_matches
        return self._sot_matches(home) < need or self._sot_matches(away) < need

    def score(
        self,
        fx: Any,
        *,
        elo_diff: Any = None,
        coef: Any = None,
    ) -> tuple[Any, Any, Any]:
        """Probabilités C (n, 3) et buts attendus pour des lignes de `fixture_frame`.

        `elo_diff` et `coef` remplacent l'écart Elo et les coefficients du modèle de buts :
        c'est ce qui permet de remettre un facteur à sa valeur neutre (explications). Le
        modèle de buts (B ou repli A) est choisi match par match comme dans `predict` ; `coef`
        n'est accepté que si tous les matchs utilisent le même modèle.
        """
        names = {
            self.config.fallback_goals.name
            if self.needs_fallback(r.home, r.away)
            else self.config.goals.name
            for r in fx.itertuples()
        }
        if coef is not None and len(names) != 1:
            raise ValueError("coef n'est accepté que pour des matchs utilisant le même modèle")
        diff = self.elo.diff_for(fx) if elo_diff is None else elo_diff
        if len(diff) != len(fx):
            raise ValueError("elo_diff doit avoir une valeur par match")
        elo_p = self.elo.proba(diff).values
        goal_p = np.zeros((len(fx), 3))
        lam_h, lam_a = np.zeros(len(fx)), np.zeros(len(fx))
        for i, r in enumerate(fx.itertuples()):
            name = (
                self.config.fallback_goals.name
                if self.needs_fallback(r.home, r.away)
                else self.config.goals.name
            )
            model = self.goal_model(name)
            row = fx.iloc[[i]]
            lh, la = model.expected_goals(row, coef)
            lam_h[i], lam_a[i] = float(lh[0]), float(la[0])
            assert model.rho is not None
            m = markets(lam_h[i], lam_a[i], model.rho)
            goal_p[i] = (m["p_h"], m["p_d"], m["p_a"])
        return combine(goal_p, elo_p, self.config.ensemble), lam_h, lam_a

    def predict(self, fixtures: Sequence[UpcomingFixture]) -> list[MatchPrediction]:
        if not fixtures:
            return []
        fx = self.fixture_frame(fixtures)
        primary = self.config.goals
        fallback = self.config.fallback_goals
        model_b = self.goal_model(primary.name)
        known = set(model_b.teams)
        elo_p = self.elo.proba(self.elo.diff_for(fx)).values
        goals_b = model_b.predict(fx)

        use_fallback = [self.needs_fallback(r.home, r.away) for r in fx.itertuples()]
        model_a = self.goal_model(fallback.name) if any(use_fallback) else None
        goals_a = model_a.predict(fx) if model_a is not None else None

        rows: list[Any] = []
        models: list[DixonColes] = []
        for i, fb in enumerate(use_fallback):
            if fb and goals_a is not None and model_a is not None:
                rows.append(goals_a.iloc[i])
                models.append(model_a)
            else:
                rows.append(goals_b.iloc[i])
                models.append(model_b)
        goal_p = np.array([[float(g["p_h"]), float(g["p_d"]), float(g["p_a"])] for g in rows])
        final = combine(goal_p, elo_p, self.config.ensemble)

        out: list[MatchPrediction] = []
        for i, (row, fixture) in enumerate(zip(fx.itertuples(), fixtures, strict=True)):
            g, model = rows[i], models[i]
            assert model.rho is not None
            score, score_p = most_likely_score(float(g["xg_h"]), float(g["xg_a"]), model.rho)
            p = (float(final[i, 0]), float(final[i, 1]), float(final[i, 2]))
            unknown = tuple(t for t in (row.home, row.away) if t not in known)
            quality = DataQuality(
                goal_model=fallback.name if use_fallback[i] else primary.name,
                sot_matches_home=self._sot_matches(row.home),
                sot_matches_away=self._sot_matches(row.away),
                history_matches_home=self._history_matches(row.home),
                history_matches_away=self._history_matches(row.away),
                unknown_teams=unknown,
                elo_map_fallback=self.elo_map_fallback,
                absences_known_home=fixture.home_absences is not None,
                absences_known_away=fixture.away_absences is not None,
                notes=_notes(use_fallback[i], unknown, self.elo_map_fallback),
                seasons_home=self._seasons(row.home),
                seasons_away=self._seasons(row.away),
                in_previous_season_home=self._in_previous_season(fixture, row.home),
                in_previous_season_away=self._in_previous_season(fixture, row.away),
                elo_map_matches=self.elo_map_matches,
                minutes_to_kickoff=float(
                    (to_naive_utc(fixture.kickoff) - self.as_of).total_seconds() / 60
                ),
                lineups_known=fixture.lineups_known,
                absences_availability_home=fixture.home_absences_availability,
                absences_availability_away=fixture.away_absences_availability,
            )
            quality = replace(quality, confidence_caps=confidence_caps(quality))
            gp = (float(goal_p[i, 0]), float(goal_p[i, 1]), float(goal_p[i, 2]))
            ep = (float(elo_p[i, 0]), float(elo_p[i, 1]), float(elo_p[i, 2]))
            p_over = float(g["p_ov"])
            out.append(
                MatchPrediction(
                    match_id=fixture.match_id,
                    as_of=self.as_of_input,
                    model_version=self.config.model_version,
                    config_hash=self.config.config_hash(),
                    p_home=p[0],
                    p_draw=p[1],
                    p_away=p[2],
                    p_home_or_draw=p[0] + p[1],
                    p_draw_or_away=p[1] + p[2],
                    p_home_or_away=p[0] + p[2],
                    p_over_25=p_over,
                    p_under_25=1.0 - p_over,
                    p_btts=float(g["p_btts"]),
                    most_likely_score=score,
                    most_likely_score_p=score_p,
                    expected_goals_home=float(g["xg_h"]),
                    expected_goals_away=float(g["xg_a"]),
                    confidence=assess_confidence(p, quality),
                    data_quality=quality,
                    components={"goals": gp, "elo": ep},
                )
            )
        return out


def _notes(fallback: bool, unknown: tuple[str, ...], elo_fallback: bool) -> tuple[str, ...]:
    notes: list[str] = []
    if fallback:
        notes.append("sot_missing_fallback_to_A")
    notes.extend(f"unknown_team:{t}" for t in unknown)
    if elo_fallback:
        notes.append("elo_map_fallback")
    return tuple(notes)
