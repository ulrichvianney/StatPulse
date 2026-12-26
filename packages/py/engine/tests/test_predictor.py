"""Comportement du prédicteur : sorties cohérentes, repli, point-in-time, configuration."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from engine_support import Synthetic

from statpulse_engine import CONFIG_A, CONFIG_B, CONFIG_C, EngineError, Predictor
from statpulse_engine.confidence import applied_caps, assess_confidence, confidence_caps
from statpulse_engine.contracts import DataQuality

AS_OF = datetime(2024, 11, 4)
CONFIG = replace(
    CONFIG_C,
    elo=replace(
        CONFIG_C.elo,
        map_start=datetime(2022, 7, 1),
        map_end=datetime(2023, 7, 1),
        map_min_matches=300,
    ),
)


def test_config_values_are_the_prototype_ones() -> None:
    assert (CONFIG_A.half_life, CONFIG_A.alpha, CONFIG_A.sot_weight) == (200, 3e-3, 0.0)
    assert (CONFIG_B.half_life, CONFIG_B.alpha, CONFIG_B.sot_weight) == (200, 1e-3, 0.5)
    e = CONFIG_C.ensemble
    assert e.weight_goals == 0.5759997192027313
    assert e.temperature == 0.920375800524894
    assert e.draw_bias == -0.003058666632864716
    assert (CONFIG_C.elo.k, CONFIG_C.elo.home_advantage, CONFIG_C.elo.carry) == (20, 60, 0.8)
    assert CONFIG_C.model_version == "C-1"


def test_config_hash_changes_with_any_value() -> None:
    other = replace(CONFIG_C, ensemble=replace(CONFIG_C.ensemble, temperature=0.92))
    assert CONFIG_C.config_hash() == CONFIG_C.config_hash()
    assert other.config_hash() != CONFIG_C.config_hash()


def test_prediction_outputs_are_consistent(synth: Synthetic) -> None:
    preds = Predictor(CONFIG).fit(synth.history(AS_OF), AS_OF).predict(synth.fixtures(AS_OF))
    assert preds
    for p in preds:
        assert p.p_home + p.p_draw + p.p_away == pytest.approx(1.0)
        assert p.p_home_or_draw == pytest.approx(p.p_home + p.p_draw)
        assert p.p_draw_or_away == pytest.approx(p.p_draw + p.p_away)
        assert p.p_home_or_away == pytest.approx(p.p_home + p.p_away)
        assert p.p_over_25 + p.p_under_25 == pytest.approx(1.0)
        assert 0 < p.p_btts < 1
        assert 0 < p.most_likely_score_p < 1
        assert p.expected_goals_home > 0 and p.expected_goals_away > 0
        assert p.confidence in ("low", "medium", "high")
        assert p.model_version == "C-1" and p.config_hash == CONFIG.config_hash()
        assert p.data_quality.history_matches_home > 10


def test_future_matches_in_history_are_ignored(synth: Synthetic) -> None:
    """Règle 2 : un match postérieur à `as_of` ne peut pas changer le pronostic, même s'il
    est passé par erreur dans l'historique."""
    fixtures = synth.fixtures(AS_OF)
    clean = Predictor(CONFIG).fit(synth.history(AS_OF), AS_OF).predict(fixtures)
    polluted_history = synth.history(AS_OF + timedelta(days=120))  # contient du futur
    polluted = Predictor(CONFIG).fit(polluted_history, AS_OF).predict(fixtures)
    assert [p.p_home for p in clean] == [p.p_home for p in polluted]
    assert [p.p_draw for p in clean] == [p.p_draw for p in polluted]
    assert [p.expected_goals_home for p in clean] == [p.expected_goals_home for p in polluted]


def test_timezone_aware_inputs_are_treated_as_utc(synth: Synthetic) -> None:
    fixtures = synth.fixtures(AS_OF)
    naive = Predictor(CONFIG).fit(synth.history(AS_OF), AS_OF).predict(fixtures)
    aware = Predictor(CONFIG).fit(synth.history(AS_OF), AS_OF.replace(tzinfo=UTC)).predict(fixtures)
    assert [p.p_home for p in naive] == [p.p_home for p in aware]


def test_unknown_team_is_flagged_with_low_confidence(synth: Synthetic) -> None:
    fixtures = synth.fixtures(AS_OF)[:1]
    ghost = replace(fixtures[0], home="SYN1:Inconnue")
    p = Predictor(CONFIG).fit(synth.history(AS_OF), AS_OF).predict([ghost])[0]
    assert p.data_quality.unknown_teams == ("SYN1:Inconnue",)
    assert "unknown_team:SYN1:Inconnue" in p.data_quality.notes
    assert p.confidence == "low"


def test_too_little_history_is_refused(synth: Synthetic) -> None:
    with pytest.raises(EngineError):
        Predictor(CONFIG).fit([], AS_OF)


def _quality(home: int, away: int, unknown: tuple[str, ...] = (), **kw: Any) -> DataQuality:
    """Qualité « parfaite » par défaut : chaque test dégrade une seule entrée."""
    base: dict[str, Any] = {
        "seasons_home": 3,
        "seasons_away": 3,
        "in_previous_season_home": True,
        "in_previous_season_away": True,
        "elo_map_matches": 1500,
        "minutes_to_kickoff": 24 * 60.0,
        "lineups_known": False,
    }
    base.update(kw)
    goal_model = base.pop("goal_model", "B")
    return DataQuality(goal_model, 30, 30, home, away, unknown, False, False, False, **base)


FAV = (0.62, 0.22, 0.16)  # écart 40 points : élevé avant plafond


def test_confidence_starts_from_the_probability_gap() -> None:
    assert assess_confidence(FAV, _quality(40, 40)) == "high"
    assert assess_confidence((0.45, 0.30, 0.25), _quality(40, 40)) == "medium"  # écart 15
    assert assess_confidence((0.38, 0.33, 0.29), _quality(40, 40)) == "low"  # écart 5
    assert assess_confidence(FAV, _quality(5, 40)) == "low"
    assert assess_confidence(FAV, _quality(40, 40, ("X",))) == "low"


@pytest.mark.parametrize(
    ("degraded", "cap"),
    [
        ({"goal_model": "A"}, "fallback_model_A"),
        ({"seasons_home": 1}, "short_history"),
        ({"seasons_away": 1}, "short_history"),
        ({"elo_map_matches": 499}, "elo_map_small"),
        ({"in_previous_season_home": False}, "not_in_previous_season"),
        ({"in_previous_season_away": False}, "not_in_previous_season"),
        ({"minutes_to_kickoff": 45.0, "lineups_known": False}, "lineups_unknown_near_kickoff"),
    ],
)
def test_each_data_quality_cap_prevents_high_confidence(degraded: dict[str, Any], cap: str) -> None:
    quality = _quality(40, 40, **degraded)
    assert confidence_caps(quality) == (cap,)
    assert assess_confidence(FAV, quality) == "medium"


def test_caps_do_not_apply_when_conditions_are_met() -> None:
    assert confidence_caps(_quality(40, 40)) == ()
    # compo connue près du match, ou loin du match sans compo : pas de plafond
    assert confidence_caps(_quality(40, 40, minutes_to_kickoff=30.0, lineups_known=True)) == ()
    assert confidence_caps(_quality(40, 40, minutes_to_kickoff=61.0, lineups_known=False)) == ()
    # coupe d'Europe : la saison précédente est sans objet
    assert confidence_caps(_quality(40, 40, in_previous_season_home=None)) == ()


def test_low_gap_stays_low_even_without_caps() -> None:
    assert assess_confidence((0.40, 0.35, 0.25), _quality(40, 40)) == "low"


def test_confidence_inputs_are_computed_from_history(synth: Synthetic) -> None:
    """Bout en bout : saisons, saison précédente et calage Elo calculés par le moteur."""
    history = synth.history(AS_OF)
    engine = Predictor(CONFIG).fit(history, AS_OF)
    previous = {
        t for m in history if m.season == "2023-24" for t in (m.home, m.away)
    }  # équipes de la saison précédente (le jeu synthétique a des promus)
    fixtures = synth.fixtures(AS_OF)
    fixture = next(f for f in fixtures if f.home in previous and f.away in previous)
    promoted = next(f for f in fixtures if f.home not in previous)
    q = engine.predict([fixture])[0].data_quality
    assert fixture.season == "2024-25" and fixture.domestic
    assert q.seasons_home >= 2 and q.seasons_away >= 2  # 2022-23, 2023-24 et la saison en cours
    assert q.in_previous_season_home is True and q.in_previous_season_away is True
    assert engine.predict([promoted])[0].data_quality.in_previous_season_home is False
    assert q.elo_map_matches > 300
    assert q.lineups_known is None and q.minutes_to_kickoff is not None
    assert q.minutes_to_kickoff > 0

    # équipe absente de la saison précédente : plafond, et sans objet pour une coupe d'Europe
    newcomer = replace(fixture, home=f"{fixture.competition}:Promue")
    q2 = engine.predict([newcomer])[0].data_quality
    assert q2.in_previous_season_home is False and q2.seasons_home == 0
    cup = replace(fixture, domestic=False)
    assert engine.predict([cup])[0].data_quality.in_previous_season_home is None

    # une seule saison d'historique : la confiance ne peut pas être « élevée »
    one_season = [m for m in synth.history(AS_OF) if m.season == "2024-25"]
    short = Predictor(replace(CONFIG, elo=replace(CONFIG.elo, map_min_matches=10**6)))
    preds = short.fit(one_season, AS_OF).predict(synth.fixtures(AS_OF))
    for pred in preds:
        assert pred.confidence != "high"
        assert pred.data_quality.seasons_home <= 1
        assert "short_history" in confidence_caps(pred.data_quality)
    # au moins un match dont la base était « élevée » : abaissé à « moyenne », plafond publié
    capped = [p for p in preds if p.data_quality.confidence_caps]
    assert capped
    for pred in capped:
        assert pred.confidence == "medium"
        assert "short_history" in pred.data_quality.confidence_caps


def test_applied_caps_only_when_they_lower_a_high_confidence() -> None:
    assert applied_caps(FAV, _quality(40, 40)) == ()  # élevée, aucun plafond
    assert applied_caps(FAV, _quality(40, 40, goal_model="A")) == ("fallback_model_A",)
    medium = (0.45, 0.30, 0.25)  # base moyenne : le plafond ne change rien, donc non publié
    assert applied_caps(medium, _quality(40, 40, goal_model="A")) == ()
    assert applied_caps(FAV, _quality(5, 40, goal_model="A")) == ()  # base faible
