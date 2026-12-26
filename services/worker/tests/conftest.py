"""Fixtures des tests du worker : jeu synthétique du moteur (aucune donnée fournisseur réelle)."""

from __future__ import annotations

import csv

import pytest
from engine_support import FIXTURES, Synthetic


@pytest.fixture(scope="session")
def synth() -> Synthetic:
    with (FIXTURES / "synthetic_matches.csv").open(encoding="utf-8", newline="") as f:
        return Synthetic(list(csv.DictReader(f)))
