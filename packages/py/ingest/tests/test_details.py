"""Détail des matchs (plan Pro) : tirs cadrés, compositions, stats joueurs, lots de 20, reprise.

Réponses `/fixtures?ids=` construites ici, synthétiques (aucune donnée fournisseur réelle).
"""

import csv
import json
from collections import Counter
from collections.abc import AsyncIterator, Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
import respx
from engine_db_support import load_fixtures, load_reference
from engine_support import FIXTURES as ENGINE_FIXTURES
from engine_support import Synthetic
from pydantic import SecretStr
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from statpulse_core.models import (
    Fixture,
    FixtureDetail,
    FixtureResult,
    JobRun,
    Lineup,
    Player,
    PlayerMatchStat,
    Season,
    TeamMatchStat,
)
from statpulse_engine.features import build_features
from statpulse_engine.predictor import Predictor
from statpulse_ingest.normalize import (
    covers,
    ingest_fixture_details,
    ingest_fixtures,
    ingest_injuries,
    ingest_league_seasons,
    ingest_players,
    upsert_competition,
)
from statpulse_ingest.report import build_report, format_report
from statpulse_ingest.resolver import TeamResolver
from statpulse_ingest.sync import (
    backfill,
    backfill_seasons,
    fetch_details,
    full_backfill_plan,
    pending_details,
    sync_fixture_details,
)
from statpulse_providers import ApiSportsProvider, Plan, QuotaGuard, RawPayloadStore
from statpulse_providers.config import API_SPORTS_COMPETITIONS

BASE = "https://v3.football.api-sports.io"
FIXTURES_DIR = Path(__file__).parent / "fixtures"
ALPHA, BETA = (9001, "Alpha FC"), (9002, "Beta United")


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))
    return data


async def count(engine: AsyncEngine, model: type) -> int:
    async with async_sessionmaker(engine)() as s:
        return int(await s.scalar(select(func.count()).select_from(model)) or 0)


# --- réponses synthétiques ------------------------------------------------------------


def _lineup(team: tuple[int, str], base: int, *, null_player: bool) -> dict[str, Any]:
    positions = ["G", "D", "D", "D", "D", "M", "M", "M", "M", "F", "F"]
    start = [
        {"player": {"id": base + i, "name": f"Joueur {base + i}", "number": i + 1, "pos": pos}}
        for i, pos in enumerate(positions)
    ]
    subs = [
        {"player": {"id": base + 11 + i, "name": f"Joueur {base + 11 + i}", "number": 12 + i}}
        for i in range(3)
    ]
    if null_player:  # cas réel : joueur sans identifiant dans une composition
        subs.append({"player": {"id": None, "name": "Inconnu", "number": 40, "pos": "F"}})
    return {
        "team": {"id": team[0], "name": team[1]},
        "formation": "4-4-2",
        "startXI": start,
        "substitutes": subs,
    }


def _stats(team: tuple[int, str], sot: int | None, total: int | None) -> dict[str, Any]:
    return {
        "team": {"id": team[0], "name": team[1]},
        "statistics": [
            {"type": "Shots on Goal", "value": sot},
            {"type": "Shots off Goal", "value": 4},
            {"type": "Total Shots", "value": total},
            {"type": "Ball Possession", "value": "55%"},
        ],
    }


def _match_players(team: tuple[int, str], base: int) -> dict[str, Any]:
    return {
        "team": {"id": team[0], "name": team[1]},
        "players": [
            {
                "player": {"id": base + i, "name": f"Joueur {base + i}"},
                "statistics": [
                    {
                        "games": {"minutes": 90 if i < 11 else 20, "rating": "6.8"},
                        "shots": {"total": 2, "on": 1},
                        "goals": {"total": 1 if i == 9 else None, "assists": None},
                    }
                ],
            }
            for i in range(12)
        ],
    }


def detail_item(
    api_id: int,
    kickoff: str,
    home: tuple[int, str] = ALPHA,
    away: tuple[int, str] = BETA,
    *,
    status: str = "FT",
    score: tuple[int, int] = (2, 1),
    league: tuple[int, int] = (39, 2024),
    sot: tuple[int | None, int | None] | None = (5, 3),
    lineups: bool = True,
    players: bool = True,
    null_player: bool = False,
) -> dict[str, Any]:
    """Un match de `/fixtures?ids=` : en-tête, score, statistiques, compositions, joueurs."""
    return {
        "fixture": {"id": api_id, "date": kickoff, "status": {"long": status, "short": status}},
        "league": {"id": league[0], "season": league[1], "round": "Regular Season - 1"},
        "teams": {
            "home": {"id": home[0], "name": home[1]},
            "away": {"id": away[0], "name": away[1]},
        },
        "goals": {"home": score[0], "away": score[1]},
        "score": {
            "halftime": {"home": None, "away": None},
            "fulltime": {"home": score[0], "away": score[1]},
            "extratime": {"home": None, "away": None},
            "penalty": {"home": None, "away": None},
        },
        "events": [],
        "lineups": (
            [_lineup(home, 71000, null_player=null_player), _lineup(away, 72000, null_player=False)]
            if lineups
            else []
        ),
        "statistics": (
            [_stats(home, sot[0], 12), _stats(away, sot[1], 8)] if sot is not None else []
        ),
        "players": [_match_players(home, 71000), _match_players(away, 72000)] if players else [],
    }


def ids_body(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"get": "fixtures", "errors": [], "results": len(items), "response": items}


# --- environnement --------------------------------------------------------------------


@pytest.fixture
def api() -> Any:
    with respx.mock(base_url=BASE, assert_all_called=False) as router:
        yield router


@pytest_asyncio.fixture
async def provider_factory(
    teams: AsyncEngine,
) -> AsyncIterator[Callable[..., ApiSportsProvider]]:
    created: list[ApiSportsProvider] = []
    sessions = async_sessionmaker(teams, expire_on_commit=False)

    def make(plan: Plan = Plan.PRO, limit: int = 7500) -> ApiSportsProvider:
        async def no_sleep(_: float) -> None:
            return None

        p = ApiSportsProvider(
            SecretStr("cle-de-test"),
            store=RawPayloadStore(sessions),
            quota=QuotaGuard(sessions, "api_sports", default_limit=limit),
            plan=plan,
            http=httpx.AsyncClient(base_url=BASE),
            sleep=no_sleep,
        )
        created.append(p)
        return p

    yield make
    for p in created:
        await p.aclose()


async def _ingest(engine: AsyncEngine, fn: Any, body: dict[str, Any], **kw: Any) -> dict[str, int]:
    async with async_sessionmaker(engine)() as s, s.begin():
        await upsert_competition(s, API_SPORTS_COMPETITIONS[0])
        resolver = await TeamResolver.load(s, "api_sports")
        return dict(await fn(s, body, resolver, **kw))


async def _base_fixtures(engine: AsyncEngine) -> None:
    """Les matchs 900001 (FT), 900002 (AET), 900003 (PEN) et 900004 (à venir)."""
    await _ingest(engine, ingest_fixtures, load("fixtures_39_2024.json"))


THREE = [
    detail_item(900001, "2024-08-17T15:00:00+02:00", sot=(6, 2)),
    detail_item(900002, "2024-08-18T20:00:00-05:00", BETA, ALPHA, status="AET", sot=None),
    detail_item(900003, "2024-08-24T16:00:00+00:00", status="PEN", null_player=True),
]


# --- ingestion ------------------------------------------------------------------------


async def test_details_are_stored_once_and_lineup_time_is_kept(teams: AsyncEngine) -> None:
    await _base_fixtures(teams)
    first = await _ingest(teams, ingest_fixture_details, ids_body(THREE))
    async with async_sessionmaker(teams)() as s:
        seen_at = {
            (r.fixture_id, r.player_id): r.fetched_at
            for r in (await s.execute(select(Lineup))).scalars()
        }
    second = await _ingest(teams, ingest_fixture_details, ids_body(THREE))
    assert first == second
    assert first["details"] == 3 and first["lineup_players_without_id"] == 1

    # tirs cadrés : deux équipes pour 900001 et 900003 ; 900002 n'a pas de statistiques
    async with async_sessionmaker(teams)() as s:
        sot = {
            (api_id, t.shots_on_target, t.shots_total)
            for t, api_id in (
                await s.execute(
                    select(TeamMatchStat, Fixture.api_sports_id).join(
                        Fixture, Fixture.id == TeamMatchStat.fixture_id
                    )
                )
            ).all()
        }
        markers = {
            api_id: (d.fixture_status, d.has_statistics, d.has_lineups, d.has_players)
            for d, api_id in (
                await s.execute(
                    select(FixtureDetail, Fixture.api_sports_id).join(
                        Fixture, Fixture.id == FixtureDetail.fixture_id
                    )
                )
            ).all()
        }
        starters = await s.scalar(select(func.count()).where(Lineup.is_starter))
        lineup_after = {
            (r.fixture_id, r.player_id): r.fetched_at
            for r in (await s.execute(select(Lineup))).scalars()
        }
    assert sot == {(900001, 6, 12), (900001, 2, 8), (900003, 5, 12), (900003, 3, 8)}
    assert markers == {
        900001: ("FT", True, True, True),
        900002: ("AET", False, True, True),
        900003: ("PEN", True, True, True),
    }
    assert await count(teams, Lineup) == 3 * 2 * 14 and starters == 3 * 2 * 11
    assert lineup_after == seen_at  # première lecture conservée (point-in-time)
    assert await count(teams, PlayerMatchStat) == 3 * 2 * 12
    assert await count(teams, Player) == 2 * 14  # chaque joueur créé une seule fois


async def test_a_reread_without_statistics_erases_nothing(teams: AsyncEngine) -> None:
    await _base_fixtures(teams)
    await _ingest(teams, ingest_fixture_details, ids_body(THREE[:1]))
    empty = detail_item(900001, "2024-08-17T15:00:00+02:00", sot=None, lineups=False)
    await _ingest(teams, ingest_fixture_details, ids_body([empty]))
    async with async_sessionmaker(teams)() as s:
        detail = (await s.execute(select(FixtureDetail))).scalar_one()
        shots = sorted(
            v for v in (await s.execute(select(TeamMatchStat.shots_on_target))).scalars() if v
        )
    assert (detail.has_statistics, detail.has_lineups) == (True, True)
    assert detail.missing_reads == 0  # tirs cadrés déjà en base : pas une lecture manquée
    assert shots == [2, 6]


async def test_first_lineup_read_is_kept_whole_and_player_stats_are_not_erased(
    teams: AsyncEngine,
) -> None:
    await _base_fixtures(teams)
    await _ingest(teams, ingest_fixture_details, ids_body(THREE[:1]))
    later = detail_item(900001, "2024-08-17T15:00:00+02:00", sot=(6, 2))
    later["lineups"][0]["startXI"][0]["player"]["number"] = 99  # correction tardive
    later["lineups"][0]["formation"] = "3-5-2"
    for entry in later["players"][0]["players"]:  # relecture sans les minutes
        entry["statistics"][0]["games"]["minutes"] = None
    await _ingest(teams, ingest_fixture_details, ids_body([later]))
    async with async_sessionmaker(teams)() as s:
        numbers = set((await s.execute(select(Lineup.shirt_number))).scalars())
        formations = set((await s.execute(select(Lineup.formation))).scalars())
        minutes = set((await s.execute(select(PlayerMatchStat.minutes))).scalars())
    # première lecture gardée telle quelle : la correction ne paraît pas connue plus tôt
    assert 99 not in numbers and formations == {"4-4-2"}
    assert minutes == {90, 20}  # une valeur absente n'efface pas la valeur connue


async def _marker(engine: AsyncEngine, api_id: int) -> FixtureDetail:
    async with async_sessionmaker(engine)() as s:
        return (
            await s.execute(
                select(FixtureDetail)
                .join(Fixture, Fixture.id == FixtureDetail.fixture_id)
                .where(Fixture.api_sports_id == api_id)
            )
        ).scalar_one()


async def _pending(engine: AsyncEngine) -> list[int]:
    async with async_sessionmaker(engine)() as s:
        return await pending_details(s, 39, 2024)


async def test_fixture_absent_from_response_is_asked_once_more_then_never(
    teams: AsyncEngine,
) -> None:
    await _base_fixtures(teams)
    only_first = ids_body(THREE[:1])
    counts = await _ingest(teams, ingest_fixture_details, only_first, requested=[900001, 900003])
    assert counts["details_missing_from_response"] == 1
    marker = await _marker(teams, 900003)
    assert (marker.fixture_status, marker.has_statistics, marker.missing_reads) == ("PEN", False, 1)
    # réponse tronquée ? redemandé une fois au passage suivant (900004 n'est pas terminé)
    assert await _pending(teams) == [900002, 900003]

    await _ingest(teams, ingest_fixture_details, only_first, requested=[900003])
    assert (await _marker(teams, 900003)).missing_reads == 2
    assert await _pending(teams) == [900002]  # absent deux fois : plus redemandé

    await _ingest(teams, ingest_fixture_details, ids_body(THREE[2:]), requested=[900003])
    marker = await _marker(teams, 900003)  # lu plus tard (à la main) : compte remis à zéro
    assert (marker.missing_reads, marker.has_statistics) == (0, True)


async def test_a_match_the_provider_no_longer_gives_finished_is_not_asked_forever(
    teams: AsyncEngine,
) -> None:
    """Terminé en base, reporté chez le fournisseur (statut corrigé après coup, que la garde ne
    laisse pas passer) : relu une fois, puis plus jamais, au lieu d'une requête par passage."""
    await _base_fixtures(teams)
    postponed = detail_item(
        900001, "2024-08-17T15:00:00+02:00", status="PST", sot=None, lineups=False, players=False
    )
    counts = await _ingest(teams, ingest_fixture_details, ids_body([postponed]))
    assert counts["details_not_finished_at_provider"] == 1
    marker = await _marker(teams, 900001)
    assert (marker.fixture_status, marker.missing_reads) == ("PST", 1)
    assert 900001 in await _pending(teams)

    await _ingest(teams, ingest_fixture_details, ids_body([postponed]))
    assert (await _marker(teams, 900001)).missing_reads == 2
    assert 900001 not in await _pending(teams)
    async with async_sessionmaker(teams)() as s:
        status = await s.scalar(select(Fixture.status).where(Fixture.api_sports_id == 900001))
    assert status == "FT"


async def test_a_match_missing_before_its_end_keeps_its_after_match_read(
    teams: AsyncEngine,
) -> None:
    """Compositions demandées à H-45 : un match absent de la réponse avant sa fin ne compte pas
    comme une lecture manquée, sinon deux passages suffiraient à priver le moteur de ses tirs
    cadrés."""
    await _base_fixtures(teams)  # 900004 à venir
    for _ in range(2):
        counts = await _ingest(teams, ingest_fixture_details, ids_body([]), requested=[900004])
        assert counts["details_missing_before_end"] == 1
        assert "details_missing_from_response" not in counts
    assert await count(teams, FixtureDetail) == 0
    async with async_sessionmaker(teams)() as s, s.begin():
        await s.execute(update(Fixture).where(Fixture.api_sports_id == 900004).values(status="FT"))
    assert 900004 in await _pending(teams)  # terminé : lu comme les autres


async def test_a_finished_match_read_without_shots_is_read_once_more_if_the_season_has_them(
    teams: AsyncEngine,
) -> None:
    await _base_fixtures(teams)
    bare = detail_item(900001, "2024-08-17T15:00:00+02:00", sot=None)
    counts = await _ingest(teams, ingest_fixture_details, ids_body([bare]))
    assert counts["details_without_statistics"] == 1
    marker = await _marker(teams, 900001)
    assert (marker.fixture_status, marker.has_statistics, marker.missing_reads) == ("FT", False, 1)
    assert 900001 in await _pending(teams)  # statistiques publiées en retard : relu une fois
    await _ingest(teams, ingest_fixture_details, ids_body([bare]))
    assert (await _marker(teams, 900001)).missing_reads == 2
    assert 900001 not in await _pending(teams)  # toujours sans : plus redemandé

    # saison dont le fournisseur ne fournit pas les statistiques : rien à attendre
    async with async_sessionmaker(teams)() as s, s.begin():
        await s.execute(
            update(Season)
            .where(Season.year == 2024)
            .values(coverage={"fixtures": {"statistics_fixtures": False}})
        )
    bare = detail_item(900003, "2024-08-24T16:00:00+00:00", status="PEN", sot=None)
    counts = await _ingest(teams, ingest_fixture_details, ids_body([bare]))
    assert counts["details"] == 1 and "details_without_statistics" not in counts
    assert (await _marker(teams, 900003)).missing_reads == 0
    assert 900003 not in await _pending(teams)


async def test_detail_read_before_the_end_is_read_again_once_finished(teams: AsyncEngine) -> None:
    await _base_fixtures(teams)
    # 900004 n'a pas commencé : compositions lues avant le match, ni statistiques ni joueurs
    early = detail_item(
        900004, "2024-09-01T14:30:00+01:00", BETA, ALPHA, status="NS", sot=None, players=False
    )
    await _ingest(teams, ingest_fixture_details, ids_body([early]))
    async with async_sessionmaker(teams)() as s:
        assert 900004 not in await pending_details(s, 39, 2024)
        await s.execute(update(Fixture).where(Fixture.api_sports_id == 900004).values(status="FT"))
        await s.commit()
        assert 900004 in await pending_details(s, 39, 2024)  # terminé : détail à relire


# --- synchronisation par lots ---------------------------------------------------------


async def _many_fixtures(engine: AsyncEngine, n: int) -> dict[int, dict[str, Any]]:
    """`n` matchs terminés Alpha - Beta, un par jour à partir du 1er août 2024."""
    start = datetime(2024, 8, 1, 15, tzinfo=UTC)
    items = {
        800000 + i: detail_item(800000 + i, (start + timedelta(days=i)).isoformat())
        for i in range(n)
    }
    await _ingest(engine, ingest_fixtures, ids_body(list(items.values())))
    return items


class FixturesApi:
    """`/fixtures` simulé : les matchs d'une saison (`league`, `season`) ou le détail (`ids`)."""

    def __init__(
        self,
        api: Any,
        items: dict[int, dict[str, Any]],
        season_body: dict[str, Any] | None = None,
    ) -> None:
        self.items = items
        self.season_body = season_body or ids_body([])
        self.batches: list[list[int]] = []
        self.season_calls = 0
        api.get("/fixtures").mock(side_effect=self._answer)

    def _answer(self, request: httpx.Request) -> httpx.Response:
        if "ids" not in request.url.params:
            self.season_calls += 1
            return httpx.Response(200, json=self.season_body)
        wanted = [int(i) for i in request.url.params["ids"].split("-")]
        self.batches.append(wanted)
        # un id absent de `items` manque à la réponse, comme chez le fournisseur
        return httpx.Response(
            200, json=ids_body([self.items[i] for i in wanted if i in self.items])
        )


async def test_details_go_by_20_and_resume_after_quota(
    teams: AsyncEngine, provider_factory: Callable[..., ApiSportsProvider], api: Any
) -> None:
    items = await _many_fixtures(teams, 45)
    fixtures = FixturesApi(api, items)
    sessions = async_sessionmaker(teams, expire_on_commit=False)

    # limite de 3, réserve de 1 : deux lots passent, le troisième attend le lendemain
    with pytest.raises(Exception, match="réserve"):
        await sync_fixture_details(sessions, provider_factory(limit=3), 39, 2024)
    assert [len(b) for b in fixtures.batches] == [20, 20]
    assert fixtures.batches[0] == sorted(items)[:20]  # du plus ancien au plus récent
    async with sessions() as s:
        run = (
            await s.execute(select(JobRun).where(JobRun.job_name == "sync_fixture_details"))
        ).scalar_one()
    assert run.status == "paused" and (run.details or {})["details"] == 40  # rien de perdu

    async with teams.begin() as conn:
        await conn.execute(text("DELETE FROM provider_quota"))
    done = await sync_fixture_details(sessions, provider_factory(limit=3), 39, 2024)
    assert done["pending"] == 5 and done["batches"] == 1
    assert fixtures.batches[-1] == sorted(items)[40:]
    again = await sync_fixture_details(sessions, provider_factory(), 39, 2024)
    assert again["pending"] == 0 and len(fixtures.batches) == 3
    assert await count(teams, FixtureDetail) == 45


async def test_matches_already_read_are_asked_again_not_served_from_the_cache(
    teams: AsyncEngine, provider_factory: Callable[..., ApiSportsProvider], api: Any
) -> None:
    """Un lot redemandé a souvent les mêmes ids, donc la même clé de cache, que la lecture
    incomplète : un match lu avant sa fin ou absent d'une réponse est redemandé au fournisseur."""
    kickoff = "2024-08-10T15:00:00+00:00"
    early = detail_item(800000, kickoff, status="NS", sot=None, players=False)
    await _ingest(teams, ingest_fixtures, ids_body([early]))
    fixtures = FixturesApi(api, {800000: early})
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    await fetch_details(sessions, provider_factory(), [800000], Counter())  # avant le match

    # 800000 se termine ; 800001, terminé aussi, manque à la réponse du fournisseur
    finished = detail_item(800000, kickoff, sot=(4, 1))
    late = detail_item(800001, "2024-08-11T15:00:00+00:00")
    await _ingest(teams, ingest_fixtures, ids_body([finished, late]))
    fixtures.items = {800000: finished}
    info = await sync_fixture_details(sessions, provider_factory(), 39, 2024)
    assert (info["pending"], info["reread"]) == (2, 1)
    assert fixtures.batches == [[800000], [800001], [800000]]
    marker = await _marker(teams, 800000)
    assert (marker.fixture_status, marker.has_statistics) == ("FT", True)
    assert (await _marker(teams, 800001)).missing_reads == 1

    fixtures.items[800001] = late  # le fournisseur l'a désormais
    await sync_fixture_details(sessions, provider_factory(), 39, 2024)
    assert fixtures.batches[-1] == [800001]
    marker = await _marker(teams, 800001)
    assert (marker.missing_reads, marker.has_statistics) == (0, True)
    assert await _pending(teams) == []


async def test_free_plan_skips_details_without_calling(
    teams: AsyncEngine, provider_factory: Callable[..., ApiSportsProvider], api: Any
) -> None:
    items = await _many_fixtures(teams, 3)
    fixtures = FixturesApi(api, items)
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    info = await sync_fixture_details(sessions, provider_factory(Plan.FREE, 100), 39, 2024)
    assert "plan gratuit" in info["reason"] and fixtures.batches == []
    async with sessions() as s:
        status = await s.scalar(
            select(JobRun.status).where(JobRun.job_name == "sync_fixture_details")
        )
    assert status == "skipped"


def _leagues_with_coverage(**fixtures: bool) -> dict[str, Any]:
    body = load("leagues_39.json")
    for season in body["response"][0]["seasons"]:
        season["coverage"] = {
            "fixtures": {
                "events": True,
                "lineups": fixtures.get("lineups", True),
                "statistics_fixtures": fixtures.get("statistics", True),
                "statistics_players": fixtures.get("players", True),
            },
            "standings": True,
            "players": True,
            "injuries": False,  # absences non couvertes : l'étape est sautée
            "odds": True,
        }
    return body


async def test_backfill_reads_details_and_skips_what_is_not_covered(
    teams: AsyncEngine, provider_factory: Callable[..., ApiSportsProvider], api: Any
) -> None:
    api.get("/leagues").mock(return_value=httpx.Response(200, json=_leagues_with_coverage()))
    api.get("/teams").mock(return_value=httpx.Response(200, json=load("teams_39_2024.json")))
    fixtures = FixturesApi(
        api, {i["fixture"]["id"]: i for i in THREE}, load("fixtures_39_2024.json")
    )
    injuries = api.get("/injuries").mock(return_value=httpx.Response(200, json={"response": []}))
    api.get("/players").mock(
        side_effect=lambda req: httpx.Response(
            200, json=load(f"players_{req.url.params['team']}_2024.json")
        )
    )
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    info = await backfill(sessions, provider_factory(), [39], [2024])
    assert info["completed"] == [
        "39/2024/reference",
        "39/2024/fixtures",
        "39/2024/details",
        "39/2024/injuries",
        "39/2024/player_stats",
    ]
    assert fixtures.season_calls == 1 and fixtures.batches == [[900001, 900002, 900003]]
    assert injuries.call_count == 0
    assert await count(teams, FixtureDetail) == 3
    async with sessions() as s:
        statuses = {r.job_name: r.status for r in (await s.execute(select(JobRun))).scalars()}
        coverage = await s.scalar(select(Season.coverage).where(Season.year == 2024))
    assert statuses["sync_injuries"] == "skipped"
    assert covers(coverage, "details") is True and covers(coverage, "injuries") is False

    # relancé : saison passée, tout est en cache ou déjà lu, sauf 900002, terminé sans tirs
    # cadrés alors que la saison les couvre : redemandé une fois (statistiques en retard ?)
    calls = api.calls.call_count
    await backfill(sessions, provider_factory(), [39], [2024], today=date(2026, 12, 27))
    assert api.calls.call_count == calls + 1 and fixtures.batches[1:] == [[900002]]
    calls = api.calls.call_count
    await backfill(sessions, provider_factory(), [39], [2024], today=date(2026, 12, 27))
    assert api.calls.call_count == calls  # puis plus aucune requête (toutes routes)
    assert fixtures.season_calls == 1 and len(fixtures.batches) == 2


async def _age_cache(engine: AsyncEngine, hours: int) -> None:
    """Vieillit le cache brut (la table refuse UPDATE : supprimé puis réinséré)."""
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """
                WITH old AS (DELETE FROM raw_payloads RETURNING *)
                INSERT INTO raw_payloads (provider, endpoint, params, params_hash, body, status,
                                          fetched_at)
                SELECT provider, endpoint, params, params_hash, body, status,
                       fetched_at - make_interval(hours => :hours)
                FROM old
                """
            ),
            {"hours": hours},
        )


async def test_backfill_rereads_the_current_season_once_its_cache_is_old(
    teams: AsyncEngine, provider_factory: Callable[..., ApiSportsProvider], api: Any
) -> None:
    api.get("/leagues").mock(return_value=httpx.Response(200, json=_leagues_with_coverage()))
    api.get("/teams").mock(return_value=httpx.Response(200, json=load("teams_39_2024.json")))
    fixtures = FixturesApi(
        api, {i["fixture"]["id"]: i for i in THREE}, load("fixtures_39_2024.json")
    )
    api.get("/players").mock(
        side_effect=lambda req: httpx.Response(
            200, json=load(f"players_{req.url.params['team']}_2024.json")
        )
    )
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    during = date(2024, 9, 2)  # 2024-25 est la saison en cours
    await backfill(sessions, provider_factory(), [39], [2024], today=during)
    await backfill(sessions, provider_factory(), [39], [2024], today=during)
    assert fixtures.season_calls == 1  # moins d'une heure : le cache suffit

    await _age_cache(teams, hours=2)
    await backfill(sessions, provider_factory(), [39], [2024], today=during)
    assert fixtures.season_calls == 2  # saison en cours : relue
    await _age_cache(teams, hours=2)
    await backfill(sessions, provider_factory(), [39], [2024], today=date(2026, 12, 27))
    assert fixtures.season_calls == 2  # devenue une saison passée : plus jamais relue


async def test_backfill_rereads_the_previous_season_once_after_its_end(
    teams: AsyncEngine, provider_factory: Callable[..., ApiSportsProvider], api: Any
) -> None:
    api.get("/leagues").mock(return_value=httpx.Response(200, json=_leagues_with_coverage()))
    api.get("/teams").mock(return_value=httpx.Response(200, json=load("teams_39_2024.json")))
    fixtures = FixturesApi(
        api, {i["fixture"]["id"]: i for i in THREE}, load("fixtures_39_2024.json")
    )
    api.get("/players").mock(
        side_effect=lambda req: httpx.Response(
            200, json=load(f"players_{req.url.params['team']}_2024.json")
        )
    )
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    last_read = datetime(2025, 5, 20, tzinfo=UTC)  # 2024-25 en cours : sa dernière lecture
    await backfill(sessions, provider_factory(), [39], [2024], today=last_read.date())
    await _age_cache(teams, hours=int((datetime.now(UTC) - last_read).total_seconds() // 3600))

    after_end = date(2025, 7, 10)  # 2024-25 est devenue la saison précédente
    await backfill(sessions, provider_factory(), [39], [2024], today=after_end)
    assert fixtures.season_calls == 2  # relue une fois après sa fin
    await backfill(sessions, provider_factory(), [39], [2024], today=after_end)
    assert fixtures.season_calls == 2  # puis lue du cache


async def test_an_older_response_never_turns_a_finished_match_back(teams: AsyncEngine) -> None:
    await _base_fixtures(teams)  # 900004 à venir
    played = load("fixtures_39_2024.json")
    later = next(i for i in played["response"] if i["fixture"]["id"] == 900004)
    later["fixture"]["status"] = {"long": "Match Finished", "short": "FT"}
    later["fixture"]["date"] = "2024-09-02T19:00:00+00:00"  # match reporté au lendemain
    later["score"]["fulltime"] = {"home": 1, "away": 0}
    await _ingest(teams, ingest_fixtures, played)  # le worker voit le match terminé

    await _base_fixtures(teams)  # puis une réponse plus ancienne est rejouée
    async with async_sessionmaker(teams)() as s:
        fixture = (
            await s.execute(select(Fixture).where(Fixture.api_sports_id == 900004))
        ).scalar_one()
        result = await s.get(FixtureResult, fixture.id)
    assert fixture.status == "FT"
    assert fixture.kickoff_at == datetime(2024, 9, 2, 19, tzinfo=UTC)
    assert result is not None and (result.ft_home, result.ft_away) == (1, 0)


async def test_a_decision_replaces_a_finished_match_and_older_answers_keep_it(
    teams: AsyncEngine,
) -> None:
    await _base_fixtures(teams)  # 900001 terminé, 900004 à venir

    def answer(statuses: dict[int, str]) -> dict[str, Any]:
        body = load("fixtures_39_2024.json")
        for item in body["response"]:
            short = statuses.get(item["fixture"]["id"])
            if short:
                item["fixture"]["status"] = {"long": short, "short": short}
        return body

    async def statuses() -> dict[int, tuple[str, datetime]]:
        async with async_sessionmaker(teams)() as s:
            rows = (
                await s.execute(select(Fixture.api_sports_id, Fixture.status, Fixture.kickoff_at))
            ).all()
        return {api_id: (status, kickoff) for api_id, status, kickoff in rows}

    # 900001 attribué après coup sur tapis vert, 900004 annulé
    await _ingest(teams, ingest_fixtures, answer({900001: "AWD", 900004: "CANC"}))
    # puis une réponse d'avant ces décisions est rejouée (backfill relancé, autre route)
    await _ingest(teams, ingest_fixtures, answer({900001: "NS", 900004: "PST"}))
    now = await statuses()
    assert (now[900001][0], now[900004][0]) == ("AWD", "CANC")

    # un « terminé » plus ancien ne défait pas le tapis vert, qui ne cède qu'à une autre décision
    await _ingest(teams, ingest_fixtures, answer({900001: "FT"}))
    assert (await statuses())[900001][0] == "AWD"
    await _ingest(teams, ingest_fixtures, answer({900001: "WO"}))
    assert (await statuses())[900001][0] == "WO"


async def test_a_cancelled_match_comes_back_only_when_rescheduled_later(
    teams: AsyncEngine,
) -> None:
    await _base_fixtures(teams)  # 900004 à venir
    body = load("fixtures_39_2024.json")
    item = next(i for i in body["response"] if i["fixture"]["id"] == 900004)
    kickoff = item["fixture"]["date"]

    def answer(status: str, date_: str) -> dict[str, Any]:
        item["fixture"]["status"] = {"long": status, "short": status}
        item["fixture"]["date"] = date_
        return body

    async def stored() -> tuple[str, datetime]:
        async with async_sessionmaker(teams)() as s:
            fixture = (
                await s.execute(select(Fixture).where(Fixture.api_sports_id == 900004))
            ).scalar_one()
        return fixture.status, fixture.kickoff_at

    await _ingest(teams, ingest_fixtures, answer("CANC", kickoff))
    # une réponse d'avant l'annulation (même coup d'envoi) ne le fait pas revenir
    await _ingest(teams, ingest_fixtures, answer("NS", kickoff))
    assert (await stored())[0] == "CANC"
    # reprogrammé plus tard : de nouveau à venir, au nouveau coup d'envoi
    await _ingest(teams, ingest_fixtures, answer("NS", "2024-10-01T19:00:00+00:00"))
    assert await stored() == ("NS", datetime(2024, 10, 1, 19, tzinfo=UTC))


async def test_a_season_answer_without_coverage_keeps_the_known_one(teams: AsyncEngine) -> None:
    async with async_sessionmaker(teams)() as s, s.begin():
        comp_id = await upsert_competition(s, API_SPORTS_COMPETITIONS[0])
        await ingest_league_seasons(s, comp_id, _leagues_with_coverage())
        bare = load("leagues_39.json")
        for season in bare["response"][0]["seasons"]:
            season.pop("coverage", None)
        await ingest_league_seasons(s, comp_id, bare)
    async with async_sessionmaker(teams)() as s:
        coverage = await s.scalar(select(Season.coverage).where(Season.year == 2024))
    assert covers(coverage, "injuries") is False  # toujours là


async def test_players_without_id_are_skipped_in_injuries_and_season_stats(
    teams: AsyncEngine,
) -> None:
    await _base_fixtures(teams)
    injuries = load("injuries_39_2024.json")
    ghost = json.loads(json.dumps(injuries["response"][0]))
    ghost["player"]["id"] = None
    injuries["response"].append(ghost)
    counts = await _ingest(teams, ingest_injuries, injuries)
    assert counts["skipped_player_without_id"] == 1 and counts["absences"] >= 1

    players = load("players_9001_2024.json")
    nobody = json.loads(json.dumps(players["response"][0]))
    nobody["player"]["id"] = None
    players["response"].append(nobody)
    counts = await _ingest(teams, ingest_players, players)
    assert counts["skipped_player_without_id"] == 1 and counts["season_stats"] >= 1


def test_coverage_is_unknown_unless_said() -> None:
    assert covers(None, "details") is None
    assert covers({"fixtures": {}}, "statistics") is None
    partial = {"fixtures": {"statistics_fixtures": False, "lineups": True}}
    assert covers(partial, "statistics") is False
    assert covers(partial, "details") is True  # les compositions restent à lire


def test_full_backfill_plan_depends_on_the_plan() -> None:
    free = full_backfill_plan(Plan.FREE)
    assert len(free) == 21 and {s for _, s in free} == {2022, 2023, 2024}
    pro = full_backfill_plan(Plan.PRO, date(2026, 12, 27))
    assert backfill_seasons(Plan.PRO, date(2026, 12, 27)) == tuple(range(2026, 2014, -1))
    assert len(pro) == 12 * 7 and pro[0] == (39, 2026) and pro[-1][1] == 2015
    assert backfill_seasons(Plan.PRO, date(2026, 6, 30))[0] == 2025  # saison 2025-26


# --- rapport --------------------------------------------------------------------------


async def test_report_counts_details_of_finished_matches(teams: AsyncEngine) -> None:
    await _base_fixtures(teams)
    await _ingest(teams, ingest_fixture_details, ids_body(THREE))
    async with async_sessionmaker(teams)() as s:
        (row,) = await build_report(s, competition=39, season=2024)
    # 4 matchs en base (Delta City non rapprochée), 3 terminés, tirs cadrés pour 2 d'entre eux
    assert (row.fixtures, row.finished, row.details_read) == (4, 3, 3)
    assert (row.with_sot, row.with_lineups, row.with_match_players) == (2, 3, 3)
    assert not row.details_ok and not row.gate(details=True)
    text_ = format_report([row], details=True)
    assert "66.7%" in text_ and "--details" in text_

    async with async_sessionmaker(teams)() as s, s.begin():
        await s.execute(
            update(Season)
            .where(Season.year == 2024)
            .values(coverage={"fixtures": {"statistics_fixtures": False}})
        )
    async with async_sessionmaker(teams)() as s:
        (row,) = await build_report(s, competition=39, season=2024)
    assert row.details_ok and "n.c." in format_report([row])  # non couvert : pas compté

    # vu le 25 août 2024 : 900004 (1er septembre) n'est pas encore dû
    async with async_sessionmaker(teams)() as s:
        (row,) = await build_report(
            s, competition=39, season=2024, now=datetime(2024, 8, 25, tzinfo=UTC)
        )
    assert (row.fixtures, row.due, row.with_result, row.pct_results) == (4, 3, 3, 100.0)


# --- moteur : du repli A au modèle C ------------------------------------------------


def _synthetic() -> Synthetic:
    with (ENGINE_FIXTURES / "synthetic_matches.csv").open(encoding="utf-8", newline="") as f:
        return Synthetic(list(csv.DictReader(f)))


async def test_engine_leaves_fallback_a_once_details_bring_shots_on_target(
    migrated: tuple[AsyncEngine, str],
) -> None:
    """Tant que les tirs cadrés manquent, repli A (confiance plafonnée) ; ingérés par le
    détail des matchs, le moteur repasse sur C (B + Elo) sans rien d'autre à changer."""
    engine, _ = migrated
    synth = _synthetic()
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as s, s.begin():
        ref = await load_reference(s, synth)
        await load_fixtures(s, synth, ref)
        await s.execute(delete(TeamMatchStat))  # base du plan gratuit : aucun tir cadré
    as_of = datetime(2024, 11, 4, tzinfo=UTC)
    targets = [
        ref.fixture_ids[int(r["match_id"])]
        for r in synth.rows
        if r["competition"] == "SYN1"
        and as_of
        <= datetime.fromisoformat(r["kickoff"]).replace(tzinfo=UTC)
        < as_of + timedelta(days=7)
    ]
    assert targets

    async def goal_models() -> set[str]:
        async with sessions() as s:
            fs = await build_features(s, targets, as_of)
        preds = Predictor().fit(fs.history, fs.as_of).predict(fs.fixtures)
        return {p.data_quality.goal_model for p in preds}

    assert await goal_models() == {"A"}

    # le détail des matchs passés de SYN1 apporte leurs tirs cadrés
    team_ids = {name: 500000 + i for i, name in enumerate(sorted(ref.team_ids))}
    items = [
        detail_item(
            100000 + int(r["match_id"]),
            f"{r['kickoff']}+00:00",
            (team_ids[r["home"]], r["home"]),
            (team_ids[r["away"]], r["away"]),
            score=(int(r["home_goals"]), int(r["away_goals"])),
            league=(9001, int(r["season"][:4])),
            sot=(int(r["home_sot"]), int(r["away_sot"])),
            lineups=False,
            players=False,
        )
        for r in synth.rows
        if r["competition"] == "SYN1"
        and r["neutral"] == "0"
        and datetime.fromisoformat(r["kickoff"]).replace(tzinfo=UTC) < as_of - timedelta(hours=3)
    ]
    async with sessions() as s, s.begin():
        resolver = await TeamResolver.load(s, "api_sports")
        counts = await ingest_fixture_details(s, ids_body(items), resolver)
    assert counts["details"] == len(items) and counts["team_stats"] == 2 * len(items)
    assert await goal_models() == {"B"}
