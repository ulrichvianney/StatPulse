"""Lecture des réponses API-Sports déjà téléchargées (plan gratuit), hors du dépôt.

Une source est un dossier (fichiers `.json`, cherchés dans les sous-dossiers : `api_cache`,
export de `raw_payloads`) ou une archive `.zip` de ces fichiers. Chaque fichier est le corps
d'une réponse : sa nature vient de `get` et `parameters` (repli : le nom du fichier). Une
réponse en erreur (`errors` non vide, ex. « Free plans do not have access to the Ids
parameter ») est ignorée : jamais rejouée comme une donnée.

Rien de ce qui est lu ici n'est écrit dans le dépôt (règle 11).
"""

from __future__ import annotations

import json
import logging
import zipfile
from collections import Counter
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger("mock_api_sports.source")

Item = dict[str, Any]


def has_errors(body: object) -> bool:
    if not isinstance(body, dict):
        return True
    errors = body.get("errors")
    return bool(errors) and errors not in ([], {})


def _int(value: object) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _kind(body: dict[str, Any], name: str) -> str:
    """`fixtures`, `injuries`, `players`, `teams`, `leagues`… (le `get` de la réponse)."""
    get = body.get("get")
    if isinstance(get, str) and get:
        return get.strip("/").split("?")[0]
    return name.split("__")[0].replace("_", "/")


@dataclass
class Source:
    """Ce qui a été lu, indexé par identifiant fournisseur (doublons fusionnés)."""

    fixtures: dict[int, Item] = field(default_factory=dict)
    injuries: dict[tuple[int, int], dict[tuple[int, int], Item]] = field(default_factory=dict)
    teams: dict[tuple[int, int], dict[int, Item]] = field(default_factory=dict)
    players: dict[tuple[int, int], dict[int, Item]] = field(default_factory=dict)
    leagues: dict[int, Item] = field(default_factory=dict)
    counts: Counter[str] = field(default_factory=Counter)

    def add(self, body: object, name: str = "") -> None:
        self.counts["documents"] += 1
        if has_errors(body):
            self.counts["skipped_errors"] += 1
            return
        assert isinstance(body, dict)
        response = body.get("response")
        raw_params = body.get("parameters")
        params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
        kind = _kind(body, name)
        if not isinstance(response, list):
            self.counts["skipped_other"] += 1
            return
        items = [i for i in response if isinstance(i, dict)]
        if kind == "fixtures":
            for item in items:
                self._fixture(item)
        elif kind == "injuries":
            for item in items:
                self._injury(item)
        elif kind == "teams":
            league, season = _int(params.get("league")), _int(params.get("season"))
            if league is None or season is None:
                self.counts["skipped_other"] += 1
                return
            bucket = self.teams.setdefault((league, season), {})
            for item in items:
                team_id = _int((item.get("team") or {}).get("id"))
                if team_id is not None:
                    bucket[team_id] = item
        elif kind == "players":
            for item in items:
                self._player(item)
        elif kind == "leagues":
            for item in items:
                league_id = _int((item.get("league") or {}).get("id"))
                if league_id is not None:
                    self.leagues[league_id] = item
        else:
            self.counts["skipped_other"] += 1
            return
        self.counts[f"documents_{kind}"] += 1

    def _fixture(self, item: Item) -> None:
        fixture_id = _int((item.get("fixture") or {}).get("id"))
        league = item.get("league") or {}
        if (
            fixture_id is None
            or _int(league.get("id")) is None
            or _int(league.get("season")) is None
        ):
            self.counts["skipped_items"] += 1
            return
        known = self.fixtures.get(fixture_id)
        # la réponse la plus complète l'emporte (détail du plan Pro s'il en existe un)
        if known is None or len(json.dumps(item)) >= len(json.dumps(known)):
            self.fixtures[fixture_id] = item

    def _injury(self, item: Item) -> None:
        league = item.get("league") or {}
        league_id, season = _int(league.get("id")), _int(league.get("season"))
        fixture_id = _int((item.get("fixture") or {}).get("id"))
        player_id = _int((item.get("player") or {}).get("id"))
        if league_id is None or season is None or fixture_id is None or player_id is None:
            self.counts["skipped_items"] += 1
            return
        self.injuries.setdefault((league_id, season), {})[(fixture_id, player_id)] = item

    def _player(self, item: Item) -> None:
        player_id = _int((item.get("player") or {}).get("id"))
        if player_id is None:
            self.counts["skipped_items"] += 1
            return
        for stat in item.get("statistics") or []:
            team = _int(((stat or {}).get("team") or {}).get("id"))
            season = _int(((stat or {}).get("league") or {}).get("season"))
            if team is not None and season is not None:
                self.players.setdefault((team, season), {})[player_id] = item

    def summary(self) -> dict[str, Any]:
        """Volumes lus, sans aucune valeur (sûr à afficher et à documenter)."""
        by_season: Counter[str] = Counter()
        for item in self.fixtures.values():
            league = item["league"]
            by_season[f"{league['id']}/{league['season']}"] += 1
        return {
            **{k: v for k, v in sorted(self.counts.items())},
            "fixtures": len(self.fixtures),
            "fixtures_by_competition_season": dict(sorted(by_season.items())),
            "injuries": sum(len(v) for v in self.injuries.values()),
            "teams": sum(len(v) for v in self.teams.values()),
            "player_seasons": sum(len(v) for v in self.players.values()),
            "leagues": len(self.leagues),
        }


def _documents(path: Path) -> Iterator[tuple[str, object]]:
    if path.is_dir():
        for file in sorted(path.rglob("*.json")):
            try:
                yield file.stem, json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                log.warning("source : %s illisible (%s)", file.name, type(exc).__name__)
    elif path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            for info in sorted(archive.infolist(), key=lambda i: i.filename):
                if info.is_dir() or not info.filename.lower().endswith(".json"):
                    continue
                try:
                    yield Path(info.filename).stem, json.loads(archive.read(info))
                except ValueError as exc:
                    log.warning("source : %s illisible (%s)", info.filename, type(exc).__name__)
    elif path.suffix.lower() == ".json":
        yield path.stem, json.loads(path.read_text(encoding="utf-8"))
    else:
        raise ValueError(f"source non lue (dossier, .zip ou .json attendu) : {path}")


def load(paths: Sequence[Path]) -> Source:
    source = Source()
    for path in paths:
        if not path.exists():
            raise FileNotFoundError(f"source introuvable : {path}")
        for name, body in _documents(path):
            source.add(body, name)
    return source
