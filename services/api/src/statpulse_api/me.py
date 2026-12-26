"""Réglages du compte : appareils, notifications, matchs suivis, jeu responsable (ADR 0011).

Le serveur applique seul ces réglages (plafond, pause, préférences) au moment d'envoyer une
notification ; l'app ne fait que les lire et les modifier ici.
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Annotated, Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_api import auth, schemas
from statpulse_api.runtime import rate_limit, session_dep
from statpulse_core.clock import real_now
from statpulse_core.models import (
    Device,
    Fixture,
    FollowedFixture,
    NotificationPreference,
    ResponsibleGaming,
)
from statpulse_core.models.notifications import DEFAULT_DAILY_CAP
from statpulse_providers.expo_push import valid_token

router = APIRouter(prefix="/v1/me", tags=["comptes"], dependencies=[Depends(rate_limit)])
Session = Annotated[AsyncSession, Depends(session_dep)]
CurrentUser = Annotated[uuid.UUID, Depends(auth.required_user)]
ERRORS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Non authentifié"},
    422: {"description": "Valeur refusée"},
}
MAX_FOLLOWS = 200
MAX_DEVICES = 10
MAX_PAUSE = timedelta(days=366)


def _zone(name: str) -> str:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(422, "fuseau horaire inconnu (nom IANA attendu)") from exc
    return name


# --------------------------------------------------------------------------- appareils


@router.post(
    "/devices", response_model=schemas.DeviceOut, operation_id="registerDevice", responses=ERRORS
)
async def register_device(
    body: schemas.DeviceIn, user_id: CurrentUser, session: Session
) -> schemas.DeviceOut:
    """Enregistre (ou met à jour) l'appareil qui reçoit les notifications de ce compte.

    Un jeton déjà connu passe à ce compte : un téléphone ne reçoit que les notifications du
    dernier compte connecté.
    """
    await auth.load_user(session, user_id)
    if not valid_token(body.expo_token):
        raise HTTPException(422, "jeton Expo Push invalide")
    zone = _zone(body.timezone)
    now = real_now()
    values = {
        "user_id": user_id,
        "expo_token": body.expo_token,
        "platform": body.platform,
        "locale": body.locale,
        "timezone": zone,
        "updated_at": now,
    }
    await session.execute(
        insert(Device)
        .values(**values, created_at=now)
        .on_conflict_do_update(index_elements=["expo_token"], set_=values)
    )
    # au plus MAX_DEVICES appareils par compte : les plus anciens sont oubliés
    stale = (
        select(Device.id)
        .where(Device.user_id == user_id)
        .order_by(Device.updated_at.desc())
        .offset(MAX_DEVICES)
    )
    await session.execute(delete(Device).where(Device.id.in_(stale)))
    await session.commit()
    return schemas.DeviceOut(
        expo_token=body.expo_token,
        platform=body.platform,
        locale=body.locale,
        timezone=zone,
        updated_at=now,
    )


@router.delete("/devices", status_code=204, operation_id="unregisterDevice", responses=ERRORS)
async def unregister_device(
    body: schemas.DeviceRef, user_id: CurrentUser, session: Session
) -> Response:
    """Oublie l'appareil (déconnexion, notifications coupées dans l'app). Sans effet s'il est
    inconnu."""
    await session.execute(
        delete(Device).where(Device.user_id == user_id, Device.expo_token == body.expo_token)
    )
    await session.commit()
    return Response(status_code=204)


# --------------------------------------------------------------------------- préférences


async def _preferences(
    session: AsyncSession, user_id: uuid.UUID
) -> schemas.NotificationPreferences:
    row = await session.get(NotificationPreference, user_id)
    if row is None:
        return schemas.NotificationPreferences(followed_updates=True, new_predictions=False)
    return schemas.NotificationPreferences(
        followed_updates=row.followed_updates, new_predictions=row.new_predictions
    )


@router.get(
    "/notifications",
    response_model=schemas.NotificationPreferences,
    operation_id="getNotificationPreferences",
    responses=ERRORS,
)
async def get_notifications(
    user_id: CurrentUser, session: Session
) -> schemas.NotificationPreferences:
    """Préférences de notification (par défaut : matchs suivis oui, nouveaux pronostics non)."""
    await auth.load_user(session, user_id)
    return await _preferences(session, user_id)


@router.put(
    "/notifications",
    response_model=schemas.NotificationPreferences,
    operation_id="putNotificationPreferences",
    responses=ERRORS,
)
async def put_notifications(
    body: schemas.NotificationPreferences, user_id: CurrentUser, session: Session
) -> schemas.NotificationPreferences:
    await auth.load_user(session, user_id)
    values = {**body.model_dump(), "updated_at": real_now()}
    await session.execute(
        insert(NotificationPreference)
        .values(user_id=user_id, **values)
        .on_conflict_do_update(index_elements=["user_id"], set_=values)
    )
    await session.commit()
    return body


# --------------------------------------------------------------------------- matchs suivis


@router.get("/follows", response_model=schemas.Follows, operation_id="getFollows", responses=ERRORS)
async def get_follows(user_id: CurrentUser, session: Session) -> schemas.Follows:
    """Matchs suivis (leurs recalculs avant le coup d'envoi déclenchent une alerte)."""
    await auth.load_user(session, user_id)
    rows = await session.execute(
        select(FollowedFixture.fixture_id)
        .where(FollowedFixture.user_id == user_id)
        .order_by(FollowedFixture.fixture_id)
    )
    return schemas.Follows(fixture_ids=list(rows.scalars()))


@router.put(
    "/follows/{fixture_id}",
    status_code=204,
    operation_id="followFixture",
    responses={**ERRORS, 404: {"description": "Match inconnu"}},
)
async def follow(fixture_id: int, user_id: CurrentUser, session: Session) -> Response:
    await auth.load_user(session, user_id)
    if await session.get(Fixture, fixture_id) is None:
        raise HTTPException(404, "match inconnu")
    if await session.get(FollowedFixture, (user_id, fixture_id)) is not None:
        return Response(status_code=204)  # déjà suivi : idempotent, même au plafond
    count = await session.execute(
        select(func.count()).select_from(FollowedFixture).where(FollowedFixture.user_id == user_id)
    )
    if int(count.scalar_one()) >= MAX_FOLLOWS:
        raise HTTPException(422, f"au plus {MAX_FOLLOWS} matchs suivis")
    await session.execute(
        insert(FollowedFixture)
        .values(user_id=user_id, fixture_id=fixture_id, created_at=real_now())
        .on_conflict_do_nothing()
    )
    await session.commit()
    return Response(status_code=204)


@router.delete(
    "/follows/{fixture_id}", status_code=204, operation_id="unfollowFixture", responses=ERRORS
)
async def unfollow(fixture_id: int, user_id: CurrentUser, session: Session) -> Response:
    await session.execute(
        delete(FollowedFixture).where(
            FollowedFixture.user_id == user_id, FollowedFixture.fixture_id == fixture_id
        )
    )
    await session.commit()
    return Response(status_code=204)


# --------------------------------------------------------------------------- jeu responsable


def _rg_out(row: ResponsibleGaming | None) -> schemas.ResponsibleGamingOut:
    if row is None:
        return schemas.ResponsibleGamingOut(
            daily_notification_cap=DEFAULT_DAILY_CAP, paused_until=None, paused=False
        )
    paused = row.paused_until is not None and row.paused_until > real_now()
    return schemas.ResponsibleGamingOut(
        daily_notification_cap=row.daily_notification_cap,
        paused_until=row.paused_until if paused else None,
        paused=paused,
    )


@router.get(
    "/responsible-gaming",
    response_model=schemas.ResponsibleGamingOut,
    operation_id="getResponsibleGaming",
    responses=ERRORS,
)
async def get_responsible_gaming(
    user_id: CurrentUser, session: Session
) -> schemas.ResponsibleGamingOut:
    """Plafond de notifications et pause en cours, appliqués par le serveur."""
    await auth.load_user(session, user_id)
    return _rg_out(await session.get(ResponsibleGaming, user_id))


@router.put(
    "/responsible-gaming",
    response_model=schemas.ResponsibleGamingOut,
    operation_id="putResponsibleGaming",
    responses={**ERRORS, 409: {"description": "Pause en cours : elle ne peut pas être raccourcie"}},
)
async def put_responsible_gaming(
    body: schemas.ResponsibleGamingIn, user_id: CurrentUser, session: Session
) -> schemas.ResponsibleGamingOut:
    """Règle le plafond et la pause. Une pause en cours peut être prolongée, jamais raccourcie
    ni levée : c'est le principe d'une pause de jeu responsable."""
    await auth.load_user(session, user_id)
    now = real_now()
    current = await session.get(ResponsibleGaming, user_id, with_for_update=True)
    paused_until = body.paused_until
    if paused_until is not None:
        if paused_until.tzinfo is None:
            raise HTTPException(422, "date de fin de pause sans fuseau (UTC attendu)")
        if paused_until <= now or paused_until > now + MAX_PAUSE:
            raise HTTPException(422, "fin de pause entre maintenant et un an")
    ends = current.paused_until if current is not None else None
    if ends is not None and ends > now and (paused_until is None or paused_until < ends):
        raise HTTPException(409, "pause en cours : elle peut être prolongée, pas raccourcie")
    values = {
        "daily_notification_cap": body.daily_notification_cap,
        "paused_until": paused_until,
        "updated_at": now,
    }
    await session.execute(
        insert(ResponsibleGaming)
        .values(user_id=user_id, **values)
        .on_conflict_do_update(index_elements=["user_id"], set_=values)
    )
    await session.commit()
    return _rg_out(await session.get(ResponsibleGaming, user_id, populate_existing=True))
