"""Orchestration : appelle le fournisseur, normalise, trace dans `job_runs`.

Chaque fonction ouvre sa propre transaction et écrit une ligne `job_runs`. Les réponses
sont mises en cache par le provider : rejouer une synchronisation déjà faite ne consomme
aucune requête, ce qui permet à `backfill` de reprendre là où il s'est arrêté.
"""

import asyncio
import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from datetime import UTC, date, timedelta
from typing import Any

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core import clock
from statpulse_core.models import Fixture, FixtureDetail, Season, TeamAlias
from statpulse_ingest.jobs import track_job
from statpulse_ingest.normalize import (
    FINISHED,
    PROVIDER,
    competition_id,
    covers,
    ingest_fixture_details,
    ingest_fixtures,
    ingest_injuries,
    ingest_league_seasons,
    ingest_odds,
    ingest_players,
    ingest_teams,
    season_coverage,
    upsert_competition,
)
from statpulse_ingest.resolver import TeamResolver
from statpulse_providers import (
    ApiSportsProvider,
    NetworkFailure,
    Plan,
    ProviderError,
    QuotaExceeded,
    RateLimited,
)
from statpulse_providers.config import (
    API_SPORTS_COMPETITIONS,
    FIXTURES_IDS_BATCH,
    ODDS_BET_MATCH_WINNER,
    PRO_FIRST_SEASON,
    api_sports_season,
    season_start,
)

log = logging.getLogger("statpulse.ingest")

Sessions = async_sessionmaker[AsyncSession]

RATE_LIMIT_WAIT = 61.0  # limite par minute (plan gratuit : 10 requêtes/min)
RATE_LIMIT_ATTEMPTS = 3
# Matchs du jour : rafraîchis au plus toutes les heures ; une saison passée ne change plus.
TODAY_MAX_AGE = timedelta(hours=1)


def _config(api_sports_id: int):  # type: ignore[no-untyped-def]
    for c in API_SPORTS_COMPETITIONS:
        if c.api_sports_id == api_sports_id:
            return c
    raise ValueError(f"compétition {api_sports_id} absente de la configuration")


async def _with_rate_limit[T](
    call: Callable[[], Awaitable[T]],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> T:
    """Attend la minute suivante si la limite par minute est atteinte, puis réessaie."""
    for attempt in range(RATE_LIMIT_ATTEMPTS):
        try:
            return await call()
        except RateLimited:
            if attempt == RATE_LIMIT_ATTEMPTS - 1:
                raise
            log.warning("limite par minute atteinte : attente de %s s", RATE_LIMIT_WAIT)
            await sleep(RATE_LIMIT_WAIT)
    raise AssertionError("inatteignable")


async def _team_pages(
    provider: ApiSportsProvider,
    team: int,
    season: int,
    sleep: Callable[[float], Awaitable[None]],
    max_age: timedelta | None = None,
) -> list[dict[str, Any]]:
    return await _with_rate_limit(
        lambda: provider.players_all(team=team, season=season, max_age=max_age), sleep
    )


async def _not_covered(sessions: Sessions, competition: int, season: int, what: str) -> bool:
    """Vrai si `/leagues` dit explicitement que le fournisseur ne couvre pas `what` cette saison."""
    async with sessions() as session:
        return covers(await season_coverage(session, competition, season), what) is False


def _skip(info: dict[str, Any], reason: str) -> dict[str, Any]:
    info.update(status="skipped", reason=reason)
    return info


async def sync_reference(
    sessions: Sessions,
    provider: ApiSportsProvider,
    competition: int,
    season: int,
    *,
    max_age: timedelta | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    """Compétition, saisons (`/leagues`) et équipes (`/teams`) d'une compétition-saison."""
    async with track_job(
        sessions, "sync_reference", {"competition": competition, "season": season}
    ) as info:
        leagues = await _with_rate_limit(
            lambda: provider.leagues(league=competition, max_age=max_age), sleep
        )
        teams = await _with_rate_limit(
            lambda: provider.teams(league=competition, season=season, max_age=max_age), sleep
        )
        async with sessions() as session, session.begin():
            comp_id = await upsert_competition(session, _config(competition))
            counts = await ingest_league_seasons(session, comp_id, leagues)
            resolver = await TeamResolver.load(session, PROVIDER)
            counts += await ingest_teams(session, teams, resolver, competition)
        info.update(counts)
    return info


async def sync_fixtures(
    sessions: Sessions,
    provider: ApiSportsProvider,
    competition: int,
    season: int,
    *,
    max_age: timedelta | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    async with track_job(
        sessions, "sync_fixtures", {"competition": competition, "season": season}
    ) as info:
        body = await _with_rate_limit(
            lambda: provider.fixtures(league=competition, season=season, max_age=max_age), sleep
        )
        async with sessions() as session, session.begin():
            comp_id = await upsert_competition(session, _config(competition))
            assert comp_id is not None
            resolver = await TeamResolver.load(session, PROVIDER)
            info.update(await ingest_fixtures(session, body, resolver))
    return info


async def sync_fixtures_by_date(
    sessions: Sessions,
    provider: ApiSportsProvider,
    day: date,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    """Matchs d'un jour (toutes compétitions suivies). Rafraîchi au plus toutes les heures."""
    async with track_job(sessions, "sync_fixtures_by_date", {"date": day.isoformat()}) as info:
        body = await _with_rate_limit(
            lambda: provider.fixtures(on_date=day, max_age=TODAY_MAX_AGE), sleep
        )
        followed = {c.api_sports_id for c in API_SPORTS_COMPETITIONS}
        body = {
            **body,
            "response": [i for i in body.get("response") or [] if i["league"]["id"] in followed],
        }
        async with sessions() as session, session.begin():
            for config in API_SPORTS_COMPETITIONS:
                await upsert_competition(session, config)
            resolver = await TeamResolver.load(session, PROVIDER)
            info.update(await ingest_fixtures(session, body, resolver))
    return info


async def sync_injuries(
    sessions: Sessions,
    provider: ApiSportsProvider,
    competition: int,
    season: int,
    *,
    max_age: timedelta | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    async with track_job(
        sessions, "sync_injuries", {"competition": competition, "season": season}
    ) as info:
        if await _not_covered(sessions, competition, season, "injuries"):
            return _skip(info, "absences non couvertes par le fournisseur pour cette saison")
        body = await _with_rate_limit(
            lambda: provider.injuries(league=competition, season=season, max_age=max_age), sleep
        )
        async with sessions() as session, session.begin():
            resolver = await TeamResolver.load(session, PROVIDER)
            info.update(await ingest_injuries(session, body, resolver))
    return info


async def sync_player_stats(
    sessions: Sessions,
    provider: ApiSportsProvider,
    competition: int,
    season: int,
    *,
    max_age: timedelta | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    """Statistiques joueurs, équipe par équipe (le plan gratuit n'accepte pas la ligue)."""
    async with track_job(
        sessions, "sync_player_stats", {"competition": competition, "season": season}
    ) as info:
        if await _not_covered(sessions, competition, season, "players"):
            return _skip(info, "statistiques joueurs non couvertes pour cette saison")
        async with sessions() as session:
            comp_id = await competition_id(session, competition)
            external_ids = (
                (
                    await session.execute(
                        select(TeamAlias.external_id)
                        .join(
                            Fixture,
                            (Fixture.home_team_id == TeamAlias.team_id)
                            | (Fixture.away_team_id == TeamAlias.team_id),
                        )
                        .join(Season, Season.id == Fixture.season_id)
                        .where(
                            TeamAlias.provider == PROVIDER,
                            TeamAlias.external_id.is_not(None),
                            Season.competition_id == comp_id,
                            Season.year == season,
                        )
                        .distinct()
                    )
                )
                .scalars()
                .all()
            )
        counts: Counter[str] = Counter()
        done = 0
        for ext in sorted(e for e in external_ids if e is not None):
            pages = await _team_pages(provider, int(ext), season, sleep, max_age)
            async with sessions() as session, session.begin():
                resolver = await TeamResolver.load(session, PROVIDER)
                for page in pages:
                    counts += await ingest_players(session, page, resolver)
            done += 1
        counts["teams_processed"] = done
        info.update(counts)
    return info


def _batches(items: Sequence[int], size: int = FIXTURES_IDS_BATCH) -> list[list[int]]:
    return [list(items[i : i + size]) for i in range(0, len(items), size)]


# Deux lectures manquées d'affilée (match absent de la réponse, ou pas terminé chez le
# fournisseur alors qu'il l'est en base) : plus redemandé.
MAX_MISSING_READS = 2
# Un match déjà lu (avant sa fin, ou absent de la réponse) est redemandé au fournisseur : un lot
# de mêmes ids a la même clé de cache, et la réponse en cache est celle qui l'a laissé incomplet.
REREAD_MAX_AGE = timedelta(0)


async def _pending(session: AsyncSession, competition: int, season: int) -> list[tuple[int, bool]]:
    """(id API-Sports, détail déjà lu) des matchs terminés sans détail lu après leur fin."""
    comp_id = await competition_id(session, competition)
    if comp_id is None:
        return []
    stmt = (
        select(Fixture.api_sports_id, FixtureDetail.fixture_id.is_not(None))
        .join(Season, Season.id == Fixture.season_id)
        .outerjoin(FixtureDetail, FixtureDetail.fixture_id == Fixture.id)
        .where(
            Season.competition_id == comp_id,
            Season.year == season,
            Fixture.status.in_(sorted(FINISHED)),
            or_(
                FixtureDetail.fixture_id.is_(None),
                # lu avant la fin, ou lecture manquée : relu, mais jamais sans fin
                and_(
                    or_(
                        FixtureDetail.fixture_status.not_in(sorted(FINISHED)),
                        FixtureDetail.missing_reads > 0,
                    ),
                    FixtureDetail.missing_reads < MAX_MISSING_READS,
                ),
            ),
        )
        .order_by(Fixture.kickoff_at, Fixture.api_sports_id)
    )
    return [(int(api_id), bool(read)) for api_id, read in (await session.execute(stmt)).all()]


async def pending_details(session: AsyncSession, competition: int, season: int) -> list[int]:
    """Ids API-Sports des matchs terminés de la saison sans détail lu après leur fin.

    Un match absent d'une réponse (réponse tronquée ?), ou que le fournisseur ne donne plus
    terminé, est redemandé une fois au passage suivant, puis plus jamais. Du plus ancien au plus
    récent : après une coupure, la reprise refait les mêmes lots.
    """
    return [api_id for api_id, _ in await _pending(session, competition, season)]


async def fetch_details(
    sessions: Sessions,
    provider: ApiSportsProvider,
    api_ids: Sequence[int],
    counts: Counter[str],
    *,
    max_age: timedelta | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Détail de ces matchs par lots de 20 (`ids`), une transaction par lot.

    `counts` est complété lot après lot : un quota atteint en cours de route laisse le compte de
    ce qui a été écrit.
    """
    for batch in _batches(api_ids):
        body = await _with_rate_limit(
            lambda batch=batch: provider.fixtures(ids=batch, max_age=max_age),  # type: ignore[misc]
            sleep,
        )
        async with sessions() as session, session.begin():
            resolver = await TeamResolver.load(session, PROVIDER)
            counts.update(await ingest_fixture_details(session, body, resolver, requested=batch))
        counts["batches"] += 1


async def sync_fixture_details(
    sessions: Sessions,
    provider: ApiSportsProvider,
    competition: int,
    season: int,
    *,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    """Détail des matchs terminés (plan Pro) : tirs cadrés, compositions, stats joueurs par match.

    Une coupure ou le quota ne perdent rien de ce qui est écrit, et la reprise ne redemande que
    les matchs sans détail. Ceux déjà lus (avant leur fin, ou absents d'une réponse) sont
    redemandés au fournisseur, jamais relus du cache. Plan gratuit, ou saison que le fournisseur
    ne couvre pas : rien.
    """
    async with track_job(
        sessions, "sync_fixture_details", {"competition": competition, "season": season}
    ) as info:
        if provider.plan is Plan.FREE:
            return _skip(info, "plan gratuit : le détail des matchs (ids) n'est pas accessible")
        if await _not_covered(sessions, competition, season, "details"):
            return _skip(info, "détail des matchs non couvert par le fournisseur pour cette saison")
        async with sessions() as session:
            pending = await _pending(session, competition, season)
        first = [api_id for api_id, read in pending if not read]
        again = [api_id for api_id, read in pending if read]
        info.update(pending=len(pending), reread=len(again))
        counts: Counter[str] = Counter()
        try:
            await fetch_details(sessions, provider, first, counts, sleep=sleep)
            await fetch_details(
                sessions, provider, again, counts, max_age=REREAD_MAX_AGE, sleep=sleep
            )
        finally:
            info.update(counts)
    return info


async def snapshot_odds(
    sessions: Sessions,
    provider: ApiSportsProvider,
    api_ids: Sequence[int],
    *,
    max_age: timedelta,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    """Cotes 1N2 de ces matchs (une requête par match), pour le CLV interne : jamais affichées.

    `max_age` : une réponse en cache plus récente est reprise sans requête. Chaque relevé porte
    l'heure à laquelle la réponse a été reçue du fournisseur, pas celle de la lecture : relire
    une réponse en cache n'écrit donc pas un second relevé. Une réponse vide (cotes pas encore
    ouvertes) n'écrit rien. Une erreur sur un match est comptée (`errors`) sans arrêter les
    suivants, sauf fournisseur injoignable ; le quota arrête la tâche après le dernier match
    écrit. `read` : matchs lus, dont `received` reçus du fournisseur pendant ce passage et
    `cached` repris du cache (une panne ne se voit qu'aux premiers).
    """
    async with track_job(sessions, "snapshot_odds", {"fixtures": len(api_ids)}) as info:
        counts: Counter[str] = Counter()
        try:
            for api_id in api_ids:
                params = provider.odds_params(api_id, ODDS_BET_MATCH_WINNER)
                before = await provider.fetched_at("/odds", params)
                try:
                    body = await _with_rate_limit(
                        lambda api_id=api_id: provider.odds(  # type: ignore[misc]
                            fixture=api_id, bet=ODDS_BET_MATCH_WINNER, max_age=max_age
                        ),
                        sleep,
                    )
                except QuotaExceeded:
                    raise
                except ProviderError as exc:
                    counts["errors"] += 1
                    info.setdefault("error", f"{api_id}: {exc}")
                    if isinstance(exc, NetworkFailure):
                        break  # fournisseur injoignable : les autres au passage suivant
                    continue
                received_at = await provider.fetched_at("/odds", params)
                # une réponse reçue pendant ce passage remplace la ligne du cache (autre heure)
                counts["received" if received_at != before else "cached"] += 1
                captured_at = received_at or clock.real_now()
                async with sessions() as session, session.begin():
                    counts.update(await ingest_odds(session, body, captured_at=captured_at))
                counts["read"] += 1
        finally:
            info.update(counts)
    return info


FREE_BACKFILL_SEASONS = (2024, 2023, 2022)  # plan gratuit : 2022 à 2024


def backfill_seasons(plan: Plan, today: date | None = None) -> tuple[int, ...]:
    """Saisons du backfill complet, la plus récente d'abord.

    Plan gratuit : 2024, 2023 puis 2022. Plan Pro : de la saison en cours jusqu'à 2015-16.
    """
    if plan is Plan.FREE:
        return FREE_BACKFILL_SEASONS
    current = api_sports_season(today or clock.real_now().astimezone(UTC).date())
    return tuple(range(current, PRO_FIRST_SEASON - 1, -1))


def full_backfill_plan(plan: Plan = Plan.FREE, today: date | None = None) -> list[tuple[int, int]]:
    """Les 7 compétitions, la saison la plus récente d'abord (utile au moteur le plus tôt).

    À relancer jusqu'au bout : chaque étape terminée est en cache et ne coûte plus de requête ;
    la commande reprend là où le quota l'a arrêtée (plan gratuit : un passage par jour).
    """
    return [
        (c.api_sports_id, s) for s in backfill_seasons(plan, today) for c in API_SPORTS_COMPETITIONS
    ]


async def backfill(
    sessions: Sessions,
    provider: ApiSportsProvider,
    competitions: Sequence[int],
    seasons: Sequence[int],
    *,
    today: date | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    """Toutes les compétitions-saisons du produit `competitions x seasons`."""
    plan = [(c, s) for c in competitions for s in seasons]
    return await backfill_plan(sessions, provider, plan, today=today, sleep=sleep)


# Saison en cours : ses réponses vieillissent (matchs joués, reportés, effectifs). Au-delà de ces
# âges, le backfill les redemande. La saison précédente est relue une fois après sa fin (1er
# juillet), puis, comme les plus anciennes, qui ne changent plus, lue du cache.
CURRENT_SEASON_MAX_AGE: dict[str, timedelta] = {
    "reference": timedelta(hours=6),
    "fixtures": TODAY_MAX_AGE,
    "injuries": timedelta(hours=6),
    "player_stats": timedelta(days=3),
}


async def backfill_plan(
    sessions: Sessions,
    provider: ApiSportsProvider,
    plan: Sequence[tuple[int, int]],
    *,
    today: date | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, Any]:
    """Enchaîne référence, matchs, détail (plan Pro), absences et stats joueurs par saison.

    Si le quota est atteint, s'arrête proprement (statut `paused`) en indiquant l'étape où
    reprendre. Relancer la commande ignore ce qui est déjà en cache : aucune requête n'est
    consommée pour les étapes terminées des saisons passées. La saison en cours est relue
    au-delà de `CURRENT_SEASON_MAX_AGE`, pour ne jamais rejouer une réponse périmée ; la
    précédente, une fois après sa fin (sa dernière lecture peut dater d'avant ses derniers
    matchs, reports et décisions). Ce que le fournisseur ne couvre pas pour une saison
    (`/leagues`) est sauté sans appel.
    """
    current = api_sports_season(today or clock.real_now().astimezone(UTC).date())
    # une réponse de la saison précédente lue avant sa fin est redemandée
    since_end = max(clock.real_now() - season_start(current), timedelta(0))
    steps: tuple[tuple[str, Callable[..., Awaitable[dict[str, Any]]]], ...] = (
        ("reference", sync_reference),
        ("fixtures", sync_fixtures),
        ("details", sync_fixture_details),
        ("injuries", sync_injuries),
        ("player_stats", sync_player_stats),
    )
    async with track_job(sessions, "backfill", {"plan": [list(p) for p in plan]}) as info:
        completed: list[str] = []
        for competition, season in plan:
            for name, step in steps:
                label = f"{competition}/{season}/{name}"
                fresh: dict[str, Any] = {}
                if season >= current and name in CURRENT_SEASON_MAX_AGE:
                    fresh["max_age"] = CURRENT_SEASON_MAX_AGE[name]
                elif season == current - 1 and name in CURRENT_SEASON_MAX_AGE:
                    fresh["max_age"] = since_end
                try:
                    await step(sessions, provider, competition, season, sleep=sleep, **fresh)
                except QuotaExceeded as exc:
                    info.update(status="paused", next=label, reason=str(exc), completed=completed)
                    log.warning("backfill en pause (quota) avant %s", label)
                    return info
                completed.append(label)
        info["completed"] = completed
    return info
