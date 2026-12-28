"""Connecteur API-Sports (API-Football v3).

Pièges connus codés explicitement :
- une erreur métier revient en HTTP 200 avec `errors` non vide : jamais mise en cache ;
- plan gratuit : saisons 2022 à 2024, `page` limité à 3, `ids` de /fixtures refusé ;
- quota : réserve configurable, HTTP 429 et message « request ... limit » = quota atteint ;
- coupures réseau : nouvelles tentatives après 10 s, 30 s puis 60 s.
La clé n'est lue que dans l'en-tête de requête : jamais journalisée ni affichée. Les images
(logos) viennent d'un autre hôte, sans la clé.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Any

import httpx
from pydantic import SecretStr

from statpulse_providers.base import Provider
from statpulse_providers.cache import RawPayloadStore, has_errors, normalize_params
from statpulse_providers.config import (
    API_SPORTS_BASE_URL,
    API_SPORTS_MEDIA_URL,
    FIXTURES_IDS_BATCH,
    FREE_PLAN_MAX_PAGES,
    FREE_PLAN_SEASONS,
    LOGO_MAX_BYTES,
    TEAM_LOGO_PATH,
)
from statpulse_providers.errors import (
    ApiSportsError,
    NetworkFailure,
    PlanLimitError,
    ProviderError,
    QuotaExceeded,
    RateLimited,
)
from statpulse_providers.media import MediaFile, check_png
from statpulse_providers.quota import QuotaGuard

log = logging.getLogger("statpulse.providers.api_sports")

RETRY_WAITS = (10.0, 30.0, 60.0)


class Plan(StrEnum):
    FREE = "free"
    PRO = "pro"


@dataclass(frozen=True)
class AccountStatus:
    """État du compte lu dans /status. Ni le nom ni l'e-mail du titulaire n'y sont repris."""

    plan: Plan
    plan_name: str
    active: bool | None
    ends_at: str | None
    used_today: int | None
    limit_day: int | None


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _count(value: object) -> int | None:
    """Compteur de /status (nombre JSON ou texte) ; None s'il est absent ou illisible."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(str(value))
    except ValueError:
        return None


def _error_messages(errors: object) -> list[str]:
    if isinstance(errors, dict):
        return [f"{k}: {v}" for k, v in errors.items()]
    if isinstance(errors, list):
        return [str(e) for e in errors]
    return [str(errors)]


def _to_int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


class ApiSportsProvider(Provider):
    name = "api_sports"

    def __init__(
        self,
        api_key: SecretStr,
        *,
        store: RawPayloadStore,
        quota: QuotaGuard,
        plan: Plan = Plan.FREE,
        http: httpx.AsyncClient | None = None,
        media_http: httpx.AsyncClient | None = None,
        base_url: str = API_SPORTS_BASE_URL,
        media_url: str = API_SPORTS_MEDIA_URL,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        retry_waits: Sequence[float] = RETRY_WAITS,
        timeout: float = 30.0,
    ) -> None:
        self._key = api_key
        self._store = store
        self._quota = quota
        self.plan = plan
        self._http = http or httpx.AsyncClient(base_url=base_url, timeout=timeout)
        # hôte des images : jamais la clé, jamais de redirection suivie vers un autre hôte
        self._media = media_http or httpx.AsyncClient(
            base_url=media_url, timeout=timeout, follow_redirects=False
        )
        self._sleep = sleep
        self._retry_waits = tuple(retry_waits)

    def __repr__(self) -> str:  # la clé n'apparaît jamais
        return f"ApiSportsProvider(plan={self.plan.value})"

    async def aclose(self) -> None:
        await self._http.aclose()
        await self._media.aclose()

    # --- transport ------------------------------------------------------------------

    async def _request(self, endpoint: str, params: Mapping[str, str]) -> httpx.Response:
        """Un appel HTTP, retenté après 10 s, 30 s puis 60 s si la connexion est coupée."""
        last: Exception | None = None
        for attempt in range(len(self._retry_waits) + 1):
            try:
                return await self._http.get(
                    endpoint,
                    params=dict(params),
                    headers={"x-apisports-key": self._key.get_secret_value()},
                )
            except httpx.TransportError as exc:
                last = exc
                if attempt < len(self._retry_waits):
                    wait = self._retry_waits[attempt]
                    log.warning(
                        "api_sports %s : connexion coupée (%s), nouvel essai dans %s s",
                        endpoint,
                        type(exc).__name__,
                        wait,
                    )
                    await self._sleep(wait)
        raise NetworkFailure(
            f"api_sports {endpoint} : connexion coupée {len(self._retry_waits) + 1} fois"
            f" ({type(last).__name__})"
        )

    async def fetch(
        self,
        endpoint: str,
        params: Mapping[str, Any] | None = None,
        *,
        max_age: timedelta | None = None,
        use_cache: bool = True,
        counted: bool = True,
        check_quota: bool = True,
    ) -> dict[str, Any]:
        norm = normalize_params(params)
        if use_cache:
            cached = await self._store.get(self.name, endpoint, norm, max_age=max_age)
            if cached is not None:
                log.info("api_sports %s %s : cache", endpoint, norm)
                return cached

        if check_quota:
            await self._quota.ensure_available()
        response = await self._request(endpoint, norm)
        await self._quota.record_call(
            remaining=_to_int(response.headers.get("x-ratelimit-requests-remaining")),
            limit=_to_int(response.headers.get("x-ratelimit-requests-limit")),
            counted=counted,
        )
        log.info("api_sports %s %s : HTTP %s", endpoint, norm, response.status_code)

        if response.status_code == 429:
            await self._quota.mark_exhausted()
            raise QuotaExceeded("api_sports : HTTP 429 (quota ou limite atteinte)")
        if response.status_code != 200:
            raise ProviderError(f"api_sports {endpoint} : HTTP {response.status_code}")
        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderError(f"api_sports {endpoint} : réponse non JSON") from exc
        if not isinstance(body, dict):
            raise ProviderError(f"api_sports {endpoint} : réponse inattendue")

        if has_errors(body):  # HTTP 200 mais erreur métier : jamais mise en cache
            self._raise_for_errors(body["errors"])
        if use_cache:
            await self._store.put(self.name, endpoint, norm, body, response.status_code)
        return body

    @staticmethod
    def _raise_for_errors(errors: object) -> None:
        text = " ".join(_error_messages(errors)).lower()
        if "ratelimit" in text:  # limite par minute : réessayer plus tard
            raise RateLimited(f"api_sports : {text}")
        if "request" in text and "limit" in text:  # quota du jour
            raise QuotaExceeded(f"api_sports : {text}")
        raise ApiSportsError(errors)

    # --- plan et statut -------------------------------------------------------------

    async def status(self) -> dict[str, Any]:
        """État du compte : jamais en cache, ne consomme rien, et n'est pas bloqué par la réserve.

        C'est la source de vérité du quota restant : on la lit même quand notre compteur dit
        « épuisé », ce qui corrige un compteur local périmé.
        """
        return await self.fetch("/status", use_cache=False, counted=False, check_quota=False)

    async def detect_plan(self, body: dict[str, Any] | None = None) -> Plan:
        """Lit le plan réel via /status (ou la réponse déjà obtenue) et l'adopte.

        Tout plan payant donne accès à `ids` et à toutes les saisons ; un abonnement inactif
        compte comme le plan gratuit (le fournisseur refuserait sinon les appels du plan Pro).
        Un nom de plan absent ou vide ne prouve rien : le plan configuré est gardé.
        """
        body = body if body is not None else await self.status()
        subscription = _dict(_dict(body.get("response")).get("subscription"))
        raw = subscription.get("plan")
        plan_name = raw.strip().lower() if isinstance(raw, str) else ""
        if subscription.get("active") is False or "free" in plan_name:
            self.plan = Plan.FREE
        elif plan_name:
            self.plan = Plan.PRO
        return self.plan

    async def refresh_status(self) -> AccountStatus:
        """Lit /status, adopte le plan réel et relève le quota du jour (limite et consommé).

        Ne consomme aucune requête et n'est jamais bloqué par la réserve. La limite relevée
        remplace pour la journée UTC celle de la configuration (`API_SPORTS_DAILY_LIMIT`).
        """
        body = await self.status()
        configured = self.plan
        plan = await self.detect_plan(body)
        response = _dict(body.get("response"))
        subscription = _dict(response.get("subscription"))
        requests = _dict(response.get("requests"))
        used, limit = _count(requests.get("current")), _count(requests.get("limit_day"))
        if limit is not None:
            await self._quota.record_status(limit=limit, used=used)
        if plan is not configured:
            log.warning(
                "api_sports : plan configuré %s, plan réel %s (adopté)",
                configured.value,
                plan.value,
            )
        active = subscription.get("active")
        return AccountStatus(
            plan=plan,
            plan_name=str(subscription.get("plan") or "?"),
            active=active if isinstance(active, bool) else None,
            ends_at=str(subscription["end"]) if subscription.get("end") else None,
            used_today=used,
            limit_day=limit,
        )

    def _check_season(self, season: int | None) -> None:
        if self.plan is Plan.FREE and season is not None and season not in FREE_PLAN_SEASONS:
            first, last = FREE_PLAN_SEASONS[0], FREE_PLAN_SEASONS[-1]
            raise PlanLimitError(
                f"Plan gratuit : saisons {first} à {last} seulement (demandé : {season})"
            )

    # --- endpoints ------------------------------------------------------------------

    async def leagues(
        self,
        *,
        league: int | None = None,
        season: int | None = None,
        max_age: timedelta | None = None,
    ) -> dict[str, Any]:
        self._check_season(season)
        return await self.fetch("/leagues", {"id": league, "season": season}, max_age=max_age)

    async def teams(
        self, *, league: int, season: int, max_age: timedelta | None = None
    ) -> dict[str, Any]:
        self._check_season(season)
        return await self.fetch("/teams", {"league": league, "season": season}, max_age=max_age)

    async def fixtures(
        self,
        *,
        league: int | None = None,
        season: int | None = None,
        on_date: date | None = None,
        ids: Sequence[int] | None = None,
        max_age: timedelta | None = None,
    ) -> dict[str, Any]:
        """Matchs d'une compétition-saison, d'un jour, ou (plan Pro) d'une liste d'ids."""
        self._check_season(season)
        if ids is not None:
            if self.plan is Plan.FREE:
                raise PlanLimitError("Plan gratuit : le paramètre `ids` de /fixtures est refusé")
            if not 0 < len(ids) <= FIXTURES_IDS_BATCH:
                raise ValueError(f"`ids` doit contenir 1 à {FIXTURES_IDS_BATCH} matchs")
        return await self.fetch(
            "/fixtures",
            {
                "league": league,
                "season": season,
                "date": on_date.isoformat() if on_date else None,
                "ids": "-".join(str(i) for i in ids) if ids else None,
            },
            max_age=max_age,
        )

    async def injuries(
        self, *, league: int, season: int, max_age: timedelta | None = None
    ) -> dict[str, Any]:
        """Toutes les absences d'une compétition-saison en une requête."""
        self._check_season(season)
        return await self.fetch("/injuries", {"league": league, "season": season}, max_age=max_age)

    async def players(
        self, *, team: int, season: int, page: int = 1, max_age: timedelta | None = None
    ) -> dict[str, Any]:
        """Une page (20 joueurs) des statistiques d'une équipe. Par équipe, pas par ligue."""
        self._check_season(season)
        if self.plan is Plan.FREE and page > FREE_PLAN_MAX_PAGES:
            raise PlanLimitError(f"Plan gratuit : page ≤ {FREE_PLAN_MAX_PAGES} (demandé : {page})")
        return await self.fetch(
            "/players", {"team": team, "season": season, "page": page}, max_age=max_age
        )

    async def players_all(
        self, *, team: int, season: int, max_age: timedelta | None = None
    ) -> list[dict[str, Any]]:
        """Toutes les pages accessibles (3 au plus sur le plan gratuit)."""
        first = await self.players(team=team, season=season, page=1, max_age=max_age)
        pages = [first]
        total = int((first.get("paging") or {}).get("total", 1) or 1)
        if self.plan is Plan.FREE:
            total = min(total, FREE_PLAN_MAX_PAGES)
        for page in range(2, total + 1):
            pages.append(await self.players(team=team, season=season, page=page, max_age=max_age))
        return pages

    async def lineups(self, *, fixture: int) -> dict[str, Any]:
        return await self.fetch("/fixtures/lineups", {"fixture": fixture})

    async def odds(
        self,
        *,
        fixture: int,
        bet: int | None = None,
        page: int = 1,
        max_age: timedelta | None = None,
    ) -> dict[str, Any]:
        """Cotes d'avant-match d'un match (`bet` : un seul marché, ex. 1 = 1N2).

        Usage interne seulement (CLV) : jamais affichées dans l'app ni sur le site.
        """
        return await self.fetch("/odds", self.odds_params(fixture, bet, page), max_age=max_age)

    @staticmethod
    def odds_params(fixture: int, bet: int | None = None, page: int = 1) -> dict[str, Any]:
        return {"fixture": fixture, "bet": bet, "page": page}

    async def team_logo(self, external_id: int) -> MediaFile:
        """Logo PNG d'une équipe (identifiant API-Sports), contrôlé avant d'être rendu.

        Hôte des images, sans la clé. API-Sports ne compte pas ces appels dans le quota du jour :
        aucun n'est enregistré (le compteur de /status corrigerait sinon le nôtre), mais la
        réserve est respectée comme pour tout appel (règle 5). Pas de nouvel essai : le logo
        sera repris à la prochaine passe. Une erreur n'est jamais stockée.
        """
        await self._quota.ensure_available()
        path = TEAM_LOGO_PATH.format(id=int(external_id))
        chunks: list[bytes] = []
        try:
            # sans compression : le plafond porte sur les octets reçus, aucun gzip ne gonfle en
            # mémoire avant le contrôle. La demande peut être ignorée : une réponse compressée
            # est alors refusée avant toute lecture.
            async with self._media.stream(
                "GET", path, headers={"Accept-Encoding": "identity"}
            ) as response:
                log.info("api_sports média %s : HTTP %s", path, response.status_code)
                if response.status_code == 429:
                    raise RateLimited("api_sports média : HTTP 429 (limite atteinte)")
                if response.status_code != 200:
                    raise ProviderError(f"api_sports média {path} : HTTP {response.status_code}")
                encoding = response.headers.get("content-encoding", "").strip().lower()
                if encoding not in ("", "identity"):
                    raise ProviderError(
                        f"api_sports média {path} : réponse compressée refusée ({encoding})"
                    )
                size = 0
                async for chunk in response.aiter_bytes():
                    size += len(chunk)
                    if size > LOGO_MAX_BYTES:  # lecture arrêtée : rien n'est gardé
                        raise ProviderError(
                            f"api_sports média {path} : plus de {LOGO_MAX_BYTES} octets"
                        )
                    chunks.append(chunk)
        except httpx.TransportError as exc:
            raise NetworkFailure(
                f"api_sports média {path} : connexion coupée ({type(exc).__name__})"
            ) from exc
        return check_png(b"".join(chunks))

    async def fetched_at(
        self, endpoint: str, params: Mapping[str, Any] | None = None
    ) -> datetime | None:
        """Heure à laquelle la réponse en cache de cette requête a été reçue du fournisseur
        (celle qu'une lecture vient de rendre, qu'elle sorte du cache ou du réseau)."""
        return await self._store.fetched_at(self.name, endpoint, normalize_params(params))
