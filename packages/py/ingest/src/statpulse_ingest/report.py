"""Contrôles qualité : couverture par compétition-saison (`statpulse data-report`)."""

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

COVERAGE_TARGET = 95.0  # porte de la phase 1 : couverture > 95 % sur les saisons accessibles

_SQL = text(
    """
    SELECT c.api_sports_id AS competition, c.name, s.year AS season,
           count(f.id) AS fixtures,
           count(r.fixture_id) FILTER (WHERE r.ft_home IS NOT NULL) AS with_result,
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
           count(f.id) - count(DISTINCT (
               f.home_team_id, f.away_team_id, (f.kickoff_at AT TIME ZONE 'UTC')::date
           )) AS duplicates
    FROM seasons s
    JOIN competitions c ON c.id = s.competition_id
    JOIN fixtures f ON f.season_id = s.id
    LEFT JOIN fixture_results r ON r.fixture_id = f.id
    WHERE (CAST(:competition AS int) IS NULL OR c.api_sports_id = :competition)
      AND (CAST(:season AS int) IS NULL OR s.year = :season)
    GROUP BY c.api_sports_id, c.name, s.year
    ORDER BY c.api_sports_id, s.year
    """
)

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

    def pct(self, value: int) -> float:
        return 100.0 * value / self.fixtures if self.fixtures else 0.0

    @property
    def ok(self) -> bool:
        """Résultats et stats joueurs au-dessus de la cible, aucun doublon, rien en attente."""
        return (
            self.pct(self.with_result) > COVERAGE_TARGET
            and self.pct(self.with_player_stats) > COVERAGE_TARGET
            and self.duplicates == 0
            and self.unmatched == 0
        )


async def build_report(
    session: AsyncSession, *, competition: int | None = None, season: int | None = None
) -> list[ReportRow]:
    result = await session.execute(_SQL, {"competition": competition, "season": season})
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
        )
        for row in result.all()
    ]


def format_report(rows: list[ReportRow]) -> str:
    if not rows:
        return (
            "Aucun match en base. Lancer d'abord : "
            "statpulse ingest backfill --competition 39 --season 2024"
        )
    head = (
        f"{'compétition':<24}{'saison':>7}{'matchs':>8}{'résultat':>10}{'absences':>10}"
        f"{'stats j.':>10}{'doublons':>10}{'non rapp.':>10}  porte"
    )
    lines = [head, "-" * len(head)]
    for r in rows:
        lines.append(
            f"{r.name[:23]:<24}{r.season:>7}{r.fixtures:>8}"
            f"{r.pct(r.with_result):>9.1f}%{r.pct(r.with_absences):>9.1f}%"
            f"{r.pct(r.with_player_stats):>9.1f}%{r.duplicates:>10}{r.unmatched:>10}"
            f"  {'OK' if r.ok else 'à revoir'}"
        )
    lines.append(
        f"Cible : couverture > {COVERAGE_TARGET:.0f} % (résultats et stats joueurs), "
        "0 doublon, 0 non rapproché."
    )
    return "\n".join(lines)
