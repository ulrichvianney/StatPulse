"""Gestion des comptes du back-office, réservée à la CLI (`statpulse admin ...`).

Aucune route de l'API ne crée de compte administrateur : le premier, comme les suivants, est
créé en ligne de commande sur le serveur. Chaque opération est inscrite au journal d'audit
(auteur « cli »).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from argon2 import PasswordHasher
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_core import admin_security
from statpulse_core.clock import real_now
from statpulse_core.models import ADMIN_ROLES, AdminSession, AdminUser, AuditLog

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CLI = "cli"
_hasher = PasswordHasher()


class AdminAccountError(Exception):
    pass


@dataclass(frozen=True)
class Enrollment:
    """Secret TOTP à saisir (ou scanner) dans l'application d'authentification, montré une fois."""

    secret: str
    uri: str


def check_password(password: str) -> None:
    if len(password) < admin_security.MIN_PASSWORD_LENGTH:
        raise AdminAccountError(
            f"mot de passe trop court ({admin_security.MIN_PASSWORD_LENGTH} caractères minimum)"
        )


def new_enrollment(email: str) -> Enrollment:
    secret = admin_security.new_totp_secret()
    return Enrollment(secret, admin_security.provisioning_uri(secret, email))


def confirm_code(enrollment: Enrollment, code: str) -> int:
    """Le code saisi doit venir de l'application : le secret est bien enregistré là-bas.
    Renvoie son pas, enregistré comme dernier pas utilisé : ce code (affiché dans le terminal)
    ne peut donc pas ouvrir de session ensuite."""
    step = admin_security.match_totp(enrollment.secret, code, 0)
    if step is None:
        raise AdminAccountError("code TOTP invalide : vérifier l'heure du téléphone et réessayer")
    return step


def _audit(session: AsyncSession, action: str, admin: AdminUser, after: dict[str, object]) -> None:
    session.add(
        AuditLog(
            admin_email=CLI,
            action=action,
            target_type="admin",
            target_id=str(admin.id),
            after={"email": admin.email, **after},
        )
    )


async def find(session: AsyncSession, email: str) -> AdminUser:
    admin = (
        await session.execute(select(AdminUser).where(AdminUser.email == email.strip().lower()))
    ).scalar_one_or_none()
    if admin is None:
        raise AdminAccountError(f"compte {email} introuvable")
    return admin


async def create(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    role: str,
    enrollment: Enrollment,
    key: str | None,
    confirmed_step: int = 0,
) -> AdminUser:
    email = email.strip().lower()
    if not EMAIL.match(email):
        raise AdminAccountError("adresse e-mail invalide")
    if role not in ADMIN_ROLES:
        raise AdminAccountError(f"rôle inconnu : {role} ({', '.join(ADMIN_ROLES)})")
    check_password(password)
    if await session.scalar(select(AdminUser.id).where(AdminUser.email == email)):
        raise AdminAccountError(f"le compte {email} existe déjà")
    admin = AdminUser(
        email=email,
        password_hash=_hasher.hash(password),
        role=role,
        totp_secret=admin_security.seal_secret(enrollment.secret, key),
        totp_last_step=confirmed_step,
        disabled=False,
        failed_logins=0,
    )
    session.add(admin)
    await session.flush()
    _audit(session, "admin_create", admin, {"role": role})
    return admin


async def _revoke_sessions(session: AsyncSession, admin: AdminUser) -> None:
    rows = await session.execute(
        select(AdminSession).where(
            AdminSession.admin_id == admin.id, AdminSession.revoked_at.is_(None)
        )
    )
    for s in rows.scalars():
        s.revoked_at = real_now()


async def set_disabled(session: AsyncSession, email: str, disabled: bool) -> AdminUser:
    admin = await find(session, email)
    admin.disabled = disabled
    if disabled:
        await _revoke_sessions(session, admin)
    _audit(session, "admin_disable" if disabled else "admin_enable", admin, {"disabled": disabled})
    return admin


async def set_role(session: AsyncSession, email: str, role: str) -> AdminUser:
    if role not in ADMIN_ROLES:
        raise AdminAccountError(f"rôle inconnu : {role} ({', '.join(ADMIN_ROLES)})")
    admin = await find(session, email)
    admin.role = role
    await _revoke_sessions(session, admin)
    _audit(session, "admin_role", admin, {"role": role})
    return admin


async def unlock(session: AsyncSession, email: str) -> AdminUser:
    admin = await find(session, email)
    admin.locked_until = None
    admin.failed_logins = 0
    _audit(session, "admin_unlock", admin, {})
    return admin


async def reset_totp(
    session: AsyncSession,
    email: str,
    enrollment: Enrollment,
    key: str | None,
    confirmed_step: int = 0,
) -> AdminUser:
    admin = await find(session, email)
    admin.totp_secret = admin_security.seal_secret(enrollment.secret, key)
    admin.totp_last_step = confirmed_step
    await _revoke_sessions(session, admin)
    _audit(session, "admin_reset_totp", admin, {})
    return admin


async def set_password(session: AsyncSession, email: str, password: str) -> AdminUser:
    check_password(password)
    admin = await find(session, email)
    admin.password_hash = _hasher.hash(password)
    await _revoke_sessions(session, admin)
    _audit(session, "admin_password", admin, {})
    return admin


async def list_all(session: AsyncSession) -> list[AdminUser]:
    return list((await session.execute(select(AdminUser).order_by(AdminUser.email))).scalars())
