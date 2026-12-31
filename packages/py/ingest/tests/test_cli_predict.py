"""Commandes `statpulse predict` et `statpulse ledger` : options, affichage et codes de sortie.

Le calcul lui-même est testé dans packages/py/engine/tests ; ici `_run` est remplacé pour ne
vérifier que la ligne de commande.
"""

import json
from collections.abc import Callable
from typing import Any

import pytest
from typer.testing import CliRunner

from statpulse_engine import ledger, service
from statpulse_engine.features import FeatureError
from statpulse_ingest import cli

OUTPUT: dict[str, Any] = {
    "fixture": {
        "id": 7,
        "kickoff": "2025-01-12T15:00:00+00:00",
        "home": {"key": "ENG:Arsenal", "name": "Arsenal"},
        "away": {"key": "ENG:Chelsea", "name": "Chelsea"},
    },
    "as_of": "2025-01-12T00:00:00+00:00",
    "model_version": "C-1",
    "prediction": {
        "p_home": 0.5, "p_draw": 0.26, "p_away": 0.24, "p_home_or_draw": 0.76,
        "p_draw_or_away": 0.5, "p_home_or_away": 0.74, "p_over_25": 0.55, "p_under_25": 0.45,
        "p_btts": 0.52, "most_likely_score": [1, 1], "most_likely_score_p": 0.12,
        "expected_goals_home": 1.6, "expected_goals_away": 1.2, "confidence": "medium",
        "data_quality": {
            "goal_model": "A", "sot_matches_home": 0, "sot_matches_away": 2,
            "history_matches_home": 60, "history_matches_away": 58,
            "absences_known_home": False, "absences_known_away": True,
            "notes": ["sot_missing_fallback_to_A"],
        },
    },
    "explanation": {
        "absences_in_model": True,
        "factors": [
            {"factor": "home_advantage", "label_fr": "Avantage du terrain", "points": 4.2,
             "detail": {}},
            {"factor": "absences_away", "label_fr": "Absences de Chelsea", "points": 1.1,
             "detail": {"players": [{"label_fr": "Absence de X (attaquant)", "points": 0.8}]}},
        ],
    },
}  # fmt: skip
runner = CliRunner()


def fake_run(value: Any) -> Callable[[Any], Any]:
    def run(job: Any, *args: Any, **kwargs: Any) -> Any:
        return value

    return run


def test_predict_prints_french_summary(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_run", fake_run((OUTPUT, None)))
    result = runner.invoke(cli.app, ["predict", "--fixture", "7", "--as-of", "2025-01-12"])
    assert result.exit_code == 0, result.output
    for expected in ("Arsenal - Chelsea", "50,0 %", "1-1 (12,0 %)", "Confiance : moyenne",
                     "+4,2  Avantage du terrain", "tirs cadrés insuffisants"):  # fmt: skip
        assert expected in result.output
    assert "Publié" not in result.output


def test_predict_json_and_publish_message(monkeypatch: pytest.MonkeyPatch) -> None:
    published = service.Published(1, 3, "h", "C-1", already_published=False)
    monkeypatch.setattr(cli, "_run", fake_run((OUTPUT, published)))
    result = runner.invoke(cli.app, ["predict", "--fixture", "7", "--publish", "--json"])
    assert result.exit_code == 0
    assert json.loads(result.output.split("\n\nPublié")[0])["fixture"]["id"] == 7
    assert "Publié : ligne 3 du journal." in result.output


@pytest.mark.parametrize(
    "args",
    [
        ["--status", "definitif"],
        ["--supersede", "1", "--publish"],  # motif manquant
        ["--supersede", "1", "--reason", "x"],  # --publish manquant
    ],
)
def test_predict_rejects_invalid_options(monkeypatch: pytest.MonkeyPatch, args: list[str]) -> None:
    monkeypatch.setattr(cli, "_run", fake_run((OUTPUT, None)))
    result = runner.invoke(cli.app, ["predict", "--fixture", "7", *args])
    assert result.exit_code == 2


def test_predict_reports_errors_without_traceback(monkeypatch: pytest.MonkeyPatch) -> None:
    def failing(job: Any) -> Any:
        raise FeatureError("match(s) déjà commencé(s)")

    monkeypatch.setattr(cli, "_run", failing)
    result = runner.invoke(cli.app, ["predict", "--fixture", "7"])
    assert result.exit_code == 1 and "Pronostic impossible" in result.output


def test_ledger_verify_ok_and_break(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_run", fake_run(ledger.VerifyReport(True, 12, sealed_days_checked=3)))
    ok = runner.invoke(cli.app, ["ledger", "verify"])
    assert ok.exit_code == 0
    assert "Journal production intact : 12 ligne(s), 3 jour(s) scellé(s)." in ok.output
    assert "Journal démo intact" in ok.output  # les deux chaînes par défaut

    broken = ledger.VerifyReport(False, 4, 5, "ligne altérée")
    monkeypatch.setattr(cli, "_run", fake_run(broken))
    bad = runner.invoke(cli.app, ["ledger", "verify", "--chain", "demo"])
    assert bad.exit_code == 1 and "RUPTURE à la ligne 5 : ligne altérée" in bad.output
    assert runner.invoke(cli.app, ["ledger", "verify", "--chain", "x"]).exit_code == 2


def test_ledger_cancel_requires_a_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_run", fake_run(9))
    assert runner.invoke(cli.app, ["ledger", "cancel", "--seq", "3"]).exit_code == 2
    done = runner.invoke(cli.app, ["ledger", "cancel", "--seq", "3", "--reason", "match reporté"])
    assert done.exit_code == 0 and "Ligne 3 annulée par la ligne 9." in done.output


def test_demo_start_date_and_full_backfill_plan() -> None:
    from datetime import UTC, datetime

    from statpulse_ingest.cli import _parse_demo_start
    from statpulse_ingest.sync import full_backfill_plan

    assert _parse_demo_start("2025-01-15") == datetime(2025, 1, 15, 8, tzinfo=UTC)
    assert _parse_demo_start("2025-01-15T12:30:00Z") == datetime(2025, 1, 15, 12, 30, tzinfo=UTC)
    plan = full_backfill_plan()
    assert len(plan) == 21 and plan[0] == (39, 2024) and plan[-1][1] == 2022
    assert [s for _, s in plan[:7]] == [2024] * 7  # la saison la plus récente d'abord


def test_backfill_requires_a_plan() -> None:
    result = runner.invoke(cli.app, ["ingest", "backfill"])
    assert result.exit_code == 2 and "--all" in result.output


def test_demo_chain_is_refused_in_production(monkeypatch: pytest.MonkeyPatch) -> None:
    """STATPULSE_MODE=production : aucune commande ne touche la chaîne démo (docs/adr/0015)."""
    from statpulse_core.settings import Settings

    production = Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url="postgresql+asyncpg://u:p@127.0.0.1:1/x",
        statpulse_mode="production",  # type: ignore[arg-type]
    )
    monkeypatch.setattr(cli, "get_settings", lambda: production)
    for args in (["demo", "status"], ["demo", "start", "--date", "2025-01-15"]):
        result = runner.invoke(cli.app, args)
        assert result.exit_code == 2, result.output
        assert "Mode démo désactivé sur ce serveur" in result.output
    # `ledger verify` sans option : seulement la chaîne de production
    modes: list[str] = []

    def record(job: Any, mode: str | None = None, **_: Any) -> Any:
        modes.append(str(mode))
        return ledger.VerifyReport(ok=True, checked=3, sealed_days_checked=1)

    monkeypatch.setattr(cli, "_run", record)
    result = runner.invoke(cli.app, ["ledger", "verify"])
    assert result.exit_code == 0 and modes == ["normal"], result.output
    assert "Journal production intact" in result.output


def test_server_commands_and_no_publication_in_demo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Serveur de démonstration (docs/adr/0020) : `server claim` ne marque la base que pour le
    rôle de la pile, `server status` signale ce qui reste de la démo, et aucun hash n'est
    publié vers le dépôt public."""
    from statpulse_core import server_role
    from statpulse_core.settings import Settings
    from statpulse_ingest import ledger_publication

    demo = Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url="postgresql+asyncpg://u:p@127.0.0.1:1/x",
        statpulse_mode="demo",
        statpulse_server=True,
        ledger_publish_repo="owner/ledger-hashes",
        ledger_publish_token="jeton-de-test",  # type: ignore[arg-type]
    )
    monkeypatch.setattr(cli, "get_settings", lambda: demo)
    result = runner.invoke(cli.app, ["server", "claim", "--role", "production"])
    assert result.exit_code == 2 and "pile de démonstration" in result.output
    assert runner.invoke(cli.app, ["server", "claim", "--role", "x"]).exit_code == 2
    monkeypatch.setattr(cli, "_run", fake_run(True))
    result = runner.invoke(cli.app, ["server", "claim", "--role", "demo"])
    assert result.exit_code == 0 and "marquée pour la démonstration" in result.output

    def refused(job: Any, *args: Any, **kwargs: Any) -> Any:
        raise server_role.RoleError("cette base est celle de la production")

    monkeypatch.setattr(cli, "_run", refused)
    result = runner.invoke(cli.app, ["server", "claim", "--role", "demo"])
    assert result.exit_code == 1 and "Refusé" in result.output

    left = server_role.Contents("production", {"demo.prediction_ledger": 4}, 0, 2)
    monkeypatch.setattr(cli, "_run", fake_run(left))
    result = runner.invoke(cli.app, ["server", "status", "--expect", "production"])
    assert result.exit_code == 0 and "demo.prediction_ledger : 4" in result.output
    result = runner.invoke(cli.app, ["server", "status", "--no-demo-data"])
    assert result.exit_code == 1 and "il reste des données de démonstration" in result.output
    result = runner.invoke(cli.app, ["server", "status", "--expect", "demo"])
    assert result.exit_code == 1 and "rôle attendu : demo" in result.output

    with pytest.raises(ledger_publication.PublicationDisabled, match="démonstration"):
        ledger_publication.build_publisher(demo)
    import asyncio

    monkeypatch.setattr(cli, "_run", lambda job, *a, **k: asyncio.run(job(None)))
    result = runner.invoke(cli.app, ["ledger", "publish"])
    assert result.exit_code == 2 and "démonstration" in result.output


def test_cli_checks_the_role_of_the_base_on_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    """Sur le serveur, une commande qui écrit refuse une base de l'autre rôle (ADR 0020), comme
    l'API et le worker ; `server status` et `ledger verify` ne font que lire."""
    from statpulse_core import server_role
    from statpulse_core.settings import Settings

    demo = Settings(  # type: ignore[call-arg]
        _env_file=None,
        database_url="postgresql+asyncpg://u:p@127.0.0.1:1/x",
        statpulse_mode="demo",
        statpulse_server=True,
    )
    from statpulse_core import db

    monkeypatch.setattr(cli, "get_settings", lambda: demo)
    monkeypatch.setattr(db, "get_settings", lambda: demo)  # moteur créé, jamais connecté
    checked: list[str | None] = []

    async def wrong_base(engine: object, role: str | None) -> None:
        checked.append(role)
        raise server_role.RoleError("cette base est celle de la production")

    monkeypatch.setattr(server_role, "ensure", wrong_base)
    result = runner.invoke(cli.app, ["ledger", "seal"])
    assert result.exit_code == 2 and "celle de la production" in result.output
    assert checked == ["demo"]
