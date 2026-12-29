"""Routes publiques en lecture : `/v1`.

Chaque réponse est `{"meta": {"mode", "now"}, "data": ...}` (plus `page` pour les listes).
La partie `data` est mise en cache (Redis ou mémoire) par mode, par « époque » d'horloge et par
URL ; `meta` est recalculé à chaque requête. L'ETag porte sur `data` seulement.
"""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_api import gating, queries, schemas
from statpulse_api.auth import Viewer, viewer_dep
from statpulse_api.runtime import (
    app_time,
    cache_get,
    cache_key,
    cache_set,
    json_response,
    rate_limit,
    runtime,
    session_dep,
)
from statpulse_core import reference
from statpulse_ingest.logos import TEAM_LOGOS_FLAG

router = APIRouter(prefix="/v1", dependencies=[Depends(rate_limit)])
Session = Annotated[AsyncSession, Depends(session_dep)]
Reader = Annotated[Viewer, Depends(viewer_dep)]
MAX_LIMIT = 200
LONG_TTL = 3600

NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"description": "Introuvable"}}


def _dump(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [_dump(v) for v in value]
    return value


async def serve(
    request: Request,
    response: Response,
    session: AsyncSession,
    produce: Callable[[datetime], Awaitable[dict[str, Any]]],
    *,
    params: dict[str, Any] | Callable[[datetime], dict[str, Any]] | None = None,
    ttl: int | None = None,
    viewer: Viewer | None = None,
    gate: Callable[[dict[str, Any], Viewer], dict[str, Any]] | None = None,
) -> Response:
    """Calcule (ou relit du cache) `data`, ajoute `meta`, pose ETag et Cache-Control.

    `params` : paramètres validés (ou fonction de l'heure de l'app) qui forment la clé de cache.
    `ttl` : durée propre à la route ; `API_CACHE_TTL_SECONDS=0` coupe le cache partout.
    """
    rt = runtime(request)
    t = await app_time(session, rt.mode)
    default = rt.settings.api_cache_ttl_seconds
    ttl = 0 if default <= 0 else default if ttl is None else ttl
    resolved = params(t.now) if callable(params) else params or {}
    key = cache_key(rt.mode, t.epoch, request.url.path, resolved)
    cached = await cache_get(rt.store, key) if ttl > 0 else None
    if cached is not None:  # « <ttl>|<json de data/page> »
        raw_ttl, _, fragment = cached.partition(b"|")
        ttl = int(raw_ttl)
    else:
        parts = await produce(t.now)
        if ttl > 0:
            ttl = int(parts.pop("_ttl", ttl))
        parts.pop("_ttl", None)
        fragment = json.dumps(
            {k: _dump(v) for k, v in parts.items()}, ensure_ascii=False, separators=(",", ":")
        ).encode()
        if ttl > 0:
            await cache_set(rt.store, key, str(ttl).encode() + b"|" + fragment, ttl)
    if gate is not None:  # masquage propre au lecteur, après le cache commun
        gated = gate(json.loads(fragment), viewer or Viewer(None, False))
        fragment = json.dumps(gated, ensure_ascii=False, separators=(",", ":")).encode()
    meta = schemas.Meta(mode=rt.mode, now=t.now).model_dump_json().encode()
    body = b'{"meta":' + meta + b"," + fragment[1:]
    headers = {k: v for k, v in response.headers.items() if k.lower().startswith("x-ratelimit")}
    return json_response(request, body, fragment, max(ttl, 0), headers)


def _tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(422, f"fuseau horaire inconnu : {name}") from exc


@router.get(
    "/competitions",
    response_model=schemas.Envelope[list[schemas.Competition]],
    operation_id="listCompetitions",
    tags=["référentiel"],
)
async def list_competitions(request: Request, response: Response, session: Session) -> Response:
    """Compétitions couvertes."""

    async def produce(now: datetime) -> dict[str, Any]:
        return {"data": await queries.competitions(session)}

    return await serve(request, response, session, produce, ttl=LONG_TTL)


@router.get(
    "/fixtures",
    response_model=schemas.PagedEnvelope[schemas.FixtureSummary],
    operation_id="listFixtures",
    tags=["matchs"],
)
async def list_fixtures(
    request: Request,
    response: Response,
    session: Session,
    viewer: Reader,
    day: Annotated[
        date | None,
        Query(
            alias="date", description="Jour (AAAA-MM-JJ) dans le fuseau `tz` ; défaut : aujourd'hui"
        ),
    ] = None,
    competition: Annotated[int | None, Query(description="Identifiant de compétition")] = None,
    tz: Annotated[str, Query(description="Fuseau IANA de l'utilisateur, ex. Europe/Paris")] = "UTC",
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 50,
) -> Response:
    """Matchs d'un jour, avec le résumé du pronostic publié (s'il existe)."""
    zone = _tz(tz)

    def wanted(now: datetime) -> date:
        return day or now.astimezone(zone).date()

    def params(now: datetime) -> dict[str, Any]:
        return {
            "date": wanted(now).isoformat(),
            "competition": competition,
            "tz": tz,
            "offset": offset,
            "limit": limit,
        }

    async def produce(now: datetime) -> dict[str, Any]:
        page = await queries.fixtures(
            session,
            now,
            runtime(request).mode,
            day=wanted(now),
            tz=zone,
            competition_id=competition,
            offset=offset,
            limit=limit,
        )
        following = offset + limit
        return {
            "page": schemas.Page(
                offset=offset,
                limit=limit,
                total=page.total,
                next_offset=following if following < page.total else None,
            ),
            "data": page.items,
        }

    return await serve(
        request, response, session, produce, params=params, viewer=viewer, gate=gating.fixtures
    )


@router.get(
    "/fixtures/days",
    response_model=schemas.Envelope[list[schemas.FixtureDay]],
    operation_id="listFixtureDays",
    tags=["matchs"],
)
async def list_fixture_days(
    request: Request,
    response: Response,
    session: Session,
    start: Annotated[date, Query(alias="from", description="Premier jour (AAAA-MM-JJ), inclus")],
    end: Annotated[date, Query(alias="to", description="Dernier jour (AAAA-MM-JJ), inclus")],
    competition: Annotated[int | None, Query(description="Identifiant de compétition")] = None,
    tz: Annotated[str, Query(description="Fuseau IANA de l'utilisateur, ex. Europe/Paris")] = "UTC",
) -> Response:
    """Jours qui comptent au moins un match (calendrier de l'app), 62 jours au plus."""
    zone = _tz(tz)
    span = (end - start).days + 1
    if not 1 <= span <= queries.MAX_DAYS_RANGE:
        raise HTTPException(
            422, f"période invalide : de 1 à {queries.MAX_DAYS_RANGE} jours, « from » avant « to »"
        )

    async def produce(now: datetime) -> dict[str, Any]:
        days = await queries.fixture_days(
            session, start=start, end=end, tz=zone, competition_id=competition
        )
        return {"data": days}

    return await serve(
        request,
        response,
        session,
        produce,
        params={
            "from": start.isoformat(),
            "to": end.isoformat(),
            "tz": tz,
            "competition": competition,
        },
        ttl=300,
    )


# déclaré après /fixtures/days : « days » n'est pas un identifiant de match
FixtureId = Annotated[int, Path(ge=1)]


@router.get(
    "/fixtures/{fixture_id}",
    response_model=schemas.Envelope[schemas.FixtureDetail],
    operation_id="getFixture",
    tags=["matchs"],
    responses=NOT_FOUND,
)
async def get_fixture(
    request: Request, response: Response, session: Session, viewer: Reader, fixture_id: FixtureId
) -> Response:
    """Fiche d'un match : forme des deux équipes et absences connues à l'heure de l'app."""
    mode = runtime(request).mode

    async def produce(now: datetime) -> dict[str, Any]:
        detail = await queries.fixture_detail(session, fixture_id, now, mode)
        if detail is None:
            raise HTTPException(404, "match introuvable")
        return {"data": detail}

    return await serve(request, response, session, produce, viewer=viewer, gate=gating.fixtures)


@router.get(
    "/fixtures/{fixture_id}/prediction",
    response_model=schemas.Envelope[schemas.Prediction],
    operation_id="getFixturePrediction",
    tags=["matchs"],
    responses=NOT_FOUND,
)
async def get_prediction(
    request: Request, response: Response, session: Session, viewer: Reader, fixture_id: FixtureId
) -> Response:
    """Dernier pronostic publié dans le journal pour ce match (404 s'il n'y en a pas)."""

    async def produce(now: datetime) -> dict[str, Any]:
        found = await queries.prediction(session, fixture_id, now)
        if found is None:
            raise HTTPException(404, "aucun pronostic publié pour ce match")
        return {"data": found}

    return await serve(request, response, session, produce, viewer=viewer, gate=gating.prediction)


@router.get(
    "/track-record",
    response_model=schemas.Envelope[schemas.TrackRecord],
    operation_id="getTrackRecord",
    tags=["track record"],
)
async def get_track_record(request: Request, response: Response, session: Session) -> Response:
    """Résultats des pronostics publiés avant match et réglés (rejeux exclus)."""

    async def produce(now: datetime) -> dict[str, Any]:
        return {"data": await queries.track_record(session, now)}

    return await serve(request, response, session, produce, ttl=300)


LINEUPS_FLAG = "official_lineups_available"


@router.get(
    "/config",
    response_model=schemas.Envelope[schemas.AppConfig],
    operation_id="getAppConfig",
    tags=["configuration"],
)
async def get_app_config(
    request: Request,
    response: Response,
    session: Session,
    platform: Annotated[Literal["ios", "android", "web"] | None, Query()] = None,
    country: Annotated[str | None, Query(pattern="^[A-Z]{2}$")] = None,
) -> Response:
    """Drapeaux d'affichage. Les compositions officielles ne sont jamais annoncées en démo."""
    mode = runtime(request).mode

    async def produce(now: datetime) -> dict[str, Any]:
        lineups = mode == "normal" and await queries.flag_enabled(
            session, LINEUPS_FLAG, country=country, platform=platform
        )
        logos = await queries.flag_enabled(
            session, TEAM_LOGOS_FLAG, country=country, platform=platform
        )
        launch = list(runtime(request).settings.launch_country_list)
        return {
            "data": schemas.AppConfig(
                official_lineups=lineups, team_logos=logos, launch_countries=launch
            )
        }

    return await serve(
        request,
        response,
        session,
        produce,
        params={"platform": platform, "country": country},
        ttl=300,
    )


@router.get(
    "/track-record/backtest",
    response_model=schemas.Envelope[schemas.Backtest],
    operation_id="getBacktest",
    tags=["track record"],
)
async def get_backtest(request: Request, response: Response, session: Session) -> Response:
    """Backtest du prototype (`data/reference/backtest_reference.json`), distinct du track
    record réel : résultats sur des saisons passées, pas des pronostics publiés à l'avance."""

    async def produce(now: datetime) -> dict[str, Any]:
        # tel quel : validé contre le schéma, puis renvoyé avec les clés exactes du fichier
        checked = schemas.Backtest.model_validate(reference.backtest_reference())
        return {"data": checked.model_dump(mode="json", by_alias=True, exclude_unset=True)}

    return await serve(
        request,
        response,
        session,
        produce,
        params={"ref": reference.reference_version()},
        ttl=LONG_TTL,
    )


@router.get(
    "/ledger/days",
    response_model=schemas.Envelope[schemas.LedgerDays],
    operation_id="listLedgerDays",
    tags=["journal"],
)
async def list_ledger_days(
    request: Request,
    response: Response,
    session: Session,
    limit: Annotated[int, Query(ge=1, le=60)] = 14,
) -> Response:
    """Derniers jours (UTC) scellés à l'heure de l'app, avec leur publication externe."""

    async def produce(now: datetime) -> dict[str, Any]:
        rt = runtime(request)
        days = await queries.ledger_days(session, now, rt.mode, limit)
        repo = rt.settings.ledger_publish_repo.strip() if rt.mode == "normal" else ""
        # même contrôle que la publication (propriétaire/dépôt), sinon pas de lien
        owner, _, name = repo.partition("/")
        url = f"https://github.com/{repo}" if owner and name and "/" not in name else None
        ttl = min(60, rt.settings.api_cache_ttl_seconds)
        return {"data": schemas.LedgerDays(days=days, repository=url), "_ttl": ttl}

    return await serve(request, response, session, produce, params={"limit": limit})


@router.get(
    "/ledger/days/{day}",
    response_model=schemas.Envelope[schemas.LedgerDay],
    operation_id="getLedgerDay",
    tags=["journal"],
    responses=NOT_FOUND,
)
async def get_ledger_day(
    request: Request, response: Response, session: Session, day: date
) -> Response:
    """Hash de clôture d'un jour (UTC) du journal, et nombre de lignes écrites ce jour-là."""

    async def produce(now: datetime) -> dict[str, Any]:
        if day > now.astimezone(UTC).date():
            raise HTTPException(404, "jour dans le futur")
        mode = runtime(request).mode
        found = await queries.ledger_day(session, day, now, mode)
        # scellé mais pas encore publié (00:05 -> 00:20, ou publication en pause) : TTL court
        final = found.sealed and (found.published is not None or mode == "demo")
        return {"data": found, "_ttl": LONG_TTL if final else 60}

    return await serve(request, response, session, produce)


@router.get(
    "/ledger/days/{day}/entries",
    response_model=schemas.Envelope[schemas.LedgerDayEntries],
    operation_id="getLedgerDayEntries",
    tags=["journal"],
    responses=NOT_FOUND,
)
async def get_ledger_day_entries(
    request: Request,
    response: Response,
    session: Session,
    day: date,
    after_seq: Annotated[int | None, Query(ge=0)] = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 500,
) -> Response:
    """Lignes d'un jour scellé, telles qu'elles sont hachées : n'importe qui peut recalculer la
    chaîne (script `verify_ledger.py` du site) et la comparer au hash publié du jour."""

    async def produce(now: datetime) -> dict[str, Any]:
        found = await queries.ledger_day_entries(
            session, day, now, runtime(request).mode, after_seq=after_seq, limit=limit
        )
        if found is None:
            raise HTTPException(404, "jour non scellé ou page hors du jour")
        return {"data": found, "_ttl": LONG_TTL}  # un jour scellé ne change plus

    return await serve(
        request, response, session, produce, params={"after_seq": after_seq, "limit": limit}
    )
