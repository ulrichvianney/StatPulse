"""`python -m mock_api_sports [serve|summary|export-db]`.

Configuration (variables d'environnement, toutes facultatives) :

- `MOCK_API_SPORTS_SOURCE` : dossiers, archives `.zip` ou fichiers `.json` séparés par `;`
  (hors du dépôt). Vide : les fixtures synthétiques des tests d'ingestion.
- `MOCK_API_SPORTS_SHIFT_YEARS` : décalage des saisons (`auto` : la dernière saison de la source
  devient la saison en cours ; défaut 0).
- `MOCK_API_SPORTS_NOW`, `MOCK_API_SPORTS_SPEED` : horloge simulée (départ ISO et vitesse ; par
  défaut l'heure réelle).
- `MOCK_API_SPORTS_PLAN` (`Pro`), `MOCK_API_SPORTS_DAILY_LIMIT` (7500),
  `MOCK_API_SPORTS_PER_MINUTE` (300 ; 0 = sans limite).
- `MOCK_API_SPORTS_LINEUP_LEAD_MINUTES` (60), `MOCK_API_SPORTS_INJURY_LEAD_DAYS` (3).
- `MOCK_API_SPORTS_HOST` (`0.0.0.0`), `MOCK_API_SPORTS_PORT` (8080).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from mock_api_sports.server import SimClock, Simulator, State, serve
from mock_api_sports.source import Source, load
from mock_api_sports.world import World

log = logging.getLogger("mock_api_sports")

HERE = Path(__file__).resolve().parent
# Racine du dépôt (tools/mock-api-sports/mock_api_sports) ; None dans l'image Docker.
REPO = (
    HERE.parents[2]
    if len(HERE.parents) > 2 and (HERE.parents[2] / "pyproject.toml").is_file()
    else None
)
# Repli sans source : les fixtures synthétiques des tests (copiées dans l'image Docker).
DEFAULT_SOURCES = tuple(
    p
    for p in (
        REPO / "packages" / "py" / "ingest" / "tests" / "fixtures" if REPO else None,
        HERE / "fixtures",
    )
    if p is not None
)


def source_paths(value: str | None) -> list[Path]:
    paths = [Path(p.strip()) for p in re.split(r"[;\n]", value or "") if p.strip()]
    if paths:
        return paths
    for candidate in DEFAULT_SOURCES:
        if candidate.is_dir():
            return [candidate]
    raise FileNotFoundError("aucune source : définir MOCK_API_SPORTS_SOURCE")


def _env(name: str, default: str) -> str:
    return os.environ.get(name, "").strip() or default


def build(env: dict[str, str] | None = None) -> Simulator:
    if env is not None:
        os.environ.update(env)
    source = load(source_paths(os.environ.get("MOCK_API_SPORTS_SOURCE")))
    start = os.environ.get("MOCK_API_SPORTS_NOW", "").strip()
    clock = SimClock(
        datetime.fromisoformat(start) if start else None,
        float(_env("MOCK_API_SPORTS_SPEED", "1")),
    )
    shift = _env("MOCK_API_SPORTS_SHIFT_YEARS", "0")
    world = World(
        source,
        shift_years=shift if shift == "auto" else int(shift),
        now=clock.now,
        lineup_lead=timedelta(minutes=float(_env("MOCK_API_SPORTS_LINEUP_LEAD_MINUTES", "60"))),
        injury_lead=timedelta(days=float(_env("MOCK_API_SPORTS_INJURY_LEAD_DAYS", "3"))),
    )
    state = State(
        plan=_env("MOCK_API_SPORTS_PLAN", "Pro"),
        limit=int(_env("MOCK_API_SPORTS_DAILY_LIMIT", "7500")),
        per_minute=int(_env("MOCK_API_SPORTS_PER_MINUTE", "300")),
    )
    return Simulator(world, state, clock)


def summary(source: Source, world: World) -> dict[str, Any]:
    """Volumes de la source et du monde simulé : aucune valeur (sûr à documenter)."""
    seasons: dict[str, int] = {}
    for (league, season), ids in sorted(world.by_comp_season.items()):
        seasons[f"{league}/{season}"] = len(ids)
    return {
        "source": source.summary(),
        "shift_years": world.shift_years,
        "simulated_fixtures_by_competition_season": seasons,
    }


async def _raw_payloads(url: str) -> list[tuple[int, str, object]]:
    import asyncpg  # type: ignore[import-not-found,import-untyped,unused-ignore]

    conn = await asyncpg.connect(url.replace("postgresql+asyncpg://", "postgresql://"))
    try:
        rows = await conn.fetch(
            "select id, endpoint, body from raw_payloads"
            " where provider = 'api_sports' and status = 200 order by id"
        )
    finally:
        await conn.close()
    return [(int(r["id"]), str(r["endpoint"]), r["body"]) for r in rows]


def export_db(url: str, out: Path) -> int:
    """Écrit les réponses API-Sports de `raw_payloads` (base de développement) en fichiers JSON,
    lisibles comme source. Seulement hors du dépôt (règle 11)."""
    repo = REPO
    target = out.resolve()
    if repo is not None and (target == repo or repo in target.parents):
        raise SystemExit("export-db : le dossier de sortie doit être hors du dépôt (règle 11)")
    rows = asyncio.run(_raw_payloads(url))
    target.mkdir(parents=True, exist_ok=True)
    for row_id, endpoint, body in rows:
        name = re.sub(r"[^a-z0-9]+", "_", endpoint.lower()).strip("_") or "x"
        data = json.loads(body) if isinstance(body, str) else body
        (target / f"{name}__{row_id}.json").write_text(json.dumps(data), encoding="utf-8")
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(prog="mock_api_sports")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="lance le simulateur (défaut)")
    sub.add_parser("summary", help="volumes lus, sans aucune valeur")
    export = sub.add_parser("export-db", help="raw_payloads -> fichiers JSON hors du dépôt")
    export.add_argument("--out", required=True, type=Path)
    export.add_argument(
        "--url-env",
        default="DATABASE_URL",
        help="variable qui contient l'URL de la base (jamais affichée)",
    )
    args = parser.parse_args(argv)
    if args.command == "export-db":
        url = os.environ.get(args.url_env, "").strip()
        if not url:
            raise SystemExit(f"export-db : {args.url_env} n'est pas défini")
        count = export_db(url, args.out)
        print(f"{count} réponse(s) exportée(s) dans {args.out}")
        return 0
    sim = build()
    if args.command == "summary":
        print(json.dumps(summary(sim.world.source, sim.world), indent=2, ensure_ascii=False))
        return 0
    host = _env("MOCK_API_SPORTS_HOST", "0.0.0.0")
    port = int(_env("MOCK_API_SPORTS_PORT", "8080"))
    server = serve(sim, host, port)
    log.info(
        "simulateur API-Sports (%s) sur %s:%s : %s matchs, décalage %s an(s), heure %s",
        sim.state.plan,
        host,
        port,
        len(sim.world.matches),
        sim.world.shift_years,
        sim.clock.now().isoformat(),
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
