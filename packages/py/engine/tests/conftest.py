"""Fixtures pytest du moteur."""

from __future__ import annotations

import csv
import sys
from collections.abc import Iterator

import pytest
from engine_support import FIXTURES, PROTOTYPE, Prototype, Synthetic


@pytest.fixture(scope="session")
def synth() -> Synthetic:
    with (FIXTURES / "synthetic_matches.csv").open(encoding="utf-8", newline="") as f:
        return Synthetic(list(csv.DictReader(f)))


@pytest.fixture(scope="module")
def prototype() -> Iterator[Prototype]:
    """Importe le code du prototype depuis `research/` (dans les tests uniquement)."""
    names = ("model", "model_abs", "player_weights")
    sys.path.insert(0, str(PROTOTYPE))
    try:
        import model  # type: ignore[import-not-found]
        import model_abs  # type: ignore[import-not-found]
        import player_weights  # type: ignore[import-not-found]

        yield Prototype(model, model_abs, player_weights)
    finally:
        sys.path.remove(str(PROTOTYPE))
        for n in names:
            sys.modules.pop(n, None)
