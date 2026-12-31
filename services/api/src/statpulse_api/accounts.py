"""Routes des comptes et du webhook RevenueCat (ADR 0008)."""

from __future__ import annotations

import logging
import uuid
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_api import auth, revenuecat, schemas
from statpulse_api.apple import AppleTokenError, AppleTokens
from statpulse_api.runtime import (
    auth_rate_limit,
    login_rate_limit,
    rate_limit,
    refresh_rate_limit,
    runtime,
    session_dep,
)
from statpulse_core import admin_security
from statpulse_core.clock import real_now
from statpulse_core.countries import country_allowed
from statpulse_core.models import AccountDeletion, AuthIdentity, Entitlement, User
from statpulse_core.settings import Settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["comptes"])
Session = Annotated[AsyncSession, Depends(session_dep)]
CurrentUser = Annotated[uuid.UUID, Depends(auth.required_user)]
ADULT_AGE = 18
UNAUTHORIZED: dict[int | str, dict[str, Any]] = {401: {"description": "Non authentifié"}}


def _settings(request: Request) -> Settings:
    return runtime(request).settings


def _age(birth: date, today: date) -> int:
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def _require_adult(birth: date) -> None:
    if _age(birth, real_now().date()) < ADULT_AGE:
        raise HTTPException(422, "l'application est réservée aux personnes de 18 ans et plus")


def _require_launch_country(country: str, settings: Settings) -> None:
    """Pays hors de `LAUNCH_COUNTRIES` (si la liste n'est pas vide) : inscription refusée."""
    launch = settings.launch_country_list
    if not country_allowed(country, launch):
        raise HTTPException(
            422,
            {
                "code": "country_not_available",
                "message": "l'application n'est pas encore ouverte dans ce pays",
                "launch_countries": list(launch),
            },
        )


async def _tokens(session: AsyncSession, user_id: uuid.UUID, settings: Settings) -> schemas.Tokens:
    access, ttl = auth.issue_access(user_id, settings)
    refresh = await auth.issue_refresh(session, user_id, settings)
    return schemas.Tokens(access_token=access, expires_in=ttl, refresh_token=refresh)


@router.post(
    "/auth/register",
    response_model=schemas.Tokens,
    status_code=201,
    operation_id="register",
    dependencies=[Depends(auth_rate_limit)],
)
async def register(
    request: Request, body: schemas.RegisterRequest, session: Session
) -> schemas.Tokens:
    """Crée un compte e-mail + mot de passe (18 ans et plus, déclaratif ; date non conservée)."""
    settings = _settings(request)
    auth._secret(settings)  # refuser avant d'écrire si les jetons ne peuvent pas être signés
    _require_adult(body.birth_date)
    _require_launch_country(body.country, settings)
    user = User(
        email=body.email.strip().lower(),
        password_hash=await auth.hash_password(body.password),
        country=body.country,
        locale=body.locale,
        adult_confirmed_at=real_now(),
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "un compte existe déjà avec cet e-mail") from exc
    tokens = await _tokens(session, user.id, settings)
    await session.commit()
    return tokens


@router.post(
    "/auth/login",
    response_model=schemas.Tokens,
    operation_id="login",
    dependencies=[Depends(auth_rate_limit), Depends(login_rate_limit)],
    responses=UNAUTHORIZED,
)
async def login(request: Request, body: schemas.LoginRequest, session: Session) -> schemas.Tokens:
    settings = _settings(request)
    user = (
        await session.execute(
            # verrou : une réinitialisation du mot de passe en cours passe avant (aucun jeton
            # créé avec l'ancien mot de passe ne survit à la révocation)
            select(User).where(User.email == body.email.strip().lower()).with_for_update()
        )
    ).scalar_one_or_none()
    if not await auth.verify_password(user.password_hash if user else None, body.password):
        raise HTTPException(401, "e-mail ou mot de passe incorrect")
    assert user is not None and user.password_hash is not None
    if auth.needs_rehash(user.password_hash):
        user.password_hash = await auth.hash_password(body.password)
    tokens = await _tokens(session, user.id, settings)
    await session.commit()
    return tokens


async def _social(
    request: Request, provider: auth.Provider, body: schemas.SocialLoginRequest, session: Session
) -> schemas.Tokens:
    settings = _settings(request)
    rt = runtime(request)
    try:
        identity = await rt.id_verifier().verify(provider, body.id_token)
    except auth.AuthError as exc:
        raise HTTPException(401, str(exc)) from exc
    found = (
        await session.execute(
            select(AuthIdentity).where(
                AuthIdentity.provider == provider, AuthIdentity.subject == identity.subject
            )
        )
    ).scalar_one_or_none()
    email_hash = auth.email_hash(identity.email, settings)
    if found is not None:
        user_id = found.user_id
        row = found
        if email_hash and found.email_hash != email_hash:
            found.email_hash = email_hash  # adresse changée chez le fournisseur, ou ancien compte
    else:  # première connexion : création du compte, profil obligatoire
        if body.birth_date is None or body.country is None:
            raise HTTPException(
                422,
                {
                    "code": "profile_required",
                    "message": "première connexion : date de naissance et pays requis",
                },
            )
        _require_adult(body.birth_date)
        _require_launch_country(body.country, settings)
        user = User(country=body.country, locale=body.locale, adult_confirmed_at=real_now())
        session.add(user)
        await session.flush()
        row = AuthIdentity(
            user_id=user.id,
            provider=provider,
            subject=identity.subject,
            email_hash=email_hash,
        )
        session.add(row)
        try:
            await session.flush()
        except IntegrityError as exc:  # deux premières connexions simultanées
            await session.rollback()
            raise HTTPException(409, "connexion en cours : réessayer") from exc
        user_id = user.id
    if provider == "apple" and body.authorization_code:
        await _keep_apple_token(rt.apple_tokens(), row, identity.audience, body.authorization_code)
    tokens = await _tokens(session, user_id, settings)
    await session.commit()
    return tokens


async def _keep_apple_token(
    apple: AppleTokens, row: AuthIdentity, client_id: str | None, code: str
) -> None:
    """Échange le code d'autorisation d'Apple contre le jeton révoqué à la suppression du
    compte. Un échec ne bloque pas la connexion : le compte n'aura simplement pas de jeton à
    révoquer (journalisé)."""
    if not apple.configured or not client_id:
        log.warning("Sign in with Apple : révocation non configurée, code non échangé")
        return
    try:
        row.apple_refresh_token = await apple.exchange(client_id, code)
    except AppleTokenError as exc:
        log.warning("Sign in with Apple : code non échangé, %s", exc)
        return
    row.apple_client_id = client_id


async def _revoke_apple(session: AsyncSession, user_id: uuid.UUID, apple: AppleTokens) -> None:
    """Révoque chez Apple les autorisations du compte (exigence d'Apple). Un échec n'empêche
    jamais la suppression : il est journalisé, sans jeton."""
    rows = (
        await session.execute(
            select(AuthIdentity).where(
                AuthIdentity.user_id == user_id, AuthIdentity.provider == "apple"
            )
        )
    ).scalars()
    for row in rows:
        if row.apple_refresh_token is None:  # clé absente ou code échoué à la connexion
            log.warning("Sign in with Apple : compte sans jeton, autorisation non révoquée")
            continue
        if not apple.configured or not row.apple_client_id:
            log.warning("Sign in with Apple : autorisation non révoquée (non configurée)")
            continue
        try:
            await apple.revoke(row.apple_client_id, row.apple_refresh_token)
        except AppleTokenError as exc:
            log.warning("Sign in with Apple : autorisation non révoquée, %s", exc)
            continue
        log.info("Sign in with Apple : autorisation révoquée")


@router.post(
    "/auth/apple",
    response_model=schemas.Tokens,
    operation_id="loginWithApple",
    dependencies=[Depends(auth_rate_limit)],
    responses=UNAUTHORIZED,
)
async def login_apple(
    request: Request, body: schemas.SocialLoginRequest, session: Session
) -> schemas.Tokens:
    """Sign in with Apple : jeton d'identité vérifié (signature, émetteur, audience)."""
    return await _social(request, "apple", body, session)


@router.post(
    "/auth/google",
    response_model=schemas.Tokens,
    operation_id="loginWithGoogle",
    dependencies=[Depends(auth_rate_limit)],
    responses=UNAUTHORIZED,
)
async def login_google(
    request: Request, body: schemas.SocialLoginRequest, session: Session
) -> schemas.Tokens:
    """Google Sign-In : jeton d'identité vérifié (signature, émetteur, audience)."""
    return await _social(request, "google", body, session)


@router.post(
    "/auth/refresh",
    response_model=schemas.Tokens,
    operation_id="refreshTokens",
    dependencies=[Depends(refresh_rate_limit)],
    responses=UNAUTHORIZED,
)
async def refresh(
    request: Request, body: schemas.RefreshRequest, session: Session
) -> schemas.Tokens:
    """Échange le jeton de rafraîchissement contre une nouvelle paire (l'ancien est révoqué)."""
    settings = _settings(request)
    try:
        user_id, new_refresh = await auth.rotate_refresh(session, body.refresh_token, settings)
    except auth.AuthError as exc:
        await session.commit()  # la révocation de la famille (vol) est conservée
        raise HTTPException(401, str(exc)) from exc
    access, ttl = auth.issue_access(user_id, settings)
    await session.commit()
    return schemas.Tokens(access_token=access, expires_in=ttl, refresh_token=new_refresh)


@router.post("/auth/logout", status_code=204, operation_id="logout")
async def logout(body: schemas.RefreshRequest, session: Session) -> Response:
    """Révoque la session (le jeton de rafraîchissement et toute sa famille)."""
    await auth.revoke_token(session, body.refresh_token)
    await session.commit()
    return Response(status_code=204)


@router.get(
    "/me",
    response_model=schemas.Me,
    operation_id="getMe",
    dependencies=[Depends(rate_limit)],
    responses=UNAUTHORIZED,
)
async def me(request: Request, user_id: CurrentUser, session: Session) -> schemas.Me:
    """Profil et droits du compte (lus côté serveur, jamais fournis par l'app)."""
    user = await auth.load_user(session, user_id)
    settings = _settings(request)
    providers = list(
        (
            await session.execute(
                select(AuthIdentity.provider).where(AuthIdentity.user_id == user_id)
            )
        ).scalars()
    )
    if user.password_hash:
        providers.insert(0, "password")
    now = real_now()
    rows = (
        await session.execute(select(Entitlement).where(Entitlement.user_id == user_id))
    ).scalars()
    entitlements = [
        schemas.EntitlementOut(
            entitlement=e.entitlement,
            expires_at=e.expires_at,
            active=e.expires_at is None or e.expires_at > now,
        )
        for e in rows
    ]
    return schemas.Me(
        id=str(user.id),
        email=user.email,
        country=user.country,
        locale=user.locale,
        created_at=user.created_at,
        providers=providers,  # type: ignore[arg-type]
        vip=await auth.is_vip(session, user_id, settings),
        entitlements=entitlements,
    )


@router.delete(
    "/me",
    status_code=204,
    operation_id="deleteMe",
    dependencies=[Depends(rate_limit)],
    responses=UNAUTHORIZED,
)
async def delete_me(request: Request, user_id: CurrentUser, session: Session) -> Response:
    """Supprime le compte et ses données personnelles (e-mail, connexions, jetons, droits).

    Le journal des webhooks garde les identifiants d'événements (idempotence), vidés de leur
    contenu. L'abonnement lui-même se résilie dans l'App Store ou Google Play.
    """
    user = await auth.load_user(session, user_id)
    await delete_account(session, user, source="self", apple=runtime(request).apple_tokens())
    await session.commit()
    return Response(status_code=204)


async def delete_account(
    session: AsyncSession,
    user: User,
    *,
    source: Literal["self", "web", "admin"],
    apple: AppleTokens,
) -> None:
    """Efface le compte et ses données personnelles ; garde une trace sans donnée personnelle
    (empreinte de l'identifiant, date, origine). Révoque d'abord les autorisations Sign in with
    Apple. L'appelant valide la transaction."""
    user_id = user.id
    await _revoke_apple(session, user_id, apple)
    await revenuecat.scrub_user(session, user_id)
    await session.delete(user)  # identités, jetons et droits : ON DELETE CASCADE
    session.add(AccountDeletion(user_ref=admin_security.user_ref(user_id), source=source))


@router.post(
    "/webhooks/revenuecat",
    response_model=schemas.WebhookAck,
    operation_id="revenuecatWebhook",
    tags=["webhooks"],
    include_in_schema=False,
)
async def revenuecat_webhook(request: Request, session: Session) -> schemas.WebhookAck:
    """Webhook RevenueCat (en-tête `Authorization` partagé) ; seule source des droits VIP."""
    if not revenuecat.authorized(request.headers.get("authorization"), _settings(request)):
        raise HTTPException(401, "webhook non authentifié")
    try:
        body = await request.json()
        status = await revenuecat.apply(session, body, _settings(request))
    except (ValueError, TypeError, AttributeError, DBAPIError) as exc:
        # corps illisible ou valeur hors format (longueur, \u0000) : 400 plutôt qu'un 500 rejoué
        await session.rollback()
        raise HTTPException(400, "corps de webhook invalide") from exc
    await session.commit()
    log.info("webhook RevenueCat : %s", status)
    return schemas.WebhookAck(status=status)  # type: ignore[arg-type]
