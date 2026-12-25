"""Comportement du prédicteur : sorties cohérentes, repli, point-in-time, configuration."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from engine_support import Synthetic

from statpulse_engine import CONFIG_A, CONFIG_B, CONFIG_C, EngineError, Predictor
from statpulse_engine.confidence import assess_confidence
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


def _quality(home: int, away: int, unknown: tuple[str, ...] = ()) -> DataQuality:
    return DataQuality("B", 30, 30, home, away, unknown, False, False, False)


def test_confidence_rule() -> None:
    fav = (0.62, 0.22, 0.16)
    assert assess_confidence(fav, fav, fav, _quality(40, 40)) == "high"
    assert assess_confidence(fav, fav, fav, _quality(15, 40)) == "medium"
    assert assess_confidence(fav, fav, (0.2, 0.3, 0.5), _quality(40, 40)) == "medium"
    assert assess_confidence((0.5, 0.3, 0.2), fav, fav, _quality(40, 40)) == "medium"
    assert assess_confidence(fav, fav, fav, _quality(5, 40)) == "low"
    assert assess_confidence(fav, fav, fav, _quality(40, 40, ("X",))) == "low"
