"""Ingestion : idempotence, UTC, scores, équipes inconnues, tâches tracées, reprise du backfill."""

import json
import logging
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio
import respx
from pydantic import SecretStr
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from statpulse_core.models import (
    Absence,
    Fixture,
    FixtureResult,
    JobRun,
    Player,
    PlayerSeasonStat,
    Team,
    TeamAlias,
    UnmatchedEntity,
)
from statpulse_ingest.names import normalize_name
from statpulse_ingest.normalize import ingest_fixtures, ingest_injuries, parse_utc
from statpulse_ingest.resolver import TeamResolver
from statpulse_ingest.seed import seed_teams
from statpulse_ingest.sync import (
    backfill,
    sync_fixtures,
    sync_injuries,
    sync_player_stats,
    sync_reference,
)
from statpulse_providers import ApiSportsProvider, Plan, QuotaGuard, RawPayloadStore

BASE = "https://v3.football.api-sports.io"
FIXTURES_DIR = Path(__file__).parent / "fixtures"


def load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))
    return data


async def count(engine: AsyncEngine, model: type) -> int:
    async with async_sessionmaker(engine)() as s:
        return int(await s.scalar(select(func.count()).select_from(model)) or 0)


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

    def make(limit: int = 100) -> ApiSportsProvider:
        async def no_sleep(_: float) -> None:
            return None

        p = ApiSportsProvider(
            SecretStr("cle-de-test"),
            store=RawPayloadStore(sessions),
            quota=QuotaGuard(sessions, "api_sports", default_limit=limit),
            plan=Plan.FREE,
            http=httpx.AsyncClient(base_url=BASE),
            sleep=no_sleep,
        )
        created.append(p)
        return p

    yield make
    for p in created:
        await p.aclose()


def mock_api(api: Any) -> dict[str, Any]:
    return {
        "leagues": api.get("/leagues").mock(
            return_value=httpx.Response(200, json=load("leagues_39.json"))
        ),
        "teams": api.get("/teams").mock(
            return_value=httpx.Response(200, json=load("teams_39_2024.json"))
        ),
        "fixtures": api.get("/fixtures").mock(
            return_value=httpx.Response(200, json=load("fixtures_39_2024.json"))
        ),
        "injuries": api.get("/injuries").mock(
            return_value=httpx.Response(200, json=load("injuries_39_2024.json"))
        ),
        "players": api.get("/players").mock(
            side_effect=lambda req: httpx.Response(
                200, json=load(f"players_{req.url.params['team']}_2024.json")
            )
        ),
    }


# --- unités ---------------------------------------------------------------------------


def test_dates_with_offset_are_stored_in_utc() -> None:
    assert parse_utc("2024-08-17T15:00:00+02:00") == datetime(2024, 8, 17, 13, 0, tzinfo=UTC)
    assert parse_utc("2024-08-18T20:00:00-05:00") == datetime(2024, 8, 19, 1, 0, tzinfo=UTC)
    with pytest.raises(ValueError, match="fuseau"):
        parse_utc("2024-08-17T15:00:00")


def test_normalize_name() -> None:
    assert normalize_name("Bor. Mönchengladbach") == normalize_name("bor monchengladbach")
    assert normalize_name("Paris Saint-Germain FC") != normalize_name("Paris SG")


# --- idempotence, UTC, scores ---------------------------------------------------------


async def _load_fixtures(engine: AsyncEngine, api_body: dict[str, Any]) -> dict[str, int]:
    async with async_sessionmaker(engine)() as s, s.begin():
        from statpulse_ingest.normalize import upsert_competition
        from statpulse_providers.config import API_SPORTS_COMPETITIONS

        await upsert_competition(s, API_SPORTS_COMPETITIONS[0])
        resolver = await TeamResolver.load(s, "api_sports")
        return dict(await ingest_fixtures(s, api_body, resolver))


async def test_second_identical_ingestion_creates_no_duplicate(teams: AsyncEngine) -> None:
    body = load("fixtures_39_2024.json")
    first = await _load_fixtures(teams, body)
    snapshot = [await count(teams, m) for m in (Fixture, FixtureResult, TeamAlias, UnmatchedEntity)]
    second = await _load_fixtures(teams, body)
    assert first["fixtures"] == second["fixtures"] == 4
    assert [await count(teams, m) for m in (Fixture, FixtureResult, TeamAlias, UnmatchedEntity)][
        :3
    ] == snapshot[:3]
    assert snapshot[:2] == [4, 3]  # 4 matchs, 3 résultats (le match à venir n'en a pas)


async def test_kickoff_is_utc_and_results_are_kept_apart(teams: AsyncEngine) -> None:
    await _load_fixtures(teams, load("fixtures_39_2024.json"))
    async with async_sessionmaker(teams)() as s:
        rows = {
            f.api_sports_id: (f, r)
            for f, r in (
                await s.execute(
                    select(Fixture, FixtureResult).join(
                        FixtureResult, FixtureResult.fixture_id == Fixture.id, isouter=True
                    )
                )
            ).all()
        }
    ft, aet, pen, ns = rows[900001], rows[900002], rows[900003], rows[900004]
    assert ft[0].kickoff_at == datetime(2024, 8, 17, 13, 0, tzinfo=UTC)
    assert aet[0].kickoff_at == datetime(2024, 8, 19, 1, 0, tzinfo=UTC)
    # Prolongation : le score à 90 min reste celui de `fulltime` (1-1), pas le score final.
    assert (aet[1].ft_home, aet[1].ft_away) == (1, 1)
    assert (aet[1].et_home, aet[1].et_away) == (2, 1)
    assert (pen[1].ft_home, pen[1].pen_home, pen[1].pen_away) == (0, 4, 3)
    assert ns[1] is None


async def test_unknown_team_is_queued_never_created(teams: AsyncEngine) -> None:
    before = await count(teams, Team)
    stats = await _load_fixtures(teams, load("fixtures_39_2024.json"))
    assert stats["skipped_unmatched_team"] == 1
    assert await count(teams, Team) == before  # Delta City n'est pas créée
    async with async_sessionmaker(teams)() as s:
        entity = (await s.execute(select(UnmatchedEntity))).scalar_one()
    assert (entity.entity_type, entity.external_id, entity.name) == ("team", "9004", "Delta City")
    await _load_fixtures(teams, load("fixtures_39_2024.json"))
    async with async_sessionmaker(teams)() as s:
        assert (await s.execute(select(UnmatchedEntity.occurrences))).scalar_one() == 2


async def test_name_match_remembers_provider_id(teams: AsyncEngine) -> None:
    await _load_fixtures(teams, load("fixtures_39_2024.json"))
    async with async_sessionmaker(teams)() as s:
        ids = set((await s.execute(select(TeamAlias.external_id))).scalars())
    assert ids == {"9001", "9002"}


async def test_injuries_are_idempotent_and_skip_unknown_fixture(teams: AsyncEngine) -> None:
    await _load_fixtures(teams, load("fixtures_39_2024.json"))
    body = load("injuries_39_2024.json")

    async def run() -> dict[str, int]:
        async with async_sessionmaker(teams)() as s, s.begin():
            resolver = await TeamResolver.load(s, "api_sports")
            return dict(await ingest_injuries(s, body, resolver))

    first = await run()
    second = await run()
    assert first == second == {"absences": 2, "skipped_unknown_fixture": 1}
    assert await count(teams, Absence) == 2
    assert await count(teams, Player) == 3  # le joueur du match inconnu est créé, sans absence
    async with async_sessionmaker(teams)() as s:
        types = set((await s.execute(select(Absence.type))).scalars())
    assert types == {"Missing Fixture", "Questionable"}


async def test_unknown_absence_reasons_are_logged_without_player_or_fixture(
    teams: AsyncEngine, caplog: pytest.LogCaptureFixture
) -> None:
    await _load_fixtures(teams, load("fixtures_39_2024.json"))
    body = load("injuries_39_2024.json")
    reasons = ["knee injury", "Synthetic Strain", None]  # connu (casse libre), inconnu, absent
    for item, reason in zip(body["response"], reasons, strict=True):
        item["player"]["reason"] = reason

    with caplog.at_level(logging.WARNING, logger="statpulse.ingest"):
        async with async_sessionmaker(teams)() as s, s.begin():
            resolver = await TeamResolver.load(s, "api_sports")
            await ingest_injuries(s, body, resolver)

    warnings = [m for r in caplog.records if (m := r.getMessage()).startswith("motifs d'absence")]
    assert warnings == ["motifs d'absence sans traduction (à ajouter) : synthetic strain"]
    assert not any(word in warnings[0] for word in ("Joueur", "70002", "900001"))
    async with async_sessionmaker(teams)() as s:
        stored = set((await s.execute(select(Absence.reason))).scalars())
    assert stored == {"knee injury", "Synthetic Strain"}  # texte d'origine conservé


async def test_seed_is_idempotent_and_resolves_openfootball_names(
    migrated: tuple[AsyncEngine, str],
) -> None:
    engine, _ = migrated
    async with async_sessionmaker(engine)() as s, s.begin():
        first = await seed_teams(s)
    async with async_sessionmaker(engine)() as s, s.begin():
        second = await seed_teams(s)
    assert first == (52, 68)
    assert second == (0, 0)
    async with async_sessionmaker(engine)() as s, s.begin():
        resolver = await TeamResolver.load(s, "api_sports")
        manchester = await resolver.resolve(s, 50, "Manchester City FC")
        assert manchester is not None
        assert await resolver.resolve(s, 50, "n'importe quoi") == manchester  # déjà mémorisé par id
        assert await resolver.resolve(s, 51, "Équipe Inconnue") is None


# --- tâches tracées et backfill -------------------------------------------------------


async def test_backfill_traces_jobs_and_rerun_costs_nothing(
    teams: AsyncEngine, provider_factory: Callable[..., ApiSportsProvider], api: Any
) -> None:
    routes = mock_api(api)
    provider = provider_factory()
    sessions = async_sessionmaker(teams, expire_on_commit=False)

    info = await backfill(sessions, provider, [39], [2024])
    assert info["completed"] == [
        "39/2024/reference",
        "39/2024/fixtures",
        "39/2024/details",  # plan gratuit : sauté sans appel
        "39/2024/injuries",
        "39/2024/player_stats",
    ]
    calls_after_first = sum(r.call_count for r in routes.values())
    assert calls_after_first == 6  # leagues, teams, fixtures, injuries, 2 équipes de joueurs
    assert await count(teams, PlayerSeasonStat) == 3  # l'entrée d'une autre compétition est ignorée

    again = await backfill(sessions, provider, [39], [2024])
    assert again["completed"] == info["completed"]
    assert sum(r.call_count for r in routes.values()) == calls_after_first  # aucune requête
    assert await count(teams, Fixture) == 4
    assert await count(teams, PlayerSeasonStat) == 3

    async with sessions() as s:
        runs = (await s.execute(select(JobRun.job_name, JobRun.status))).all()
    assert {r for r in runs if r[0] != "backfill"} == {
        ("sync_reference", "success"),
        ("sync_fixtures", "success"),
        ("sync_fixture_details", "skipped"),
        ("sync_injuries", "success"),
        ("sync_player_stats", "success"),
    }
    assert [r.status for r in runs if r.job_name == "backfill"] == ["success", "success"]


async def test_backfill_pauses_on_quota_and_resumes(
    teams: AsyncEngine, provider_factory: Callable[..., ApiSportsProvider], api: Any
) -> None:
    routes = mock_api(api)
    provider = provider_factory(limit=5)  # réserve = 1 : 4 appels possibles
    sessions = async_sessionmaker(teams, expire_on_commit=False)

    paused = await backfill(sessions, provider, [39], [2024])
    assert paused["next"] == "39/2024/player_stats"
    assert routes["players"].call_count == 0
    async with sessions() as s:
        statuses = {r.job_name: r.status for r in (await s.execute(select(JobRun))).scalars().all()}
    assert statuses["backfill"] == "paused"
    assert statuses["sync_player_stats"] == "paused"  # un quota atteint n'est pas une panne

    # Le lendemain (quota remis à zéro) : seule l'étape restante consomme des requêtes.
    async with teams.begin() as conn:
        await conn.execute(text("DELETE FROM provider_quota"))
    done = await backfill(sessions, provider_factory(limit=5), [39], [2024])
    assert done["completed"][-1] == "39/2024/player_stats"
    assert routes["leagues"].call_count == 1  # pas rejoué
    assert routes["players"].call_count == 2


async def test_failed_job_is_traced_with_error(
    teams: AsyncEngine, provider_factory: Callable[..., ApiSportsProvider], api: Any
) -> None:
    api.get("/injuries").mock(
        return_value=httpx.Response(200, json={"errors": {"token": "invalide"}, "response": []})
    )
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    with pytest.raises(Exception, match="invalide"):
        await sync_injuries(sessions, provider_factory(), 39, 2024)
    async with sessions() as s:
        run = (await s.execute(select(JobRun))).scalar_one()
    assert run.status == "failed"
    assert run.finished_at is not None
    assert "invalide" in (run.error or "")


async def test_single_sync_functions(
    teams: AsyncEngine, provider_factory: Callable[..., ApiSportsProvider], api: Any
) -> None:
    mock_api(api)
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    provider = provider_factory()
    ref = await sync_reference(sessions, provider, 39, 2024)
    assert ref["seasons"] == 2
    assert ref["teams_matched"] == 2
    assert ref["teams_unmatched"] == 1
    fixtures = await sync_fixtures(sessions, provider, 39, 2024)
    assert fixtures["fixtures"] == 4
    stats = await sync_player_stats(sessions, provider, 39, 2024)
    assert stats["teams_processed"] == 2


async def test_api_key_not_in_ingest_logs(
    teams: AsyncEngine,
    provider_factory: Callable[..., ApiSportsProvider],
    api: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    mock_api(api)
    await backfill(
        async_sessionmaker(teams, expire_on_commit=False), provider_factory(), [39], [2024]
    )
    assert "cle-de-test" not in caplog.text
    assert "entité non rapprochée" in caplog.text  # les non-rapprochés sont visibles dans les logs


async def test_absence_first_seen_is_never_rewritten_and_backfill_is_estimated(
    teams: AsyncEngine,
) -> None:
    """Point-in-time : `first_seen_at` reste celui de la 1re ingestion ; un backfill est estimé."""
    await _load_fixtures(teams, load("fixtures_39_2024.json"))
    body = load("injuries_39_2024.json")

    async def run() -> None:
        async with async_sessionmaker(teams)() as s, s.begin():
            resolver = await TeamResolver.load(s, "api_sports")
            await ingest_injuries(s, body, resolver)

    async def rows() -> list[Any]:
        async with async_sessionmaker(teams)() as s:
            stmt = (
                select(Absence, Fixture.kickoff_at)
                .join(Fixture, Fixture.id == Absence.fixture_id)
                .order_by(Absence.id)
            )
            return list((await s.execute(stmt)).all())

    await run()
    first = await rows()
    await run()
    second = await rows()
    assert [a.first_seen_at for a, _ in first] == [a.first_seen_at for a, _ in second]
    assert all(b.fetched_at >= a.fetched_at for (a, _), (b, _) in zip(first, second, strict=True))
    # matchs de 2024 ingérés aujourd'hui : vus après le coup d'envoi, donc estimés à -2 h
    for absence, kickoff in second:
        assert absence.availability == "estimated"
        assert absence.available_at_estimated == kickoff - timedelta(hours=2)


async def test_absence_type_change_is_dated_and_team_is_frozen(teams: AsyncEngine) -> None:
    await _load_fixtures(teams, load("fixtures_39_2024.json"))
    body = load("injuries_39_2024.json")

    async def run(payload: dict[str, Any]) -> None:
        async with async_sessionmaker(teams)() as s, s.begin():
            resolver = await TeamResolver.load(s, "api_sports")
            await ingest_injuries(s, payload, resolver)

    await run(body)
    async with async_sessionmaker(teams)() as s:
        before = {a.id: (a.type, a.first_type, a.type_since, a.team_id) for a in
                  (await s.execute(select(Absence))).scalars()}  # fmt: skip
    changed = json.loads(json.dumps(body))
    for item in changed["response"]:
        item["player"]["type"] = (
            "Missing Fixture" if item["player"].get("type") == "Questionable" else "Questionable"
        )
    await run(changed)
    async with async_sessionmaker(teams)() as s:
        after = {a.id: (a.type, a.first_type, a.type_since, a.team_id) for a in
                 (await s.execute(select(Absence))).scalars()}  # fmt: skip
    for pk, (type_, first, since, team) in after.items():
        old_type, old_first, old_since, old_team = before[pk]
        assert type_ != old_type and first == old_first == old_type  # premier type conservé
        assert since > old_since and team == old_team
