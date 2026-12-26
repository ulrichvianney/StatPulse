"""Authentification du back-office (docs/adr/0013-back-office.md).

- Comptes séparés des comptes utilisateurs (`admin_users`), créés par la CLI uniquement.
- Connexion en une étape : e-mail + mot de passe + code TOTP, toujours exigé. Aucune session ne
  peut donc exister sans second facteur.
- Session courte : cookie HttpOnly, SameSite=Strict, Secure ; seul le hash du jeton est stocké.
  Expire après `ADMIN_SESSION_IDLE_MINUTES` d'inactivité et au plus `ADMIN_SESSION_MAX_HOURS`.
- Toute action qui modifie exige l'en-tête `X-CSRF-Token` de la session.
- Essais limités par IP et par couple (e-mail, IP), compteur indisponible = refus ; compte
  verrouillé après N échecs du second facteur (mot de passe correct, code faux) : un inconnu qui
  ne connaît que l'e-mail ne peut pas verrouiller le compte. Liste d'IP autorisées facultative.
- Adresse du visiteur : celle que le relais du site signe (`X-Admin-Client-IP`, HMAC avec
  `ADMIN_RELAY_SECRET`), sinon celle de la connexion (`client_key`). Un en-tête non signé ou mal
  signé est ignoré.
- Connexions réussies et échouées inscrites au journal d'audit (jamais l'e-mail saisi pour un
  compte inconnu : seulement une empreinte tronquée).
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import uuid
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from datetime import timedelta
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_api import auth
from statpulse_api.runtime import _limit, client_key, runtime, session_dep
from statpulse_core import admin_security
from statpulse_core.clock import real_now
from statpulse_core.models import ADMIN_ROLES, AdminSession, AdminUser, AuditLog
from statpulse_core.settings import Settings

COOKIE = "sp_admin"
CSRF_HEADER = "x-csrf-token"
LAST_SEEN_RESOLUTION = timedelta(seconds=60)  # écriture de `last_seen_at` au plus 1 fois/min
GENERIC_LOGIN_ERROR = "identifiants invalides ou compte verrouillé"

Session = Annotated[AsyncSession, Depends(session_dep)]


RELAY_IP_HEADER = "x-admin-client-ip"
RELAY_SIGNATURE_HEADER = "x-admin-relay-signature"


def client_ip(request: Request, settings: Settings) -> str:
    """Adresse du visiteur : signée par le relais du site, sinon celle de la connexion."""
    relayed = request.headers.get(RELAY_IP_HEADER, "").strip()
    signature = request.headers.get(RELAY_SIGNATURE_HEADER, "")
    secret = settings.admin_relay_secret.get_secret_value() if settings.admin_relay_secret else ""
    if relayed and signature and len(secret) >= admin_security.MIN_KEY_LENGTH:
        expected = admin_security.relay_signature(secret, relayed)
        if hmac.compare_digest(signature, expected):
            try:
                return str(ipaddress.ip_address(relayed))
            except ValueError:
                pass
    return client_key(request, settings).removeprefix("ip:")


def secret_key(settings: Settings) -> str:
    key = settings.admin_secret_key.get_secret_value() if settings.admin_secret_key else ""
    if len(key) < admin_security.MIN_KEY_LENGTH:
        raise HTTPException(503, "back-office non configuré (ADMIN_SECRET_KEY)")
    return key


def ip_allowed(ip: str, allowlist: str) -> bool:
    networks = [n.strip() for n in allowlist.split(",") if n.strip()]
    if not networks:
        return True
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(address in ipaddress.ip_network(n, strict=False) for n in networks)


async def admin_guard(request: Request, response: Response) -> None:
    """Toutes les routes /v1/admin : configuré, IP autorisée, jamais mis en cache ni indexé."""
    rt = runtime(request)
    # l'adresse d'abord : hors liste, rien n'est révélé, pas même l'état de la configuration
    ip = client_ip(request, rt.settings)
    if not ip_allowed(ip, rt.settings.admin_ip_allowlist):
        raise HTTPException(403, "adresse non autorisée")
    secret_key(rt.settings)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"


@dataclass(frozen=True)
class AdminContext:
    admin: AdminUser
    session: AdminSession
    ip: str


def audit(
    db: AsyncSession,
    ctx: AdminContext | None,
    action: str,
    *,
    target_type: str | None = None,
    target_id: object = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    reason: str | None = None,
    ip: str | None = None,
    email: str | None = None,
) -> None:
    """Ajoute une ligne au journal d'audit, dans la transaction de l'action elle-même."""
    db.add(
        AuditLog(
            admin_id=ctx.admin.id if ctx else None,
            admin_email=ctx.admin.email if ctx else email,
            role=ctx.admin.role if ctx else None,
            action=action,
            target_type=target_type,
            target_id=None if target_id is None else str(target_id),
            before=before,
            after=after,
            reason=reason,
            ip=ctx.ip if ctx else ip,
        )
    )


def _cookie(response: Response, value: str, settings: Settings, max_age: int) -> None:
    response.set_cookie(
        COOKIE,
        value,
        max_age=max_age,
        httponly=True,
        secure=settings.admin_cookie_secure,
        samesite="strict",
        path="/",
    )


async def login(
    request: Request, response: Response, db: AsyncSession, email: str, password: str, code: str
) -> tuple[AdminUser, AdminSession]:
    """Vérifie e-mail, mot de passe et TOTP ; ouvre une session. Erreur toujours générique."""
    rt = runtime(request)
    settings = rt.settings
    key = secret_key(settings)
    ip = client_ip(request, settings)
    email = email.strip().lower()
    limit = settings.admin_login_rate_limit_per_minute
    digest = hashlib.sha256(email.encode()).hexdigest()
    await _limit(rt, f"rl-admin-ip:{ip}", limit, fail_closed=True)
    # par couple (e-mail, IP) : un tiers ne peut pas bloquer le vrai administrateur par ce biais
    pair = hashlib.sha256(f"{digest}|{ip}".encode()).hexdigest()[:32]
    await _limit(rt, f"rl-admin-login:{pair}", limit, fail_closed=True)

    now = real_now()
    # ligne verrouillée jusqu'au commit : deux connexions simultanées avec le même code ne
    # peuvent pas réussir toutes les deux, et chaque échec est bien compté
    admin = (
        await db.execute(select(AdminUser).where(AdminUser.email == email).with_for_update())
    ).scalar_one_or_none()
    if admin is None:
        await auth.verify_password(None, password)  # même durée qu'un mauvais mot de passe
        audit(
            db,
            None,
            "login_failed",
            target_type="admin",
            target_id=f"email:{digest[:12]}",  # jamais l'e-mail saisi (donnée libre)
            reason="compte inconnu",
            ip=ip,
        )
        await db.commit()
        raise HTTPException(401, GENERIC_LOGIN_ERROR)
    password_ok = await auth.verify_password(admin.password_hash, password)
    locked = admin.locked_until is not None and admin.locked_until > now
    step = None
    if password_ok and not locked and not admin.disabled:
        secret = admin_security.open_secret(admin.totp_secret, key)
        step = admin_security.match_totp(secret, code, admin.totp_last_step, now)
    if step is None:
        why = (
            "compte désactivé"
            if admin.disabled
            else "compte verrouillé"
            if locked
            else "mot de passe"
            if not password_ok
            else "code TOTP"
        )
        # seuls les échecs du second facteur comptent : verrouiller sur un mauvais mot de passe
        # permettrait à quiconque connaît l'e-mail de bloquer le compte
        if password_ok and not locked and not admin.disabled:
            admin.failed_logins += 1
            if admin.failed_logins >= settings.admin_max_failed_logins:
                admin.locked_until = now + timedelta(minutes=settings.admin_lock_minutes)
                admin.failed_logins = 0
                why += " (compte verrouillé)"
        audit(
            db,
            None,
            "login_failed",
            target_type="admin",
            target_id=admin.id,
            reason=why,
            ip=ip,
            email=email,
        )
        await db.commit()
        raise HTTPException(401, GENERIC_LOGIN_ERROR)

    admin.totp_last_step = step
    admin.failed_logins = 0
    admin.locked_until = None
    admin.last_login_at = now
    if auth.needs_rehash(admin.password_hash):
        admin.password_hash = await auth.hash_password(password)
    token = admin_security.new_token()
    max_age = settings.admin_session_max_hours * 3600
    session = AdminSession(
        id=uuid.uuid4(),
        token_hash=admin_security.token_hash(token),
        csrf_token=admin_security.new_token(),
        admin_id=admin.id,
        created_at=now,
        last_seen_at=now,
        expires_at=now + timedelta(seconds=max_age),
        ip=ip,
    )
    db.add(session)
    ctx = AdminContext(admin, session, ip)
    audit(db, ctx, "login", target_type="admin", target_id=admin.id)
    await db.commit()
    _cookie(response, token, settings, max_age)
    return admin, session


async def logout(response: Response, db: AsyncSession, ctx: AdminContext) -> None:
    ctx.session.revoked_at = real_now()
    audit(db, ctx, "logout", target_type="admin", target_id=ctx.admin.id)
    await db.commit()
    response.delete_cookie(COOKIE, path="/")


async def current_admin(request: Request, db: Session) -> AdminContext:
    """Session valide (non révoquée, non expirée, active récemment) d'un compte actif."""
    rt = runtime(request)
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "connexion requise")
    found = (
        await db.execute(
            select(AdminSession, AdminUser)
            .join(AdminUser, AdminUser.id == AdminSession.admin_id)
            .where(AdminSession.token_hash == admin_security.token_hash(token))
        )
    ).first()
    now = real_now()
    idle = timedelta(minutes=rt.settings.admin_session_idle_minutes)
    if found is None:
        raise HTTPException(401, "session invalide")
    session, admin = found
    if (
        session.revoked_at is not None
        or session.expires_at <= now
        or now - session.last_seen_at > idle
        or admin.disabled
    ):
        raise HTTPException(401, "session expirée")
    if now - session.last_seen_at > LAST_SEEN_RESOLUTION:
        session.last_seen_at = now
        await db.commit()
    return AdminContext(admin, session, client_ip(request, rt.settings))


def _rank(role: str) -> int:
    return ADMIN_ROLES.index(role)


def require(role: str, *, write: bool = False) -> Callable[..., Coroutine[Any, Any, AdminContext]]:
    """Rôle minimal (viewer < operator < admin) ; pour une modification, jeton CSRF exigé."""

    async def dependency(
        request: Request, ctx: Annotated[AdminContext, Depends(current_admin)]
    ) -> AdminContext:
        if _rank(ctx.admin.role) < _rank(role):
            raise HTTPException(403, f"rôle « {role} » requis")
        if write:
            sent = request.headers.get(CSRF_HEADER, "")
            if not sent or not hmac.compare_digest(sent, ctx.session.csrf_token):
                raise HTTPException(403, "jeton CSRF manquant ou invalide")
        return ctx

    return dependency


Viewer = Annotated[AdminContext, Depends(require("viewer"))]
Operator = Annotated[AdminContext, Depends(require("operator", write=True))]
Admin = Annotated[AdminContext, Depends(require("admin", write=True))]
AnyWriter = Annotated[AdminContext, Depends(require("viewer", write=True))]
