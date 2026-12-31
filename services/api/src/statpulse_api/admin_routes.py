"""Back-office : `/v1/admin/*` (docs/adr/0013-back-office.md).

Le back-office web ne passe que par ces routes, jamais par la base. Lecture : rôle `viewer`.
Données et journal : `operator`. Drapeaux et comptes utilisateurs : `admin`. Chaque
modification est inscrite au journal d'audit dans la même transaction, avec son motif ; les
corrections du journal des pronostics passent par les garde-fous existants du moteur (ligne
d'annulation ou de remplacement, jamais de modification).
"""

from __future__ import annotations

import math
import uuid
from datetime import timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from statpulse_api import admin_schemas as s
from statpulse_api import queries
from statpulse_api.accounts import delete_account
from statpulse_api.admin_auth import (
    Admin,
    AdminContext,
    AnyWriter,
    Operator,
    Viewer,
    admin_guard,
    audit,
    login,
    logout,
)
from statpulse_api.runtime import app_time, runtime, session_dep
from statpulse_core import admin_security, clock
from statpulse_core.countries import country_allowed
from statpulse_core.models import (
    AccountDeletion,
    AuditLog,
    AuthIdentity,
    Device,
    Entitlement,
    FeatureFlag,
    Feedback,
    JobRun,
    LedgerDailyHash,
    LedgerEntry,
    LedgerPublication,
    ModelVersion,
    Prediction,
    RefreshToken,
    UnmatchedEntity,
    User,
)
from statpulse_core.models.base import ANY
from statpulse_core.settings import Settings
from statpulse_engine import ledger, service
from statpulse_engine.features import FeatureError
from statpulse_engine.predictor import EngineError
from statpulse_ingest import report, unmatched
from statpulse_providers.config import API_SPORTS_DEFAULT_DAILY_LIMIT
from statpulse_providers.quota import QuotaGuard

router = APIRouter(prefix="/v1/admin", tags=["admin"], dependencies=[Depends(admin_guard)])
Session = Annotated[AsyncSession, Depends(session_dep)]

VALUE_BETS = "value_bets_enabled"


def _me(ctx: AdminContext, settings: Settings) -> s.AdminMe:
    return s.AdminMe(
        id=ctx.admin.id,
        email=ctx.admin.email,
        role=ctx.admin.role,  # type: ignore[arg-type]
        csrf_token=ctx.session.csrf_token,
        expires_at=ctx.session.expires_at,
        idle_minutes=settings.admin_session_idle_minutes,
    )


# --------------------------------------------------------------------------- session


@router.post("/auth/login", response_model=s.AdminMe, operation_id="adminLogin")
async def admin_login(
    body: s.LoginRequest, request: Request, response: Response, db: Session
) -> s.AdminMe:
    """E-mail, mot de passe et code TOTP, toujours ensemble : pas de session sans 2FA."""
    admin, session = await login(request, response, db, body.email, body.password, body.code)
    ip = session.ip or ""
    return _me(AdminContext(admin, session, ip), runtime(request).settings)


@router.post("/auth/logout", status_code=204, operation_id="adminLogout")
async def admin_logout(response: Response, ctx: AnyWriter, db: Session) -> Response:
    await logout(response, db, ctx)
    response.status_code = 204
    return response


@router.get("/me", response_model=s.AdminMe, operation_id="adminMe")
async def admin_me(request: Request, ctx: Viewer) -> s.AdminMe:
    return _me(ctx, runtime(request).settings)


# --------------------------------------------------------------------------- santé


@router.get("/health", response_model=s.Health, operation_id="adminHealth")
async def admin_health(request: Request, ctx: Viewer, db: Session) -> s.Health:
    """Services, quota API-Sports (sans appel réseau), dernières exécutions, tâches en pause."""
    rt = runtime(request)
    settings = rt.settings
    services = [s.ServiceState(name="database", ok=True)]
    try:
        await rt.store.set("admin:health", b"1", 10)
        cache_ok = await rt.store.get("admin:health") == b"1"
        services.append(s.ServiceState(name="cache", ok=cache_ok, detail=type(rt.store).__name__))
    except Exception as exc:  # noqa: BLE001 - état affiché, jamais levé
        services.append(s.ServiceState(name="cache", ok=False, detail=type(exc).__name__))

    quota = None
    if rt.sessions is not None:
        plan = settings.api_sports_plan.lower()
        limit_default = settings.api_sports_daily_limit or API_SPORTS_DEFAULT_DAILY_LIMIT.get(
            plan, 100
        )
        guard = QuotaGuard(
            rt.sessions,
            "api_sports",
            default_limit=limit_default,
            reserve_fraction=settings.provider_quota_reserve,
        )
        remaining, limit = await guard.remaining()
        reserve = math.ceil(limit * settings.provider_quota_reserve)
        quota = s.QuotaState(
            provider="api_sports",
            remaining=remaining,
            daily_limit=limit,
            reserve=reserve,
            blocked=remaining <= reserve,
        )

    since = clock.real_now() - timedelta(hours=24)
    last = (
        await db.execute(
            text(
                "SELECT DISTINCT ON (job_name) job_name, status, started_at, finished_at, error "
                "FROM job_runs ORDER BY job_name, started_at DESC"
            )
        )
    ).all()
    failures = dict(
        (
            await db.execute(
                select(JobRun.job_name, func.count())
                .where(JobRun.status == "failed", JobRun.started_at >= since)
                .group_by(JobRun.job_name)
            )
        ).all()
    )
    jobs = [
        s.JobState(
            job_name=r.job_name,
            status=r.status,
            started_at=r.started_at,
            finished_at=r.finished_at,
            error=r.error,
            failures_24h=int(failures.get(r.job_name, 0)),
        )
        for r in last
    ]
    now = await app_time(db, rt.mode)
    return s.Health(
        mode=rt.mode,
        now=now.now,
        services=services,
        switches={
            "beat": settings.statpulse_beat_enabled,
            "retrain": settings.statpulse_retrain_enabled,
            "notifications": settings.notifications_enabled,
        },
        quota=quota,
        jobs=jobs,
        paused=[j for j in jobs if j.status == "paused"],
    )


# --------------------------------------------------------------------------- données


@router.get("/data/coverage", response_model=list[s.CoverageRow], operation_id="adminCoverage")
async def admin_coverage(
    ctx: Viewer,
    db: Session,
    competition: int | None = None,
    season: int | None = None,
) -> list[s.CoverageRow]:
    """Rapport de couverture (`statpulse data-report`)."""
    rows = await report.build_report(db, competition=competition, season=season)
    return [
        s.CoverageRow(
            competition=r.competition,
            name=r.name,
            season=r.season,
            fixtures=r.fixtures,
            with_result=r.with_result,
            with_absences=r.with_absences,
            with_player_stats=r.with_player_stats,
            duplicates=r.duplicates,
            unmatched=r.unmatched,
            ok=r.ok,
        )
        for r in rows
    ]


def _unmatched_out(e: UnmatchedEntity) -> s.Unmatched:
    return s.Unmatched.model_validate(e, from_attributes=True)


@router.get("/data/unmatched", response_model=list[s.Unmatched], operation_id="adminUnmatched")
async def admin_unmatched(ctx: Viewer, db: Session) -> list[s.Unmatched]:
    return [_unmatched_out(e) for e in await unmatched.list_unmatched(db)]


async def _resolve(
    db: AsyncSession, ctx: AdminContext, entity_id: int, action: str, run: Any
) -> s.TeamOut:
    entity = await db.get(UnmatchedEntity, entity_id)
    before = _unmatched_out(entity).model_dump(mode="json") if entity else None
    try:
        team = await run()
    except unmatched.UnmatchedError as exc:
        await db.rollback()
        raise HTTPException(409, str(exc)) from exc
    out = s.TeamOut(id=team.id, internal_key=team.internal_key, name=team.name)
    audit(
        db,
        ctx,
        action,
        target_type="unmatched_entity",
        target_id=entity_id,
        before=before,
        after=out.model_dump(mode="json"),
    )
    await db.commit()
    return out


@router.post(
    "/data/unmatched/{entity_id}/adopt",
    response_model=s.TeamOut,
    operation_id="adminAdoptUnmatched",
)
async def admin_adopt(
    entity_id: int, body: s.AdoptRequest, ctx: Operator, db: Session
) -> s.TeamOut:
    """Crée explicitement une équipe interne pour l'entité (`statpulse unmatched adopt`)."""
    return await _resolve(
        db, ctx, entity_id, "unmatched_adopt", lambda: unmatched.adopt_team(db, entity_id, body.key)
    )


@router.post(
    "/data/unmatched/{entity_id}/map", response_model=s.TeamOut, operation_id="adminMapUnmatched"
)
async def admin_map(entity_id: int, body: s.MapRequest, ctx: Operator, db: Session) -> s.TeamOut:
    """Rattache l'entité à une équipe interne existante (`statpulse unmatched map`)."""
    return await _resolve(
        db,
        ctx,
        entity_id,
        "unmatched_map",
        lambda: unmatched.map_team(db, entity_id, body.team_key),
    )


# --------------------------------------------------------------------------- journal


@router.get("/ledger/entries", response_model=list[s.LedgerRow], operation_id="adminLedgerEntries")
async def admin_ledger_entries(
    ctx: Viewer,
    db: Session,
    seq: int | None = None,
    fixture_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[s.LedgerRow]:
    """Recherche dans le journal (chaîne du mode courant), du plus récent au plus ancien."""
    later = aliased(LedgerEntry)
    corrected = (
        select(later.seq).where(later.references_seq == LedgerEntry.seq).limit(1).scalar_subquery()
    )
    stmt = (
        select(LedgerEntry, Prediction.fixture_id, corrected)
        .outerjoin(Prediction, Prediction.id == LedgerEntry.prediction_id)
        .order_by(LedgerEntry.seq.desc())
        .limit(limit)
    )
    if seq is not None:
        stmt = stmt.where(LedgerEntry.seq == seq)
    if fixture_id is not None:
        cancelled = aliased(LedgerEntry)
        cancelled_pred = aliased(Prediction)
        target_fixture = (
            select(cancelled_pred.fixture_id)
            .join(cancelled, cancelled.prediction_id == cancelled_pred.id)
            .where(cancelled.seq == LedgerEntry.references_seq)
            .scalar_subquery()
        )
        stmt = stmt.where(or_(Prediction.fixture_id == fixture_id, target_fixture == fixture_id))
    rows = (await db.execute(stmt)).all()
    return [
        s.LedgerRow(
            seq=e.seq,
            entry_type=e.entry_type,
            prediction_id=e.prediction_id,
            fixture_id=fx,
            references_seq=e.references_seq,
            reason=e.reason,
            created_at=e.created_at,
            hash=e.hash,
            corrected_by=by,
        )
        for e, fx, by in rows
    ]


def _entry_summary(e: LedgerEntry) -> dict[str, Any]:
    return {
        "seq": e.seq,
        "entry_type": e.entry_type,
        "prediction_id": e.prediction_id,
        "hash": e.hash,
    }


@router.post(
    "/ledger/{seq}/cancel", response_model=s.LedgerAction, operation_id="adminLedgerCancel"
)
async def admin_ledger_cancel(
    request: Request, seq: int, body: s.ReasonRequest, ctx: Operator, db: Session
) -> s.LedgerAction:
    """Ajoute une ligne d'annulation motivée (`statpulse ledger cancel`), datée de l'heure de
    l'application (simulée en mode démo, comme la chaîne qu'elle prolonge)."""
    now = (await app_time(db, runtime(request).mode)).now
    target = await db.get(LedgerEntry, seq)
    try:
        entry = await ledger.append_cancel(db, seq, body.reason, now=now)
    except ledger.LedgerError as exc:
        await db.rollback()
        raise HTTPException(409, str(exc)) from exc
    audit(
        db,
        ctx,
        "ledger_cancel",
        target_type="ledger_entry",
        target_id=seq,
        before=_entry_summary(target) if target else None,
        after=_entry_summary(entry),
        reason=body.reason,
    )
    await db.commit()
    return s.LedgerAction(seq=entry.seq, hash=entry.hash, entry_type=entry.entry_type)


@router.post(
    "/ledger/{seq}/supersede", response_model=s.LedgerAction, operation_id="adminLedgerSupersede"
)
async def admin_ledger_supersede(
    request: Request, seq: int, body: s.ReasonRequest, ctx: Operator, db: Session
) -> s.LedgerAction:
    """Recalcule le pronostic du match maintenant et remplace la ligne (motif obligatoire).
    Mêmes garde-fous que `statpulse predict --publish --supersede` (match pas commencé…)."""
    target = await db.get(LedgerEntry, seq)
    if target is None or target.prediction_id is None:
        raise HTTPException(404, "ligne introuvable ou sans pronostic")
    prediction = await db.get(Prediction, target.prediction_id)
    if prediction is None:
        raise HTTPException(404, "pronostic introuvable")
    before = _entry_summary(target)
    try:
        now = (await app_time(db, runtime(request).mode)).now
        computed = await service.compute(db, prediction.fixture_id, now)
        published = await service.publish(
            db, computed, supersede_seq=seq, reason=body.reason, now=now
        )
    except (FeatureError, EngineError, service.PublishConflict, ledger.LedgerError) as exc:
        await db.rollback()
        raise HTTPException(409, str(exc)) from exc
    entry = await db.get(LedgerEntry, published.ledger_seq)
    assert entry is not None
    audit(
        db,
        ctx,
        "ledger_supersede",
        target_type="ledger_entry",
        target_id=seq,
        before=before,
        after=_entry_summary(entry),
        reason=body.reason,
    )
    await db.commit()
    return s.LedgerAction(seq=entry.seq, hash=entry.hash, entry_type=entry.entry_type)


@router.get("/ledger/days", response_model=list[s.SealedDay], operation_id="adminSealedDays")
async def admin_sealed_days(
    ctx: Viewer, db: Session, limit: Annotated[int, Query(ge=1, le=120)] = 30
) -> list[s.SealedDay]:
    """Jours scellés et état de leur publication dans le dépôt public."""
    rows = (
        await db.execute(
            select(LedgerDailyHash, LedgerPublication)
            .outerjoin(LedgerPublication, LedgerPublication.day == LedgerDailyHash.day)
            .order_by(LedgerDailyHash.day.desc())
            .limit(limit)
        )
    ).all()
    return [
        s.SealedDay(
            day=d.day,
            last_seq=d.last_seq,
            last_hash=d.last_hash,
            published_url=p.url if p else None,
            published_at=p.published_at if p else None,
        )
        for d, p in rows
    ]


# --------------------------------------------------------------------------- modèles


@router.get("/models", response_model=list[s.ModelOut], operation_id="adminModels")
async def admin_models(ctx: Viewer, db: Session) -> list[s.ModelOut]:
    """Versions du modèle (lecture seule : le moteur ne change pas sans backtest, règle 6)."""
    rows = (await db.execute(select(ModelVersion).order_by(ModelVersion.id.desc()))).scalars()
    return [s.ModelOut.model_validate(m, from_attributes=True) for m in rows]


# --------------------------------------------------------------------------- drapeaux


def _flag_out(f: FeatureFlag) -> s.Flag:
    return s.Flag.model_validate(f, from_attributes=True)


@router.get("/flags", response_model=list[s.Flag], operation_id="adminFlags")
async def admin_flags(ctx: Viewer, db: Session) -> list[s.Flag]:
    rows = await db.execute(
        select(FeatureFlag).order_by(FeatureFlag.key, FeatureFlag.country, FeatureFlag.platform)
    )
    return [_flag_out(f) for f in rows.scalars()]


@router.get("/launch-countries", response_model=list[str], operation_id="adminLaunchCountries")
async def admin_launch_countries(request: Request, ctx: Viewer) -> list[str]:
    """Pays de `LAUNCH_COUNTRIES` (vide : aucun pays bloqué), pour le choix du pays d'un drapeau."""
    return list(runtime(request).settings.launch_country_list)


@router.put("/flags", response_model=s.Flag, operation_id="adminSetFlag")
async def admin_set_flag(request: Request, body: s.FlagUpdate, ctx: Admin, db: Session) -> s.Flag:
    """Crée ou modifie un drapeau pour un pays et une plateforme (clé existante seulement).
    Activer `value_bets_enabled` exige une confirmation explicite (CLAUDE.md)."""
    known = await db.scalar(select(func.count()).where(FeatureFlag.key == body.key))
    if not known:
        raise HTTPException(404, "drapeau inconnu")
    launch = runtime(request).settings.launch_country_list
    if body.country != ANY and not country_allowed(body.country, launch):
        raise HTTPException(
            422, f"pays hors de LAUNCH_COUNTRIES ({', '.join(launch)}) : « * » ou l'un d'eux"
        )
    if body.key == VALUE_BETS and body.enabled and body.confirm != VALUE_BETS:
        raise HTTPException(
            422,
            "activer value_bets_enabled exige de recopier la clé dans « confirm » "
            "(module réservé à une compétition au CLV positif sur 500 sélections au moins)",
        )
    flag = await db.get(FeatureFlag, (body.key, body.country, body.platform))
    before = _flag_out(flag).model_dump(mode="json") if flag else None
    now = clock.real_now()
    if flag is None:
        flag = FeatureFlag(
            key=body.key,
            country=body.country,
            platform=body.platform,
            enabled=body.enabled,
            updated_at=now,
        )
        db.add(flag)
    else:
        flag.enabled = body.enabled
        flag.updated_at = now
    await db.flush()
    after = _flag_out(flag)
    audit(
        db,
        ctx,
        "flag_set",
        target_type="feature_flag",
        target_id=f"{body.key}|{body.country}|{body.platform}",
        before=before,
        after=after.model_dump(mode="json"),
        reason=body.reason,
    )
    await db.commit()
    return after


# --------------------------------------------------------------------------- utilisateurs


async def _users_out(db: AsyncSession, users: list[User], settings: Settings) -> list[s.UserOut]:
    ids = [u.id for u in users]
    if not ids:
        return []
    providers: dict[uuid.UUID, list[str]] = {}
    for uid, provider in (
        await db.execute(
            select(AuthIdentity.user_id, AuthIdentity.provider).where(AuthIdentity.user_id.in_(ids))
        )
    ).all():
        providers.setdefault(uid, []).append(provider)
    vip = dict(
        (
            await db.execute(
                select(Entitlement.user_id, Entitlement.expires_at).where(
                    Entitlement.user_id.in_(ids),
                    Entitlement.entitlement == settings.revenuecat_vip_entitlement,
                )
            )
        ).all()
    )
    now = clock.real_now()
    out = []
    for u in users:
        expires = vip.get(u.id)
        active = u.id in vip and (expires is None or expires > now)
        out.append(
            s.UserOut(
                id=u.id,
                email=u.email,
                country=u.country,
                locale=u.locale,
                created_at=u.created_at,
                sign_in=(["password"] if u.password_hash else []) + sorted(providers.get(u.id, [])),
                vip=active,
                vip_expires_at=expires,
            )
        )
    return out


@router.get("/users", response_model=list[s.UserOut], operation_id="adminUsers")
async def admin_users(
    request: Request,
    ctx: Viewer,
    db: Session,
    q: Annotated[str, Query(max_length=320)] = "",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[s.UserOut]:
    """Recherche par e-mail (partie) ou identifiant. VIP en lecture seule (RevenueCat, règle 4).
    Aucun accès aux mots de passe, aucune connexion à la place d'un utilisateur."""
    stmt = select(User).order_by(User.created_at.desc()).limit(limit)
    term = q.strip().lower()
    if term:
        try:
            stmt = stmt.where(User.id == uuid.UUID(term))
        except ValueError:
            escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            stmt = stmt.where(User.email.ilike(f"%{escaped}%", escape="\\"))
    users = list((await db.execute(stmt)).scalars())
    return await _users_out(db, users, runtime(request).settings)


@router.delete("/users/{user_id}", status_code=204, operation_id="adminDeleteUser")
async def admin_delete_user(
    user_id: uuid.UUID, body: s.UserDelete, ctx: Admin, db: Session, request: Request
) -> Response:
    """Supprime un compte sur demande de l'utilisateur (même effet que la suppression dans
    l'app) ; l'identifiant doit être recopié. Trace sans donnée personnelle + audit."""
    if body.confirm_id != user_id:
        raise HTTPException(422, "l'identifiant recopié ne correspond pas")
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "compte introuvable")
    [before] = await _users_out(db, [user], runtime(request).settings)
    await delete_account(db, user, source="admin", apple=runtime(request).apple_tokens())
    audit(
        db,
        ctx,
        "user_delete",
        target_type="user",
        # même empreinte que la trace `account_deletions`, jamais l'identifiant en clair
        target_id=admin_security.user_ref(user_id),
        # avant : rien de personnel au-delà de ce qui est supprimé (pas d'e-mail dans l'audit)
        before={
            "vip": before.vip,
            "sign_in": before.sign_in,
            "created_at": before.created_at.isoformat(),
        },
        reason=body.reason,
    )
    await db.commit()
    return Response(status_code=204)


@router.get("/users/deletions", response_model=list[s.DeletionOut], operation_id="adminDeletions")
async def admin_deletions(
    ctx: Viewer, db: Session, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[s.DeletionOut]:
    """Suppressions de compte effectuées (dans l'app ou par un administrateur)."""
    rows = await db.execute(
        select(AccountDeletion).order_by(AccountDeletion.id.desc()).limit(limit)
    )
    return [s.DeletionOut.model_validate(d, from_attributes=True) for d in rows.scalars()]


# --------------------------------------------------------------------------- audit


@router.get("/audit", response_model=list[s.AuditOut], operation_id="adminAudit")
async def admin_audit(
    ctx: Viewer,
    db: Session,
    action: str | None = None,
    before_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[s.AuditOut]:
    """Journal d'audit, du plus récent au plus ancien (pagination par `before_id`)."""
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if before_id is not None:
        stmt = stmt.where(AuditLog.id < before_id)
    return [
        s.AuditOut.model_validate(a, from_attributes=True)
        for a in (await db.execute(stmt)).scalars()
    ]


# --------------------------------------------------------------------------- bêta


@router.get("/feedback", response_model=list[s.FeedbackRow], operation_id="adminFeedback")
async def admin_feedback(
    ctx: Viewer,
    db: Session,
    before_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> list[s.FeedbackRow]:
    """Retours envoyés depuis l'app, du plus récent au plus ancien (pagination par `before_id`)."""
    stmt = (
        select(
            Feedback.id,
            Feedback.created_at,
            Feedback.user_id,
            User.email,
            Feedback.message,
            Feedback.app_version,
            Feedback.platform,
            Feedback.screenshot_consent_at,
        )
        .join(User, User.id == Feedback.user_id)
        .order_by(Feedback.id.desc())
        .limit(limit)
    )
    if before_id is not None:
        stmt = stmt.where(Feedback.id < before_id)
    return [
        s.FeedbackRow(
            id=r.id,
            created_at=r.created_at,
            user_id=r.user_id,
            email=r.email,
            message=r.message,
            app_version=r.app_version,
            platform=r.platform,
            has_screenshot=r.screenshot_consent_at is not None,
            screenshot_consent_at=r.screenshot_consent_at,
        )
        for r in (await db.execute(stmt)).all()
    ]


@router.get(
    "/feedback/{feedback_id}/screenshot",
    response_class=Response,
    operation_id="adminFeedbackScreenshot",
    responses={
        200: {"content": {"image/jpeg": {}}, "description": "Capture, JPEG sans métadonnées"},
        404: {"description": "Retour inconnu ou sans capture"},
    },
)
async def admin_feedback_screenshot(feedback_id: int, ctx: Viewer, db: Session) -> Response:
    """Capture jointe au retour (réencodée par l'API à la réception)."""
    data = await db.scalar(select(Feedback.screenshot).where(Feedback.id == feedback_id))
    if data is None:
        raise HTTPException(404, "aucune capture pour ce retour")
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/beta", response_model=s.BetaDashboard, operation_id="adminBeta")
async def admin_beta(request: Request, ctx: Viewer, db: Session) -> s.BetaDashboard:
    """Tableau de bord de la bêta. Testeurs et retours à l'heure réelle ; pronostics et track
    record à l'heure de l'application (simulée en mode démo), rejeux exclus."""
    rt = runtime(request)
    real = clock.real_now()
    now = (await app_time(db, rt.mode)).now

    async def count(stmt: Any) -> int:
        return int(await db.scalar(stmt) or 0)

    def active(since: Any) -> Any:
        return select(func.count(func.distinct(RefreshToken.user_id))).where(
            RefreshToken.created_at >= since
        )

    testers = s.BetaTesters(
        accounts=await count(select(func.count()).select_from(User)),
        active_24h=await count(active(real - timedelta(hours=24))),
        active_7d=await count(active(real - timedelta(days=7))),
        with_device=await count(select(func.count(func.distinct(Device.user_id)))),
        vip=await count(
            select(func.count())
            .select_from(Entitlement)
            .where(
                Entitlement.entitlement == rt.settings.revenuecat_vip_entitlement,
                or_(Entitlement.expires_at.is_(None), Entitlement.expires_at > real),
            )
        ),
    )

    target = aliased(LedgerEntry)
    live = (
        LedgerEntry.entry_type.in_(("publish", "supersede")),
        LedgerEntry.payload["replay"].astext.is_(None),
        LedgerEntry.created_at <= now,
    )
    matches = (
        select(func.count(func.distinct(Prediction.fixture_id)))
        .select_from(LedgerEntry)
        .join(Prediction, Prediction.id == LedgerEntry.prediction_id)
        .where(*live)
    )
    predictions = s.BetaPredictions(
        published=await count(matches),
        published_7d=await count(matches.where(LedgerEntry.created_at > now - timedelta(days=7))),
        # annulations de pronostics publiés (pas celles des rejeux, exclus comme ci-dessus)
        cancelled=await count(
            select(func.count())
            .select_from(LedgerEntry)
            .join(target, target.seq == LedgerEntry.references_seq)
            .where(
                LedgerEntry.entry_type == "cancel",
                LedgerEntry.created_at <= now,
                target.payload["replay"].astext.is_(None),
            )
        ),
        last_published_at=await db.scalar(select(func.max(LedgerEntry.created_at)).where(*live)),
        last_sealed_day=await db.scalar(select(func.max(LedgerDailyHash.day))),
        # la publication externe ne concerne que la chaîne de production (`public`)
        last_external_day=None
        if rt.mode == "demo"
        else await db.scalar(select(func.max(LedgerPublication.day))),
    )

    track = await queries.track_record(db, now)

    total, last_7d, with_screenshot = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(Feedback.created_at > real - timedelta(days=7)),
                func.count(Feedback.screenshot_consent_at),
            ).select_from(Feedback)
        )
    ).one()
    return s.BetaDashboard(
        mode=rt.mode,
        now=now,
        testers=testers,
        predictions=predictions,
        track_record=track,
        feedback=s.BetaFeedback(
            total=int(total), last_7d=int(last_7d), with_screenshot=int(with_screenshot)
        ),
    )
