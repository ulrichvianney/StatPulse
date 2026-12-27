"""Cotes 1N2 d'avant-match (CLV interne, jamais affichées).

Réponses `/odds` construites ici, synthétiques (aucune donnée fournisseur réelle).
"""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx
import respx
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from statpulse_core.models import OddsSnapshot
from statpulse_ingest.normalize import ingest_fixtures, ingest_odds, upsert_competition
from statpulse_ingest.resolver import TeamResolver
from statpulse_ingest.sync import snapshot_odds
from statpulse_providers import ApiSportsProvider, Plan, QuotaGuard, RawPayloadStore
from statpulse_providers.config import API_SPORTS_COMPETITIONS

BASE = "https://v3.football.api-sports.io"
FIXTURES_DIR = Path(__file__).parent / "fixtures"
AT = datetime(2024, 8, 31, 18, tzinfo=UTC)


def odds_body(
    api_id: int,
    bookmakers: list[tuple[str, list[str]]],
    *,
    update: str | None = "2024-08-31T15:00:00+00:00",
    bet: int = 1,
) -> dict[str, Any]:
    """Une réponse `/odds?fixture=…&bet=1` : un match, des bookmakers, Home / Draw / Away."""
    return {
        "get": "odds",
        "errors": [],
        "results": 1,
        "response": [
            {
                "fixture": {"id": api_id},
                "update": update,
                "bookmakers": [
                    {
                        "id": i + 1,
                        "name": name,
                        "bets": [
                            {
                                "id": bet,
                                "name": "Match Winner",
                                "values": [
                                    {"value": v, "odd": o}
                                    for v, o in zip(("Home", "Draw", "Away"), odds, strict=True)
                                ],
                            }
                        ],
                    }
                    for i, (name, odds) in enumerate(bookmakers)
                ],
            }
        ],
    }


async def _fixtures(engine: AsyncEngine) -> None:
    """Les matchs 900001 à 900004 du jeu synthétique (900004 à venir)."""
    body = json.loads((FIXTURES_DIR / "fixtures_39_2024.json").read_text(encoding="utf-8"))
    async with async_sessionmaker(engine)() as s, s.begin():
        await upsert_competition(s, API_SPORTS_COMPETITIONS[0])
        await ingest_fixtures(s, body, await TeamResolver.load(s, "api_sports"))


async def _odds(engine: AsyncEngine, body: dict[str, Any], at: datetime) -> dict[str, int]:
    async with async_sessionmaker(engine)() as s, s.begin():
        return dict(await ingest_odds(s, body, captured_at=at))


async def _rows(engine: AsyncEngine) -> list[OddsSnapshot]:
    async with async_sessionmaker(engine)() as s:
        return list((await s.execute(select(OddsSnapshot).order_by(OddsSnapshot.id))).scalars())


async def test_odds_are_kept_per_bookmaker_and_outcome_at_capture_time(
    teams: AsyncEngine,
) -> None:
    await _fixtures(teams)
    body = odds_body(
        900004, [("Cote A", ["2.10", "3.40", "3.60"]), ("Cote B", ["2.05", "3.50", "3.70"])]
    )
    assert (await _odds(teams, body, AT))["odds"] == 6
    await _odds(teams, body, AT)  # même relevé rejoué : rien en double
    rows = await _rows(teams)
    assert len(rows) == 6
    assert {(r.bookmaker, r.outcome, r.odd) for r in rows if r.bookmaker == "Cote A"} == {
        ("Cote A", "home", Decimal("2.100")),
        ("Cote A", "draw", Decimal("3.400")),
        ("Cote A", "away", Decimal("3.600")),
    }
    assert {r.market for r in rows} == {"1x2"}
    # heure du relevé (point-in-time) et heure de mise à jour chez le fournisseur, à part
    assert {r.captured_at for r in rows} == {AT}
    assert {r.provider_updated_at for r in rows} == {datetime(2024, 8, 31, 15, tzinfo=UTC)}

    await _odds(teams, body, AT + timedelta(hours=20))  # relevé suivant : nouvelles lignes
    assert len(await _rows(teams)) == 12


async def test_unusable_odds_are_skipped_and_counted(teams: AsyncEngine) -> None:
    await _fixtures(teams)
    body = odds_body(
        900004,
        [("Cote A", ["1.00", "abc", "3.60"]), ("", ["2.10", "3.40", "3.60"])],
        update="2024-08-31 15:00",  # sans fuseau : illisible, ignorée sans erreur
    )
    body["response"][0]["bookmakers"][0]["bets"][0]["values"].append({"value": "Other", "odd": "9"})
    other_market = odds_body(900004, [("Cote B", ["2.10", "3.40", "3.60"])], bet=5)
    unknown = odds_body(123456789, [("Cote A", ["2.10", "3.40", "3.60"])])
    counts = await _odds(teams, body, AT)
    assert (counts["odds"], counts["odds_skipped_value"], counts["odds_skipped_bookmaker"]) == (
        1,
        3,
        1,
    )
    assert (await _odds(teams, other_market, AT))["odds_skipped_bookmaker"] == 1
    assert (await _odds(teams, unknown, AT))["odds_skipped_unknown_fixture"] == 1
    [row] = await _rows(teams)
    assert (row.outcome, row.odd, row.provider_updated_at) == ("away", Decimal("3.600"), None)


async def test_odds_that_are_not_finite_numbers_are_skipped(teams: AsyncEngine) -> None:
    await _fixtures(teams)
    body = odds_body(900004, [("Cote A", ["NaN", "Infinity", "3.60"])])
    counts = await _odds(teams, body, AT)  # une comparaison avec NaN lèverait une exception
    assert (counts["odds"], counts["odds_skipped_value"]) == (1, 2)


def _provider(engine: AsyncEngine, **kw: Any) -> ApiSportsProvider:
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def no_sleep(_: float) -> None:
        return None

    return ApiSportsProvider(
        SecretStr("cle-de-test"),
        store=RawPayloadStore(sessions),
        quota=QuotaGuard(sessions, "api_sports", default_limit=7500),
        plan=Plan.PRO,
        http=httpx.AsyncClient(base_url=BASE),
        sleep=no_sleep,
        **kw,
    )


async def test_snapshot_from_the_cache_keeps_the_time_the_answer_was_received(
    teams: AsyncEngine,
) -> None:
    await _fixtures(teams)
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    provider = _provider(teams)
    body = odds_body(900004, [("Cote A", ["2.10", "3.40", "3.60"])])
    try:
        with respx.mock(base_url=BASE) as api:
            route = api.get("/odds").mock(return_value=httpx.Response(200, json=body))
            done = await snapshot_odds(sessions, provider, [900004], max_age=timedelta(hours=6))
            assert (done["read"], done["received"], done["odds"]) == (1, 1, 3)
            assert "cached" not in done
            assert route.calls[0].request.url.params["bet"] == "1"
            received = await provider.fetched_at("/odds", provider.odds_params(900004, 1))
            again = await snapshot_odds(sessions, provider, [900004], max_age=timedelta(hours=6))
            assert route.call_count == 1  # réponse récente : reprise du cache, sans requête
            assert (again["read"], again["cached"], "received" in again) == (1, 1, False)
            later = await snapshot_odds(sessions, provider, [900004], max_age=timedelta(0))
            assert route.call_count == 2  # relevé suivant : nouvelle réponse
            assert (later["received"], "cached" in later) == (1, False)
    finally:
        await provider.aclose()
    rows = await _rows(teams)
    # la réponse reprise du cache garde l'heure de sa réception : pas de second relevé déguisé
    assert len(rows) == 6
    times = sorted({r.captured_at for r in rows})
    assert len(times) == 2 and times[0] == received


async def test_a_failed_match_does_not_stop_the_others_but_an_outage_does(
    teams: AsyncEngine,
) -> None:
    await _fixtures(teams)
    sessions = async_sessionmaker(teams, expire_on_commit=False)
    provider = _provider(teams, retry_waits=())
    body = odds_body(900004, [("Cote A", ["2.10", "3.40", "3.60"])])

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.params["fixture"] == "900003":
            return httpx.Response(200, json={"errors": {"fixture": "inconnu"}, "response": []})
        return httpx.Response(200, json=body)

    try:
        with respx.mock(base_url=BASE) as api:
            route = api.get("/odds").mock(side_effect=answer)
            done = await snapshot_odds(
                sessions, provider, [900003, 900004], max_age=timedelta(hours=6)
            )
            assert (done["errors"], done["read"], done["received"], done["odds"]) == (1, 1, 1, 3)
            assert done["error"].startswith("900003: ")
            route.mock(side_effect=httpx.ConnectError("coupure"))
            cut = await snapshot_odds(sessions, provider, [900001, 900002], max_age=timedelta(0))
            # injoignable : les suivants attendent le passage suivant
            assert (cut["errors"], "read" in cut, route.call_count) == (1, False, 3)
    finally:
        await provider.aclose()
