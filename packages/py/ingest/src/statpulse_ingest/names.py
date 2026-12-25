"""Normalisation des noms pour le rapprochement (casse, accents, ponctuation)."""

import re
import unicodedata


def normalize_name(name: str) -> str:
    """« Bor. Mönchengladbach » et « bor mongchengladbach »... : même clé de comparaison."""
    decomposed = unicodedata.normalize("NFKD", name)
    ascii_only = "".join(c for c in decomposed if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", "", ascii_only.casefold())
