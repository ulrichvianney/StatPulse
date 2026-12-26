"""Script public `verify_ledger.py` (téléchargeable sur le site) : il refait seul le calcul du
moteur et refuse toute chaîne altérée. Chaîne synthétique, sans base."""

from __future__ import annotations

import copy
import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from statpulse_engine import ledger

SCRIPT = Path(__file__).parents[3] / "apps" / "web" / "public" / "downloads" / "verify_ledger.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("verify_ledger", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def synthetic_days() -> list[dict[str, Any]]:
    """Deux jours scellés d'une chaîne démo fictive, hashés par le code du moteur."""
    start = datetime(2025, 1, 13, 18, 0, 0, 123456, tzinfo=UTC)
    prev = ledger.genesis_hash("demo")
    rows: list[dict[str, Any]] = []
    for seq in range(1, 6):
        created = start + timedelta(hours=8 * seq)
        cancel = seq == 4
        row: dict[str, Any] = {
            "seq": seq,
            "entry_type": "cancel" if cancel else "publish",
            "prediction_id": None if cancel else 100 + seq,
            "references_seq": 2 if cancel else None,
            "reason": "Match reporté (fictif) — été" if cancel else None,
            "payload": {}
            if cancel
            else {
                "fixture_id": seq,
                "probabilities": {"home": 0.1 * seq, "draw": 1 / 3, "away": 1e-7},
            },
            "created_at": ledger.format_ts(created),
            "prev_hash": prev,
        }
        row["hash"] = ledger.entry_hash(
            seq=seq,
            entry_type=row["entry_type"],
            prediction_id=row["prediction_id"],
            references_seq=row["references_seq"],
            reason=row["reason"],
            payload=row["payload"],
            created_at=created,
            prev_hash=prev,
        )
        prev = row["hash"]
        rows.append(row)

    def day(label: str, part: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "day": label,
            "chain": "demo",
            "genesis_hash": ledger.genesis_hash("demo"),
            "first_seq": part[0]["seq"],
            "last_seq": part[-1]["seq"],
            "last_hash": part[-1]["hash"],
            "entries": part,
            "next_after_seq": None,
        }

    # transport JSON : le script reçoit ce que l'API envoie
    days: list[dict[str, Any]] = json.loads(
        json.dumps([day("2025-01-14", rows[:2]), day("2025-01-15", rows[2:])])
    )
    return days


def test_script_validates_an_intact_chain() -> None:
    script = load_script()
    report = script.verify_days(synthetic_days())
    assert len(report) == 2 and all("vérifié" in line for line in report)


@pytest.mark.parametrize(
    "alter",
    [
        lambda d: d[1]["entries"][0]["payload"]["probabilities"].__setitem__("home", 0.31),
        lambda d: d[1]["entries"][1].__setitem__("reason", "autre motif"),
        lambda d: d[1]["entries"][0].__setitem__("created_at", "2025-01-15T02:00:00.123457Z"),
        lambda d: d[1]["entries"].pop(1),  # ligne supprimée
        lambda d: d[1]["entries"].reverse(),  # ordre changé
        lambda d: d[1].__setitem__("last_hash", "f" * 64),  # sceau réécrit
        lambda d: d[0]["entries"][0].__setitem__("prev_hash", "1" * 64),  # genesis remplacé
    ],
)
def test_script_rejects_an_altered_chain(alter: Any) -> None:
    script = load_script()
    days = synthetic_days()
    alter(days)
    with pytest.raises(script.Failure):
        script.verify_days(days)


def test_script_rejects_a_rewritten_day_even_with_consistent_hashes() -> None:
    """Ligne modifiée PUIS toute la suite rehachée : le chaînage tient, mais pas le sceau du
    jour précédent ni le fichier publié."""
    script = load_script()
    days = synthetic_days()
    forged = copy.deepcopy(days)
    entry = forged[0]["entries"][1]
    entry["payload"]["probabilities"]["home"] = 0.9
    entry["hash"] = script.entry_hash(entry)
    forged[0]["last_hash"] = entry["hash"]
    published = {"day": "2025-01-14", "last_seq": 2, "last_hash": days[0]["last_hash"]}
    with pytest.raises(script.Failure, match="publié"):
        script.verify_day(forged[0], published=published)
    with pytest.raises(script.Failure):  # le jour suivant ne référence plus ce hash
        script.verify_days(forged)


def test_script_command_line_on_a_saved_day(tmp_path: Path, capsys: Any) -> None:
    script = load_script()
    days = synthetic_days()
    saved = tmp_path / "day.json"
    saved.write_text(json.dumps({"meta": {"mode": "demo"}, "data": days[0]}), encoding="utf-8")
    assert script.main(["--file", str(saved)]) == 0
    assert "OK" in capsys.readouterr().out
    days[0]["entries"][0]["payload"]["fixture_id"] = 99
    saved.write_text(json.dumps({"data": days[0]}), encoding="utf-8")
    assert script.main(["--file", str(saved)]) == 1
    assert "ÉCHEC" in capsys.readouterr().err


def test_script_has_no_repository_dependency() -> None:
    """Bibliothèque standard uniquement : le script doit tourner chez n'importe qui."""
    source = SCRIPT.read_text(encoding="utf-8")
    imports = {
        line.split()[1].split(".")[0]
        for line in source.splitlines()
        if line.startswith(("import ", "from "))
    }
    assert imports <= {
        "__future__",
        "argparse",
        "collections",
        "hashlib",
        "json",
        "sys",
        "urllib",
        "typing",
    }
