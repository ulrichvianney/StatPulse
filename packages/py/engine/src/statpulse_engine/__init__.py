"""Moteur de prédiction : portage du prototype `research/prototype-football/`."""

from statpulse_engine.config import (
    CONFIG_A,
    CONFIG_B,
    CONFIG_C,
    AbsenceConfig,
    EloConfig,
    EnsembleConfig,
    GoalModelConfig,
    ModelConfig,
)
from statpulse_engine.contracts import (
    DataQuality,
    HistoricalMatch,
    MatchPrediction,
    TeamAbsences,
    UpcomingFixture,
)
from statpulse_engine.predictor import EngineError, FittedEngine, Predictor

__all__ = [
    "CONFIG_A",
    "CONFIG_B",
    "CONFIG_C",
    "AbsenceConfig",
    "DataQuality",
    "EloConfig",
    "EngineError",
    "EnsembleConfig",
    "FittedEngine",
    "GoalModelConfig",
    "HistoricalMatch",
    "MatchPrediction",
    "ModelConfig",
    "Predictor",
    "TeamAbsences",
    "UpcomingFixture",
]
