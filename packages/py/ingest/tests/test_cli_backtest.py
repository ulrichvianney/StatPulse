"""Commande `statpulse backtest` : période, sorties et erreurs.

Le calcul lui-même est testé dans packages/py/engine/tests/test_backtest.py ; ici le
walk-forward est remplacé pour ne vérifier que la ligne de commande.
"""

import asyncio
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from typer.testing import CliRunner

from statpulse_core import reference
from statpulse_engine import backtest
from statpulse_engine.backtest import BacktestError, BacktestRun, Scored, Target
from statpulse_ingest import cli

REFERENCE: dict[str, Any] = {
    "generated_at": "2026-12-26",
    "period": {"from": "2023-07-01", "to": "2026-06-30"},
    "all_matches": {
        "matches": 2,
        "log_loss": 0.9772,
        "favourite_hit_rate": 0.531,
        "calibration_mean_abs_error_points": 0.5,
        "high_confidence": {"threshold": 0.6, "matches": 1, "hit_rate": 0.7},
    },
    "by_competition": [{"competition": "Liga", "matches": 2, "log_loss": 0.9693}],
}
runner = CliRunner()


def _fake(monkeypatch: pytest.MonkeyPatch, seen: dict[str, Any]) -> None:
    async def run_backtest(_: Any, start: datetime, end: datetime, *, progress: Any) -> Any:
        seen.update(start=start, end=end)
        target = Target(7, start + timedelta(days=3), "Liga", "2024-25", 0)
        progress(1, 1, start, 1)
        return BacktestRun(start, end, [Scored(target, (0.6, 0.25, 0.15), "B", start)], 1)

    # la commande appelle ces fonctions par leur module : on les remplace là
    monkeypatch.setattr(reference, "backtest_reference", lambda: REFERENCE)
    monkeypatch.setattr(backtest, "run_backtest", run_backtest)
    monkeypatch.setattr(cli, "_run", lambda job, *_, **__: asyncio.run(job(None)))


def test_backtest_replays_the_reference_period_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    _fake(monkeypatch, seen)
    result = runner.invoke(cli.app, ["backtest"])
    assert result.exit_code == 0, result.output
    assert seen == {
        "start": datetime(2023, 7, 1, tzinfo=UTC),
        "end": datetime(2026, 7, 1, tzinfo=UTC),  # dernier jour de la référence inclus
    }
    assert result.stdout.startswith("# Backtest d'acceptation du plan Pro")
    assert "| Liga | 1 | 2 |" in result.stdout
    assert "entraînement du 2023-07-01 : 1 match(s) (1/1)" in result.stderr  # avancement à part
    assert "Terminé en" in result.stderr


def test_backtest_json_on_a_chosen_period(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    _fake(monkeypatch, seen)
    args = ["backtest", "--from", "2024-08-01", "--to", "2024-08-31", "--json"]
    result = runner.invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    assert seen["end"] - seen["start"] == timedelta(days=31)
    data = json.loads(result.stdout)
    assert data["period"] == {"from": "2024-08-01", "to": "2024-08-31"}
    assert data["summary"]["matches"] == 1
    assert [g["scope"] for g in data["gaps"]] == ["Ensemble", "Liga"]


def test_backtest_rejects_bad_dates_and_reports_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    _fake(monkeypatch, seen)
    bad = runner.invoke(cli.app, ["backtest", "--from", "01/07/2023"])
    assert bad.exit_code == 2 and "Date invalide" in bad.output
    reversed_period = runner.invoke(
        cli.app, ["backtest", "--from", "2024-09-01", "--to", "2024-08-01"]
    )
    assert reversed_period.exit_code == 2 and "Période invalide" in reversed_period.output
    assert seen == {}  # aucun backtest lancé

    def failing(*_: Any, **__: Any) -> Any:
        raise BacktestError("aucun match pronostiqué sur la période")

    monkeypatch.setattr(cli, "_run", failing)
    empty = runner.invoke(cli.app, ["backtest"])
    assert empty.exit_code == 1 and "Backtest impossible : aucun match" in empty.output
    assert "Traceback" not in empty.output
