"""Backtest d'acceptation : le moteur de production rejoué sur la base, en lecture seule.

Même méthode que la référence du prototype (`data/reference/backtest_reference.json`) :
walk-forward, réentraînement chaque lundi à 00:00 UTC, aucune donnée postérieure. Chaque
semaine, `build_features` (les règles point-in-time de la production, `replay=True` comme
tout rejeu) puis le modèle C pronostiquent les matchs de la semaine, comme `service.compute`.
Rien n'est écrit : ni journal, ni instantané, ni pronostic.

Périmètre : matchs terminés de la base, issue au score à 90 minutes. Les tours préliminaires
des coupes d'Europe sont écartés, comme dans la référence : tour « qualifying » ou
« preliminary », ou match de coupe joué avant le 1er septembre de sa saison.

Chaque session ouvre une transaction en lecture seule : PostgreSQL refuserait toute écriture.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from statpulse_core.models import Competition, Fixture, FixtureResult, Season
from statpulse_engine.config import CONFIG_C, ModelConfig
from statpulse_engine.features import FINISHED, as_utc, build_features, season_label
from statpulse_engine.predictor import EngineError, Predictor

WEEK = timedelta(days=7)
LOG_LOSS_TOLERANCE = 0.005  # écart à la référence au-delà duquel le signaler
CALIBRATION_MIN = 30  # une tranche de calibration compte à partir de 30 probabilités
EPS = 1e-15
QUALIFYING_ROUND = re.compile(r"qualif|prelim", re.IGNORECASE)
MAIN_PHASE_START = (9, 1)  # (mois, jour) : phase de groupes ou de ligue des coupes d'Europe
# Noms des compétitions dans la référence (`by_competition`), par identifiant API-Sports
REFERENCE_NAMES = {
    2: "Ligue des champions",
    3: "Ligue Europa",
    39: "Premier League",
    61: "Ligue 1",
    78: "Bundesliga",
    135: "Serie A",
    140: "Liga",
}

Sessions = async_sessionmaker[AsyncSession]


class BacktestError(Exception):
    """Période vide ou incohérente."""


@dataclass(frozen=True)
class Target:
    fixture_id: int
    kickoff: datetime
    competition: str  # nom de la référence quand il existe
    season: str
    outcome: int  # 0 domicile, 1 nul, 2 extérieur (score à 90 minutes)


@dataclass(frozen=True)
class Scored:
    target: Target
    probs: tuple[float, float, float]
    goal_model: str
    as_of: datetime


@dataclass
class BacktestRun:
    start: datetime
    end: datetime
    scored: list[Scored] = field(default_factory=list)
    retrains: int = 0
    qualifying_excluded: int = 0
    weeks_without_history: list[date] = field(default_factory=list)


@dataclass(frozen=True)
class Gap:
    """Log loss d'un périmètre comparée à la référence."""

    scope: str
    matches: int
    reference_matches: int | None
    log_loss: float | None
    reference_log_loss: float | None

    @property
    def delta(self) -> float | None:
        if self.log_loss is None or self.reference_log_loss is None:
            return None
        return self.log_loss - self.reference_log_loss

    @property
    def flagged(self) -> bool:
        """À signaler : écart au-delà de la tolérance, ou compétition absente de la base."""
        if self.reference_log_loss is not None and self.log_loss is None:
            return True
        # au dix-millième, comme la référence et le compte rendu (0,9822 - 0,9772 : non signalé)
        return self.delta is not None and abs(round(self.delta, 4)) > LOG_LOSS_TOLERANCE


def is_qualifying(kind: str, round_name: str | None, kickoff: datetime, year: int) -> bool:
    """Tour préliminaire d'une coupe d'Europe (hors du périmètre de la référence)."""
    if kind == "league":
        return False
    if round_name and QUALIFYING_ROUND.search(round_name):
        return True
    month, day = MAIN_PHASE_START
    return as_utc(kickoff) < datetime(year, month, day, tzinfo=UTC)


async def read_only_transaction(session: AsyncSession) -> None:
    """Première instruction de la session : sa transaction refuse toute écriture."""
    await session.execute(text("SET TRANSACTION READ ONLY"))


def retrain_monday(kickoff: datetime) -> datetime:
    """Dernier lundi 00:00 UTC strictement avant le coup d'envoi : l'entraînement du match."""
    before = as_utc(kickoff) - timedelta(microseconds=1)
    day = before.date() - timedelta(days=before.weekday())
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


async def load_targets(
    session: AsyncSession, start: datetime, end: datetime
) -> tuple[list[Target], int]:
    """Matchs terminés dans [start, end) et nombre de matchs de tours préliminaires écartés."""
    stmt = (
        select(
            Fixture.id,
            Fixture.kickoff_at,
            Fixture.round,
            Competition.api_sports_id,
            Competition.name,
            Competition.kind,
            Season.year,
            FixtureResult.ft_home,
            FixtureResult.ft_away,
        )
        .join(FixtureResult, FixtureResult.fixture_id == Fixture.id)
        .join(Competition, Competition.id == Fixture.competition_id)
        .join(Season, Season.id == Fixture.season_id)
        .where(
            Fixture.kickoff_at >= start,
            Fixture.kickoff_at < end,
            Fixture.status.in_(FINISHED),
            FixtureResult.ft_home.is_not(None),
            FixtureResult.ft_away.is_not(None),
        )
        .order_by(Fixture.kickoff_at, Fixture.id)
    )
    targets: list[Target] = []
    excluded = 0
    for fid, kickoff, round_name, api_id, name, kind, year, home, away in (
        await session.execute(stmt)
    ).all():
        if is_qualifying(kind, round_name, kickoff, year):
            excluded += 1
            continue
        assert home is not None and away is not None  # filtré par la requête
        outcome = 0 if home > away else 1 if home == away else 2
        competition = REFERENCE_NAMES.get(api_id, name)
        targets.append(Target(fid, as_utc(kickoff), competition, season_label(year), outcome))
    return targets, excluded


Progress = Callable[[int, int, datetime, int], None]


async def run_backtest(
    sessions: Sessions,
    start: datetime,
    end: datetime,
    *,
    config: ModelConfig = CONFIG_C,
    progress: Progress | None = None,
) -> BacktestRun:
    """Walk-forward sur [start, end) : un entraînement par lundi qui précède des matchs."""
    start, end = as_utc(start), as_utc(end)
    if end <= start:
        raise BacktestError("fin de période avant son début")
    async with sessions() as session:
        await read_only_transaction(session)
        targets, excluded = await load_targets(session, start, end)
    weeks: dict[datetime, list[Target]] = defaultdict(list)
    for target in targets:
        weeks[retrain_monday(target.kickoff)].append(target)
    run = BacktestRun(start, end, qualifying_excluded=excluded)
    for i, as_of in enumerate(sorted(weeks), start=1):
        week = weeks[as_of]
        async with sessions() as session:
            await read_only_transaction(session)
            features = await build_features(
                session, [t.fixture_id for t in week], as_of, replay=True
            )
        try:
            engine = Predictor(config).fit(features.history, features.as_of)
        except EngineError:
            run.weeks_without_history.append(as_of.date())
            continue
        by_id = {t.fixture_id: t for t in week}
        for p in engine.predict(features.fixtures):
            probs = (p.p_home, p.p_draw, p.p_away)
            run.scored.append(Scored(by_id[p.match_id], probs, p.data_quality.goal_model, as_of))
        run.retrains += 1
        if progress is not None:
            progress(i, len(weeks), as_of, len(week))
    return run


# --------------------------------------------------------------------------- mesures


def favourite(probs: Sequence[float]) -> int:
    return max(range(3), key=lambda k: probs[k])


def log_loss(items: Sequence[Scored]) -> float:
    return sum(-math.log(max(s.probs[s.target.outcome], EPS)) for s in items) / len(items)


def hit_rate(items: Sequence[Scored]) -> float:
    return sum(1 for s in items if favourite(s.probs) == s.target.outcome) / len(items)


def calibration(
    items: Sequence[Scored], min_count: int = CALIBRATION_MIN
) -> tuple[list[dict[str, Any]], float | None]:
    """Tranches de 10 points sur les trois probabilités de chaque match, et écart moyen
    (pondéré par le nombre de probabilités, en points) sur les tranches retenues."""
    count, predicted, observed = [0] * 10, [0.0] * 10, [0.0] * 10
    for s in items:
        for k, p in enumerate(s.probs):
            b = min(int(p * 10), 9)
            count[b] += 1
            predicted[b] += p
            observed[b] += 1.0 if s.target.outcome == k else 0.0
    bins: list[dict[str, Any]] = [
        {
            "bin": f"{10 * b}-{10 * (b + 1)} %",
            "n": count[b],
            "predicted": predicted[b] / count[b],
            "observed": observed[b] / count[b],
        }
        for b in range(10)
        if count[b] >= min_count
    ]
    total = sum(x["n"] for x in bins)
    if not total:
        return bins, None
    error = sum(x["n"] * abs(x["predicted"] - x["observed"]) for x in bins) / total
    return bins, 100 * error


def _groups(
    items: Sequence[Scored],
    key: Callable[[Scored], tuple[str, ...]],
    fields: tuple[str, ...] = ("name",),
) -> list[dict[str, Any]]:
    """Log loss et favori juste par groupe ; `fields` nomme les éléments de la clé."""
    groups: dict[tuple[str, ...], list[Scored]] = defaultdict(list)
    for s in items:
        groups[key(s)].append(s)
    return [
        {
            **dict(zip(fields, labels, strict=True)),
            "matches": len(rows),
            "log_loss": log_loss(rows),
            "favourite_hit_rate": hit_rate(rows),
        }
        for labels, rows in sorted(groups.items())
    ]


def summarize(
    scored: Sequence[Scored], *, high_confidence: float, min_bin: int = CALIBRATION_MIN
) -> dict[str, Any]:
    """Mêmes mesures que la référence (`all_matches`), plus la log loss et le favori juste par
    compétition, par saison et par compétition et saison (la référence n'a pas ce dernier
    détail : il isole une saison qu'elle ne couvre pas, comme la Ligue Europa 2025-26)."""
    if not scored:
        raise BacktestError("aucun match pronostiqué sur la période")
    bins, error = calibration(scored, min_bin)
    confident = [s for s in scored if max(s.probs) >= high_confidence]
    return {
        "matches": len(scored),
        "log_loss": log_loss(scored),
        "favourite_hit_rate": hit_rate(scored),
        "calibration_mean_abs_error_points": error,
        "calibration_bins": bins,
        "high_confidence": {
            "threshold": high_confidence,
            "matches": len(confident),
            "hit_rate": hit_rate(confident) if confident else None,
        },
        "by_competition": _groups(scored, lambda s: (s.target.competition,)),
        "by_season": _groups(scored, lambda s: (s.target.season,)),
        "by_competition_season": _groups(
            scored, lambda s: (s.target.competition, s.target.season), ("competition", "season")
        ),
        "goal_models": dict(sorted(Counter(s.goal_model for s in scored).items())),
    }


def compare(summary: dict[str, Any], reference: dict[str, Any]) -> list[Gap]:
    """Ensemble puis chaque compétition (ordre de la référence, puis les autres)."""
    ref_all = reference["all_matches"]
    gaps = [
        Gap(
            "Ensemble",
            summary["matches"],
            ref_all["matches"],
            summary["log_loss"],
            ref_all["log_loss"],
        )
    ]
    ours = {row["name"]: row for row in summary["by_competition"]}
    theirs = {row["competition"]: row for row in reference.get("by_competition", [])}
    for name in [*theirs, *(n for n in ours if n not in theirs)]:
        mine, ref = ours.get(name), theirs.get(name)
        gaps.append(
            Gap(
                name,
                mine["matches"] if mine else 0,
                ref["matches"] if ref else None,
                mine["log_loss"] if mine else None,
                ref["log_loss"] if ref else None,
            )
        )
    return gaps


# --------------------------------------------------------------------------- rapport


def _dec(value: float | None, digits: int = 4) -> str:
    return "—" if value is None else f"{value:.{digits}f}".replace(".", ",")


def _signed(value: float | None, digits: int = 4) -> str:
    return "—" if value is None else f"{value:+.{digits}f}".replace(".", ",")


def _pct(value: float | None) -> str:
    return "—" if value is None else f"{100 * value:.1f} %".replace(".", ",")


def _int(value: int | None) -> str:
    return "—" if value is None else f"{value:,}".replace(",", "\u202f")


def _points(ours: float | None, theirs: float | None) -> str:
    if ours is None or theirs is None:
        return "—"
    return f"{100 * (ours - theirs):+.1f} pt".replace(".", ",")


def render(run: BacktestRun, summary: dict[str, Any], reference: dict[str, Any]) -> str:
    """Compte rendu en Markdown (français), à verser dans `research/acceptation-plan-pro/`."""
    gaps = compare(summary, reference)
    ref_all = reference["all_matches"]
    ref_conf = ref_all.get("high_confidence", {})
    conf = summary["high_confidence"]
    confident = f"Confiance ≥ {_pct(conf['threshold'])}"
    ref_n, ref_hit = ref_conf.get("matches"), ref_conf.get("hit_rate")
    error, ref_error = (
        summary["calibration_mean_abs_error_points"],
        ref_all["calibration_mean_abs_error_points"],
    )
    last_day = (run.end - timedelta(days=1)).date().isoformat()
    lines = [
        "# Backtest d'acceptation du plan Pro (moteur de production)",
        "",
        f"- Période : du {run.start.date().isoformat()} au {last_day} (UTC) ; "
        f"{run.retrains} entraînements, chaque lundi à 00:00 UTC.",
        f"- Référence : `data/reference/backtest_reference.json` "
        f"(générée le {reference.get('generated_at', '?')}).",
        f"- Matchs pronostiqués : {_int(summary['matches'])} ; tours préliminaires des coupes "
        f"d'Europe écartés : {_int(run.qualifying_excluded)}.",
    ]
    if run.weeks_without_history:
        days = ", ".join(d.isoformat() for d in run.weeks_without_history)
        lines.append(f"- Semaines sans historique suffisant (non pronostiquées) : {days}.")
    lines += [
        "",
        "## Ensemble",
        "",
        "| Mesure | Base | Référence | Écart |",
        "| --- | ---: | ---: | ---: |",
        f"| Matchs | {_int(summary['matches'])} | {_int(ref_all['matches'])} | "
        f"{summary['matches'] - ref_all['matches']:+d} |",
        f"| Log loss 1N2 | {_dec(summary['log_loss'])} | {_dec(ref_all['log_loss'])} | "
        f"{_signed(summary['log_loss'] - ref_all['log_loss'])} |",
        f"| Favori juste | {_pct(summary['favourite_hit_rate'])} | "
        f"{_pct(ref_all['favourite_hit_rate'])} | "
        f"{_points(summary['favourite_hit_rate'], ref_all['favourite_hit_rate'])} |",
        f"| Calibration, écart moyen (points) | {_dec(error, 1)} | {_dec(ref_error, 1)} | "
        f"{_signed(_diff(error, ref_error), 1)} |",
        f"| {confident} : matchs | {_int(conf['matches'])} | {_int(ref_n)} | "
        f"{_count_gap(conf['matches'], ref_n)} |",
        f"| {confident} : favori juste | {_pct(conf['hit_rate'])} | {_pct(ref_hit)} | "
        f"{_points(conf['hit_rate'], ref_hit)} |",
        "",
        "## Par compétition",
        "",
        "| Compétition | Matchs | Réf. | Log loss | Réf. | Écart | À signaler |",
        "| --- | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for gap in gaps[1:]:
        mark = "oui" if gap.flagged else ""
        lines.append(
            f"| {gap.scope} | {_int(gap.matches)} | {_int(gap.reference_matches)} | "
            f"{_dec(gap.log_loss)} | {_dec(gap.reference_log_loss)} | {_signed(gap.delta)} | "
            f"{mark} |"
        )
    lines += [
        "",
        "## Par saison",
        "",
        "| Saison | Matchs | Log loss | Favori juste |",
        "| --- | ---: | ---: | ---: |",
    ]
    for row in summary["by_season"]:
        lines.append(
            f"| {row['name']} | {_int(row['matches'])} | {_dec(row['log_loss'])} | "
            f"{_pct(row['favourite_hit_rate'])} |"
        )
    lines += [
        "",
        "## Par compétition et saison",
        "",
        "Détail absent de la référence : il isole une saison qu'elle ne couvre pas.",
        "",
        "| Compétition | Saison | Matchs | Log loss | Favori juste |",
        "| --- | --- | ---: | ---: | ---: |",
    ]
    for row in summary["by_competition_season"]:
        lines.append(
            f"| {row['competition']} | {row['season']} | {_int(row['matches'])} | "
            f"{_dec(row['log_loss'])} | {_pct(row['favourite_hit_rate'])} |"
        )
    lines += [
        "",
        "## Calibration",
        "",
        "| Tranche | Probabilités | Prévu | Observé |",
        "| --- | ---: | ---: | ---: |",
    ]
    for b in summary["calibration_bins"]:
        lines.append(
            f"| {b['bin']} | {_int(b['n'])} | {_pct(b['predicted'])} | {_pct(b['observed'])} |"
        )
    models = summary["goal_models"]
    total = sum(models.values())
    lines += [
        "",
        "## Modèle de buts",
        "",
        f"- B (buts et tirs cadrés) : {_pct(models.get('B', 0) / total)} des matchs.",
        f"- A (repli, tirs cadrés insuffisants) : {_pct(models.get('A', 0) / total)} des matchs.",
        "",
        "## À signaler",
        "",
    ]
    flagged = [g for g in gaps if g.flagged]
    if not flagged:
        lines.append(
            f"Aucun écart de log loss supérieur à {_dec(LOG_LOSS_TOLERANCE, 3)} avec la référence."
        )
    for gap in flagged:
        if gap.log_loss is None:
            lines.append(f"- {gap.scope} : absente de la base sur la période.")
        else:
            lines.append(
                f"- {gap.scope} : log loss {_dec(gap.log_loss)} contre "
                f"{_dec(gap.reference_log_loss)} ({_signed(gap.delta)}), "
                f"{_int(gap.matches)} matchs contre {_int(gap.reference_matches)}."
            )
    return "\n".join(lines) + "\n"


def _diff(ours: float | None, theirs: float | None) -> float | None:
    return None if ours is None or theirs is None else ours - theirs


def _count_gap(ours: int, theirs: int | None) -> str:
    return "—" if theirs is None else f"{ours - theirs:+d}"


def as_json(run: BacktestRun, summary: dict[str, Any], reference: dict[str, Any]) -> dict[str, Any]:
    """Les mêmes résultats, lisibles par une machine (agrégats seulement, aucun match)."""
    return {
        "period": {
            "from": run.start.date().isoformat(),
            "to": (run.end - timedelta(days=1)).date().isoformat(),
        },
        "method": "walk-forward, réentraînement chaque lundi 00:00 UTC, moteur de production",
        "retrains": run.retrains,
        "qualifying_excluded": run.qualifying_excluded,
        "weeks_without_history": [d.isoformat() for d in run.weeks_without_history],
        "summary": summary,
        "gaps": [
            {
                "scope": g.scope,
                "matches": g.matches,
                "reference_matches": g.reference_matches,
                "log_loss": g.log_loss,
                "reference_log_loss": g.reference_log_loss,
                "delta": g.delta,
                "flagged": g.flagged,
            }
            for g in compare(summary, reference)
        ],
    }
