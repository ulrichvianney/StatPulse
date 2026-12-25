"""Configuration des fournisseurs : identifiants de compétitions, limites par plan.

Ces valeurs sont de la configuration, pas de la logique métier : une compétition
s'ajoute ici (ou en base) sans toucher au client.
"""

from dataclasses import dataclass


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

# Limite de requêtes par jour (UTC) quand /status ne l'a pas encore donnée.
API_SPORTS_DEFAULT_DAILY_LIMIT = {"free": 100, "pro": 7500}

# Plan gratuit : saisons accessibles, pages maximum, pas de paramètre `ids`.
FREE_PLAN_SEASONS = range(2022, 2025)
FREE_PLAN_MAX_PAGES = 3
# Plan Pro : détail de 20 matchs maximum par appel avec `ids`.
FIXTURES_IDS_BATCH = 20
