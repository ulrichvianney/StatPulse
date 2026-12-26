"""Chiffres du backtest du prototype affichés dans l'app (écran Track record, vue « Backtest »).

Ce ne sont pas des pronostics publiés à l'avance : ce sont les résultats du prototype sur les
saisons 2023-24 à 2025-26, recopiés du document de référence (onglet « Prototype football —
résultats ») et de la maquette (`docs/design`). Les log loss (5 256 matchs de championnat)
viennent de `statpulse_engine.service.PROTOTYPE_METRICS` ; les autres chiffres portent sur
les 7 compétitions (6 089 matchs, coupes comprises). Rien n'est recalculé ici : une nouvelle
version du backtest remplace ces constantes, avec sa note dans `research/`.
"""

from __future__ import annotations

from typing import Any

ALL_MATCHES = 6089
FAVOURITE_WIN_RATE = 0.531
HIGH_CONFIDENCE = {"threshold": 0.60, "matches": 1689, "favourite_win_rate": 0.700}
# (borne basse, borne haute, probabilité annoncée moyenne, fréquence observée)
CALIBRATION = (
    (0.0, 0.1, 0.071, 0.060),
    (0.1, 0.2, 0.159, 0.152),
    (0.2, 0.3, 0.250, 0.255),
    (0.3, 0.4, 0.349, 0.342),
    (0.4, 0.5, 0.449, 0.448),
    (0.5, 0.6, 0.548, 0.545),
    (0.6, 0.7, 0.647, 0.648),
    (0.7, 0.8, 0.745, 0.763),
    (0.8, 0.9, 0.837, 0.836),
)
# (id API-Sports, nom FR, nom EN, favori gagnant)
BY_COMPETITION = (
    (2, "Ligue des champions", "Champions League", 0.584),
    (3, "Ligue Europa", "Europa League", 0.545),
    (140, "Liga", "LaLiga", 0.530),
    (135, "Serie A", "Serie A", 0.530),
    (39, "Premier League", "Premier League", 0.523),
    (78, "Bundesliga", "Bundesliga", 0.523),
    (61, "Ligue 1", "Ligue 1", 0.517),
)
# mêmes matchs (ceux qui ont une cote de clôture) : le marché reste plus précis
MARKET = {"market_favourite_win_rate": 0.547, "model_favourite_win_rate": 0.525}


def figures() -> dict[str, Any]:
    return {
        "all_matches": ALL_MATCHES,
        "favourite_win_rate": FAVOURITE_WIN_RATE,
        "high_confidence": HIGH_CONFIDENCE,
        "calibration": [
            {"range": (lo, hi), "mean_predicted": p, "observed_rate": o}
            for lo, hi, p, o in CALIBRATION
        ],
        "by_competition": [
            {"api_sports_id": cid, "name_fr": fr, "name_en": en, "favourite_win_rate": rate}
            for cid, fr, en, rate in BY_COMPETITION
        ],
        "market": MARKET,
    }
