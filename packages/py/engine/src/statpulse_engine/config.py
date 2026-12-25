"""Configurations versionnées du moteur.

Chaque configuration est un objet immuable ; sa version et son empreinte (`config_hash`)
sont écrites avec chaque pronostic. Changer une valeur = nouvelle version, et d'après la
règle 6 de CLAUDE.md, un nouveau backtest dans `research/`.

Valeurs reprises à l'identique du prototype (`research/prototype-football/backtest.py`
pour A et B, `ensemble_params.json` pour C).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime

from statpulse_engine.contracts import GoalModelName

ENGINE_API_VERSION = "1"


@dataclass(frozen=True)
class GoalModelConfig:
    """Dixon-Coles pondéré dans le temps (prototype : `model.DixonColes`)."""

    name: GoalModelName
    version: str
    half_life: float
    alpha: float
    sot_weight: float
    window_days: int = 1100


@dataclass(frozen=True)
class EloConfig:
    """Elo (prototype : `model.Elo`) et sa conversion en 1N2."""

    k: float = 20.0
    home_advantage: float = 60.0
    carry: float = 0.8  # retour de 20 % vers la moyenne entre deux saisons
    # Fenêtre de calage de la conversion Elo -> 1N2 (prototype : saisons 2016-17 à 2021-22).
    map_start: datetime = datetime(2016, 7, 1)
    map_end: datetime = datetime(2022, 7, 1)
    # En dessous de ce nombre de matchs dans la fenêtre, on cale sur tout l'historique
    # antérieur à `as_of` et on le signale dans `data_quality`.
    map_min_matches: int = 500


@dataclass(frozen=True)
class EnsembleConfig:
    """Combinaison B + Elo puis recalibrage (prototype : `ensemble.combine`)."""

    weight_goals: float  # poids du modèle de buts ; 1 - poids pour Elo
    temperature: float
    draw_bias: float


@dataclass(frozen=True)
class AbsenceConfig:
    """Absences (prototype : `model_abs.DixonColesAbs` + `exp_weighted.DixonColesW`)."""

    count: bool = True  # absents comptés (confirmés / incertains), en écart à la normale
    weighted: bool = True  # absents pondérés par l'importance en saison N-1
    count_scale: float = 1.0
    window: int = 10  # matchs précédents servant de « normale » de l'équipe


@dataclass(frozen=True)
class ModelConfig:
    """Configuration complète d'un modèle publiable (la « C » du prototype)."""

    name: str
    version: str
    goals: GoalModelConfig  # B
    fallback_goals: GoalModelConfig  # A : repli si les tirs cadrés manquent
    elo: EloConfig
    ensemble: EnsembleConfig
    # Nombre minimal de matchs avec tirs cadrés (par équipe, dans la fenêtre) pour utiliser B.
    min_sot_matches: int = 5
    absences: AbsenceConfig = field(default_factory=AbsenceConfig)

    def canonical(self) -> str:
        """JSON canonique (clés triées) : base de l'empreinte de configuration."""
        return json.dumps(asdict(self), sort_keys=True, default=_iso, separators=(",", ":"))

    def config_hash(self) -> str:
        return hashlib.sha256(self.canonical().encode()).hexdigest()

    @property
    def model_version(self) -> str:
        return f"{self.name}-{self.version}"


def _iso(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"non sérialisable : {type(value)!r}")


CONFIG_A = GoalModelConfig(name="A", version="1", half_life=200, alpha=3e-3, sot_weight=0.0)
CONFIG_B = GoalModelConfig(name="B", version="1", half_life=200, alpha=1e-3, sot_weight=0.5)

CONFIG_C = ModelConfig(
    name="C",
    version="1",
    goals=CONFIG_B,
    fallback_goals=CONFIG_A,
    elo=EloConfig(),
    ensemble=EnsembleConfig(
        weight_goals=0.5759997192027313,
        temperature=0.920375800524894,
        draw_bias=-0.003058666632864716,
    ),
)
