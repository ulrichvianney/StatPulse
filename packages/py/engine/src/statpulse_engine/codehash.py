"""Empreinte du code du moteur, écrite dans `model_versions`.

Elle couvre les modules qui déterminent un pronostic (maths, variables, confiance,
explications), pas la plomberie (CLI, journal). Les fins de ligne sont normalisées pour que
l'empreinte soit la même sous Windows et Linux.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

MODEL_FILES = (
    "config.py",
    "confidence.py",
    "contracts.py",
    "elo.py",
    "ensemble.py",
    "explain.py",
    "features.py",
    "frame.py",
    "goals.py",
    "predictor.py",
    "weights.py",
)


def engine_code_hash() -> str:
    root = Path(__file__).parent
    digest = hashlib.sha256()
    for name in MODEL_FILES:
        digest.update(name.encode())
        digest.update((root / name).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()
