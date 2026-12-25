"""Explications par contrefactuel : chaque contribution correspond à un terme réel du modèle."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

import numpy as np
import pytest
from engine_support import Synthetic

from statpulse_engine import CONFIG_C, HistoricalMatch, TeamAbsences, UpcomingFixture
from statpulse_engine.explain import LABELS, AbsentPlayer, Explainer, Explanation

AS_OF = datetime(2024, 11, 4)
HEAVY = TeamAbsences(
    missing=7, questionable=3, weighted_gk=1.0, weighted_def=2.0,
    weighted_mid=2.0, weighted_att=2.0, weighted_ga=1.5,
)  # fmt: skip


@pytest.fixture(scope="module")
def setup(synth: Synthetic) -> tuple[Explainer, list[UpcomingFixture]]:
    fixtures = synth.fixtures(AS_OF)
    syn1 = [f for f in fixtures if f.competition == "SYN1"]
    assert syn1 and all(f.home_absences for f in syn1)
    return Explainer.fit(synth.history(AS_OF), AS_OF, fixtures, CONFIG_C), fixtures


def _by_factor(e: Explanation) -> dict[str, float]:
    return {f.factor: f.points for f in e.factors}


def test_score_matches_predict(setup: tuple[Explainer, list[UpcomingFixture]]) -> None:
    explainer, fixtures = setup
    eng = explainer.engine
    preds = eng.predict(fixtures)
    probs, _, _ = eng.score(eng.fixture_frame(fixtures))
    got = np.array([[p.p_home, p.p_draw, p.p_away] for p in preds])
    assert np.abs(probs - got).max() < 1e-12


def test_structure_labels_and_order(setup: tuple[Explainer, list[UpcomingFixture]]) -> None:
    explainer, fixtures = setup
    for fixture in fixtures:
        e = explainer.explain(fixture)
        pts = [abs(f.points) for f in e.factors]
        assert pts == sorted(pts, reverse=True)
        assert e.factors and all(f.factor.split("_")[0] in {k.split("_")[0] for k in LABELS}
                                 for f in e.factors)  # fmt: skip
        for f in e.factors:
            assert f.label_fr and f.label_en and "{" not in f.label_fr + f.label_en
            assert np.isfinite(f.points)
    assert explainer.explain(fixtures[0]) == explainer.explain(fixtures[0])


def test_home_advantage_equals_neutral_venue_prediction(
    setup: tuple[Explainer, list[UpcomingFixture]],
) -> None:
    """Chemin indépendant : le même match joué sur terrain neutre, via `predict`."""
    explainer, fixtures = setup
    eng = explainer.engine
    for fixture in fixtures[:6]:
        pts = _by_factor(explainer.explain(fixture))["home_advantage"]
        base = eng.predict([fixture])[0].p_home
        neutral = eng.predict([replace(fixture, neutral=True)])[0].p_home
        assert pts == pytest.approx(100 * (base - neutral), abs=1e-9)
        assert pts > 0  # l'avantage du terrain favorise le domicile


def test_neutral_venue_has_no_home_advantage_factor(
    setup: tuple[Explainer, list[UpcomingFixture]],
) -> None:
    explainer, fixtures = setup
    e = explainer.explain(replace(fixtures[0], neutral=True))
    assert "home_advantage" not in _by_factor(e)


def test_signs_follow_the_model_terms(setup: tuple[Explainer, list[UpcomingFixture]]) -> None:
    """Meilleure attaque / moins bonne défense du domicile => favorise le domicile, etc."""
    explainer, fixtures = setup
    eng = explainer.engine
    for fixture in fixtures:
        fallback = eng.needs_fallback(fixture.home, fixture.away)
        model = eng.goal_model("A" if fallback else "B")
        avg_att, avg_def = model.league_average()
        coef = model.coefficients()
        pts = _by_factor(explainer.explain(fixture))
        t = len(model.teams)
        i_h, i_a = model.attack_index(fixture.home), model.attack_index(fixture.away)
        assert i_h is not None and i_a is not None
        assert np.sign(pts["attack_home"]) == np.sign(coef[i_h] - avg_att)
        assert np.sign(pts["defense_home"]) == -np.sign(coef[t + i_h] - avg_def)
        assert np.sign(pts["attack_away"]) == -np.sign(coef[i_a] - avg_att)
        assert np.sign(pts["defense_away"]) == np.sign(coef[t + i_a] - avg_def)
        diff = eng.elo.diff_for(eng.fixture_frame([fixture]))[0]
        assert np.sign(pts["elo"]) == np.sign(diff - (0 if fixture.neutral else eng.elo.home))


def test_unknown_team_has_no_attack_or_defense_factor(
    setup: tuple[Explainer, list[UpcomingFixture]],
) -> None:
    explainer, fixtures = setup
    e = explainer.explain(replace(fixtures[0], home="SYN1:Inconnue", home_absences=None))
    factors = _by_factor(e)
    assert "attack_home" not in factors and "defense_home" not in factors
    assert "attack_away" in factors


def _with(fixture: UpcomingFixture, side: str, absences: TeamAbsences) -> UpcomingFixture:
    if side == "home":
        return replace(fixture, home_absences=absences)
    return replace(fixture, away_absences=absences)


def _normal(history: list[HistoricalMatch], team: str, fixture: UpcomingFixture) -> TeamAbsences:
    """Niveau habituel d'absents d'une équipe : moyenne de ses 10 derniers matchs renseignés."""
    rows = [
        (m.kickoff, m.home_absences if m.home == team else m.away_absences)
        for m in history
        if team in (m.home, m.away) and (m.home_absences if m.home == team else m.away_absences)
    ]
    last = [a for _, a in sorted(rows, key=lambda r: r[0])[-10:] if a is not None]
    means = {
        f: float(np.mean([getattr(a, f) for a in last])) for f in TeamAbsences.__dataclass_fields__
    }
    return TeamAbsences(**means)


def test_team_absence_factor_is_the_effect_of_returning_to_the_normal_level(
    setup: tuple[Explainer, list[UpcomingFixture]], synth: Synthetic
) -> None:
    """Chemin indépendant : même match, absences remplacées par le niveau habituel de l'équipe
    (écart nul), via `predict`."""
    explainer, fixtures = setup
    eng = explainer.engine
    history = synth.history(AS_OF)
    for fixture in [f for f in fixtures if f.competition == "SYN1"][:4]:
        for side in ("home", "away"):
            heavy = _with(fixture, side, HEAVY)
            points = _by_factor(explainer.explain(heavy))[f"absences_{side}"]
            team = getattr(fixture, side)
            normal = _with(fixture, side, _normal(history, team, fixture))
            expected = 100 * (eng.predict([heavy])[0].p_home - eng.predict([normal])[0].p_home)
            assert points == pytest.approx(expected, abs=1e-7)
            assert abs(points) > 0  # le niveau d'absences inhabituel déplace bien la probabilité
    e = explainer.explain(heavy)
    assert e.absences_in_model and e.model_version.endswith("+abs")


def test_player_level_contributions(
    setup: tuple[Explainer, list[UpcomingFixture]],
) -> None:
    """Contribution d'un joueur = même match sans ce joueur parmi les absents (via `predict`)."""
    explainer, fixtures = setup
    eng = explainer.engine
    fixture = replace(
        next(f for f in fixtures if f.competition == "SYN1"),
        home_absences=HEAVY,
        away_absences=HEAVY,
    )
    striker = AbsentPlayer(10, "Missing Fixture", "att", 0.9, 0.5, "A. Buteur")
    keeper = AbsentPlayer(11, "Questionable", "gk", 0.95, 0.0, "G. Gardien")
    e = explainer.explain(fixture, absent_players={"home": [keeper, striker], "away": [striker]})
    home = next(f for f in e.factors if f.factor == "absences_home")
    players = {p["player_id"]: p for p in home.detail["players"]}

    without_striker = replace(
        HEAVY,
        missing=HEAVY.missing - 1,
        weighted_att=HEAVY.weighted_att - 0.9,
        weighted_ga=HEAVY.weighted_ga - 0.5,
    )
    without_keeper = replace(
        HEAVY, questionable=HEAVY.questionable - 1, weighted_gk=HEAVY.weighted_gk - 0.5 * 0.95
    )
    base = eng.predict([fixture])[0].p_home
    for pid, absences in ((10, without_striker), (11, without_keeper)):
        alt = replace(fixture, home_absences=absences)
        expected = 100 * (base - eng.predict([alt])[0].p_home)
        assert players[pid]["points"] == pytest.approx(expected, abs=1e-7)
    assert "A. Buteur" in players[10]["label_fr"] and "attaquant" in players[10]["label_fr"]
    assert players[10]["label_en"] == "A. Buteur absent (forward)"
    assert players[11]["label_fr"] == "G. Gardien incertain (gardien)"
    magnitudes = [abs(p["points"]) for p in home.detail["players"]]
    assert magnitudes == sorted(magnitudes, reverse=True)


def test_no_absence_factor_without_absence_data(synth: Synthetic) -> None:
    fixtures = [f for f in synth.fixtures(AS_OF) if f.competition == "SYN2"]
    explainer = Explainer.fit(synth.history(AS_OF), AS_OF, fixtures, CONFIG_C)
    assert not explainer.engine.use_absences
    e = explainer.explain(fixtures[0])
    assert not any(f.factor.startswith("absences") for f in e.factors)
    assert not e.model_version.endswith("+abs") and not e.absences_in_model


def test_promoted_team_factor(setup: tuple[Explainer, list[UpcomingFixture]]) -> None:
    explainer, fixtures = setup
    eng = explainer.engine
    frame = eng.fixture_frame(fixtures)
    flagged = [f for f, (_, r) in zip(fixtures, frame.iterrows(), strict=True) if r.home_promoted]
    others = [f for f, (_, r) in zip(fixtures, frame.iterrows(), strict=True)
              if not r.home_promoted]  # fmt: skip
    assert flagged, "le jeu synthétique contient des promus"
    assert "promoted_home" in _by_factor(explainer.explain(flagged[0]))
    assert "promoted_home" not in _by_factor(explainer.explain(others[0]))


def test_unknown_absence_type_is_ignored(setup: tuple[Explainer, list[UpcomingFixture]]) -> None:
    explainer, fixtures = setup
    fixture = replace(next(f for f in fixtures if f.competition == "SYN1"), home_absences=HEAVY)
    suspended = AbsentPlayer(1, "Suspended", "att", 0.5, 0.2, "X")
    odd_role = AbsentPlayer(2, "Missing Fixture", "coach", 0.5, 0.2, "Y")
    e = explainer.explain(fixture, absent_players={"home": [suspended, odd_role]})
    home = next(f for f in e.factors if f.factor == "absences_home")
    assert [p["player_id"] for p in home.detail["players"]] == [2]
    assert "(" not in home.detail["players"][0]["label_fr"]  # rôle inconnu : pas de rôle affiché


def test_fallback_model_is_explained_and_nothing_is_mutated(synth: Synthetic) -> None:
    """Avant 5 matchs avec tirs cadrés, SYN2 passe par le modèle A ; SYN1 reste sur B."""
    as_of = datetime(2024, 8, 26)
    fixtures = synth.fixtures(as_of)
    explainer = Explainer.fit(synth.history(as_of), as_of, fixtures, CONFIG_C)
    eng = explainer.engine
    syn2 = next(f for f in fixtures if f.competition == "SYN2")
    syn1 = next(f for f in fixtures if f.competition == "SYN1")
    assert eng.needs_fallback(syn2.home, syn2.away) and not eng.needs_fallback(syn1.home, syn1.away)

    coef_before = eng.goal_model("A").coefficients()
    frame_before = eng.frame.copy()
    e = explainer.explain(syn2)
    assert e.p_home_explained == pytest.approx(eng.predict([syn2])[0].p_home, abs=1e-12)
    assert {"attack_home", "defense_away", "elo"} <= {f.factor for f in e.factors}
    assert (eng.goal_model("A").coefficients() == coef_before).all()
    assert eng.frame.equals(frame_before)

    mixed = eng.fixture_frame([syn1, syn2])
    with pytest.raises(ValueError, match="même modèle"):
        eng.score(mixed, coef=coef_before)
    with pytest.raises(ValueError, match="elo_diff"):
        eng.score(mixed, elo_diff=[0.0])
