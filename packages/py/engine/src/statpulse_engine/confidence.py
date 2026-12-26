"""Indice de confiance (faible / moyen / élevé), règle `v2`.

Ce n'est PAS une probabilité de réussite : il dit à quel point le pronostic désigne nettement
un favori ET à quel point les données qui le portent sont solides. Règle documentée, pas
encore calibrée par un backtest.

1. Point de départ : l'écart entre les deux issues les plus probables du 1N2 final.
   - écart >= 25 points : élevé ;
   - écart >= 10 points : moyen ;
   - sinon : faible.
2. Faible d'office : une équipe inconnue du modèle, ou moins de 10 matchs dans la fenêtre
   d'entraînement d'une équipe.
3. Plafond « moyen » (la confiance ne peut pas être élevée) si au moins une condition est vraie :
   - `fallback_model_A` : repli sur le modèle de buts A (tirs cadrés insuffisants) ;
   - `short_history` : moins de 2 saisons d'historique pour l'une des équipes ;
   - `elo_map_small` : conversion Elo -> 1N2 calée sur moins de 500 matchs ;
   - `not_in_previous_season` : en championnat, une équipe promue ou absente de la saison
     précédente de cette compétition (ou saison précédente absente de l'historique) ;
   - `lineups_unknown_near_kickoff` : moins d'une heure avant le coup d'envoi et compositions
     officielles inconnues.

Les plafonds qui ont abaissé un indice « élevé » sont publiés (`DataQuality.confidence_caps`).
"""

from __future__ import annotations

from statpulse_engine.contracts import Confidence, DataQuality

CONFIDENCE_RULE_VERSION = "v2"
LOW_HISTORY = 10
HIGH_GAP = 0.25
MEDIUM_GAP = 0.10
MIN_SEASONS = 2
MIN_ELO_MAP_MATCHES = 500
LINEUP_HORIZON_MINUTES = 60.0

Triplet = tuple[float, float, float]


def confidence_caps(quality: DataQuality) -> tuple[str, ...]:
    """Raisons qui empêchent une confiance élevée, dans un ordre fixe."""
    caps: list[str] = []
    if quality.goal_model == "A":
        caps.append("fallback_model_A")
    if min(quality.seasons_home, quality.seasons_away) < MIN_SEASONS:
        caps.append("short_history")
    if quality.elo_map_matches < MIN_ELO_MAP_MATCHES:
        caps.append("elo_map_small")
    if quality.in_previous_season_home is False or quality.in_previous_season_away is False:
        caps.append("not_in_previous_season")
    near = (
        quality.minutes_to_kickoff is not None
        and quality.minutes_to_kickoff < LINEUP_HORIZON_MINUTES
    )
    if near and not quality.lineups_known:
        caps.append("lineups_unknown_near_kickoff")
    return tuple(caps)


def base_confidence(final: Triplet, quality: DataQuality) -> Confidence:
    """Indice avant plafonds (étapes 1 et 2)."""
    fewest = min(quality.history_matches_home, quality.history_matches_away)
    if quality.unknown_teams or fewest < LOW_HISTORY:
        return "low"
    first, second = sorted(final, reverse=True)[:2]
    gap = first - second
    return "high" if gap >= HIGH_GAP else "medium" if gap >= MEDIUM_GAP else "low"


def applied_caps(final: Triplet, quality: DataQuality) -> tuple[str, ...]:
    """Plafonds qui ont réellement abaissé l'indice (vide si l'indice n'était pas « élevé »)."""
    return confidence_caps(quality) if base_confidence(final, quality) == "high" else ()


def assess_confidence(final: Triplet, quality: DataQuality) -> Confidence:
    base = base_confidence(final, quality)
    if base == "high" and confidence_caps(quality):
        return "medium"
    return base
