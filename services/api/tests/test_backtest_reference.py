"""Le backtest servi par l'API est le fichier de référence, sans perte ni ajout (sans base)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from statpulse_api import schemas
from statpulse_core import reference

REFERENCE_FILE = Path(__file__).parents[3] / "data" / "reference" / "backtest_reference.json"


def _served() -> dict[str, Any]:
    checked = schemas.Backtest.model_validate(reference.backtest_reference())
    return checked.model_dump(mode="json", by_alias=True, exclude_unset=True)


def test_served_payload_is_the_file() -> None:
    assert _served() == json.loads(REFERENCE_FILE.read_text(encoding="utf-8"))


def test_scopes_are_kept_apart() -> None:
    data = _served()
    league = data["league_matches_with_odds"]
    everything = data["all_matches"]
    # comparaison au marché : championnats avec cotes seulement ; coupes comprises : sans marché
    assert league["matches"] < everything["matches"]
    assert not any("Marché" in key for key in everything)
    cups = [c for c in data["by_competition"] if "market_close_log_loss" not in c]
    assert {c["competition"] for c in cups} == {"Ligue des champions", "Ligue Europa"}


def test_unknown_field_is_rejected() -> None:
    altered = {**reference.backtest_reference(), "roi_promis": 0.2}
    with pytest.raises(ValueError):
        schemas.Backtest.model_validate(altered)


def test_model_metrics_come_from_the_file() -> None:
    ref = json.loads(REFERENCE_FILE.read_text(encoding="utf-8"))
    metrics = reference.model_metrics()
    assert (
        metrics["league_matches_with_odds"]["log_loss"]
        == ref["league_matches_with_odds"]["log_loss"]
    )
    assert metrics["all_matches"]["log_loss"] == ref["all_matches"]["log_loss"]


def test_compared_log_loss_keys_are_required() -> None:
    ref = reference.backtest_reference()
    league = dict(ref["league_matches_with_odds"])
    league["log_loss"] = {
        k: v for k, v in league["log_loss"].items() if k != schemas.MARKET_LOSS_KEY
    }
    with pytest.raises(ValueError):
        schemas.Backtest.model_validate({**ref, "league_matches_with_odds": league})


def test_cache_version_follows_the_file_content() -> None:
    import hashlib

    digest = hashlib.sha256(REFERENCE_FILE.read_bytes()).hexdigest()[:16]
    assert reference.reference_version() == digest


def test_engine_publishes_without_the_file(monkeypatch: pytest.MonkeyPatch) -> None:
    from statpulse_engine import service

    def missing() -> dict[str, Any]:
        raise reference.ReferenceMissing("absent")

    monkeypatch.setattr(reference, "model_metrics", missing)
    assert service._reference_metrics() is None
