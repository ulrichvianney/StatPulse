"""Normalisation des noms pour le rapprochement (casse, accents, ponctuation)."""

import re
import unicodedata


def _ascii_casefold(name: str) -> str:
    decomposed = unicodedata.normalize("NFKD", name)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def normalize_name(name: str) -> str:
    """« Bor. Mönchengladbach » et « bor mongchengladbach »... : même clé de comparaison."""
    return re.sub(r"[^a-z0-9]+", "", _ascii_casefold(name))


def name_tokens(name: str) -> list[str]:
    """Mots d'un nom, sans accents ni ponctuation : « Vitória S.C. » -> ["vitoria", "s", "c"]."""
    return re.findall(r"[a-z0-9]+", _ascii_casefold(name))
