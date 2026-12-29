"""Lectures de l'API publique, toujours vues à l'heure de l'application (`now`).

Point-in-time côté affichage : en mode démo l'heure est dans le passé alors que la base
contient déjà les résultats ; on ne montre donc ni score ni statut final avant `coup d'envoi +
3 h` simulé, ni une absence avant qu'elle ait été connue, ni une ligne du journal écrite après
`now`. En mode normal, ces règles ne changent rien (la base ne contient pas le futur).

Les pronostics viennent toujours du journal (ligne vivante), jamais d'un calcul à la volée.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import Select, and_, case, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from statpulse_api import schemas
from statpulse_core.absence_reasons import reason_code
from statpulse_core.clock import Mode
from statpulse_core.models import (
    Absence,
    Competition,
    FeatureFlag,
    Fixture,
    FixtureResult,
    LedgerDailyHash,
    LedgerEntry,
    LedgerPublication,
    ModelVersion,
    Player,
    Prediction,
    Team,
    TeamLogo,
)
from statpulse_core.models.base import ANY
from statpulse_engine import ledger, settlement
from statpulse_engine.settlement import FINISHED, SETTLE_DELAY

DISCOVERY_PER_DAY = 2
FORM_MATCHES = 5
ALIVE_TYPES = ("publish", "supersede")


def day_bounds(day: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Début et fin (UTC) d'un jour calendaire dans le fuseau de l'utilisateur."""
    start = datetime.combine(day, time(0), tzinfo=tz)
    return start.astimezone(UTC), (start + timedelta(days=1)).astimezone(UTC)


# statuts d'un match qui ne se joue pas (ou plus) à sa date : jamais « découverte »
NOT_PLAYED = ("PST", "CANC", "ABD", "AWD", "WO", "SUSP", "INT")


def result_delay(mode: Mode) -> timedelta:
    """Délai avant qu'un résultat soit « connu » : en démo, la base contient déjà le futur."""
    return SETTLE_DELAY if mode == "demo" else timedelta(0)


def result_known(kickoff: datetime, now: datetime, mode: Mode) -> bool:
    return mode != "demo" or kickoff + SETTLE_DELAY <= now


def displayed_status(fixture: Fixture, now: datetime, mode: Mode) -> str:
    """Statut tel qu'on le connaissait à `now`. En mode normal : le statut en base."""
    if mode != "demo":
        return fixture.status
    if fixture.kickoff_at > now:
        return "NS"
    if not result_known(fixture.kickoff_at, now, mode):
        return "LIVE"  # quel que soit le statut final (FT, ABD...) : pas encore connu
    return fixture.status


# --------------------------------------------------------------------------- journal


def _alive_stmt(now: datetime) -> Select[LedgerEntry, Prediction, ModelVersion]:
    """Lignes publish/supersede écrites avant `now` et non corrigées avant `now`."""
    later = aliased(LedgerEntry)
    return (
        select(LedgerEntry, Prediction, ModelVersion)
        .join(Prediction, Prediction.id == LedgerEntry.prediction_id)
        .join(ModelVersion, ModelVersion.id == Prediction.model_version_id)
        .where(
            LedgerEntry.entry_type.in_(ALIVE_TYPES),
            LedgerEntry.created_at <= now,
            ~exists().where(later.references_seq == LedgerEntry.seq, later.created_at <= now),
        )
    )


async def alive_predictions(
    session: AsyncSession, fixture_ids: Iterable[int], now: datetime
) -> dict[int, tuple[LedgerEntry, Prediction, ModelVersion]]:
    """Dernière ligne vivante du journal par match (la plus récente si plusieurs modèles)."""
    ids = list(set(fixture_ids))
    if not ids:
        return {}
    stmt = _alive_stmt(now).where(Prediction.fixture_id.in_(ids)).order_by(LedgerEntry.seq)
    out: dict[int, tuple[LedgerEntry, Prediction, ModelVersion]] = {}
    for entry, prediction, model in (await session.execute(stmt)).all():
        out[prediction.fixture_id] = (entry, prediction, model)
    return out


async def discovery_ids(session: AsyncSession, days: Iterable[date]) -> set[int]:
    """Matchs « découverte » : par jour UTC, les 2 premiers coups d'envoi du calendrier.

    Choisis par le serveur, identiques pour tous et stables dans la journée : ils ne dépendent
    ni de l'heure de lecture ni de l'ordre de publication des pronostics (un match vu en
    découverte le matin le reste le soir). Le fuseau de l'utilisateur n'y change rien.
    """
    chosen: set[int] = set()
    for day in sorted(set(days)):
        start, end = day_bounds(day, ZoneInfo("UTC"))
        kick = await session.execute(
            select(Fixture.id)
            .where(
                Fixture.kickoff_at >= start,
                Fixture.kickoff_at < end,
                Fixture.status.not_in(NOT_PLAYED),
            )
            .order_by(Fixture.kickoff_at, Fixture.id)
            .limit(DISCOVERY_PER_DAY)
        )
        chosen.update(kick.scalars())
    return chosen


def _access(fixture_id: int, discovery: set[int]) -> schemas.Access:
    return "discovery" if fixture_id in discovery else "vip"


# --------------------------------------------------------------------------- référentiel


def competition_out(c: Competition) -> schemas.Competition:
    kind: Any = c.kind if c.kind in ("league", "cup") else "league"
    return schemas.Competition(
        id=c.id, api_sports_id=c.api_sports_id, name=c.name, country=c.country, kind=kind
    )


async def competitions(session: AsyncSession) -> list[schemas.Competition]:
    rows = (await session.execute(select(Competition).order_by(Competition.id))).scalars()
    return [competition_out(c) for c in rows]


@dataclass(frozen=True)
class _TeamRef:
    name: str
    logo_sha: str | None


def logo_url(team_id: int, sha256: str) -> str:
    """Chemin du logo ; la version (début de l'empreinte) change avec l'image, ce qui permet à
    l'app de la garder en cache sans limite de durée."""
    return f"/v1/teams/{team_id}/logo?v={sha256[:12]}"


async def _teams(session: AsyncSession, ids: Iterable[int]) -> dict[int, _TeamRef]:
    """Nom et empreinte du logo (sans l'image) des équipes demandées."""
    wanted = list(set(ids))
    if not wanted:
        return {}
    rows = await session.execute(
        select(Team.id, Team.name, TeamLogo.sha256)
        .outerjoin(TeamLogo, TeamLogo.team_id == Team.id)
        .where(Team.id.in_(wanted))
    )
    return {team_id: _TeamRef(name, sha) for team_id, name, sha in rows.all()}


def _team(t: _TeamRef | None, team_id: int) -> schemas.Team:
    return schemas.Team(
        id=team_id,
        name=t.name if t else f"#{team_id}",
        logo_url=logo_url(team_id, t.logo_sha) if t and t.logo_sha else None,
    )


# --------------------------------------------------------------------------- matchs


@dataclass
class FixturePage:
    items: list[schemas.FixtureSummary]
    total: int


async def _summaries(
    session: AsyncSession,
    rows: Sequence[tuple[Fixture, FixtureResult | None]],
    now: datetime,
    mode: Mode,
) -> list[schemas.FixtureSummary]:
    fixtures = [f for f, _ in rows]
    teams = await _teams(session, [t for f in fixtures for t in (f.home_team_id, f.away_team_id)])
    comps = {
        c.id: c
        for c in (
            await session.execute(
                select(Competition).where(Competition.id.in_({f.competition_id for f in fixtures}))
            )
        ).scalars()
    }
    alive = await alive_predictions(session, (f.id for f in fixtures), now)
    days = {f.kickoff_at.astimezone(UTC).date() for f in fixtures if f.id in alive}
    discovery = await discovery_ids(session, days)
    out: list[schemas.FixtureSummary] = []
    for f, result in rows:
        score = None
        if (
            result is not None
            and result.ft_home is not None
            and result.ft_away is not None
            and result_known(f.kickoff_at, now, mode)
        ):
            score = schemas.Score(home=result.ft_home, away=result.ft_away)
        summary = None
        if f.id in alive:
            entry, p, _ = alive[f.id]
            summary = schemas.PredictionSummary(
                probabilities=schemas.Probabilities(home=p.p_home, draw=p.p_draw, away=p.p_away),
                confidence=p.output["prediction"]["confidence"],
                status=p.status,  # type: ignore[arg-type]
                published_at=entry.created_at,
                access=_access(f.id, discovery),
            )
        out.append(
            schemas.FixtureSummary(
                id=f.id,
                kickoff_at=f.kickoff_at,
                status=displayed_status(f, now, mode),
                competition=competition_out(comps[f.competition_id]),
                home=_team(teams.get(f.home_team_id), f.home_team_id),
                away=_team(teams.get(f.away_team_id), f.away_team_id),
                score=score,
                prediction=summary,
            )
        )
    return out


async def fixtures(
    session: AsyncSession,
    now: datetime,
    mode: Mode,
    *,
    day: date,
    tz: ZoneInfo,
    competition_id: int | None,
    offset: int,
    limit: int,
) -> FixturePage:
    start, end = day_bounds(day, tz)
    where = [Fixture.kickoff_at >= start, Fixture.kickoff_at < end]
    if competition_id is not None:
        where.append(Fixture.competition_id == competition_id)
    total = (await session.execute(select(func.count(Fixture.id)).where(*where))).scalar_one()
    stmt = (
        select(Fixture, FixtureResult)
        .outerjoin(FixtureResult, FixtureResult.fixture_id == Fixture.id)
        .where(*where)
        .order_by(Fixture.kickoff_at, Fixture.id)
        .offset(offset)
        .limit(limit)
    )
    rows = list((await session.execute(stmt)).all())
    return FixturePage(await _summaries(session, rows, now, mode), int(total))


MAX_DAYS_RANGE = 62


async def fixture_days(
    session: AsyncSession,
    *,
    start: date,
    end: date,
    tz: ZoneInfo,
    competition_id: int | None,
) -> list[schemas.FixtureDay]:
    """Jours de `start` à `end` (inclus, dans le fuseau `tz`) qui comptent au moins un match,
    avec leur nombre de matchs : les mêmes que ceux que liste `/v1/fixtures` pour ce jour."""
    lower, _ = day_bounds(start, tz)
    _, upper = day_bounds(end, tz)
    where = [Fixture.kickoff_at >= lower, Fixture.kickoff_at < upper]
    if competition_id is not None:
        where.append(Fixture.competition_id == competition_id)
    kickoffs = (await session.execute(select(Fixture.kickoff_at).where(*where))).scalars()
    counts: dict[date, int] = defaultdict(int)
    for kickoff in kickoffs:
        counts[kickoff.astimezone(tz).date()] += 1
    return [schemas.FixtureDay(day=d, count=n) for d, n in sorted(counts.items())]


async def _form(
    session: AsyncSession, team_id: int, before: datetime, mode: Mode
) -> list[schemas.FormItem]:
    """Derniers résultats connus avant le match affiché et avant `now`."""
    stmt = (
        select(Fixture, FixtureResult)
        .join(FixtureResult, FixtureResult.fixture_id == Fixture.id)
        .where(
            or_(Fixture.home_team_id == team_id, Fixture.away_team_id == team_id),
            Fixture.status.in_(FINISHED),
            Fixture.kickoff_at + result_delay(mode) <= before,
            FixtureResult.ft_home.is_not(None),
            FixtureResult.ft_away.is_not(None),
        )
        .order_by(Fixture.kickoff_at.desc(), Fixture.id.desc())
        .limit(FORM_MATCHES)
    )
    rows = list((await session.execute(stmt)).all())
    teams = await _teams(
        session,
        [f.away_team_id if f.home_team_id == team_id else f.home_team_id for f, _ in rows],
    )
    out: list[schemas.FormItem] = []
    for f, r in rows:
        assert r.ft_home is not None and r.ft_away is not None
        home = f.home_team_id == team_id
        gf, ga = (r.ft_home, r.ft_away) if home else (r.ft_away, r.ft_home)
        opponent = f.away_team_id if home else f.home_team_id
        out.append(
            schemas.FormItem(
                fixture_id=f.id,
                kickoff_at=f.kickoff_at,
                opponent=_team(teams.get(opponent), opponent),
                venue="home" if home else "away",
                goals_for=gf,
                goals_against=ga,
                result="W" if gf > ga else "D" if gf == ga else "L",
            )
        )
    return out


async def _absences(
    session: AsyncSession, fixture_id: int, now: datetime, mode: Mode
) -> dict[int, list[schemas.AbsenceItem]]:
    """Absences connues à `now`, avec le type valable à `now` (par équipe)."""
    known = Absence.first_seen_at <= now
    if mode == "demo":  # données backfillées : la date de connaissance est estimée
        known = or_(
            known,
            and_(Absence.availability == "estimated", Absence.available_at_estimated <= now),
        )
    kind = case((Absence.type_since <= now, Absence.type), else_=Absence.first_type)
    stmt = (
        select(Absence, Player.name, kind)
        .join(Player, Player.id == Absence.player_id)
        .where(Absence.fixture_id == fixture_id, known)
        .order_by(Absence.team_id, kind, Player.name, Absence.player_id)
    )
    out: dict[int, list[schemas.AbsenceItem]] = defaultdict(list)
    for a, name, type_at in (await session.execute(stmt)).all():
        availability: Any = a.availability
        out[a.team_id].append(
            schemas.AbsenceItem(
                player_id=a.player_id,
                player=name,
                type=type_at,
                reason=a.reason,
                reason_code=reason_code(a.reason),
                availability=availability,
            )
        )
    return out


async def fixture_detail(
    session: AsyncSession, fixture_id: int, now: datetime, mode: Mode
) -> schemas.FixtureDetail | None:
    row = (
        await session.execute(
            select(Fixture, FixtureResult)
            .outerjoin(FixtureResult, FixtureResult.fixture_id == Fixture.id)
            .where(Fixture.id == fixture_id)
        )
    ).first()
    if row is None:
        return None
    fixture, result = row
    (summary,) = await _summaries(session, [(fixture, result)], now, mode)
    before = min(now, fixture.kickoff_at)
    absences = await _absences(session, fixture.id, now, mode)
    sides = {
        team_id: schemas.SideDetail(
            form=await _form(session, team_id, before, mode), absences=absences.get(team_id, [])
        )
        for team_id in (fixture.home_team_id, fixture.away_team_id)
    }
    return schemas.FixtureDetail(
        **summary.model_dump(),
        round=fixture.round,
        home_detail=sides[fixture.home_team_id],
        away_detail=sides[fixture.away_team_id],
    )


# --------------------------------------------------------------------------- pronostic


def _factor(raw: dict[str, Any]) -> schemas.Factor:
    players = [
        schemas.FactorPlayer(
            player_id=p["player_id"],
            label_fr=p["label_fr"],
            label_en=p["label_en"],
            points=p["points"],
        )
        for p in (raw.get("detail") or {}).get("players", [])
    ]
    return schemas.Factor(
        factor=raw["factor"],
        label_fr=raw["label_fr"],
        label_en=raw["label_en"],
        points=raw["points"],
        players=players,
    )


async def prediction(
    session: AsyncSession, fixture_id: int, now: datetime
) -> schemas.Prediction | None:
    alive = await alive_predictions(session, [fixture_id], now)
    if fixture_id not in alive:
        return None
    entry, p, model = alive[fixture_id]
    fixture = await session.get(Fixture, fixture_id)
    assert fixture is not None
    discovery = await discovery_ids(session, [fixture.kickoff_at.astimezone(UTC).date()])
    out = p.output["prediction"]
    score = out["most_likely_score"]
    return schemas.Prediction(
        fixture_id=fixture_id,
        status=p.status,  # type: ignore[arg-type]
        published_at=entry.created_at,
        as_of=p.as_of,
        model_version=model.model_version,
        ledger_seq=entry.seq,
        ledger_hash=entry.hash,
        replay=bool(entry.payload.get("replay")),
        access=_access(fixture_id, discovery),
        confidence=out["confidence"],
        confidence_rule=str(p.output.get("confidence_rule", "")),
        probabilities=schemas.Probabilities(home=p.p_home, draw=p.p_draw, away=p.p_away),
        double_chance={
            "home_or_draw": out["p_home_or_draw"],
            "draw_or_away": out["p_draw_or_away"],
            "home_or_away": out["p_home_or_away"],
        },
        over_25=out["p_over_25"],
        under_25=out["p_under_25"],
        btts=out["p_btts"],
        most_likely_score=schemas.MostLikelyScore(
            home=score[0], away=score[1], probability=out["most_likely_score_p"]
        ),
        expected_goals={"home": out["expected_goals_home"], "away": out["expected_goals_away"]},
        data_quality=out["data_quality"],
        factors=[_factor(f) for f in p.output["explanation"]["factors"]],
    )


# --------------------------------------------------------------------------- journal du jour


async def ledger_day(
    session: AsyncSession, day: date, now: datetime, mode: Mode = "normal"
) -> schemas.LedgerDay:
    """État d'un jour vu à `now` : lignes écrites avant `now`, scellé seulement s'il est fini."""
    start, end = day_bounds(day, ZoneInfo("UTC"))
    sealed = await session.get(LedgerDailyHash, day) if end <= now else None
    entries = (
        await session.execute(
            select(func.count())
            .select_from(LedgerEntry)
            .where(
                LedgerEntry.created_at >= start,
                LedgerEntry.created_at < end,
                LedgerEntry.created_at <= now,
            )
        )
    ).scalar_one()
    published = None
    if sealed is not None and mode == "normal":  # la chaîne démo n'est jamais publiée
        pub = await session.get(LedgerPublication, day)
        if pub is not None and pub.published_at <= now:
            published = schemas.ExternalPublication(
                url=pub.url,
                commit_sha=pub.commit_sha,
                published_at=pub.published_at,
            )
    return schemas.LedgerDay(
        day=day,
        sealed=sealed is not None,
        last_seq=sealed.last_seq if sealed else None,
        last_hash=sealed.last_hash if sealed else None,
        entries=int(entries),
        published=published,
    )


async def ledger_day_entries(
    session: AsyncSession,
    day: date,
    now: datetime,
    mode: Mode,
    *,
    after_seq: int | None,
    limit: int,
) -> schemas.LedgerDayEntries | None:
    """Lignes scellées d'un jour terminé à `now` : celles qui suivent le jour scellé précédent,
    jusqu'au `last_seq` du jour (couverture exacte de la chaîne, sans trou ni recouvrement)."""
    _, end = day_bounds(day, ZoneInfo("UTC"))
    if end > now:
        return None
    sealed = await session.get(LedgerDailyHash, day)
    if sealed is None:
        return None
    previous = (
        await session.execute(
            select(LedgerDailyHash.last_seq)
            .where(LedgerDailyHash.day < day)
            .order_by(LedgerDailyHash.day.desc())
            .limit(1)
        )
    ).scalar()
    first = (previous or 0) + 1
    if after_seq is not None and not first - 1 <= after_seq < sealed.last_seq:
        return None  # page hors du jour : 404, jamais mise en cache (clés bornées)
    start = first - 1 if after_seq is None else after_seq
    rows = list(
        (
            await session.execute(
                select(LedgerEntry)
                .where(LedgerEntry.seq > start, LedgerEntry.seq <= sealed.last_seq)
                .order_by(LedgerEntry.seq)
                .limit(limit + 1)
            )
        ).scalars()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    return schemas.LedgerDayEntries(
        day=day,
        chain="production" if mode == "normal" else "demo",
        genesis_hash=ledger.genesis_hash(mode),
        first_seq=first,
        last_seq=sealed.last_seq,
        last_hash=sealed.last_hash,
        entries=[
            schemas.LedgerChainEntry(
                seq=r.seq,
                entry_type=r.entry_type,  # type: ignore[arg-type]
                prediction_id=r.prediction_id,
                references_seq=r.references_seq,
                reason=r.reason,
                payload=r.payload,
                created_at=ledger.format_ts(r.created_at),
                prev_hash=r.prev_hash,
                hash=r.hash,
            )
            for r in rows
        ],
        next_after_seq=rows[-1].seq if more else None,
    )


async def ledger_days(
    session: AsyncSession, now: datetime, mode: Mode, limit: int
) -> list[schemas.LedgerDay]:
    """Derniers jours scellés et terminés à `now`, du plus récent au plus ancien."""
    today = now.astimezone(UTC).date()
    days = (
        await session.execute(
            select(LedgerDailyHash.day)
            .where(LedgerDailyHash.day < today)
            .order_by(LedgerDailyHash.day.desc())
            .limit(limit)
        )
    ).scalars()
    return [await ledger_day(session, day, now, mode) for day in list(days)]


async def flag_enabled(
    session: AsyncSession, key: str, *, country: str | None, platform: str | None
) -> bool:
    """Valeur d'un drapeau pour un pays et une plateforme : la ligne la plus précise l'emporte
    (pays et plateforme, puis pays, puis plateforme, puis `*`) ; absent = désactivé."""
    rows = (
        await session.execute(
            select(FeatureFlag).where(
                FeatureFlag.key == key,
                FeatureFlag.country.in_({ANY, country or ANY}),
                FeatureFlag.platform.in_({ANY, platform or ANY}),
            )
        )
    ).scalars()
    best = max(
        rows,
        key=lambda f: (f.country != ANY) * 2 + (f.platform != ANY),
        default=None,
    )
    return bool(best and best.enabled)


async def track_record(session: AsyncSession, now: datetime) -> schemas.TrackRecord:
    """Track record à `now` (heure de l'app) : le même pour l'API publique et le back-office."""
    record = await settlement.track_record(session, until=now)
    return schemas.TrackRecord(
        settled=record.settled,
        min_settled=settlement.MIN_SETTLED_FOR_TRACK_RECORD,
        enough_data=record.enough_data,
        favourite_win_rate=record.favourite_win_rate,
        log_loss=record.log_loss,
        brier=record.brier,
        calibration=[schemas.CalibrationBucket(**b) for b in record.calibration],
        by_competition=[schemas.CompetitionRecord(**c) for c in record.by_competition],
        replays_excluded=record.replays_excluded,
    )
