"""Indice de confiance (faible / moyen / élevé), règle `v1`.

Ce n'est PAS une probabilité de réussite : il résume la solidité des entrées et l'accord des
composants. Règle documentée, pas encore calibrée par un backtest (à faire avant de s'en
servir comme argument produit).

- faible : une équipe inconnue du modèle, ou moins de 10 matchs dans la fenêtre d'une équipe ;
- élevé : au moins 20 matchs pour chaque équipe, probabilité maximale >= 55 % et le modèle de
  buts, Elo et le résultat final désignent le même favori (issue la plus probable) ;
- moyen : le reste.
"""

from __future__ import annotations

from statpulse_engine.contracts import Confidence, DataQuality

CONFIDENCE_RULE_VERSION = "v1"
LOW_HISTORY = 10
HIGH_HISTORY = 20
HIGH_PROBABILITY = 0.55

Triplet = tuple[float, float, float]


def _argmax(p: Triplet) -> int:
    return max(range(3), key=lambda i: p[i])


def assess_confidence(
    final: Triplet, goals: Triplet, elo: Triplet, quality: DataQuality
) -> Confidence:
    fewest = min(quality.history_matches_home, quality.history_matches_away)
    if quality.unknown_teams or fewest < LOW_HISTORY:
        return "low"
    same_favourite = _argmax(final) == _argmax(goals) == _argmax(elo)
    if fewest >= HIGH_HISTORY and max(final) >= HIGH_PROBABILITY and same_favourite:
        return "high"
    return "medium"
