"""Webhooks RevenueCat : seule source des droits VIP (règle 4).

- Authentification : RevenueCat envoie l'en-tête `Authorization` configuré dans son tableau de
  bord ; on le compare en temps constant à `REVENUECAT_WEBHOOK_SECRET`.
- Idempotence : chaque événement est inscrit une fois (`revenuecat_events`, clé = id de
  l'événement) ; une seconde livraison du même id ne change rien.
- Ordre : un événement plus ancien que le dernier appliqué à un droit est noté `stale`.
- `app_user_id` est l'identifiant du compte StatPulse (l'app appelle `Purchases.logIn` avec).
"""

from __future__ import annotations

import hmac
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_core.clock import real_now
from statpulse_core.models import Entitlement, RevenueCatEvent, User
from statpulse_core.settings import Settings

GRANTS = {
    "INITIAL_PURCHASE",
    "RENEWAL",
    "PRODUCT_CHANGE",
    "UNCANCELLATION",
    "NON_RENEWING_PURCHASE",
    "SUBSCRIPTION_EXTENDED",
    "TEMPORARY_ENTITLEMENT_GRANT",
    "REFUND_REVERSED",
}
# l'expiration portée par l'événement fait foi (remboursement : immédiate ; résiliation : fin
# de la période payée ; problème de paiement : période de grâce)
EXPIRY_UPDATES = {"CANCELLATION", "EXPIRATION", "BILLING_ISSUE"}


def authorized(header: str | None, settings: Settings) -> bool:
    secret = settings.revenuecat_webhook_secret
    if secret is None or not secret.get_secret_value() or not header:
        return False
    expected = secret.get_secret_value().strip()
    received = header.strip()
    # RevenueCat envoie la valeur configurée telle quelle : valeur exacte, ou valeur nue si l'un
    # des deux côtés porte le préfixe « Bearer »
    candidates = {received, received.removeprefix("Bearer ").strip()}
    accepted = {expected, expected.removeprefix("Bearer ").strip()}
    return any(hmac.compare_digest(c.encode(), e.encode()) for c in candidates for e in accepted)


def _ms(value: Any) -> datetime | None:
    if value is None:
        return None
    return datetime.fromtimestamp(int(value) / 1000, tz=UTC)


def _candidate_ids(event: dict[str, Any]) -> list[uuid.UUID]:
    raw = [
        event.get("app_user_id"),
        event.get("original_app_user_id"),
        *(event.get("aliases") or []),
    ]
    ids: list[uuid.UUID] = []
    for value in raw:
        try:
            parsed = uuid.UUID(str(value))
        except ValueError:
            continue  # identifiant anonyme RevenueCat ($RCAnonymousID:...) : pas un compte
        if parsed not in ids:
            ids.append(parsed)
    return ids


async def _user_of(session: AsyncSession, event: dict[str, Any]) -> uuid.UUID | None:
    for candidate in _candidate_ids(event):
        if await session.get(User, candidate) is not None:
            return candidate
    return None


def _entitlement_ids(event: dict[str, Any]) -> list[str]:
    ids = list(event.get("entitlement_ids") or [])
    if not ids and event.get("entitlement_id"):
        ids = [event["entitlement_id"]]
    return [str(i) for i in ids]


async def _upsert(
    session: AsyncSession,
    user_id: uuid.UUID,
    name: str,
    *,
    expires_at: datetime | None,
    product_id: str | None,
    event_id: str,
    event_at: datetime,
) -> bool:
    """Applique l'état porté par l'événement, sauf s'il est plus ancien que le dernier appliqué."""
    current = await session.get(Entitlement, (user_id, name), with_for_update=True)
    if current is not None and current.last_event_at > event_at:
        return False
    if current is None:
        session.add(
            Entitlement(
                user_id=user_id,
                entitlement=name,
                expires_at=expires_at,
                product_id=product_id,
                last_event_id=event_id,
                last_event_at=event_at,
            )
        )
    else:
        current.expires_at = expires_at
        current.product_id = product_id
        current.last_event_id = event_id
        current.last_event_at = event_at
        current.updated_at = real_now()
    await session.flush()
    return True


async def apply(session: AsyncSession, body: dict[str, Any], settings: Settings) -> str:
    """Inscrit et applique un webhook ; renvoie applied, ignored, stale ou duplicate."""
    event = body.get("event")
    if not isinstance(event, dict) or not event.get("id") or not event.get("type"):
        raise ValueError("événement RevenueCat sans id ni type")
    event_id = str(event["id"])
    event_type = str(event["type"])
    event_at = _ms(event.get("event_timestamp_ms")) or real_now()
    inserted = await session.execute(
        insert(RevenueCatEvent)
        .values(
            event_id=event_id,
            event_type=event_type,
            app_user_id=str(event.get("app_user_id") or "") or None,
            event_at=event_at,
            status="ignored",
            payload=event,
        )
        .on_conflict_do_nothing(index_elements=["event_id"])
        .returning(RevenueCatEvent.event_id)
    )
    if inserted.first() is None:
        return "duplicate"
    status = await _apply(session, event, event_type, event_id, event_at, settings)
    row = await session.get(RevenueCatEvent, event_id)
    assert row is not None
    row.status = status
    if status == "ignored" and not await _concerns_a_user(session, event):
        # aucun compte StatPulse concerné (inconnu ou supprimé) : on ne garde que l'id
        row.payload = {}
        row.app_user_id = None
    await session.flush()
    return status


async def _apply(
    session: AsyncSession,
    event: dict[str, Any],
    event_type: str,
    event_id: str,
    event_at: datetime,
    settings: Settings,
) -> str:
    if settings.app_env == "production" and event.get("environment") == "SANDBOX":
        return "ignored"  # un achat de test ne donne jamais de droit en production
    if event_type == "TRANSFER":
        return await _transfer(session, event, event_id, event_at)
    if event_type not in GRANTS | EXPIRY_UPDATES:
        return "ignored"
    user_id = await _user_of(session, event)
    names = _entitlement_ids(event)
    if user_id is None or not names:
        return "ignored"
    expires_at = _ms(event.get("expiration_at_ms"))
    if event_type in EXPIRY_UPDATES and expires_at is None:
        expires_at = event_at  # jamais « sans expiration » sur une résiliation ou un impayé
    if event_type == "EXPIRATION" and expires_at is not None and expires_at > event_at:
        expires_at = event_at
    if event_type in GRANTS and expires_at is None and event_type != "NON_RENEWING_PURCHASE":
        return "ignored"  # un abonnement sans date d'expiration n'est pas un achat à vie
    applied = [
        await _upsert(
            session,
            user_id,
            name,
            expires_at=expires_at,
            product_id=event.get("product_id"),
            event_id=event_id,
            event_at=event_at,
        )
        for name in names
    ]
    return "applied" if any(applied) else "stale"


async def _transfer(
    session: AsyncSession, event: dict[str, Any], event_id: str, event_at: datetime
) -> str:
    """Achats transférés d'un compte à un autre (restauration sur un autre compte)."""
    sources = _candidate_ids({"aliases": event.get("transferred_from") or []})
    targets = [
        t
        for t in _candidate_ids({"aliases": event.get("transferred_to") or []})
        if await session.get(User, t) is not None
    ]
    rows = list(
        (
            await session.execute(select(Entitlement).where(Entitlement.user_id.in_(sources)))
        ).scalars()
    )
    if not rows:
        return "ignored"
    if targets:
        # plusieurs sources : on garde, par droit, l'expiration la plus tardive (nulle = à vie)
        best: dict[str, Entitlement] = {}
        for row in rows:
            kept = best.get(row.entitlement)
            if kept is None or (
                kept.expires_at is not None
                and (row.expires_at is None or row.expires_at > kept.expires_at)
            ):
                best[row.entitlement] = row
        for row in best.values():
            await _upsert(
                session,
                targets[0],
                row.entitlement,
                expires_at=row.expires_at,
                product_id=row.product_id,
                event_id=event_id,
                event_at=event_at,
            )
    # l'achat a quitté ces comptes : ils perdent le droit, même vers un compte anonyme
    await session.execute(delete(Entitlement).where(Entitlement.user_id.in_(sources)))
    return "applied"


async def _concerns_a_user(session: AsyncSession, event: dict[str, Any]) -> bool:
    ids = _candidate_ids(
        {
            "aliases": [
                event.get("app_user_id"),
                event.get("original_app_user_id"),
                *(event.get("aliases") or []),
                *(event.get("transferred_from") or []),
                *(event.get("transferred_to") or []),
            ]
        }
    )
    for candidate in ids:
        if await session.get(User, candidate) is not None:
            return True
    return False


async def scrub_user(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Suppression de compte : le journal garde l'id d'événement (idempotence), pas le contenu."""
    await session.execute(
        text(
            "UPDATE revenuecat_events SET app_user_id = NULL, payload = '{}'::jsonb "
            "WHERE app_user_id = :uid OR payload::text LIKE :pattern"
        ).bindparams(uid=str(user_id), pattern=f"%{user_id}%")
    )
