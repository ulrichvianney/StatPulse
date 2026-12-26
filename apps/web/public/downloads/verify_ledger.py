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
(dans un jour et d'un jour à l'autre, et depuis le genesis quand la ligne 1 est incluse) et
compare le dernier hash de chaque jour au hash scellé, puis au fichier du dépôt public quand le
jour est publié (lu automatiquement en mode --api, ou fourni avec --published).

Ce que cela prouve : sans le dépôt public, que le journal servi est cohérent ; avec lui, que les
jours publiés n'ont pas été modifiés depuis leur publication (le lendemain vers 00:20 UTC).
L'heure d'une ligne est son `created_at` : comparez-la au coup d'envoi du match si besoin.

Exemples :
    python verify_ledger.py --api https://api.example.org/v1               # 7 derniers jours
    python verify_ledger.py --api https://api.example.org/v1 --days 30
    python verify_ledger.py --api https://api.example.org/v1 --day 2025-01-14 \\
        --published https://github.com/<compte>/<depot>/blob/main/days/2025/2025-01-14.json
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
# Débuts de chaîne connus, écrits ici et non lus dans la réponse : une chaîne recommencée
# ailleurs, ou la chaîne de démo présentée comme la production, est refusée.
GENESIS = {
    "production": "0" * 64,
    "demo": hashlib.sha256(b"statpulse:demo:genesis").hexdigest(),
}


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

    `previous_hash` : hash scellé du jour scellé précédent, s'il a été vérifié juste avant.
    `published` : fichier du dépôt public pour ce jour (chaîne de production seulement).
    Renvoie le hash scellé du jour, pour enchaîner avec le jour suivant."""
    label = day["day"]
    chain = day["chain"]
    if chain not in GENESIS or day["genesis_hash"] != GENESIS[chain]:
        raise Failure(f"{label} : chaîne inconnue ou genesis inattendu")
    entries = day["entries"]
    if not entries:  # un jour n'est scellé que s'il a au moins une ligne
        raise Failure(f"{label} : aucune ligne reçue pour un jour scellé")
    if entries[0]["seq"] != day["first_seq"] or entries[-1]["seq"] != day["last_seq"]:
        raise Failure(f"{label} : les lignes reçues ne couvrent pas tout le jour")
    expected_seq = day["first_seq"]
    last = previous_hash
    for entry in entries:
        seq = entry["seq"]
        if seq != expected_seq:
            raise Failure(f"{label} : ligne {expected_seq} attendue, ligne {seq} reçue")
        if seq == 1 and entry["prev_hash"] != GENESIS[chain]:
            raise Failure(f"{label} : la ligne 1 ne part pas du genesis de la chaîne")
        if last is not None and entry["prev_hash"] != last:
            raise Failure(f"{label} : la ligne {seq} ne référence pas la ligne précédente")
        computed = entry_hash(entry)
        if computed != entry["hash"]:
            raise Failure(f"{label} : la ligne {seq} a été modifiée (hash recalculé différent)")
        last = computed
        expected_seq += 1
    if last != day["last_hash"]:
        raise Failure(f"{label} : le dernier hash ne correspond pas au hash scellé du jour")
    if published is not None:
        if chain != "production":
            raise Failure(f"{label} : seule la chaîne de production est publiée")
        expected = {
            "chain": "production",
            "day": label,
            "last_seq": day["last_seq"],
            "last_hash": day["last_hash"],
            "entries_that_day": len(entries),
            "genesis_hash": GENESIS["production"],
        }
        for key, value in expected.items():
            if published.get(key) != value:
                raise Failure(f"{label} : le fichier du dépôt public diffère ({key})")
    return last


def summary(day: dict[str, Any], published: bool = False) -> str:
    anchor = ", identique au dépôt public" if published else ""
    return (
        f"{day['day']} : {len(day['entries'])} ligne(s), hash {day['last_hash'][:16]}… "
        f"vérifié{anchor}"
    )


def verify_days(
    days: Iterable[dict[str, Any]], published: dict[str, dict[str, Any]] | None = None
) -> list[str]:
    """Vérifie des jours scellés consécutifs, du plus ancien au plus récent : chaque jour doit
    commencer juste après le précédent et référencer son dernier hash."""
    report = []
    previous: dict[str, Any] | None = None
    for day in sorted(days, key=lambda d: d["day"]):
        if previous is not None and previous["last_seq"] + 1 != day["first_seq"]:
            raise Failure(
                f"{day['day']} : lignes manquantes entre la ligne {previous['last_seq']} "
                f"et la ligne {day['first_seq']}"
            )
        doc = (published or {}).get(day["day"])
        verify_day(day, previous["last_hash"] if previous else None, doc)
        report.append(summary(day, doc is not None))
        previous = day
    return report


def _get(url: str) -> Any:
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 (URL fournie par l'utilisateur)
        return json.loads(response.read().decode("utf-8"))


def raw_url(url: str) -> str:
    """Lien GitHub d'un fichier (page HTML « blob ») -> contenu brut du fichier."""
    parts = urllib.parse.urlsplit(url)
    segments = parts.path.strip("/").split("/")
    if parts.netloc == "github.com" and len(segments) > 4 and segments[2] == "blob":
        owner, repo, _, branch, *path = segments
        return f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{'/'.join(path)}"
    return url


def _load(source: str) -> Any:
    if source.startswith(("http://", "https://")):
        return _get(raw_url(source))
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


def conclusion(days: list[dict[str, Any]], anchored: int) -> str:
    """Ce qui a été prouvé, ni plus ni moins."""
    chain = days[0]["chain"]
    lines = [f"OK : {len(days)} jour(s) scellé(s) cohérent(s), chaîne {chain}."]
    if days[0]["first_seq"] == 1:
        lines.append("La vérification part du début de la chaîne (ligne 1).")
    else:
        lines.append(
            f"La vérification commence à la ligne {days[0]['first_seq']} : augmentez --days "
            "pour remonter plus loin."
        )
    if chain == "demo":
        lines.append("Chaîne de démonstration : elle n'est jamais publiée dans le dépôt public.")
    elif anchored < len(days):
        lines.append(
            f"{len(days) - anchored} jour(s) pas encore publié(s) dans le dépôt public : "
            "pour eux, seule la cohérence du journal est vérifiée."
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Vérifie le journal public de StatPulse.")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--api", help="adresse de l'API publique, ex. https://api.example.org/v1")
    source.add_argument("--file", help="réponse enregistrée de /ledger/days/{jour}/entries")
    parser.add_argument("--day", help="un jour précis (AAAA-MM-JJ), avec --api")
    parser.add_argument(
        "--days", type=int, default=7, help="derniers jours scellés, de 1 à 60 (défaut 7)"
    )
    parser.add_argument(
        "--published",
        help="fichier du dépôt public pour ce jour (chemin ou URL), avec --day/--file",
    )
    args = parser.parse_args(argv)
    if args.day and not args.api:
        parser.error("--day s'utilise avec --api")
    if args.published and not (args.day or args.file):
        parser.error("--published s'utilise avec --day ou --file (sinon il est lu automatiquement)")
    if not 1 <= args.days <= 60:
        parser.error("--days doit être compris entre 1 et 60")

    try:
        if args.file or args.day:
            if args.file:
                raw = _load(args.file)
                day = raw.get("data", raw)  # liste ou autre forme : erreur propre plus bas
            else:
                day = fetch_day(args.api, args.day)
            published = _load(args.published) if args.published else None
            verify_day(day, published=published)
            print(summary(day, published is not None))
            print(conclusion([day], int(published is not None)))
            return 0
        listing = _get(f"{args.api.rstrip('/')}/ledger/days?limit={args.days}")["data"]
        sealed = [d for d in listing["days"] if d["sealed"]]
        if not sealed:
            print("Aucun jour scellé pour l'instant.")
            return 0
        days = [fetch_day(args.api, d["day"]) for d in sealed]
        # copie publique de chaque jour déjà publié, lue hors de StatPulse
        published = {d["day"]: _load(d["published"]["url"]) for d in sealed if d.get("published")}
        for line in verify_days(days, published):
            print(line)
        print(conclusion(sorted(days, key=lambda d: d["day"]), len(published)))
        return 0
    except Failure as error:
        print(f"ÉCHEC : {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        print(f"Impossible de vérifier : {error!r}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
