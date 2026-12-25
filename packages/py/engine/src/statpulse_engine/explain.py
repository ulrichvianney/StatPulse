"""Explications d'un pronostic par contrefactuel (onglet « Pourquoi » de l'app).

Pour chaque facteur du modèle, on le remet à sa valeur neutre, on recalcule la probabilité de
victoire de l'équipe à domicile (modèle C complet) et l'écart, en points de probabilité, est la
contribution du facteur. Positif = favorise l'équipe à domicile. Valeurs neutres :

- attaque / défense d'une équipe : la moyenne des équipes du modèle ;
- avantage du terrain : terrain neutre (pour le modèle de buts et pour Elo) ;
- équipe promue : l'équipe n'est pas traitée comme promue ;
- Elo : deux équipes de même niveau (seul l'avantage du terrain subsiste) ;
- absences : le niveau habituel d'absents de l'équipe (écart à la normale nul). Pour un joueur,
  on retire ce seul joueur des absents (si l'équipe a moins de 3 matchs avec absences connues,
  sa « normale » est nulle et la contribution d'un joueur est peu significative).

Une équipe inconnue du modèle n'a ni facteur d'attaque ni de défense : son coefficient implicite
est 0, déjà la valeur que le modèle lui applique.

Chaque facteur correspond à un terme réel du modèle ; aucun texte décoratif. Les facteurs ne
s'additionnent pas exactement (le modèle n'est pas linéaire) : chaque contribution est un effet
isolé, les autres facteurs restant à leur valeur réelle.

Les absences sont une EXPLICATION, pas un gain de précision (CLAUDE.md : gain non significatif
en backtest). La probabilité publiée est celle du modèle C sans absences ; `p_home_explained`
est celle du modèle sur lequel les contributions sont calculées (C avec absences s'il y en a).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from statpulse_engine.config import CONFIG_C, ModelConfig
from statpulse_engine.contracts import HistoricalMatch, UpcomingFixture
from statpulse_engine.goals import WEIGHTED_FEATURES
from statpulse_engine.predictor import FittedEngine, Predictor
from statpulse_engine.weights import ABSENCE_WEIGHT, MISSING

# facteur -> (libellé FR, libellé EN) ; {team} est remplacé par le nom de l'équipe
LABELS: dict[str, tuple[str, str]] = {
    "attack_home": ("Attaque de {team}", "{team} attack"),
    "defense_home": ("Défense de {team}", "{team} defence"),
    "attack_away": ("Attaque de {team}", "{team} attack"),
    "defense_away": ("Défense de {team}", "{team} defence"),
    "home_advantage": ("Avantage du terrain", "Home advantage"),
    "elo": ("Niveau global des équipes (Elo)", "Overall team rating (Elo)"),
    "promoted_home": ("{team} est promu", "{team} is newly promoted"),
    "promoted_away": ("{team} est promu", "{team} is newly promoted"),
    "absences_home": ("Absences de {team}", "{team} absences"),
    "absences_away": ("Absences de {team}", "{team} absences"),
}
# libellé joueur : (FR, EN) selon le type d'absence (le poids du modèle diffère : 1,0 ou 0,5)
PLAYER_LABELS = {
    "Missing Fixture": ("Absence de {player}", "{player} absent"),
    "Questionable": ("{player} incertain", "{player} doubtful"),
}
ROLES = {
    "gk": ("gardien", "goalkeeper"),
    "def": ("défenseur", "defender"),
    "mid": ("milieu", "midfielder"),
    "att": ("attaquant", "forward"),
}


@dataclass(frozen=True)
class AbsentPlayer:
    """Un absent d'un match, avec son importance en saison N-1 (issu de `feature_snapshots`)."""

    player_id: int
    type: str  # "Missing Fixture" | "Questionable"
    position_group: str | None
    min_share: float | None
    ga_share: float | None
    name: str | None = None


@dataclass(frozen=True)
class FactorExplanation:
    factor: str
    label_fr: str
    label_en: str
    points: float  # points de probabilité de victoire à domicile (+ = favorise le domicile)
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Explanation:
    match_id: int
    model_version: str
    p_home_explained: float  # victoire à domicile, modèle sur lequel on a calculé les écarts
    absences_in_model: bool
    factors: tuple[FactorExplanation, ...]  # triés par |points| décroissant


def short_name(team_key: str, names: Mapping[str, str] | None) -> str:
    if names and team_key in names:
        return names[team_key]
    return team_key.split(":", 1)[-1]


class Explainer:
    """Explique les pronostics d'un `as_of` donné."""

    def __init__(self, engine: FittedEngine) -> None:
        self.engine = engine

    @classmethod
    def fit(
        cls,
        history: Sequence[HistoricalMatch],
        as_of: datetime,
        fixtures: Sequence[UpcomingFixture],
        config: ModelConfig = CONFIG_C,
    ) -> Explainer:
        """Entraîne le modèle d'explication : avec la couche absences si un match en a."""
        with_absences = any(f.home_absences or f.away_absences for f in fixtures)
        return cls(Predictor(config, use_absences=with_absences).fit(history, as_of))

    def explain(
        self,
        fixture: UpcomingFixture,
        *,
        absent_players: Mapping[str, Sequence[AbsentPlayer]] | None = None,
        team_names: Mapping[str, str] | None = None,
    ) -> Explanation:
        eng = self.engine
        fx = eng.fixture_frame([fixture])
        base_probs, base_lh, base_la = eng.score(fx)
        base = float(base_probs[0, 0])
        diff = eng.elo.diff_for(fx)

        def home_win(**kw: Any) -> float:
            return float(eng.score(kw.pop("fx", fx), **kw)[0][0, 0])

        def points(counterfactual: float) -> float:
            return 100.0 * (base - counterfactual)

        factors: list[FactorExplanation] = []

        def add(key: str, pts: float, detail: dict[str, Any], team: str = "") -> None:
            fr, en = LABELS[key]
            name = short_name(team, team_names)
            factors.append(
                FactorExplanation(key, fr.format(team=name), en.format(team=name), pts, detail)
            )

        # --- avantage du terrain
        if not fixture.neutral:
            neutral_fx = fx.copy()
            neutral_fx["neutral"] = True
            p = home_win(fx=neutral_fx, elo_diff=eng.elo.diff_for(neutral_fx))
            add("home_advantage", points(p), {"neutral_probability_home": p})

        # --- Elo : même niveau pour les deux équipes
        even = [0.0 if fixture.neutral else eng.elo.home]
        add(
            "elo",
            points(home_win(elo_diff=even)),
            {"elo_diff": float(diff[0]), "elo_diff_neutral": even[0]},
        )

        # --- attaque et défense (modèle de buts) : coefficient remplacé par la moyenne
        name = (
            eng.config.fallback_goals.name
            if eng.needs_fallback(fixture.home, fixture.away)
            else eng.config.goals.name
        )
        model = eng.goal_model(name)
        avg_att, avg_def = model.league_average()
        coef0 = model.coefficients()
        for side, team in (("home", fixture.home), ("away", fixture.away)):
            for kind, idx, avg in (
                ("attack", model.attack_index(team), avg_att),
                ("defense", model.defense_index(team), avg_def),
            ):
                if idx is None:
                    continue  # équipe inconnue du modèle : déjà à la valeur neutre
                coef = coef0.copy()
                rating = float(coef[idx])
                coef[idx] = avg
                probs, lh, la = eng.score(fx, coef=coef)
                p = float(probs[0, 0])
                add(
                    f"{kind}_{side}",
                    points(p),
                    {
                        "team": team,
                        "rating": rating,
                        "league_average": avg,
                        "expected_goals_home": float(base_lh[0]),
                        "expected_goals_away": float(base_la[0]),
                        "expected_goals_home_neutral": float(lh[0]),
                        "expected_goals_away_neutral": float(la[0]),
                    },
                    team,
                )

        # --- équipe promue
        for side, team in (("home", fixture.home), ("away", fixture.away)):
            if bool(fx[f"{side}_promoted"].iloc[0]):
                cf = fx.copy()
                cf[f"{side}_promoted"] = False
                add(f"promoted_{side}", points(home_win(fx=cf)), {"team": team}, team)

        # --- absences (modèle avec la couche absences uniquement)
        if eng.use_absences:
            for side, team, known in (
                ("home", fixture.home, fixture.home_absences is not None),
                ("away", fixture.away, fixture.away_absences is not None),
            ):
                if not known:
                    continue
                cf = _without_absences(fx, side)
                detail: dict[str, Any] = {"team": team, "players": []}
                for player in (absent_players or {}).get(side, ()):
                    if player.type not in PLAYER_LABELS:
                        continue  # type d'absence que le modèle ignore (ex. suspension inconnue)
                    pcf = _without_player(fx, side, player)
                    pts = points(home_win(fx=pcf))
                    pname = player.name or f"#{player.player_id}"
                    fr, en = PLAYER_LABELS[player.type]
                    role = ROLES.get(player.position_group or "")
                    detail["players"].append(
                        {
                            "player_id": player.player_id,
                            "type": player.type,
                            "position_group": player.position_group,
                            "min_share": player.min_share,
                            "ga_share": player.ga_share,
                            "points": pts,
                            "label_fr": fr.format(player=pname) + (f" ({role[0]})" if role else ""),
                            "label_en": en.format(player=pname) + (f" ({role[1]})" if role else ""),
                        }
                    )
                detail["players"].sort(key=lambda d: -abs(d["points"]))
                add(f"absences_{side}", points(home_win(fx=cf)), detail, team)

        factors.sort(key=lambda f: -abs(f.points))
        return Explanation(
            match_id=fixture.match_id,
            model_version=eng.config.model_version + ("+abs" if eng.use_absences else ""),
            p_home_explained=base,
            absences_in_model=eng.use_absences,
            factors=tuple(factors),
        )


def _dev_columns(side: str) -> list[str]:
    cols = [f"{side}_miss_dev", f"{side}_quest_dev"]
    return cols + [f"{side}_{f}_dev" for f in WEIGHTED_FEATURES]


def _without_absences(fx: Any, side: str) -> Any:
    """Écart des absences à la normale de l'équipe ramené à zéro (valeur neutre)."""
    cf = fx.copy()
    for col in _dev_columns(side):
        if col in cf.columns:
            cf[col] = 0.0
    return cf


def _without_player(fx: Any, side: str, player: AbsentPlayer) -> Any:
    """Retire ce seul joueur des absents : son poids sort de chaque variable d'absences."""
    cf = fx.copy()
    if player.type not in ABSENCE_WEIGHT:
        return cf
    w = ABSENCE_WEIGHT[player.type]
    count_col = f"{side}_miss_dev" if player.type == MISSING else f"{side}_quest_dev"
    if count_col in cf.columns:
        cf[count_col] = cf[count_col] - 1.0
    if player.position_group and player.min_share is not None:
        col = f"{side}_abs_{player.position_group}_dev"
        if col in cf.columns:
            cf[col] = cf[col] - w * player.min_share
    if player.ga_share is not None and f"{side}_abs_ga_dev" in cf.columns:
        cf[f"{side}_abs_ga_dev"] = cf[f"{side}_abs_ga_dev"] - w * player.ga_share
    return cf
