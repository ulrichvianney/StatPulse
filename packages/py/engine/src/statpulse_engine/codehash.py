"""Empreinte du code du moteur, écrite dans `model_versions`.

Elle couvre automatiquement **tous** les modules Python du paquet `statpulse_engine`, sauf la
plomberie qui ne change pas un pronostic (CLI, journal, orchestration) : un nouveau module de
calcul est donc pris en compte sans qu'on ait à l'ajouter à une liste. Les fins de ligne sont
normalisées pour que l'empreinte soit la même sous Windows et Linux.

Elle couvre aussi les versions des bibliothèques de calcul (`LIBRARIES`) : un même code peut
donner d'autres nombres avec une autre version de numpy ou de scikit-learn, donc une montée de
version crée une nouvelle ligne dans `model_versions` (la configuration, elle, ne change pas).
"""

from __future__ import annotations

import hashlib
from importlib.metadata import version
from pathlib import Path

# Modules sans effet sur le contenu d'un pronostic (exclus de l'empreinte)
# (`service.py` est inclus : il assemble le contenu publié d'un pronostic ; `backtest.py` ne
# fait que rejouer le moteur et mesurer, il ne publie rien)
PLUMBING = frozenset(
    {
        "__init__.py",
        "backtest.py",
        "cli_support.py",
        "codehash.py",
        "demo_ops.py",
        "ledger.py",
        "schedule.py",
        "settlement.py",
    }
)


# Bibliothèques dont la version peut changer un pronostic (noms de distribution)
LIBRARIES = ("numpy", "pandas", "scikit-learn", "scipy")


def library_versions() -> dict[str, str]:
    """Versions installées des bibliothèques de calcul, enregistrées dans `model_versions`."""
    return {name: version(name) for name in LIBRARIES}


def model_files() -> list[Path]:
    root = Path(__file__).parent
    return sorted(p for p in root.glob("*.py") if p.name not in PLUMBING)


def engine_code_hash() -> str:
    digest = hashlib.sha256()
    for path in model_files():
        digest.update(path.name.encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    for name, installed in sorted(library_versions().items()):
        digest.update(f"{name}=={installed}\n".encode())
    return digest.hexdigest()
