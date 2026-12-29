"""Ligne de commande : source par défaut, export hors du dépôt, résumé sans valeurs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from mock_api_sports import __main__ as cli
from mock_api_sports.sample import write_source


def test_default_source_is_the_synthetic_test_fixtures() -> None:
    [path] = cli.source_paths("")
    assert path.name == "fixtures" and (path / "fixtures_39_2024.json").is_file()


def test_sources_are_split_on_semicolons(tmp_path: Path) -> None:
    value = f"{tmp_path / 'a'} ; {tmp_path / 'b.zip'}"
    assert cli.source_paths(value) == [tmp_path / "a", tmp_path / "b.zip"]


def test_export_refuses_a_folder_inside_the_repository() -> None:
    assert cli.REPO is not None
    with pytest.raises(SystemExit, match="hors du dépôt"):
        cli.export_db("postgresql://jamais-appele/x", cli.REPO / "tools" / "export")


def test_summary_shows_volumes_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("MOCK_API_SPORTS_SOURCE", str(write_source(tmp_path / "src")))
    monkeypatch.setenv("MOCK_API_SPORTS_SHIFT_YEARS", "auto")
    assert cli.main(["summary"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["source"]["fixtures"] == 12 and out["source"]["skipped_errors"] == 1
    assert "Alpha" not in json.dumps(out)  # aucun nom, aucune valeur
