"""Exécution de l'API : sessions, horloge par requête, cache des réponses, limite de débit.

- L'heure de l'application est lue à chaque requête (`demo_clock` en mode démo), sans toucher
  à l'horloge globale du processus : deux requêtes ne se marchent jamais dessus.
- Le cache et la limite de débit passent par Redis si `REDIS_URL` répond, sinon par une
  mémoire locale au processus (développement, tests). Une panne de Redis ne casse jamais une
  requête : on calcule sans cache.
"""

from __future__ import annotations

import hashlib
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from fastapi import HTTPException, Request, Response
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core import demo
from statpulse_core.clock import Mode, PilotedClock, get_clock, real_now
from statpulse_core.settings import Settings

log = logging.getLogger(__name__)


class Store(Protocol):
    async def get(self, key: str) -> bytes | None: ...

    async def set(self, key: str, value: bytes, ttl: int) -> None: ...

    async def incr(self, key: str, ttl: int) -> int: ...


@dataclass
class MemoryStore:
    """Cache et compteurs en mémoire (un seul processus)."""

    items: dict[str, tuple[float, bytes]] = field(default_factory=dict)
    counters: dict[str, tuple[float, int]] = field(default_factory=dict)

    max_entries: int = 10_000

    def _purge(self, now: float) -> None:
        """Retire les entrées expirées, puis les plus anciennes au-delà du plafond."""
        for table in (self.items, self.counters):
            if len(table) < self.max_entries:
                continue
            for key in [k for k, v in table.items() if v[0] <= now]:
                del table[key]
            while len(table) >= self.max_entries:
                del table[next(iter(table))]

    async def get(self, key: str) -> bytes | None:
        hit = self.items.get(key)
        if hit is None or hit[0] <= time.monotonic():
            return None
        return hit[1]

    async def set(self, key: str, value: bytes, ttl: int) -> None:
        now = time.monotonic()
        self._purge(now)
        self.items[key] = (now + ttl, value)

    async def incr(self, key: str, ttl: int) -> int:
        now = time.monotonic()
        self._purge(now)
        expires, count = self.counters.get(key, (now + ttl, 0))
        if expires <= now:
            expires, count = now + ttl, 0
        self.counters[key] = (expires, count + 1)
        return count + 1


class RedisStore:
    """Cache et compteurs partagés entre processus (Redis)."""

    def __init__(self, url: str) -> None:
        from redis.asyncio import Redis

        self.redis = Redis.from_url(url, socket_timeout=0.5, socket_connect_timeout=0.5)

    async def get(self, key: str) -> bytes | None:
        value = await self.redis.get(key)
        return value if isinstance(value, bytes) else None

    async def set(self, key: str, value: bytes, ttl: int) -> None:
        await self.redis.set(key, value, ex=ttl)

    async def incr(self, key: str, ttl: int) -> int:
        async with self.redis.pipeline(transaction=True) as pipe:
            pipe.incr(key)
            pipe.expire(key, ttl, nx=True)
            count, _ = await pipe.execute()
        return int(count)

    async def close(self) -> None:
        await self.redis.aclose()


async def make_store(settings: Settings) -> Store:
    if settings.redis_url:
        store = RedisStore(settings.redis_url)
        try:
            await store.redis.ping()
            return store
        except Exception:  # Redis absent : mémoire locale, sans bloquer le démarrage
            log.warning("Redis injoignable : cache et limite de débit en mémoire locale")
            await store.close()
    return MemoryStore()


@dataclass
class Runtime:
    engine: AsyncEngine | None
    mode: Mode
    store: Store
    settings: Settings
    sessions: async_sessionmaker[AsyncSession] | None = None
    verifier: Any = None  # vérificateur des jetons Apple/Google (tests : un faux)
    mailer: Any = None  # envoi des e-mails (tests : OutboxMailer)
    apple: Any = None  # jetons Sign in with Apple, échange et révocation (tests : un faux)

    def __post_init__(self) -> None:
        if self.engine is not None and self.sessions is None:
            self.sessions = async_sessionmaker(self.engine, expire_on_commit=False)

    def id_verifier(self) -> Any:
        if self.verifier is None:
            from statpulse_api.auth import JwksVerifier

            self.verifier = JwksVerifier(self.settings)
        return self.verifier

    def apple_tokens(self) -> Any:
        if self.apple is None:
            from statpulse_api.apple import AppleTokenClient

            self.apple = AppleTokenClient(self.settings)
        return self.apple

    def email_sender(self) -> Any:
        if self.mailer is None:
            from statpulse_providers.mailer import SmtpMailer

            self.mailer = SmtpMailer(self.settings)
        return self.mailer


def runtime(request: Request) -> Runtime:
    rt: Runtime = request.app.state.runtime
    return rt


async def session_dep(request: Request) -> AsyncIterator[AsyncSession]:
    rt = runtime(request)
    if rt.sessions is None:
        raise HTTPException(503, "base de données non configurée")
    async with rt.sessions() as session:
        yield session


@dataclass(frozen=True)
class AppTime:
    """Heure de l'application pour une requête, et son « époque » de cache.

    En démo, l'époque change à chaque avance de l'horloge (`sim_anchor`) : un `demo advance`
    invalide donc le cache sans attendre son expiration.
    """

    now: datetime
    epoch: str


async def app_time(session: AsyncSession, mode: Mode) -> AppTime:
    if mode != "demo":
        # heure réelle, sauf horloge pilotée de la répétition locale (installée au démarrage)
        current = get_clock()
        return AppTime(current.now() if isinstance(current, PilotedClock) else real_now(), "live")
    state = await demo.get_state(session)
    if state is None:
        raise HTTPException(503, "mode démo : horloge non démarrée (statpulse demo start)")
    clock = demo.clock_of(state)
    # real_anchor change aussi après `demo reset` + `start` à la même date : pas de cache servi
    # d'une démo à la suivante
    epoch = f"{clock.sim_anchor.isoformat()}|{clock.real_anchor.isoformat()}|{clock.speed}"
    return AppTime(clock.now(), epoch)


def client_key(request: Request, settings: Settings) -> str:
    """Identité de limite de débit : l'IP (l'étape 2 y ajoute l'identifiant du compte)."""
    if settings.api_trust_proxy:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            # dernier élément : celui ajouté par notre proxy, pas un en-tête forgé par le client
            return "ip:" + forwarded.split(",")[-1].strip()
    return "ip:" + (request.client.host if request.client else "unknown")


async def rate_limit(request: Request, response: Response) -> None:
    """Fenêtre fixe d'une minute ; 429 + Retry-After au-delà de la limite."""
    rt = runtime(request)
    limit = rt.settings.api_rate_limit_per_minute
    if limit <= 0:
        return
    window = int(time.time() // 60)
    identities = [client_key(request, rt.settings)]
    user = _token_subject(request, rt.settings)
    if user is not None:  # par IP et par compte : changer d'IP ne contourne pas la limite
        identities.append("user:" + user)
    try:
        count = max([await rt.store.incr(f"rl:{i}:{window}", 60) for i in identities])
    except Exception:
        log.warning("compteur de débit indisponible : requête acceptée")
        return
    retry = 60 - int(time.time() % 60)
    if count > limit:
        raise HTTPException(
            429,
            "trop de requêtes : réessayer plus tard",
            headers={
                "Retry-After": str(retry),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )
    response.headers["X-RateLimit-Limit"] = str(limit)
    response.headers["X-RateLimit-Remaining"] = str(limit - count)


def _token_subject(request: Request, settings: Settings) -> str | None:
    """Compte du jeton d'accès s'il est valide (sinon None : le 401 vient plus tard)."""
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token or settings.jwt_secret is None:
        return None
    try:
        import jwt

        claims = jwt.decode(
            token.strip(),
            settings.jwt_secret.get_secret_value(),
            algorithms=["HS256"],
            issuer="statpulse",
        )
    except Exception:
        return None
    sub = claims.get("sub")
    return str(sub) if sub and claims.get("typ") == "access" else None


async def _limit(
    rt: Runtime, key: str, limit: int, *, fail_closed: bool = False, window_seconds: int = 60
) -> None:
    """Compteur par fenêtre fixe (une minute par défaut). Compteur indisponible : laisse passer,
    sauf `fail_closed` (connexion au back-office), où la requête est refusée plutôt que de perdre
    la limitation."""
    if limit <= 0:
        return
    window = int(time.time() // window_seconds)
    try:
        count = await rt.store.incr(f"{key}:{window}", window_seconds)
    except Exception as exc:
        if fail_closed:
            raise HTTPException(503, "limitation des tentatives indisponible") from exc
        return
    if count > limit:
        wait = window_seconds - int(time.time() % window_seconds)
        raise HTTPException(
            429,
            "trop de tentatives : réessayer dans une minute"
            if window_seconds == 60
            else "trop de tentatives : réessayer plus tard",
            headers={"Retry-After": str(wait)},
        )


async def auth_rate_limit(request: Request) -> None:
    """Limite stricte des routes d'inscription et de connexion, par IP."""
    rt = runtime(request)
    key = f"rl-auth:{client_key(request, rt.settings)}"
    await _limit(rt, key, rt.settings.auth_rate_limit_per_minute)


async def login_rate_limit(request: Request) -> None:
    """Par e-mail visé, quelle que soit l'IP : une attaque répartie sur un compte est freinée."""
    rt = runtime(request)
    try:
        email = str((await request.json()).get("email", "")).strip().lower()
    except Exception:
        return
    if email:
        digest = hashlib.sha256(email.encode()).hexdigest()[:32]
        await _limit(rt, f"rl-login:{digest}", rt.settings.auth_rate_limit_per_minute)


async def attempt_limit(request: Request, key: str, limit: int, *, window_seconds: int) -> None:
    """Compteur d'essais (aboutis ou non) d'une clé sur une fenêtre fixe ; 429 au-delà.
    Compteur indisponible : la requête passe (les autres plafonds restent appliqués)."""
    await _limit(runtime(request), key, limit, window_seconds=window_seconds)


async def media_rate_limit(request: Request) -> None:
    """Images (logos) : compteur à part et plus large que celui des routes JSON, par IP."""
    rt = runtime(request)
    key = f"rl-media:{client_key(request, rt.settings)}"
    await _limit(rt, key, rt.settings.api_media_rate_limit_per_minute)


async def refresh_rate_limit(request: Request) -> None:
    """Rafraîchissement : limite à part et plus large (NAT mobile : beaucoup d'apps par IP)."""
    rt = runtime(request)
    key = f"rl-refresh:{client_key(request, rt.settings)}"
    await _limit(rt, key, rt.settings.api_rate_limit_per_minute)


def cache_key(mode: Mode, epoch: str, path: str, params: dict[str, Any]) -> str:
    """Clé faite des seuls paramètres validés : un paramètre inconnu ne contourne pas le cache."""
    query = "&".join(f"{k}={params[k]}" for k in sorted(params))
    raw = f"{mode}|{epoch}|{path}|{query}"
    return "resp:" + hashlib.sha256(raw.encode()).hexdigest()


async def cache_get(store: Store, key: str) -> bytes | None:
    try:
        return await store.get(key)
    except Exception:
        log.warning("cache indisponible : calcul sans cache")
        return None


async def cache_set(store: Store, key: str, value: bytes, ttl: int) -> None:
    try:
        await store.set(key, value, ttl)
    except Exception:
        log.warning("cache indisponible : réponse non mise en cache")


def json_response(
    request: Request, body: bytes, etag_of: bytes, max_age: int, headers: dict[str, Any]
) -> Response:
    """Réponse JSON avec ETag faible (calculé sur `etag_of`) et Cache-Control ; 304 si connu."""
    etag = 'W/"' + hashlib.sha256(etag_of).hexdigest()[:32] + '"'
    # private : la réponse porte les compteurs de débit du client (et, étape 2, ses droits)
    out = {
        "ETag": etag,
        "Cache-Control": f"private, max-age={max_age}",
        "Vary": "Authorization",
        **headers,
    }
    if _matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=out)
    return Response(body, media_type="application/json", headers=out)


def not_modified(request: Request, etag: str) -> bool:
    """Vrai si le client a déjà cette version (If-None-Match)."""
    return _matches(request.headers.get("if-none-match"), etag)


def _matches(header: str | None, etag: str) -> bool:
    """If-None-Match : liste de valeurs, `*`, comparaison faible (avec ou sans `W/`)."""
    if not header:
        return False
    if header.strip() == "*":
        return True
    bare = etag.removeprefix("W/")
    return any(tag.strip().removeprefix("W/") == bare for tag in header.split(","))
