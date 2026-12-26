"""Liens envoyés par e-mail (docs/adr/0014-e-mails-transactionnels.md).

- Suppression du compte depuis le site, sans l'app (exigence Google Play) : la personne tape
  son adresse, reçoit un lien à usage unique, puis confirme sur le site (deux étapes : ouvrir
  le lien ne supprime rien, un scanner d'e-mails ne peut donc pas déclencher la suppression).
  Comptes e-mail : adresse du compte. Comptes Apple/Google : empreinte de l'adresse vérifiée
  par le fournisseur (`auth_identities.email_hash`) ; le lien part à l'adresse tapée.
- Mot de passe oublié (comptes e-mail) : lien à usage unique vers une page du site qui fixe
  un nouveau mot de passe et déconnecte tous les appareils.

Les demandes répondent toujours 202 (aucune information sur l'existence d'un compte), sont
limitées par IP et par adresse, et n'écrivent jamais l'adresse dans les logs.
"""

from __future__ import annotations

import hashlib
import secrets
import urllib.parse
from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_api import auth, schemas
from statpulse_api.accounts import delete_account
from statpulse_api.mailer import Email
from statpulse_api.runtime import _limit, auth_rate_limit, client_key, runtime, session_dep
from statpulse_core.clock import real_now
from statpulse_core.models import AuthIdentity, EmailToken, RefreshToken, User

router = APIRouter(prefix="/v1", tags=["comptes"])
Session = Annotated[AsyncSession, Depends(session_dep)]
Purpose = Literal["delete", "reset"]

ACCEPTED = schemas.EmailLinkAccepted(
    message="Si un compte correspond à cette adresse, un e-mail vient d'être envoyé."
)

TEXTS: dict[str, dict[Purpose, tuple[str, str]]] = {
    "fr": {
        "delete": (
            "StatPulse : confirmer la suppression de votre compte",
            "Bonjour,\n\nVous avez demandé la suppression de votre compte StatPulse. Pour la "
            "confirmer, ouvrez ce lien puis validez sur la page (valable {minutes} minutes, "
            "une seule fois) :\n\n{link}\n\nSi vous n'êtes pas à l'origine de cette demande, "
            "ignorez cet e-mail : votre compte reste actif.\n\nUn abonnement en cours se "
            "résilie dans l'App Store ou Google Play : supprimer le compte ne l'arrête pas.\n",
        ),
        "reset": (
            "StatPulse : choisir un nouveau mot de passe",
            "Bonjour,\n\nPour choisir un nouveau mot de passe, ouvrez ce lien (valable "
            "{minutes} minutes, une seule fois) :\n\n{link}\n\nSi vous n'êtes pas à l'origine "
            "de cette demande, ignorez cet e-mail : votre mot de passe ne change pas.\n",
        ),
    },
    "en": {
        "delete": (
            "StatPulse: confirm your account deletion",
            "Hello,\n\nYou asked to delete your StatPulse account. To confirm, open this link "
            "and validate on the page (valid for {minutes} minutes, once):\n\n{link}\n\nIf you "
            "did not ask for this, ignore this e-mail: your account stays active.\n\nAn active "
            "subscription is cancelled in the App Store or Google Play: deleting the account "
            "does not stop it.\n",
        ),
        "reset": (
            "StatPulse: choose a new password",
            "Hello,\n\nTo choose a new password, open this link (valid for {minutes} minutes, "
            "once):\n\n{link}\n\nIf you did not ask for this, ignore this e-mail: your password "
            "does not change.\n",
        ),
    },
}
PAGES: dict[Purpose, str] = {"delete": "account-deletion/confirm", "reset": "reset-password"}


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def _limit_email(request: Request, email: str) -> None:
    """Limites par IP et par adresse ; 503 avant toute recherche si l'envoi n'est pas
    configuré (la réponse ne dépend donc jamais de l'existence du compte)."""
    rt = runtime(request)
    if not rt.settings.site_url:
        raise HTTPException(503, "envoi de liens non configuré (SITE_URL)")
    limit = rt.settings.auth_rate_limit_per_minute
    await _limit(rt, f"rl-mail-ip:{client_key(request, rt.settings)}", limit)
    await _limit(rt, f"rl-mail:{hashlib.sha256(email.encode()).hexdigest()[:32]}", 3)


async def _find_for_deletion(session: AsyncSession, email: str, request: Request) -> User | None:
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is not None:
        return user
    digest = auth.email_hash(email, runtime(request).settings)
    if digest is None:
        return None
    identity = (
        (await session.execute(select(AuthIdentity).where(AuthIdentity.email_hash == digest)))
        .scalars()
        .first()
    )
    return await session.get(User, identity.user_id) if identity else None


async def _send_link(
    request: Request,
    session: AsyncSession,
    tasks: BackgroundTasks,
    user: User,
    email: str,
    purpose: Purpose,
    locale: str,
) -> None:
    rt = runtime(request)
    settings = rt.settings
    now = real_now()
    # un seul lien valable à la fois par compte et par usage
    await session.execute(
        delete(EmailToken).where(EmailToken.user_id == user.id, EmailToken.purpose == purpose)
    )
    token = secrets.token_urlsafe(32)
    minutes = settings.email_link_minutes
    session.add(
        EmailToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=_digest(token),
            expires_at=now + timedelta(minutes=minutes),
        )
    )
    await session.commit()
    lang = locale if locale in TEXTS else "fr"
    link = (
        f"{settings.site_url.rstrip('/')}/{lang}/{PAGES[purpose]}?token={urllib.parse.quote(token)}"
    )
    subject, body = TEXTS[lang][purpose]
    # envoi après la réponse : même délai de réponse qu'un compte existe ou non
    tasks.add_task(
        rt.email_sender().send,
        Email(to=email, subject=subject, text=body.format(minutes=minutes, link=link)),
    )


async def _consume(session: AsyncSession, token: str, purpose: Purpose) -> User:
    """Jeton valable (bon usage, non expiré, jamais utilisé), ligne verrouillée ; sinon 410."""
    row = (
        await session.execute(
            select(EmailToken)
            .where(EmailToken.token_hash == _digest(token), EmailToken.purpose == purpose)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None or row.used_at is not None or row.expires_at <= real_now():
        raise HTTPException(410, "lien invalide, expiré ou déjà utilisé : en demander un nouveau")
    user = await session.get(User, row.user_id)
    if user is None:
        raise HTTPException(410, "lien invalide, expiré ou déjà utilisé : en demander un nouveau")
    row.used_at = real_now()
    return user


@router.post(
    "/account/deletion-request",
    status_code=202,
    response_model=schemas.EmailLinkAccepted,
    operation_id="requestAccountDeletion",
    dependencies=[Depends(auth_rate_limit)],
)
async def request_deletion(
    request: Request, body: schemas.EmailLinkRequest, session: Session, tasks: BackgroundTasks
) -> schemas.EmailLinkAccepted:
    """Envoie un lien de confirmation de suppression à l'adresse tapée, si elle correspond à un
    compte (e-mail, ou adresse vérifiée Apple/Google). Réponse identique dans tous les cas."""
    email = body.email.strip().lower()
    await _limit_email(request, email)
    user = await _find_for_deletion(session, email, request)
    if user is not None:
        await _send_link(request, session, tasks, user, email, "delete", body.locale)
    return ACCEPTED


@router.post(
    "/account/deletion-confirm",
    status_code=204,
    operation_id="confirmAccountDeletion",
    dependencies=[Depends(auth_rate_limit)],
    responses={410: {"description": "Lien invalide, expiré ou déjà utilisé"}},
)
async def confirm_deletion(body: schemas.EmailLinkConfirm, session: Session) -> Response:
    """Supprime le compte du lien (même effet que dans l'app) ; trace anonymisée `web`."""
    user = await _consume(session, body.token, "delete")
    await delete_account(session, user, source="web")
    await session.commit()
    return Response(status_code=204)


@router.post(
    "/auth/password-reset-request",
    status_code=202,
    response_model=schemas.EmailLinkAccepted,
    operation_id="requestPasswordReset",
    dependencies=[Depends(auth_rate_limit)],
)
async def request_password_reset(
    request: Request, body: schemas.EmailLinkRequest, session: Session, tasks: BackgroundTasks
) -> schemas.EmailLinkAccepted:
    """Envoie un lien pour choisir un nouveau mot de passe (comptes e-mail seulement).
    Réponse identique dans tous les cas."""
    email = body.email.strip().lower()
    await _limit_email(request, email)
    user = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if user is not None and user.password_hash is not None:
        await _send_link(request, session, tasks, user, email, "reset", body.locale)
    return ACCEPTED


@router.post(
    "/auth/password-reset",
    status_code=204,
    operation_id="resetPassword",
    dependencies=[Depends(auth_rate_limit)],
    responses={410: {"description": "Lien invalide, expiré ou déjà utilisé"}},
)
async def reset_password(body: schemas.PasswordReset, session: Session) -> Response:
    """Fixe le nouveau mot de passe et déconnecte tous les appareils (jetons révoqués)."""
    user = await _consume(session, body.token, "reset")
    user.password_hash = await auth.hash_password(body.password)
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=real_now())
    )
    await session.commit()
    return Response(status_code=204)
