"""Authentification : mots de passe (argon2), jetons d'accès (JWT court), jetons de
rafraîchissement (opaques, hachés, rotation et révocation), jetons d'identité Apple/Google.

Règle 4 : le statut VIP est lu en base (`entitlements`, écrit par les webhooks RevenueCat), à
chaque requête ; il n'est jamais lu dans le jeton ni dans ce que l'app envoie.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal, Protocol

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request
from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_api.runtime import session_dep
from statpulse_core.clock import real_now
from statpulse_core.models import Entitlement, RefreshToken, User
from statpulse_core.settings import Settings

Provider = Literal["apple", "google"]
ALGORITHM = "HS256"
ISSUER = "statpulse"
_hasher = PasswordHasher()
# hash factice : une connexion sur un e-mail inconnu coûte autant qu'un mauvais mot de passe
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


class AuthError(Exception):
    """Identifiants invalides (message volontairement neutre)."""


# --------------------------------------------------------------------------- mots de passe


def _verify_sync(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerificationError, InvalidHashError):
        return False


async def hash_password(password: str) -> str:
    """argon2 dans un thread : le calcul (volontairement lent) ne bloque pas la boucle."""
    return await asyncio.to_thread(_hasher.hash, password)


async def verify_password(password_hash: str | None, password: str) -> bool:
    return await asyncio.to_thread(_verify_sync, password_hash, password)


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


def secret_available(settings: Settings) -> bool:
    secret = settings.jwt_secret
    return secret is not None and len(secret.get_secret_value()) >= 32


# --------------------------------------------------------------------------- jetons d'accès


def _secret(settings: Settings) -> str:
    if settings.jwt_secret is None or len(settings.jwt_secret.get_secret_value()) < 32:
        raise HTTPException(503, "comptes indisponibles : JWT_SECRET absent ou trop court")
    return settings.jwt_secret.get_secret_value()


def issue_access(user_id: uuid.UUID, settings: Settings) -> tuple[str, int]:
    now = real_now()
    ttl = settings.jwt_access_minutes * 60
    claims = {
        "iss": ISSUER,
        "sub": str(user_id),
        "typ": "access",
        "iat": int(now.timestamp()),
        "exp": int(now.timestamp()) + ttl,
    }
    return jwt.encode(claims, _secret(settings), algorithm=ALGORITHM), ttl


def decode_access(token: str, settings: Settings) -> uuid.UUID:
    try:
        claims = jwt.decode(
            token,
            _secret(settings),
            algorithms=[ALGORITHM],
            issuer=ISSUER,
            options={"require": ["exp", "iat", "sub", "iss"]},
        )
        if claims.get("typ") != "access":
            raise AuthError("type de jeton invalide")
        return uuid.UUID(claims["sub"])
    except (jwt.PyJWTError, ValueError) as exc:
        raise AuthError("jeton invalide ou expiré") from exc


def bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token:
        return None
    return token.strip()


# --------------------------------------------------------------------------- rafraîchissement


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def issue_refresh(
    session: AsyncSession, user_id: uuid.UUID, settings: Settings, family: uuid.UUID | None = None
) -> str:
    token = secrets.token_urlsafe(32)
    session.add(
        RefreshToken(
            user_id=user_id,
            token_hash=_digest(token),
            family=family or uuid.uuid4(),
            expires_at=real_now() + timedelta(days=settings.jwt_refresh_days),
        )
    )
    await session.flush()
    return token


async def rotate_refresh(
    session: AsyncSession, token: str, settings: Settings
) -> tuple[uuid.UUID, str]:
    """Échange un jeton contre un nouveau (même famille). Un jeton déjà utilisé révoque toute
    sa famille : c'est le signe d'un vol."""
    now = real_now()
    row = (
        await session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == _digest(token)).with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise AuthError("jeton de rafraîchissement invalide ou expiré")
    if row.revoked_at is not None:  # avant l'expiration : un jeton volé périmé alerte aussi
        await revoke_family(session, row.family)
        raise AuthError("jeton de rafraîchissement déjà utilisé : session révoquée")
    if row.expires_at <= now:
        raise AuthError("jeton de rafraîchissement invalide ou expiré")
    row.revoked_at = now
    new = await issue_refresh(session, row.user_id, settings, family=row.family)
    return row.user_id, new


async def revoke_family(session: AsyncSession, family: uuid.UUID) -> None:
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family == family, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=real_now())
    )


async def revoke_token(session: AsyncSession, token: str) -> None:
    row = (
        await session.execute(select(RefreshToken).where(RefreshToken.token_hash == _digest(token)))
    ).scalar_one_or_none()
    if row is not None:
        await revoke_family(session, row.family)


# --------------------------------------------------------------------------- Apple / Google


@dataclass(frozen=True)
class Identity:
    provider: Provider
    subject: str
    email: str | None = None  # adresse vérifiée par le fournisseur (jamais stockée en clair)
    audience: str | None = None  # identifiant de l'app qui a reçu le jeton (variante iOS…)


def email_hash(email: str | None, settings: Settings) -> str | None:
    """Empreinte HMAC d'une adresse (EMAIL_HASH_KEY) ; None sans adresse ou sans clé."""
    key = settings.email_hash_key.get_secret_value() if settings.email_hash_key else ""
    if not email or len(key) < 32:
        return None
    normalized = email.strip().lower().encode()
    return hmac.new(key.encode(), b"statpulse:email:" + normalized, "sha256").hexdigest()


def verified_email(claims: dict[str, Any]) -> str | None:
    """Adresse du jeton si le fournisseur l'a vérifiée (Apple envoie "true" en texte)."""
    email = claims.get("email")
    verified = claims.get("email_verified")
    if isinstance(email, str) and "@" in email and verified in (True, "true"):
        return email.strip().lower()
    return None


class IdTokenVerifier(Protocol):
    async def verify(self, provider: Provider, token: str) -> Identity: ...


ISSUERS: dict[Provider, tuple[str, ...]] = {
    "apple": ("https://appleid.apple.com",),
    "google": ("https://accounts.google.com", "accounts.google.com"),
}
JWKS_URLS: dict[Provider, str] = {
    "apple": "https://appleid.apple.com/auth/keys",
    "google": "https://www.googleapis.com/oauth2/v3/certs",
}


class JwksVerifier:
    """Vérifie un jeton d'identité : signature (clés publiques du fournisseur), émetteur,
    audience (identifiants de l'app configurés), expiration."""

    def __init__(self, settings: Settings) -> None:
        self.audiences: dict[Provider, list[str]] = {
            "apple": [a.strip() for a in settings.apple_client_ids.split(",") if a.strip()],
            "google": [a.strip() for a in settings.google_client_ids.split(",") if a.strip()],
        }
        self.clients = {p: jwt.PyJWKClient(url, cache_keys=True) for p, url in JWKS_URLS.items()}

    async def verify(self, provider: Provider, token: str) -> Identity:
        audiences = self.audiences[provider]
        if not audiences:
            raise HTTPException(503, f"connexion {provider} non configurée")
        try:
            key = await asyncio.to_thread(self.clients[provider].get_signing_key_from_jwt, token)
            claims: dict[str, Any] = jwt.decode(
                token,
                key.key,
                algorithms=["RS256"],
                audience=audiences,
                issuer=list(ISSUERS[provider]),
                options={"require": ["exp", "iat", "sub", "iss", "aud"]},
            )
        except jwt.PyJWKClientConnectionError as exc:  # clés du fournisseur injoignables
            raise HTTPException(503, f"connexion {provider} momentanément indisponible") from exc
        except jwt.PyJWTError as exc:
            raise AuthError("jeton d'identité invalide") from exc
        audience = claims["aud"]
        if isinstance(audience, list):
            audience = next((a for a in audience if a in audiences), None)
        return Identity(provider, str(claims["sub"]), verified_email(claims), audience)


# --------------------------------------------------------------------------- lecteur courant


@dataclass(frozen=True)
class Viewer:
    """Qui lit : anonyme, compte gratuit ou VIP (droit actif lu en base à chaque requête)."""

    user_id: uuid.UUID | None
    vip: bool


async def is_vip(session: AsyncSession, user_id: uuid.UUID, settings: Settings) -> bool:
    now: datetime = real_now()
    found = (
        await session.execute(
            select(Entitlement.user_id).where(
                Entitlement.user_id == user_id,
                Entitlement.entitlement == settings.revenuecat_vip_entitlement,
                or_(Entitlement.expires_at.is_(None), Entitlement.expires_at > now),
            )
        )
    ).first()
    return found is not None


def _runtime_settings(request: Request) -> Settings:
    settings: Settings = request.app.state.runtime.settings
    return settings


async def optional_user(request: Request) -> uuid.UUID | None:
    token = bearer(request)
    settings = _runtime_settings(request)
    if token is None or not secret_available(settings):
        return None  # comptes non configurés : la lecture publique reste anonyme
    try:
        return decode_access(token, settings)
    except AuthError as exc:
        raise HTTPException(
            401, str(exc), headers={"WWW-Authenticate": 'Bearer error="invalid_token"'}
        ) from exc


async def required_user(
    user_id: Annotated[uuid.UUID | None, Depends(optional_user)],
) -> uuid.UUID:
    if user_id is None:
        raise HTTPException(401, "connexion requise", headers={"WWW-Authenticate": "Bearer"})
    return user_id


async def viewer_dep(
    request: Request,
    user_id: Annotated[uuid.UUID | None, Depends(optional_user)],
    session: Annotated[AsyncSession, Depends(session_dep)],
) -> Viewer:
    """Lecteur de la requête ; le droit VIP est relu en base à chaque fois (jamais en cache)."""
    if user_id is None:
        return Viewer(None, False)
    await load_user(session, user_id)
    return Viewer(user_id, await is_vip(session, user_id, _runtime_settings(request)))


async def load_user(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = await session.get(User, user_id)
    if user is None:  # compte supprimé : le jeton d'accès encore valide ne sert plus à rien
        raise HTTPException(401, "compte introuvable", headers={"WWW-Authenticate": "Bearer"})
    return user
