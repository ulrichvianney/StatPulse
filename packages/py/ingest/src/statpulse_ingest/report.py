"""Contrôles qualité : couverture par compétition-saison (`statpulse data-report`)."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_core import clock
from statpulse_ingest.normalize import covers

COVERAGE_TARGET = 95.0  # porte de la phase 1 : couverture > 95 % sur les saisons accessibles
# Un match « dû » a un résultat attendu : terminé, ou coup d'envoi passé de plus de 3 h sans
# être reporté, annulé, interrompu ou attribué sur tapis vert (saison en cours, saison écourtée).
NOT_PLAYED = ("PST", "CANC", "ABD", "AWD", "WO", "SUSP", "INT", "TBD")
RESULT_DELAY = timedelta(hours=3)

# Résultats : rapportés aux matchs dus. Détail des matchs (plan Pro) : aux matchs terminés,
# les seuls qui en ont un.
_DUE = """(f.status IN ('FT', 'AET', 'PEN')
           OR (f.kickoff_at < :played_before AND f.status NOT IN :not_played))"""
_SQL = text(
    f"""
    SELECT c.api_sports_id AS competition, c.name, s.year AS season, s.coverage,
           count(f.id) AS fixtures,
           count(f.id) FILTER (WHERE {_DUE}) AS due,
           count(r.fixture_id) FILTER (WHERE r.ft_home IS NOT NULL AND {_DUE}) AS with_result,
           count(f.id) FILTER (
               WHERE EXISTS (SELECT 1 FROM absences a WHERE a.fixture_id = f.id)
           ) AS with_absences,
           count(f.id) FILTER (
               WHERE EXISTS (
                   SELECT 1 FROM player_season_stats p
                   WHERE p.season_id = f.season_id AND p.team_id = f.home_team_id
               ) AND EXISTS (
                   SELECT 1 FROM player_season_stats p
                   WHERE p.season_id = f.season_id AND p.team_id = f.away_team_id
               )
           ) AS with_player_stats,
           count(f.id) FILTER (WHERE f.status IN ('FT', 'AET', 'PEN')) AS finished,
           count(f.id) FILTER (
               WHERE f.status IN ('FT', 'AET', 'PEN') AND (
                   SELECT count(*) FROM team_match_stats t
                   WHERE t.fixture_id = f.id AND t.shots_on_target IS NOT NULL
               ) = 2
           ) AS with_sot,
           count(f.id) FILTER (
               WHERE f.status IN ('FT', 'AET', 'PEN') AND (
                   SELECT count(DISTINCT l.team_id) FROM lineups l WHERE l.fixture_id = f.id
               ) = 2
           ) AS with_lineups,
           count(f.id) FILTER (
               WHERE f.status IN ('FT', 'AET', 'PEN') AND (
                   SELECT count(DISTINCT m.team_id) FROM player_match_stats m
                   WHERE m.fixture_id = f.id
               ) = 2
           ) AS with_match_players,
           count(f.id) FILTER (
               WHERE f.status IN ('FT', 'AET', 'PEN') AND EXISTS (
                   SELECT 1 FROM fixture_details d
                   WHERE d.fixture_id = f.id AND d.fixture_status IN ('FT', 'AET', 'PEN')
               )
           ) AS details_read,
           count(f.id) - count(DISTINCT (
               f.home_team_id, f.away_team_id, (f.kickoff_at AT TIME ZONE 'UTC')::date
           )) AS duplicates
    FROM seasons s
    JOIN competitions c ON c.id = s.competition_id
    JOIN fixtures f ON f.season_id = s.id
    LEFT JOIN fixture_results r ON r.fixture_id = f.id
    WHERE (CAST(:competition AS int) IS NULL OR c.api_sports_id = :competition)
      AND (CAST(:season AS int) IS NULL OR s.year = :season)
    GROUP BY s.id, c.api_sports_id, c.name, s.year, s.coverage
    ORDER BY c.api_sports_id, s.year
    """
).bindparams(bindparam("not_played", expanding=True))

_UNMATCHED_SQL = text(
    """
    SELECT (context ->> 'competition')::int AS competition, count(*) AS unmatched
    FROM unmatched_entities WHERE NOT resolved GROUP BY 1
    """
)


@dataclass(frozen=True)
class ReportRow:
    competition: int
    name: str
    season: int
    fixtures: int
    with_result: int
    with_absences: int
    with_player_stats: int
    duplicates: int
    unmatched: int
    finished: int = 0
    with_sot: int = 0
    with_lineups: int = 0
    with_match_players: int = 0
    details_read: int = 0
    coverage: dict[str, Any] | None = None
    due: int | None = None  # matchs dont le résultat est attendu (None : tous)

    def pct(self, value: int) -> float:
        return 100.0 * value / self.fixtures if self.fixtures else 0.0

    @property
    def expected_results(self) -> int:
        return self.fixtures if self.due is None else self.due

    @property
    def pct_results(self) -> float:
        """Part des matchs dus qui ont leur résultat (saison en cours : les matchs joués)."""
        due = self.expected_results
        return 100.0 * self.with_result / due if due else 100.0

    def pct_finished(self, value: int) -> float:
        """Part des matchs terminés (détail des matchs)."""
        return 100.0 * value / self.finished if self.finished else 0.0

    @property
    def sot_covered(self) -> bool:
        """Faux seulement si le fournisseur dit ne pas fournir les statistiques de match."""
        return covers(self.coverage, "statistics") is not False

    @property
    def players_covered(self) -> bool:
        """Faux seulement si le fournisseur dit ne pas fournir les stats joueurs de la saison."""
        return covers(self.coverage, "players") is not False

    @property
    def ok(self) -> bool:
        """Résultats et stats joueurs au-dessus de la cible, aucun doublon, rien en attente.

        Les résultats sont rapportés aux matchs dus : une saison en cours n'est pas en défaut
        pour ses matchs à venir. Une saison dont le fournisseur ne couvre pas les stats joueurs
        (anciennes saisons) n'est jugée que sur les résultats : la donnée n'existe pas, le
        backfill la saute sans appel.
        """
        return (
            self.pct_results > COVERAGE_TARGET
            and (not self.players_covered or self.pct(self.with_player_stats) > COVERAGE_TARGET)
            and self.duplicates == 0
            and self.unmatched == 0
        )

    @property
    def details_ok(self) -> bool:
        """Après le backfill du plan Pro : tirs cadrés des deux équipes au-dessus de la cible,
        sauf saison que le fournisseur ne couvre pas (signalée « n.c. ») ou pas encore commencée
        (aucun match terminé : rien à contrôler, les résultats le sont par `ok`)."""
        if not self.sot_covered or self.finished == 0:
            return True
        return self.pct_finished(self.with_sot) > COVERAGE_TARGET

    def gate(self, details: bool) -> bool:
        return self.ok and (self.details_ok if details else True)


async def build_report(
    session: AsyncSession,
    *,
    competition: int | None = None,
    season: int | None = None,
    now: datetime | None = None,
) -> list[ReportRow]:
    """Couverture par compétition-saison ; `now` (heure réelle par défaut) dit ce qui est dû."""
    when = (now or clock.real_now()).astimezone(UTC)
    result = await session.execute(
        _SQL,
        {
            "competition": competition,
            "season": season,
            "played_before": when - RESULT_DELAY,
            "not_played": list(NOT_PLAYED),
        },
    )
    unmatched = {
        row.competition: row.unmatched for row in (await session.execute(_UNMATCHED_SQL)).all()
    }
    return [
        ReportRow(
            competition=row.competition,
            name=row.name,
            season=row.season,
            fixtures=row.fixtures,
            with_result=row.with_result,
            with_absences=row.with_absences,
            with_player_stats=row.with_player_stats,
            duplicates=row.duplicates,
            unmatched=unmatched.get(row.competition, 0),
            finished=row.finished,
            with_sot=row.with_sot,
            with_lineups=row.with_lineups,
            with_match_players=row.with_match_players,
            details_read=row.details_read,
            coverage=row.coverage,
            due=row.due,
        )
        for row in result.all()
    ]


def _pct(value: float, covered: bool | None = True) -> str:
    return "n.c." if covered is False else f"{value:.1f}%"


def format_report(rows: list[ReportRow], *, details: bool = False) -> str:
    if not rows:
        return (
            "Aucun match en base. Lancer d'abord : "
            "statpulse ingest backfill --competition 39 --season 2024"
        )
    head = (
        f"{'compétition':<24}{'saison':>7}{'matchs':>8}{'résultat':>10}{'absences':>10}"
        f"{'stats j.':>10}{'détail':>9}{'tirs c.':>9}{'compos':>9}{'j./match':>10}"
        f"{'doublons':>10}{'non rapp.':>10}  porte"
    )
    lines = [head, "-" * len(head)]
    for r in rows:
        lines.append(
            f"{r.name[:23]:<24}{r.season:>7}{r.fixtures:>8}"
            f"{_pct(r.pct_results):>10}"
            f"{_pct(r.pct(r.with_absences), covers(r.coverage, 'injuries')):>10}"
            f"{_pct(r.pct(r.with_player_stats), r.players_covered):>10}"
            f"{_pct(r.pct_finished(r.details_read), covers(r.coverage, 'details')):>9}"
            f"{_pct(r.pct_finished(r.with_sot), r.sot_covered):>9}"
            f"{_pct(r.pct_finished(r.with_lineups), covers(r.coverage, 'lineups')):>9}"
            f"{_pct(r.pct_finished(r.with_match_players), covers(r.coverage, 'match_players')):>10}"
            f"{r.duplicates:>10}{r.unmatched:>10}"
            f"  {'OK' if r.gate(details) else 'à revoir'}"
        )
    lines.append(
        f"Cible : couverture > {COVERAGE_TARGET:.0f} % (résultats et stats joueurs, si le "
        "fournisseur les couvre), 0 doublon, 0 non rapproché."
    )
    lines.append(
        "Résultat : part des matchs déjà joués (coup d'envoi passé de 3 h, hors reportés, "
        "annulés et interrompus) ; les matchs à venir de la saison en cours ne comptent pas."
    )
    lines.append(
        "Détail lu, tirs cadrés (deux équipes), compositions et joueurs par match : part des "
        "matchs terminés (plan Pro) ; « n.c. » = non couvert par le fournisseur pour la saison."
    )
    if details:
        lines.append(
            f"--details : les tirs cadrés des deux équipes doivent aussi dépasser "
            f"{COVERAGE_TARGET:.0f} % des matchs terminés (saisons couvertes)."
        )
    return "\n".join(lines)
