"""Combinaison du modèle de buts et d'Elo, puis recalibrage (portage de `ensemble.combine`)."""

from __future__ import annotations

from typing import Any

import numpy as np

from statpulse_engine.config import EnsembleConfig


def combine(goals: Any, elo: Any, config: EnsembleConfig) -> Any:
    """Moyenne géométrique pondérée des 1N2 (colonnes H, N, A), température, biais sur le nul."""
    w = config.weight_goals
    logits = w * np.log(goals) + (1 - w) * np.log(elo)
    logits = logits / config.temperature
    logits[:, 1] += config.draw_bias
    e = np.exp(logits - logits.max(1, keepdims=True))
    return e / e.sum(1, keepdims=True)
