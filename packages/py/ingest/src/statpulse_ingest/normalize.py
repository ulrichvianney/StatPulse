"""Transforme les réponses API-Sports en lignes du schéma, de façon idempotente.

Chaque fonction prend le corps JSON d'une réponse et fait des upserts sur l'identifiant
fournisseur : rejouer la même réponse ne crée aucun doublon. Les dates sont converties
en UTC (règle 8). Les équipes passent par `TeamResolver` (jamais créées en silence).
"""

import logging
from collections import Counter
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import and_, case, func, null, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_core.absence_reasons import unknown_reason
from statpulse_core.models import (
    Absence,
    Competition,
    Fixture,
    FixtureDetail,
    FixtureResult,
    Lineup,
    OddsSnapshot,
    Player,
    PlayerAlias,
    PlayerMatchStat,
    PlayerSeasonStat,
    Season,
    TeamMatchStat,
    utcnow,
)
from statpulse_ingest.resolver import TeamResolver
from statpulse_providers.config import ODDS_BET_MATCH_WINNER, CompetitionConfig

log = logging.getLogger("statpulse.ingest")

PROVIDER = "api_sports"
FINISHED = {"FT", "AET", "PEN"}
# Décisions : match attribué sur tapis vert, forfait, match annulé. Avec les matchs terminés, ce
# sont les statuts finals. Le tapis vert et le forfait sont définitifs ; un match annulé peut
# être reprogrammé sous le même identifiant (statut à venir, coup d'envoi plus tardif).
DECIDED = {"AWD", "WO", "CANC"}
FINAL = FINISHED | DECIDED
DEFINITIVE = {"AWD", "WO"}
UPCOMING = {"NS", "TBD", "PST"}
# Statistiques d'équipe d'un match (`statistics[].statistics[].type`) : « Shots on Goal » est
# le nombre de tirs cadrés chez API-Sports.
STAT_SHOTS_ON_TARGET = "Shots on Goal"
STAT_SHOTS_TOTAL = "Total Shots"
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
    """Décimal fini d'une réponse ; None s'il est absent, illisible, « NaN » ou infini (une
    comparaison avec NaN lève une exception)."""
    try:
        number = Decimal(str(value)) if value not in (None, "") else None
    except InvalidOperation:
        return None
    return number if number is None or number.is_finite() else None


def _int(value: Any) -> int | None:
    """Entier d'une réponse (nombre ou texte) ; None s'il est absent ou illisible."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(str(value).strip())
    except ValueError:
        return None


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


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
    """Saisons d'une compétition depuis `/leagues` (dates, saison courante, couverture)."""
    counts: Counter[str] = Counter()
    for item in body.get("response") or []:
        for s in item.get("seasons") or []:
            coverage = s.get("coverage")
            stmt = insert(Season).values(
                competition_id=comp_id,
                year=int(s["year"]),
                start_date=_date(s.get("start")),
                end_date=_date(s.get("end")),
                is_current=bool(s.get("current")),
                # NULL SQL et non `null` JSON, que COALESCE garderait
                coverage=coverage if isinstance(coverage, dict) else null(),
            )
            stmt = stmt.on_conflict_do_update(
                constraint="uq_seasons_competition_year",
                set_={
                    "start_date": stmt.excluded.start_date,
                    "end_date": stmt.excluded.end_date,
                    "is_current": stmt.excluded.is_current,
                    # une réponse sans couverture ne l'efface pas
                    "coverage": func.coalesce(stmt.excluded.coverage, Season.coverage),
                },
            )
            await session.execute(stmt)
            counts["seasons"] += 1
    return counts


# Couverture d'une saison (`/leagues` : `seasons[].coverage`) : chemins lus par le backfill.
COVERAGE_PATHS: dict[str, tuple[tuple[str, ...], ...]] = {
    "details": (
        ("fixtures", "statistics_fixtures"),
        ("fixtures", "lineups"),
        ("fixtures", "statistics_players"),
    ),
    "statistics": (("fixtures", "statistics_fixtures"),),
    "lineups": (("fixtures", "lineups"),),
    "match_players": (("fixtures", "statistics_players"),),
    "injuries": (("injuries",),),
    "players": (("players",),),
    "odds": (("odds",),),
}


def covers(coverage: dict[str, Any] | None, what: str) -> bool | None:
    """Le fournisseur couvre-t-il `what` pour cette saison ? None si on ne le sait pas.

    Faux seulement si tous les indicateurs concernés sont explicitement faux : dans le doute,
    on interroge le fournisseur.
    """
    if not coverage:
        return None
    flags: list[bool] = []
    for path in COVERAGE_PATHS[what]:
        node: Any = coverage
        for key in path:
            node = node.get(key) if isinstance(node, dict) else None
        if isinstance(node, bool):
            flags.append(node)
    if not flags:
        return None
    return any(flags)


async def season_coverage(
    session: AsyncSession, competition_api_id: int, year: int
) -> dict[str, Any] | None:
    return (
        await session.execute(
            select(Season.coverage)
            .join(Competition, Competition.id == Season.competition_id)
            .where(Competition.api_sports_id == competition_api_id, Season.year == year)
        )
    ).scalar_one_or_none()


async def ingest_teams(
    session: AsyncSession, body: dict[str, Any], resolver: TeamResolver, competition: int
) -> Counter[str]:
    """Rapproche les équipes d'une compétition-saison (`/teams`) avec le référentiel."""
    counts: Counter[str] = Counter()
    for item in body.get("response") or []:
        team = item["team"]
        context: dict[str, Any] = {"competition": competition}
        if team.get("country"):  # pays du club : clé interne des clubs des coupes d'Europe
            context["country"] = team["country"]
        team_id = await resolver.resolve(session, team["id"], team["name"], context=context)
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
        # Une réponse plus ancienne (cache d'une autre route, backfill relancé) ne fait pas
        # repasser un match terminé ou décidé (FINAL) à « à venir », « en cours », « reporté »
        # ou « arrêté » : son statut et son coup d'envoi restent. Une décision remplace en
        # revanche un match terminé : attribué après coup, il sort de l'historique du moteur.
        # Le tapis vert et le forfait ne cèdent qu'à une autre décision du même ordre : un
        # « terminé » plus ancien ne les défait pas (une décision annulée en appel n'est donc pas
        # reprise d'elle-même). Seule exception : un match annulé reprogrammé (statut à venir,
        # coup d'envoi plus tardif) redevient à venir.
        rescheduled = and_(
            Fixture.status == "CANC",
            stmt.excluded.status.in_(sorted(UPCOMING)),
            stmt.excluded.kickoff_at > Fixture.kickoff_at,
        )
        regress = or_(
            and_(
                Fixture.status.in_(sorted(FINAL)),
                stmt.excluded.status.not_in(sorted(FINAL)),
                ~rescheduled,
            ),
            and_(
                Fixture.status.in_(sorted(DEFINITIVE)),
                stmt.excluded.status.not_in(sorted(DEFINITIVE)),
            ),
        )
        upsert = stmt.on_conflict_do_update(
            index_elements=["api_sports_id"],
            set_={
                **{
                    k: stmt.excluded[k]
                    for k in values
                    if k not in ("api_sports_id", "status", "kickoff_at")
                },
                "status": case((regress, Fixture.status), else_=stmt.excluded.status),
                "kickoff_at": case((regress, Fixture.kickoff_at), else_=stmt.excluded.kickoff_at),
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
    """Id interne par id API-Sports ; crée les joueurs inconnus (un joueur n'est pas une équipe).

    Un joueur sans identifiant (cas des compositions) est ignoré : rien ne permettrait de le
    retrouver ensuite.
    """
    players = [p for p in players if p.get("id") is not None]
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
    # motifs sans code (statpulse_core.absence_reasons) : journalisés sans joueur ni match
    unknown = {u for i in items if (u := unknown_reason(_dict(i.get("player")).get("reason")))}
    if unknown:
        log.warning("motifs d'absence sans traduction (à ajouter) : %s", ", ".join(sorted(unknown)))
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
        player_id = players.get(str(p.get("id")))
        if player_id is None:  # joueur sans identifiant : impossible à suivre
            counts["skipped_player_without_id"] += 1
            continue
        values = {
            "fixture_id": fixture_pk,
            "team_id": team_id,
            "player_id": player_id,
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
        player_id = players.get(str(_dict(item.get("player")).get("id")))
        if player_id is None:  # joueur sans identifiant : impossible à suivre
            counts["skipped_player_without_id"] += 1
            continue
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
                "player_id": player_id,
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


# --- détail des matchs (plan Pro) -------------------------------------------------------


def _team(team_of: dict[int, int], block: Any) -> int | None:
    """Équipe interne d'un bloc du détail, par l'id fournisseur des deux équipes du match."""
    ext = _int(_dict(_dict(block).get("team")).get("id"))
    return None if ext is None else team_of.get(ext)


def _player_entries(block: Any, *keys: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for key in keys:
        out.extend(_dict(e) for e in _list(_dict(block).get(key)))
    return out


async def ingest_fixture_details(
    session: AsyncSession,
    body: dict[str, Any],
    resolver: TeamResolver,
    *,
    requested: Sequence[int] = (),
) -> Counter[str]:
    """Détail de matchs (`/fixtures?ids=`, plan Pro) : tirs cadrés, compositions, stats joueurs.

    Le match lui-même (statut, score) est d'abord mis à jour comme par `ingest_fixtures`. Chaque
    match lu reçoit une ligne `fixture_details`, même vide ; un match terminé demandé
    (`requested`, ids API-Sports) mais absent de la réponse en reçoit une aussi, sans contenu.
    Cette absence, un match terminé en base que le fournisseur ne donne plus terminé, ou un
    match terminé lu sans tirs cadrés alors que la saison les couvre (statistiques publiées en
    retard) comptent comme une lecture manquée (`missing_reads`) : le match est redemandé une
    fois, puis plus jamais. Avant la fin du match (compositions à H-45), une absence ne compte
    pas : la lecture d'après-match reste due.

    Point-in-time : une composition est gardée telle qu'à sa première lecture, contenu et
    `lineups.fetched_at` ; le moteur ne la voit qu'à partir du moment où nous l'avons eue.
    """
    counts = await ingest_fixtures(session, body, resolver)
    items = [i for i in _list(body.get("response")) if isinstance(i, dict)]
    wanted = {int(i["fixture"]["id"]) for i in items} | {int(r) for r in requested}
    known = {
        api_id: (pk, home, away, status, coverage, had_stats)
        for api_id, pk, home, away, status, coverage, had_stats in (
            await session.execute(
                select(
                    Fixture.api_sports_id,
                    Fixture.id,
                    Fixture.home_team_id,
                    Fixture.away_team_id,
                    Fixture.status,
                    Season.coverage,
                    func.coalesce(FixtureDetail.has_statistics, False),
                )
                .outerjoin(Season, Season.id == Fixture.season_id)
                .outerjoin(FixtureDetail, FixtureDetail.fixture_id == Fixture.id)
                .where(Fixture.api_sports_id.in_(wanted))
            )
        ).all()
    }
    people = [
        _dict(entry.get("player"))
        for item in items
        for block in [
            *_list(item.get("lineups")),
            *_list(item.get("players")),
        ]
        for entry in _player_entries(block, "startXI", "substitutes", "players")
    ]
    players = await _player_ids(session, people)
    now = utcnow()
    seen: set[int] = set()
    for item in items:
        fx, teams = _dict(item.get("fixture")), _dict(item.get("teams"))
        found = known.get(int(fx["id"]))
        if found is None:  # équipe non rapprochée : le match n'est pas en base
            counts["details_skipped_unknown_fixture"] += 1
            continue
        pk, home, away, stored, coverage, had_stats = found
        seen.add(int(fx["id"]))
        team_of: dict[int, int] = {}
        for side, internal in (("home", home), ("away", away)):
            ext = _int(_dict(teams.get(side)).get("id"))
            if ext is not None:
                team_of[ext] = internal
        has_stats = await _team_match_stats(
            session, pk, _list(item.get("statistics")), team_of, counts
        )
        has_lineups = await _lineups(
            session, pk, _list(item.get("lineups")), team_of, players, now, counts
        )
        has_players = await _player_match_stats(
            session, pk, _list(item.get("players")), team_of, players, counts
        )
        status = str(_dict(fx.get("status")).get("short") or "?")
        # Terminé en base, pas chez le fournisseur (statut corrigé après coup, que la garde ne
        # laisse pas passer) : une relecture n'y changerait rien, elle compte comme manquée.
        behind = stored in FINISHED and status not in FINISHED
        # Terminé sans tirs cadrés, ni lus ici ni en base, alors que la saison les couvre :
        # statistiques publiées en retard, relu une fois (la nuit suivante).
        late_stats = (
            status in FINISHED
            and not (has_stats or had_stats)
            and covers(coverage, "statistics") is not False
        )
        await _mark_details(
            session,
            pk,
            status,
            has_stats,
            has_lineups,
            has_players,
            now,
            incomplete=behind or late_stats,
        )
        counts["details"] += 1
        if behind:
            counts["details_not_finished_at_provider"] += 1
        if late_stats:
            counts["details_without_statistics"] += 1
    for api_id in sorted({int(r) for r in requested} - seen):
        found = known.get(api_id)
        if found is None:
            continue
        if found[3] not in FINISHED:
            # avant la fin (compositions à H-45) : rien à marquer, la lecture d'après-match
            # reste due
            counts["details_missing_before_end"] += 1
            continue
        await _mark_details(session, found[0], found[3], False, False, False, now, incomplete=True)
        counts["details_missing_from_response"] += 1
    return counts


async def _mark_details(
    session: AsyncSession,
    fixture_pk: int,
    status: str,
    has_stats: bool,
    has_lineups: bool,
    has_players: bool,
    now: datetime,
    *,
    incomplete: bool = False,
) -> None:
    """Marqueur du détail.

    `incomplete` : lecture manquée, comptée d'affilée dans `missing_reads` (match terminé absent
    de la réponse, pas terminé chez le fournisseur alors qu'il l'est en base, ou terminé sans
    les tirs cadrés que la saison couvre).
    """
    stmt = insert(FixtureDetail).values(
        fixture_id=fixture_pk,
        fixture_status=status[:8],
        has_statistics=has_stats,
        has_lineups=has_lineups,
        has_players=has_players,
        missing_reads=1 if incomplete else 0,
        first_fetched_at=now,
        fetched_at=now,
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["fixture_id"],
        set_={
            "fixture_status": stmt.excluded.fixture_status,
            # une relecture vide n'efface rien de ce qui est en base
            "has_statistics": or_(FixtureDetail.has_statistics, stmt.excluded.has_statistics),
            "has_lineups": or_(FixtureDetail.has_lineups, stmt.excluded.has_lineups),
            "has_players": or_(FixtureDetail.has_players, stmt.excluded.has_players),
            # encore manquée : +1 ; lecture complète : le compte repart de zéro
            "missing_reads": case(
                (stmt.excluded.missing_reads == 0, 0),
                else_=FixtureDetail.missing_reads + 1,
            ),
            "fetched_at": stmt.excluded.fetched_at,
        },
    )
    await session.execute(stmt)


async def _team_match_stats(
    session: AsyncSession,
    fixture_pk: int,
    blocks: list[Any],
    team_of: dict[int, int],
    counts: Counter[str],
) -> bool:
    """Tirs cadrés et tirs de chaque équipe ; vrai si un nombre de tirs cadrés au moins est lu."""
    stored = False
    for block in blocks:
        team_id = _team(team_of, block)
        if team_id is None:
            counts["team_stats_skipped_team"] += 1
            continue
        values = {
            str(s.get("type")): s.get("value")
            for s in _list(_dict(block).get("statistics"))
            if isinstance(s, dict)
        }
        sot, total = _int(values.get(STAT_SHOTS_ON_TARGET)), _int(values.get(STAT_SHOTS_TOTAL))
        if sot is None and total is None:
            counts["team_stats_empty"] += 1
            continue
        stmt = insert(TeamMatchStat).values(
            fixture_id=fixture_pk, team_id=team_id, shots_on_target=sot, shots_total=total
        )
        stmt = stmt.on_conflict_do_update(
            constraint="uq_tms_fixture_team",
            set_={
                # une valeur corrigée remplace l'ancienne ; une valeur absente ne l'efface pas
                "shots_on_target": func.coalesce(
                    stmt.excluded.shots_on_target, TeamMatchStat.shots_on_target
                ),
                "shots_total": func.coalesce(stmt.excluded.shots_total, TeamMatchStat.shots_total),
                "fetched_at": utcnow(),
            },
        )
        await session.execute(stmt)
        counts["team_stats"] += 1
        stored = stored or sot is not None
    return stored


async def _lineups(
    session: AsyncSession,
    fixture_pk: int,
    blocks: list[Any],
    team_of: dict[int, int],
    players: dict[str, int],
    now: datetime,
    counts: Counter[str],
) -> bool:
    """Compositions : titulaires et remplaçants ; vrai si une équipe au moins en a une."""
    stored = False
    for block in blocks:
        team_id = _team(team_of, block)
        if team_id is None:
            counts["lineups_skipped_team"] += 1
            continue
        formation = _dict(block).get("formation")
        entries = [(e, True) for e in _player_entries(block, "startXI")] + [
            (e, False) for e in _player_entries(block, "substitutes")
        ]
        written = 0
        for entry, starter in entries:
            p = _dict(entry.get("player"))
            pid = players.get(str(p["id"])) if p.get("id") is not None else None
            if pid is None:
                counts["lineup_players_without_id"] += 1
                continue
            values = {
                "fixture_id": fixture_pk,
                "team_id": team_id,
                "player_id": pid,
                "is_starter": starter,
                "position": str(p["pos"])[:8] if p.get("pos") else None,
                "shirt_number": _int(p.get("number")),
                "formation": str(formation)[:16] if formation else None,
                "fetched_at": now,
            }
            # La première lecture est gardée telle quelle, contenu et heure (point-in-time) : une
            # relecture plus tardive ne peut pas faire paraître une correction connue plus tôt.
            stmt = (
                insert(Lineup)
                .values(**values)
                .on_conflict_do_nothing(constraint="uq_lineups_fixture_team_player")
            )
            await session.execute(stmt)
            written += 1
        counts["lineup_players"] += written
        stored = stored or written > 0
    return stored


async def _player_match_stats(
    session: AsyncSession,
    fixture_pk: int,
    blocks: list[Any],
    team_of: dict[int, int],
    players: dict[str, int],
    counts: Counter[str],
) -> bool:
    """Statistiques de chaque joueur sur le match ; vrai si un joueur au moins en a."""
    stored = False
    for block in blocks:
        team_id = _team(team_of, block)
        if team_id is None:
            counts["match_players_skipped_team"] += 1
            continue
        for entry in _player_entries(block, "players"):
            p = _dict(entry.get("player"))
            pid = players.get(str(p["id"])) if p.get("id") is not None else None
            if pid is None:
                counts["match_players_without_id"] += 1
                continue
            stats = _dict((_list(entry.get("statistics")) or [{}])[0])
            games, goals = _dict(stats.get("games")), _dict(stats.get("goals"))
            values = {
                "fixture_id": fixture_pk,
                "team_id": team_id,
                "player_id": pid,
                "minutes": _int(games.get("minutes")),
                "rating": _decimal(games.get("rating")),
                "goals": _int(goals.get("total")),
                "assists": _int(goals.get("assists")),
                "stats": stats or null(),  # NULL SQL : COALESCE garde alors la valeur connue
            }
            stmt = insert(PlayerMatchStat).values(**values)
            stmt = stmt.on_conflict_do_update(
                constraint="uq_pms_fixture_team_player",
                set_={
                    # une valeur corrigée remplace l'ancienne ; une valeur absente ne l'efface pas
                    **{
                        k: func.coalesce(stmt.excluded[k], getattr(PlayerMatchStat, k))
                        for k in ("minutes", "rating", "goals", "assists", "stats")
                    },
                    "fetched_at": utcnow(),
                },
            )
            await session.execute(stmt)
            counts["player_match_stats"] += 1
            stored = True
    return stored


# --- cotes (CLV interne, jamais affichées) ----------------------------------------------

ODDS_MARKET_1X2 = "1x2"
_ODDS_OUTCOMES = {"home": "home", "draw": "draw", "away": "away"}  # « Home », « Draw », « Away »


def _utc_or_none(value: Any) -> datetime | None:
    """Date ISO avec fuseau, ou None si elle manque ou ne se lit pas : jamais d'exception."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return parse_utc(value)
    except ValueError:
        return None


async def ingest_odds(
    session: AsyncSession, body: dict[str, Any], *, captured_at: datetime
) -> Counter[str]:
    """Cotes 1N2 d'avant-match (`/odds?fixture=…&bet=1`), pour le CLV interne : jamais affichées.

    Une ligne par bookmaker et par issue, à l'heure du relevé (`captured_at`, point-in-time) ;
    l'heure de mise à jour chez le fournisseur (`update`) est gardée à part. Un relevé rejoué à
    la même heure n'écrit rien en double.
    """
    counts: Counter[str] = Counter()
    for item in _list(body.get("response")):
        api_id = _int(_dict(_dict(item).get("fixture")).get("id"))
        fixture_pk = (
            await session.scalar(select(Fixture.id).where(Fixture.api_sports_id == api_id))
            if api_id is not None
            else None
        )
        if fixture_pk is None:
            counts["odds_skipped_unknown_fixture"] += 1
            continue
        updated_at = _utc_or_none(item.get("update"))
        for bookmaker in _list(item.get("bookmakers")):
            name = str(_dict(bookmaker).get("name") or "").strip()[:64]
            bets = [
                b
                for b in _list(_dict(bookmaker).get("bets"))
                if _int(_dict(b).get("id")) == ODDS_BET_MATCH_WINNER
            ]
            if not name or not bets:
                counts["odds_skipped_bookmaker"] += 1
                continue
            for value in _list(_dict(bets[0]).get("values")):
                outcome = _ODDS_OUTCOMES.get(str(_dict(value).get("value") or "").strip().lower())
                odd = _decimal(_dict(value).get("odd"))
                if outcome is None or odd is None or not Decimal(1) < odd < Decimal(100000):
                    counts["odds_skipped_value"] += 1
                    continue
                stmt = (
                    insert(OddsSnapshot)
                    .values(
                        fixture_id=fixture_pk,
                        bookmaker=name,
                        market=ODDS_MARKET_1X2,
                        outcome=outcome,
                        odd=odd,
                        captured_at=captured_at,
                        provider_updated_at=updated_at,
                    )
                    .on_conflict_do_nothing(constraint="uq_odds_snapshot")
                )
                await session.execute(stmt)
                counts["odds"] += 1
        counts["odds_fixtures"] += 1
    return counts
