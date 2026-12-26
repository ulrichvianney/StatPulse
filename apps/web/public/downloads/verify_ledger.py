#!/usr/bin/env python3
"""Vérifie le journal public de StatPulse, sans rien installer (Python 3.8+, bibliothèque standard).

Chaque analyse publiée est une ligne d'un journal en ajout seul. Chaque ligne contient le hash
de la précédente :

    hash = sha256(JSON canonique {seq, entry_type, prediction_id, references_seq, reason,
                                  payload, created_at} + prev_hash)

JSON canonique : clés triées, aucun espace, caractères non ASCII écrits tels quels, UTF-8.
Chaque jour UTC est scellé par le hash de sa dernière ligne ; pour la chaîne de production, ce
hash est aussi publié dans un dépôt public, hors de notre base.

Ce script télécharge les lignes des jours scellés, recalcule chaque hash, contrôle le chaînage
(y compris d'un jour à l'autre et depuis le genesis) et compare le dernier hash du jour au hash
scellé, et si vous le fournissez, au fichier publié.

Exemples :
    python verify_ledger.py --api https://api.example.org/v1               # 7 derniers jours
    python verify_ledger.py --api https://api.example.org/v1 --days 30
    python verify_ledger.py --api https://api.example.org/v1 --day 2025-01-14 \\
        --published https://raw.githubusercontent.com/<compte>/<depot>/main/days/2025/2025-01-14.json
    python verify_ledger.py --file 2025-01-14.json      # réponse de l'API enregistrée

Code de sortie : 0 si tout est vérifié, 1 sinon.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.parse
import urllib.request
from collections.abc import Iterable
from typing import Any

HASHED_FIELDS = (
    "seq",
    "entry_type",
    "prediction_id",
    "references_seq",
    "reason",
    "payload",
    "created_at",
)
USER_AGENT = "statpulse-verify-ledger/1"


class Failure(Exception):
    """La chaîne ne se vérifie pas."""


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def entry_hash(entry: dict[str, Any]) -> str:
    content = canonical_json({name: entry[name] for name in HASHED_FIELDS})
    return hashlib.sha256((content + entry["prev_hash"]).encode("utf-8")).hexdigest()


def verify_day(
    day: dict[str, Any],
    previous_hash: str | None = None,
    published: dict[str, Any] | None = None,
) -> str:
    """Vérifie un jour (`data` de /ledger/days/{jour}/entries, toutes pages réunies).

    `previous_hash` : hash scellé du jour précédent, s'il a été vérifié juste avant.
    Renvoie le hash scellé du jour, pour enchaîner avec le jour suivant."""
    label = day["day"]
    entries = day["entries"]
    expected_seq = day["first_seq"]
    last = previous_hash
    for entry in entries:
        seq = entry["seq"]
        if seq != expected_seq:
            raise Failure(
                f"{label} : ligne {expected_seq} attendue, ligne {seq} reçue (trou ou ordre)"
            )
        if seq == 1 and entry["prev_hash"] != day["genesis_hash"]:
            raise Failure(f"{label} : la ligne 1 ne part pas du genesis de la chaîne")
        if last is not None and entry["prev_hash"] != last:
            raise Failure(
                f"{label} : la ligne {seq} ne référence pas le hash de la ligne précédente"
            )
        computed = entry_hash(entry)
        if computed != entry["hash"]:
            raise Failure(f"{label} : la ligne {seq} a été modifiée (hash recalculé différent)")
        last = computed
        expected_seq += 1
    if entries and entries[-1]["seq"] != day["last_seq"]:
        raise Failure(f"{label} : lignes manquantes après la ligne {entries[-1]['seq']}")
    if last is not None and last != day["last_hash"]:
        raise Failure(f"{label} : le dernier hash ne correspond pas au hash scellé du jour")
    if published is not None:
        if published.get("day") != label:
            raise Failure(f"{label} : le fichier publié concerne le jour {published.get('day')}")
        if (
            published.get("last_seq") != day["last_seq"]
            or published.get("last_hash") != day["last_hash"]
        ):
            raise Failure(f"{label} : le hash publié dans le dépôt public diffère du journal")
    return day["last_hash"]


def summary(day: dict[str, Any]) -> str:
    return f"{day['day']} : {len(day['entries'])} ligne(s), hash {day['last_hash'][:16]}… vérifié"


def verify_days(days: Iterable[dict[str, Any]]) -> list[str]:
    """Vérifie plusieurs jours, du plus ancien au plus récent, chaînage entre jours compris."""
    report = []
    previous: dict[str, Any] | None = None
    for day in sorted(days, key=lambda d: d["day"]):
        # le chaînage entre jours n'est contrôlable que si le jour précédent est le scellé précédent
        linked = previous is not None and previous["last_seq"] + 1 == day["first_seq"]
        verify_day(day, previous["last_hash"] if linked else None)
        report.append(summary(day))
        previous = day
    return report


def _get(url: str) -> Any:
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 (URL fournie par l'utilisateur)
        return json.loads(response.read().decode("utf-8"))


def _load(source: str) -> Any:
    if source.startswith(("http://", "https://")):
        return _get(source)
    with open(source, encoding="utf-8") as handle:
        return json.load(handle)


def fetch_day(api: str, day: str) -> dict[str, Any]:
    """Toutes les pages d'un jour scellé."""
    base = f"{api.rstrip('/')}/ledger/days/{urllib.parse.quote(day)}/entries"
    data = _get(f"{base}?limit=1000")["data"]
    entries = list(data["entries"])
    while data.get("next_after_seq") is not None:
        data = _get(f"{base}?limit=1000&after_seq={data['next_after_seq']}")["data"]
        entries.extend(data["entries"])
    data["entries"] = entries
    return data


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Vérifie le journal public de StatPulse.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--api", help="adresse de l'API publique, ex. https://api.example.org/v1")
    source.add_argument("--file", help="réponse enregistrée de /ledger/days/{jour}/entries")
    parser.add_argument("--day", help="un jour précis (AAAA-MM-JJ), avec --api")
    parser.add_argument(
        "--days", type=int, default=7, help="nombre de derniers jours scellés (défaut 7)"
    )
    parser.add_argument("--published", help="fichier du dépôt public pour ce jour (chemin ou URL)")
    args = parser.parse_args(argv)

    try:
        if args.file:
            raw = _load(args.file)
            day = raw.get("data", raw)
            published = _load(args.published) if args.published else None
            verify_day(day, published=published)
            print(summary(day))
        elif args.day:
            day = fetch_day(args.api, args.day)
            published = _load(args.published) if args.published else None
            verify_day(day, published=published)
            print(summary(day))
        else:
            listing = _get(f"{args.api.rstrip('/')}/ledger/days?limit={max(1, min(args.days, 60))}")
            sealed = [d["day"] for d in listing["data"]["days"] if d["sealed"]]
            if not sealed:
                print("Aucun jour scellé pour l'instant.")
                return 0
            for line in verify_days(fetch_day(args.api, d) for d in sealed):
                print(line)
            chain = (
                "démo (jamais publiée)" if listing["meta"].get("mode") != "normal" else "production"
            )
            print(f"Chaîne {chain} : {len(sealed)} jour(s) vérifié(s).")
    except Failure as error:
        print(f"ÉCHEC : {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError) as error:
        print(f"Impossible de vérifier : {error}", file=sys.stderr)
        return 1
    print("OK : la chaîne est intacte.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
