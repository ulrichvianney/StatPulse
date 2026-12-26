"""Transforme les réponses API-Sports en lignes du schéma, de façon idempotente.

Chaque fonction prend le corps JSON d'une réponse et fait des upserts sur l'identifiant
fournisseur : rejouer la même réponse ne crée aucun doublon. Les dates sont converties
en UTC (règle 8). Les équipes passent par `TeamResolver` (jamais créées en silence).
"""

from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import case, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_core.models import (
    Absence,
    Competition,
    Fixture,
    FixtureResult,
    Player,
    PlayerAlias,
    PlayerSeasonStat,
    Season,
    utcnow,
)
from statpulse_ingest.resolver import TeamResolver
from statpulse_providers.config import CompetitionConfig

PROVIDER = "api_sports"
FINISHED = {"FT", "AET", "PEN"}
# Finales de Ligue des champions (2) et de Ligue Europa (3) : jouées sur terrain neutre.
NEUTRAL_FINAL_COMPETITIONS = {2, 3}


def is_neutral_venue(competition_api_id: int, round_name: str | None) -> bool:
    """Vrai pour la finale d'une coupe d'Europe (tour « Final » exactement, pas « Semi-finals »)."""
    return (
        competition_api_id in NEUTRAL_FINAL_COMPETITIONS
        and (round_name or "").strip().casefold() == "final"
    )


def parse_utc(value: str) -> datetime:
    """Date ISO avec fuseau (`2024-08-17T15:00:00+02:00`) -> datetime UTC."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError(f"date sans fuseau : {value!r}")
    return parsed.astimezone(UTC)


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value[:10]) if value else None


def _decimal(value: Any) -> Decimal | None:
    try:
        return Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None


# --- compétitions et saisons ------------------------------------------------------------


async def upsert_competition(session: AsyncSession, config: CompetitionConfig) -> int:
    stmt = insert(Competition).values(
        api_sports_id=config.api_sports_id,
        name=config.name,
        country=config.country,
        kind=config.kind,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["api_sports_id"],
        set_={
            "name": stmt.excluded.name,
            "country": stmt.excluded.country,
            "kind": stmt.excluded.kind,
        },
    )
    await session.execute(stmt)
    return int(
        (
            await session.execute(
                select(Competition.id).where(Competition.api_sports_id == config.api_sports_id)
            )
        ).scalar_one()
    )


async def competition_id(session: AsyncSession, api_sports_id: int) -> int | None:
    return (
        await session.execute(
            select(Competition.id).where(Competition.api_sports_id == api_sports_id)
        )
    ).scalar_one_or_none()


async def season_id(session: AsyncSession, comp_id: int, year: int) -> int:
    """Saison existante, ou créée (c'est une référence, pas une entité à rapprocher)."""
    await session.execute(
        insert(Season)
        .values(competition_id=comp_id, year=year)
        .on_conflict_do_nothing(constraint="uq_seasons_competition_year")
    )
    return int(
        (
            await session.execute(
                select(Season.id).where(Season.competition_id == comp_id, Season.year == year)
            )
        ).scalar_one()
    )


async def ingest_league_seasons(
    session: AsyncSession, comp_id: int, body: dict[str, Any]
) -> Counter[str]:
    """Saisons d'une compétition depuis `/leagues` (dates de début/fin, saison courante)."""
    counts: Counter[str] = Counter()
    for item in body.get("response") or []:
        for s in item.get("seasons") or []:
            stmt = insert(Season).values(
                competition_id=comp_id,
                year=int(s["year"]),
                start_date=_date(s.get("start")),
                end_date=_date(s.get("end")),
                is_current=bool(s.get("current")),
            )
            stmt = stmt.on_conflict_do_update(
                constraint="uq_seasons_competition_year",
                set_={
                    "start_date": stmt.excluded.start_date,
                    "end_date": stmt.excluded.end_date,
                    "is_current": stmt.excluded.is_current,
                },
            )
            await session.execute(stmt)
            counts["seasons"] += 1
    return counts


async def ingest_teams(
    session: AsyncSession, body: dict[str, Any], resolver: TeamResolver, competition: int
) -> Counter[str]:
    """Rapproche les équipes d'une compétition-saison (`/teams`) avec le référentiel."""
    counts: Counter[str] = Counter()
    for item in body.get("response") or []:
        team = item["team"]
        team_id = await resolver.resolve(
            session, team["id"], team["name"], context={"competition": competition}
        )
        counts["teams_matched" if team_id else "teams_unmatched"] += 1
    return counts


# --- matchs -----------------------------------------------------------------------------


async def ingest_fixtures(
    session: AsyncSession, body: dict[str, Any], resolver: TeamResolver
) -> Counter[str]:
    counts: Counter[str] = Counter()
    for item in body.get("response") or []:
        fx, league, teams = item["fixture"], item["league"], item["teams"]
        comp_id = await competition_id(session, int(league["id"]))
        if comp_id is None:
            counts["skipped_unknown_competition"] += 1
            continue
        ctx = {"competition": league["id"], "fixture": fx["id"]}
        home = await resolver.resolve(
            session, teams["home"]["id"], teams["home"]["name"], context=ctx
        )
        away = await resolver.resolve(
            session, teams["away"]["id"], teams["away"]["name"], context=ctx
        )
        if home is None or away is None:
            counts["skipped_unmatched_team"] += 1
            continue
        sid = await season_id(session, comp_id, int(league["season"]))
        values = {
            "api_sports_id": int(fx["id"]),
            "competition_id": comp_id,
            "season_id": sid,
            "round": league.get("round"),
            "kickoff_at": parse_utc(fx["date"]),
            "status": fx["status"]["short"],
            "home_team_id": home,
            "away_team_id": away,
            "is_neutral": is_neutral_venue(int(league["id"]), league.get("round")),
        }
        stmt = insert(Fixture).values(**values)
        upsert = stmt.on_conflict_do_update(
            index_elements=["api_sports_id"],
            set_={
                **{k: stmt.excluded[k] for k in values if k != "api_sports_id"},
                "updated_at": utcnow(),
            },
        ).returning(Fixture.id)
        fixture_pk = (await session.execute(upsert)).scalar_one()
        counts["fixtures"] += 1

        score = item.get("score") or {}
        ft, et, pen = (score.get(k) or {} for k in ("fulltime", "extratime", "penalty"))
        # score.fulltime = score à 90 minutes ; la prolongation et les tirs au but sont à part.
        if fx["status"]["short"] in FINISHED or ft.get("home") is not None:
            rvalues = {
                "fixture_id": fixture_pk,
                "ft_home": ft.get("home"),
                "ft_away": ft.get("away"),
                "et_home": et.get("home"),
                "et_away": et.get("away"),
                "pen_home": pen.get("home"),
                "pen_away": pen.get("away"),
            }
            rstmt = insert(FixtureResult).values(**rvalues)
            rstmt = rstmt.on_conflict_do_update(
                index_elements=["fixture_id"],
                set_={
                    **{k: rstmt.excluded[k] for k in rvalues if k != "fixture_id"},
                    "updated_at": utcnow(),
                },
            )
            await session.execute(rstmt)
            counts["results"] += 1
    return counts


# --- joueurs ----------------------------------------------------------------------------


async def _player_ids(session: AsyncSession, players: list[dict[str, Any]]) -> dict[str, int]:
    """Id interne par id API-Sports ; crée les joueurs inconnus (un joueur n'est pas une équipe)."""
    wanted = {str(p["id"]) for p in players}
    found: dict[str, int] = {}
    rows = await session.execute(
        select(PlayerAlias.external_id, PlayerAlias.player_id).where(
            PlayerAlias.provider == PROVIDER, PlayerAlias.external_id.in_(wanted)
        )
    )
    for ext, pid in rows.all():
        if ext is not None:
            found[ext] = pid
    for p in players:
        ext = str(p["id"])
        if ext in found:
            continue
        player = Player(
            name=p.get("name") or ext,
            firstname=p.get("firstname"),
            lastname=p.get("lastname"),
            birth_date=_date((p.get("birth") or {}).get("date")),
            nationality=p.get("nationality"),
        )
        session.add(player)
        await session.flush()
        session.add(PlayerAlias(player_id=player.id, provider=PROVIDER, external_id=ext))
        found[ext] = player.id
    return found


ESTIMATED_LEAD = timedelta(hours=2)


def _availability(seen_at: datetime, kickoff: datetime) -> dict[str, Any]:
    """Vue avant le coup d'envoi : observée. Vue après (backfill) : estimée à coup d'envoi - 2 h."""
    if seen_at < kickoff:
        return {"availability": "observed", "available_at_estimated": None}
    return {"availability": "estimated", "available_at_estimated": kickoff - ESTIMATED_LEAD}


async def ingest_injuries(
    session: AsyncSession, body: dict[str, Any], resolver: TeamResolver
) -> Counter[str]:
    """Absences d'une compétition-saison (`/injuries`), rattachées aux matchs déjà ingérés."""
    counts: Counter[str] = Counter()
    items = body.get("response") or []
    fixtures = {
        api_id: (pk, kickoff)
        for api_id, pk, kickoff in (
            await session.execute(
                select(Fixture.api_sports_id, Fixture.id, Fixture.kickoff_at).where(
                    Fixture.api_sports_id.in_({int(i["fixture"]["id"]) for i in items})
                )
            )
        ).all()
    }
    players = await _player_ids(session, [i["player"] for i in items])
    now = utcnow()
    for item in items:
        found = fixtures.get(int(item["fixture"]["id"]))
        if found is None:
            counts["skipped_unknown_fixture"] += 1
            continue
        fixture_pk, kickoff = found
        team = item["team"]
        team_id = await resolver.resolve(session, team["id"], team["name"])
        if team_id is None:
            counts["skipped_unmatched_team"] += 1
            continue
        p = item["player"]
        values = {
            "fixture_id": fixture_pk,
            "team_id": team_id,
            "player_id": players[str(p["id"])],
            "type": p.get("type") or "Unknown",
            "reason": p.get("reason"),
            # figés à la première observation : jamais réécrits par on_conflict_do_update
            "first_seen_at": now,
            "fetched_at": now,
            "first_type": p.get("type") or "Unknown",
            "type_since": now,
            **_availability(now, kickoff),
        }
        stmt = insert(Absence).values(**values)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_absences_fixture_player",
            # équipe, première observation et disponibilité figées ; un changement de type est
            # daté (`type_since`) pour que le moteur ne le voie qu'à partir de ce moment-là
            set_={
                "type": stmt.excluded.type,
                "type_since": case(
                    (Absence.type != stmt.excluded.type, now), else_=Absence.type_since
                ),
                "reason": stmt.excluded.reason,
                "fetched_at": now,
            },
        )
        await session.execute(stmt)
        counts["absences"] += 1
    return counts


async def ingest_players(
    session: AsyncSession, body: dict[str, Any], resolver: TeamResolver
) -> Counter[str]:
    """Statistiques de saison des joueurs (`/players`), pour les compétitions suivies."""
    counts: Counter[str] = Counter()
    items = body.get("response") or []
    players = await _player_ids(session, [i["player"] for i in items])
    for item in items:
        counts["players"] += 1
        for stat in item.get("statistics") or []:
            league = stat.get("league") or {}
            comp_id = await competition_id(session, int(league["id"])) if league.get("id") else None
            if comp_id is None or not league.get("season"):
                counts["stats_skipped_other_competition"] += 1
                continue
            team = stat["team"]
            team_id = await resolver.resolve(session, team["id"], team["name"])
            if team_id is None:
                counts["stats_skipped_unmatched_team"] += 1
                continue
            games, goals = stat.get("games") or {}, stat.get("goals") or {}
            values = {
                "player_id": players[str(item["player"]["id"])],
                "team_id": team_id,
                "season_id": await season_id(session, comp_id, int(league["season"])),
                # « appearences » : orthographe de l'API
                "appearances": games.get("appearences"),
                "minutes": games.get("minutes"),
                "rating": _decimal(games.get("rating")),
                "goals": goals.get("total"),
                "assists": goals.get("assists"),
                "position": games.get("position"),
            }
            stmt = insert(PlayerSeasonStat).values(**values)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_pss_player_team_season",
                set_={
                    **{
                        k: stmt.excluded[k]
                        for k in values
                        if k not in ("player_id", "team_id", "season_id")
                    },
                    "fetched_at": utcnow(),
                },
            )
            await session.execute(stmt)
            counts["season_stats"] += 1
    return counts
