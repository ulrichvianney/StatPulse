"""Chiffres de référence du backtest du prototype : `data/reference/backtest_reference.json`.

Ce fichier est la **seule source** des chiffres du backtest affichés par l'API, l'app et le site
(phase 5, étape 0). Il est recalculé depuis les résultats du prototype (`research/`) et remplacé
en bloc ; aucun de ses chiffres n'est recopié dans le code.

Deux périmètres à ne pas mélanger :
- `all_matches` : 7 compétitions, coupes d'Europe comprises, sans comparaison au marché ;
- `league_matches_with_odds` : matchs de championnat qui ont une cote, comparés au marché.

Emplacement : `BACKTEST_REFERENCE_PATH` s'il est défini, sinon `data/reference/` cherché depuis
le répertoire courant puis depuis ce module (dépôt, image Docker où `data/reference` est copié).
"""

from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

RELATIVE = Path("data") / "reference" / "backtest_reference.json"


class ReferenceMissing(RuntimeError):
    """Le fichier de référence du backtest est introuvable."""


def reference_path() -> Path:
    explicit = os.environ.get("BACKTEST_REFERENCE_PATH")
    if explicit:
        return Path(explicit)
    starts = [Path.cwd(), Path(__file__).resolve().parent]
    for start in starts:
        for folder in (start, *start.parents):
            candidate = folder / RELATIVE
            if candidate.is_file():
                return candidate
    raise ReferenceMissing(f"{RELATIVE.as_posix()} introuvable (BACKTEST_REFERENCE_PATH ?)")


@lru_cache(maxsize=1)
def backtest_reference() -> dict[str, Any]:
    """Contenu du fichier, tel quel (lu une fois par processus)."""
    with reference_path().open(encoding="utf-8") as f:
        data: dict[str, Any] = json.load(f)
    return data


@lru_cache(maxsize=1)
def reference_version() -> str:
    """Empreinte du contenu (sha256 court) : entre dans les clés de cache, pour qu'un fichier
    remplacé (ou un nouveau format) ne soit jamais masqué par une réponse déjà en cache."""
    return hashlib.sha256(reference_path().read_bytes()).hexdigest()[:16]


def model_metrics() -> dict[str, Any]:
    """Résumé rattaché au modèle C dans `model_versions.backtest_metrics` (dérivé du fichier)."""
    ref = backtest_reference()
    league = ref["league_matches_with_odds"]
    return {
        "source": "data/reference/backtest_reference.json",
        "generated_at": ref["generated_at"],
        "period": ref["period"],
        "league_matches_with_odds": {
            "matches": league["matches"],
            "log_loss": league["log_loss"],
        },
        "all_matches": {
            "matches": ref["all_matches"]["matches"],
            "log_loss": ref["all_matches"]["log_loss"],
            "calibration_mean_abs_error_points": ref["all_matches"][
                "calibration_mean_abs_error_points"
            ],
        },
    }
