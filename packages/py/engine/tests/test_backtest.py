"""Backtest d'acceptation : mesures, comparaison à la référence, walk-forward sur la base."""

from __future__ import annotations

import ast
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from engine_db_support import COMPETITION_API_IDS, load_fixtures, load_reference
from engine_support import Synthetic
from sqlalchemy import func, insert, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core.models import (
    Competition,
    FeatureSnapshot,
    Fixture,
    FixtureResult,
    LedgerEntry,
    ModelVersion,
    Prediction,
    Season,
)
from statpulse_engine import backtest, service
from statpulse_engine.backtest import Gap, Scored, Target
from statpulse_engine.codehash import model_files
from statpulse_engine.features import build_features as real_features

UTC_DAY = datetime(2024, 10, 7, tzinfo=UTC)  # un lundi


def _scored(probs: tuple[float, float, float], outcome: int, **kw: Any) -> Scored:
    target = Target(
        fixture_id=kw.get("fid", 1),
        kickoff=UTC_DAY + timedelta(days=2),
        competition=kw.get("competition", "Premier League"),
        season=kw.get("season", "2024-25"),
        outcome=outcome,
    )
    return Scored(target, probs, kw.get("model", "B"), UTC_DAY)


def test_measures_follow_the_reference_definitions() -> None:
    items = [
        _scored((0.7, 0.2, 0.1), 0),  # favori juste, confiance haute
        _scored((0.5, 0.3, 0.2), 2),  # favori faux
        _scored((0.2, 0.3, 0.5), 2, competition="Liga", model="A"),
        _scored((0.65, 0.25, 0.1), 1, season="2023-24"),  # confiance haute, favori faux
    ]
    summary = backtest.summarize(items, high_confidence=0.6, min_bin=1)
    expected = -(math.log(0.7) + math.log(0.2) + math.log(0.5) + math.log(0.25)) / 4
    assert summary["log_loss"] == pytest.approx(expected)
    assert summary["favourite_hit_rate"] == pytest.approx(0.5)
    assert summary["high_confidence"] == {"threshold": 0.6, "matches": 2, "hit_rate": 0.5}
    assert summary["goal_models"] == {"A": 1, "B": 3}
    assert [(r["name"], r["matches"]) for r in summary["by_competition"]] == [
        ("Liga", 1),
        ("Premier League", 3),
    ]
    assert [r["name"] for r in summary["by_season"]] == ["2023-24", "2024-25"]
    assert [
        (r["competition"], r["season"], r["matches"]) for r in summary["by_competition_season"]
    ] == [
        ("Liga", "2024-25", 1),
        ("Premier League", "2023-24", 1),
        ("Premier League", "2024-25", 2),
    ]
    pl_2425 = summary["by_competition_season"][2]
    assert pl_2425["log_loss"] == pytest.approx(-(math.log(0.7) + math.log(0.2)) / 2)
    assert pl_2425["favourite_hit_rate"] == pytest.approx(0.5)
    # calibration : les 12 probabilités par tranche de 10 points
    bins = {b["bin"]: b for b in summary["calibration_bins"]}
    # 0.2 (nul, non), 0.2 (extérieur, oui), 0.2 (domicile, non), 0.25 (nul, oui)
    assert bins["20-30 %"]["n"] == 4
    assert bins["20-30 %"]["observed"] == pytest.approx(0.5)
    assert bins["60-70 %"]["n"] == 1 and bins["60-70 %"]["observed"] == 0.0
    total = sum(b["n"] for b in bins.values())
    error = sum(b["n"] * abs(b["predicted"] - b["observed"]) for b in bins.values()) / total
    assert total == 12
    assert summary["calibration_mean_abs_error_points"] == pytest.approx(100 * error)


def test_small_calibration_bins_are_left_out() -> None:
    items = [_scored((0.95, 0.03, 0.02), 0)] + [_scored((0.4, 0.3, 0.3), 1)] * 40
    bins = {b["bin"] for b in backtest.summarize(items, high_confidence=0.6)["calibration_bins"]}
    assert "90-100 %" not in bins and "0-10 %" not in bins  # 1 et 2 probabilités : < 30
    assert bins == {"30-40 %", "40-50 %"}


def test_gaps_beyond_the_tolerance_are_flagged() -> None:
    reference = {
        "all_matches": {"matches": 100, "log_loss": 0.9772},
        "by_competition": [
            {"competition": "Liga", "matches": 50, "log_loss": 0.9693},
            {"competition": "Ligue 1", "matches": 50, "log_loss": 0.9977},
        ],
    }
    summary = {
        "matches": 90,
        "log_loss": 0.9822,  # +0.0050 : à la limite, non signalé
        "by_competition": [
            {"name": "Liga", "matches": 50, "log_loss": 0.9750},  # +0.0057
            {"name": "Coupe synthétique", "matches": 40, "log_loss": 0.99},
        ],
    }
    gaps = {g.scope: g for g in backtest.compare(summary, reference)}
    assert list(gaps) == ["Ensemble", "Liga", "Ligue 1", "Coupe synthétique"]
    assert gaps["Ensemble"].delta == pytest.approx(0.005) and not gaps["Ensemble"].flagged
    assert gaps["Liga"].flagged
    assert gaps["Ligue 1"] == Gap("Ligue 1", 0, 50, None, 0.9977) and gaps["Ligue 1"].flagged
    assert gaps["Coupe synthétique"].delta is None and not gaps["Coupe synthétique"].flagged


def test_qualifying_rounds_and_retrain_days() -> None:
    def at(day: str) -> datetime:
        return datetime.fromisoformat(day).replace(tzinfo=UTC)

    assert backtest.is_qualifying("cup", "2nd Qualifying Round", at("2024-07-24T18:00"), 2024)
    assert backtest.is_qualifying("cup", "Play-offs", at("2024-08-27T19:00"), 2024)
    assert not backtest.is_qualifying("cup", "League Stage - 1", at("2024-09-17T19:00"), 2024)
    assert not backtest.is_qualifying(
        "cup", "Knockout Round Play-offs", at("2025-02-11T20:00"), 2024
    )
    assert not backtest.is_qualifying("league", "Regular Season - 1", at("2024-08-16T19:00"), 2024)
    # entraînement : le lundi 00:00 UTC qui précède strictement le coup d'envoi
    assert backtest.retrain_monday(at("2024-10-13T21:00")) == at("2024-10-07T00:00")
    assert backtest.retrain_monday(at("2024-10-14T00:00")) == at("2024-10-07T00:00")
    assert backtest.retrain_monday(at("2024-10-14T00:01")) == at("2024-10-14T00:00")


def _imported(path: Path) -> set[str]:
    """Modules importés par un fichier, relatifs compris (`from . import x` donne `x`)."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            names |= {base} | {f"{base}.{a.name}".lstrip(".") for a in node.names}
    return names


def test_backtest_module_stays_out_of_the_engine_code_hash() -> None:
    files = model_files()
    assert "backtest.py" not in {p.name for p in files}
    # l'exclusion ne vaut que si aucun module de l'empreinte ne dépend du backtest
    for path in files:
        parts = {part for name in _imported(path) for part in name.split(".")}
        assert "backtest" not in parts, path.name


START = datetime(2024, 10, 1, tzinfo=UTC)
END = datetime(2024, 10, 29, tzinfo=UTC)


async def _load(session: AsyncSession, synth: Synthetic) -> dict[str, int]:
    """Jeu synthétique jusqu'à END, plus une coupe : un tour préliminaire et un match reporté."""
    ref = await load_reference(session, synth)
    await load_fixtures(session, synth, ref, before=END)
    cup = Competition(api_sports_id=9003, name="Coupe synthétique", kind="cup")
    session.add(cup)
    await session.flush()
    season = Season(competition_id=cup.id, year=2024)
    session.add(season)
    await session.flush()
    teams = sorted(ref.team_ids.items())
    extra: dict[str, int] = {}
    for label, kickoff, round_name, status in (
        ("qualifying", datetime(2024, 10, 2, 18, tzinfo=UTC), "3rd Qualifying Round", "FT"),
        ("postponed", datetime(2024, 10, 9, 18, tzinfo=UTC), "League Stage - 2", "PST"),
        ("cup", datetime(2024, 10, 16, 19, tzinfo=UTC), "League Stage - 3", "AET"),
    ):
        f = Fixture(
            api_sports_id=900000 + len(extra),
            competition_id=cup.id,
            season_id=season.id,
            kickoff_at=kickoff,
            status=status,
            round=round_name,
            home_team_id=teams[0][1],
            away_team_id=teams[-1][1],
        )
        session.add(f)
        await session.flush()
        extra[label] = f.id
        if status != "PST":
            # 1-1 à 90 minutes, 2-1 après prolongation : l'issue retenue est le nul
            session.add(FixtureResult(fixture_id=f.id, ft_home=1, ft_away=1, et_home=1, et_away=0))
    await session.flush()
    return extra


async def _rows(engine: AsyncEngine, model: Any) -> int:
    async with AsyncSession(engine) as s:
        return int(await s.scalar(select(func.count()).select_from(model)) or 0)


async def test_walk_forward_replays_the_production_engine_week_by_week(
    migrated: tuple[AsyncEngine, str], synth: Synthetic, monkeypatch: pytest.MonkeyPatch
) -> None:
    engine, _ = migrated
    async with AsyncSession(engine) as session, session.begin():
        extra = await _load(session, synth)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    # chaque lecture du backtest se fait dans une transaction en lecture seule
    read_only: list[str] = []
    real_targets = backtest.load_targets

    async def _check(session: AsyncSession, step: str) -> None:
        assert await session.scalar(text("SHOW transaction_read_only")) == "on", step
        read_only.append(step)

    async def load_targets(session: AsyncSession, *args: Any) -> Any:
        await _check(session, "targets")
        return await real_targets(session, *args)

    async def build_features(session: AsyncSession, *args: Any, **kwargs: Any) -> Any:
        await _check(session, "features")
        return await real_features(session, *args, **kwargs)

    monkeypatch.setattr(backtest, "load_targets", load_targets)
    monkeypatch.setattr(backtest, "build_features", build_features)
    seen: list[tuple[int, int]] = []
    run = await backtest.run_backtest(
        sessions, START, END, progress=lambda done, total, _, n: seen.append((done, n))
    )
    weeks = run.retrains + len(run.weeks_without_history)
    assert read_only == ["targets"] + ["features"] * weeks
    in_period = [
        r
        for r in synth.rows
        if START <= datetime.fromisoformat(r["kickoff"]).replace(tzinfo=UTC) < END
    ]
    ids = {s.target.fixture_id for s in run.scored}
    assert len(run.scored) == len(in_period) + 1  # + le match de coupe joué (prolongation)
    assert extra["cup"] in ids and extra["qualifying"] not in ids and extra["postponed"] not in ids
    assert run.qualifying_excluded == 1
    cup = next(s for s in run.scored if s.target.fixture_id == extra["cup"])
    assert cup.target.outcome == 1 and cup.target.competition == "Coupe synthétique"
    # un entraînement par lundi qui précède des matchs, jamais après le coup d'envoi
    mondays = {s.as_of for s in run.scored}
    assert run.retrains == len(mondays) == len(seen) and all(m.weekday() == 0 for m in mondays)
    assert all(s.as_of < s.target.kickoff <= s.as_of + timedelta(days=7) for s in run.scored)
    assert {s.target.competition for s in run.scored} >= {"SYN1", "SYN2"}

    # même calcul que la production : chaque semaine, deux matchs (et le match de coupe)
    # comparés au pronostic de service.compute calculé seul, au même lundi
    for as_of in sorted(mondays):
        week = [s for s in run.scored if s.as_of == as_of]
        for s in week[:2] + [s for s in week[2:] if s.target.fixture_id == extra["cup"]]:
            async with AsyncSession(engine) as session:
                alone = await service.compute(session, s.target.fixture_id, as_of, replay=True)
            p = alone.prediction
            assert s.probs == (p.p_home, p.p_draw, p.p_away), (as_of, s.target.fixture_id)
            assert s.goal_model == p.data_quality.goal_model

    # lecture seule : ni pronostic, ni journal, ni instantané, ni version de modèle
    for model in (Prediction, LedgerEntry, FeatureSnapshot, ModelVersion):
        assert await _rows(engine, model) == 0

    reference = {
        "generated_at": "2026-12-26",
        "all_matches": {
            "matches": 6089,
            "log_loss": 0.9772,
            "favourite_hit_rate": 0.531,
            "calibration_mean_abs_error_points": 0.5,
            "high_confidence": {"threshold": 0.6, "matches": 1689, "hit_rate": 0.6998},
        },
        "by_competition": [{"competition": "Liga", "matches": 1140, "log_loss": 0.9693}],
    }
    summary = backtest.summarize(run.scored, high_confidence=0.6)
    report = backtest.render(run, summary, reference)
    assert report.startswith("# Backtest d'acceptation du plan Pro (moteur de production)")
    for heading in (
        "## Ensemble",
        "## Par compétition\n",
        "## Par saison",
        "## Par compétition et saison",
        "## Calibration",
    ):
        assert heading in report
    cup_line = next(
        row for row in summary["by_competition_season"] if row["competition"] == "Coupe synthétique"
    )
    assert cup_line["season"] == "2024-25" and cup_line["matches"] == 1
    assert "| Coupe synthétique | 2024-25 | 1 |" in report
    assert "- Liga : absente de la base sur la période." in report
    data = backtest.as_json(run, summary, reference)
    assert data["period"] == {"from": "2024-10-01", "to": "2024-10-28"}
    assert data["summary"]["matches"] == len(run.scored)
    assert set(COMPETITION_API_IDS) <= {g["scope"] for g in data["gaps"]}


async def test_backtest_sessions_refuse_any_write(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    before = await _rows(engine, Competition)
    async with AsyncSession(engine) as session:
        await backtest.read_only_transaction(session)
        with pytest.raises(DBAPIError, match="read-only transaction"):
            await session.execute(
                insert(Competition).values(api_sports_id=9004, name="Écriture refusée", kind="cup")
            )
    assert await _rows(engine, Competition) == before


async def test_an_empty_period_is_an_error(migrated: tuple[AsyncEngine, str]) -> None:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    run = await backtest.run_backtest(sessions, START, END)
    assert run.scored == [] and run.retrains == 0
    with pytest.raises(backtest.BacktestError, match="aucun match"):
        backtest.summarize(run.scored, high_confidence=0.6)
    with pytest.raises(backtest.BacktestError, match="fin de période"):
        await backtest.run_backtest(sessions, END, START)
