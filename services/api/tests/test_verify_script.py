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

from statpulse_core.clock import Mode
from statpulse_engine import ledger

SCRIPT = Path(__file__).parents[3] / "apps" / "web" / "public" / "downloads" / "verify_ledger.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("verify_ledger", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def synthetic_days(mode: Mode = "demo") -> list[dict[str, Any]]:
    """Deux jours scellés d'une chaîne fictive, hashés par le code du moteur."""
    start = datetime(2025, 1, 13, 18, 0, 0, 123456, tzinfo=UTC)
    prev = ledger.genesis_hash(mode)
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
            "chain": "production" if mode == "normal" else "demo",
            "genesis_hash": ledger.genesis_hash(mode),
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
        lambda d: d[1].__setitem__("entries", []),  # jour scellé sans lignes
        lambda d: d[1]["entries"].pop(),  # dernière ligne du jour manquante
        lambda d: d[1]["entries"].pop(0),  # première ligne du jour manquante
        lambda d: d[0].__setitem__("chain", "production"),  # démo présentée comme production
        lambda d: d[0].__setitem__("chain", "autre"),
    ],
)
def test_script_rejects_an_altered_chain(alter: Any) -> None:
    script = load_script()
    days = synthetic_days()
    alter(days)
    with pytest.raises(script.Failure):
        script.verify_days(days)


def published_doc(day: dict[str, Any]) -> dict[str, Any]:
    """Fichier du dépôt public, au format de ledger_publication.day_document."""
    return {
        "schema": 1,
        "chain": "production",
        "day": day["day"],
        "last_seq": day["last_seq"],
        "last_hash": day["last_hash"],
        "entries_that_day": len(day["entries"]),
        "genesis_hash": ledger.genesis_hash("normal"),
        "verify": "…",
    }


def test_script_compares_each_published_day() -> None:
    script = load_script()
    days = synthetic_days("normal")
    docs = {d["day"]: published_doc(d) for d in days}
    report = script.verify_days(days, docs)
    assert all("dépôt public" in line for line in report)
    for key, value in [
        ("last_hash", "e" * 64),
        ("entries_that_day", 9),
        ("genesis_hash", "1" * 64),
    ]:
        bad = copy.deepcopy(docs)
        bad["2025-01-15"][key] = value
        with pytest.raises(script.Failure, match="dépôt public"):
            script.verify_days(days, bad)
    with pytest.raises(script.Failure, match="production"):  # la démo n'est jamais publiée
        script.verify_day(synthetic_days()[0], published=docs["2025-01-14"])


def test_script_rejects_a_rewritten_day_even_with_consistent_hashes() -> None:
    """Ligne modifiée PUIS toute la suite rehachée : le chaînage tient, mais pas le fichier
    publié ni le chaînage avec le jour suivant."""
    script = load_script()
    days = synthetic_days("normal")
    published = published_doc(days[0])
    forged = copy.deepcopy(days)
    entry = forged[0]["entries"][1]
    entry["payload"]["probabilities"]["home"] = 0.9
    entry["hash"] = script.entry_hash(entry)
    forged[0]["last_hash"] = entry["hash"]
    with pytest.raises(script.Failure, match="dépôt public"):
        script.verify_day(forged[0], published=published)
    with pytest.raises(script.Failure):  # le jour suivant ne référence plus ce hash
        script.verify_days(forged)


def test_script_rejects_a_fresh_chain_with_its_own_genesis() -> None:
    """Une chaîne recommencée sur un autre genesis, cohérente avec elle-même, est refusée : le
    genesis attendu est écrit dans le script, pas lu dans la réponse."""
    script = load_script()
    day = synthetic_days()[0]
    fake = "2" * 64
    day["genesis_hash"] = fake
    prev = fake
    for entry in day["entries"]:
        entry["prev_hash"] = prev
        entry["hash"] = prev = script.entry_hash(entry)
    day["last_hash"] = prev
    with pytest.raises(script.Failure, match="genesis"):
        script.verify_day(day)


def test_script_rejects_missing_lines_between_days() -> None:
    script = load_script()
    days = synthetic_days()
    days[1]["first_seq"] = 4
    days[1]["entries"] = days[1]["entries"][1:]  # ligne 3 retirée avec son jour recadré
    with pytest.raises(script.Failure, match="manquantes"):
        script.verify_days(days)


def test_script_reads_github_links_as_raw_files() -> None:
    script = load_script()
    assert (
        script.raw_url("https://github.com/o/statpulse-ledger/blob/main/days/2025/2025-01-14.json")
        == "https://raw.githubusercontent.com/o/statpulse-ledger/main/days/2025/2025-01-14.json"
    )
    assert script.raw_url("https://example.org/f.json") == "https://example.org/f.json"


@pytest.mark.parametrize(
    "argv",
    [
        ["--api", "http://x/v1", "--published", "f.json"],
        ["--file", "f.json", "--day", "2025-01-14"],
        ["--api", "http://x/v1", "--days", "61"],
    ],
)
def test_script_refuses_ambiguous_options(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        load_script().main(argv)
    assert stop.value.code == 2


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
    saved.write_text("[1, 2]", encoding="utf-8")  # forme inattendue : erreur propre
    assert script.main(["--file", str(saved)]) == 1
    assert "Impossible de vérifier" in capsys.readouterr().err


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
