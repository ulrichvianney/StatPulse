"""Configuration des fournisseurs : identifiants de compétitions, limites par plan.

Ces valeurs sont de la configuration, pas de la logique métier : une compétition
s'ajoute ici (ou en base) sans toucher au client.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime


@dataclass(frozen=True)
class CompetitionConfig:
    api_sports_id: int
    name: str
    country: str | None
    kind: str  # league | cup


API_SPORTS_COMPETITIONS: tuple[CompetitionConfig, ...] = (
    CompetitionConfig(39, "Premier League", "England", "league"),
    CompetitionConfig(140, "La Liga", "Spain", "league"),
    CompetitionConfig(135, "Serie A", "Italy", "league"),
    CompetitionConfig(78, "Bundesliga", "Germany", "league"),
    CompetitionConfig(61, "Ligue 1", "France", "league"),
    CompetitionConfig(2, "UEFA Champions League", None, "cup"),
    CompetitionConfig(3, "UEFA Europa League", None, "cup"),
)

API_SPORTS_BASE_URL = "https://v3.football.api-sports.io"

# Images (logos des équipes) : hôte à part, sans la clé. Un logo est un PNG de quelques
# dizaines de Ko ; au-delà du plafond ou des dimensions maximales, il est refusé.
API_SPORTS_MEDIA_URL = "https://media.api-sports.io"
TEAM_LOGO_PATH = "/football/teams/{id}.png"
LOGO_MAX_BYTES = 256 * 1024
LOGO_MAX_SIDE = 1024

# Limite de requêtes par jour (UTC) quand /status ne l'a pas encore donnée.
API_SPORTS_DEFAULT_DAILY_LIMIT = {"free": 100, "pro": 7500}

# Plan gratuit : saisons accessibles, pages maximum, pas de paramètre `ids`.
FREE_PLAN_SEASONS = range(2022, 2025)
FREE_PLAN_MAX_PAGES = 3
# Plan Pro : détail de 20 matchs maximum par appel avec `ids`.
FIXTURES_IDS_BATCH = 20
# Plan Pro : première saison du backfill complet (2015-16), jusqu'à la saison en cours.
PRO_FIRST_SEASON = 2015
# Cotes 1N2 (« Match Winner ») : le seul marché relevé pour le CLV interne.
ODDS_BET_MATCH_WINNER = 1


def api_sports_season(day: date) -> int:
    """Saison API-Sports (année de début) d'une date : août à juin, bascule au 1er juillet."""
    return day.year if day.month >= 7 else day.year - 1


def season_start(season: int) -> datetime:
    """Début d'une saison API-Sports (bascule au 1er juillet, UTC), fin de la précédente."""
    return datetime(season, 7, 1, tzinfo=UTC)
