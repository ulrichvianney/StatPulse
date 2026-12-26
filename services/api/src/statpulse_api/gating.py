"""Masquage des contenus VIP selon le lecteur (règle 4 : décidé côté serveur uniquement).

Appliqué après le cache, sur la réponse complète : le cache est commun à tous, le masquage est
propre à chaque lecteur. Une liste blanche de champs (et non une liste noire) garantit qu'un
champ VIP ajouté plus tard au schéma ne fuit pas vers un compte gratuit, et aucun paramètre de
requête n'intervient dans la décision.
"""

from __future__ import annotations

from typing import Any

from statpulse_api.auth import Viewer

# Match « découverte » (2 par jour, choisis par le serveur) : contenu complet pour tous, c'est
# l'« Analyse gratuite » de l'app (ADR 0012). Les autres matchs : métadonnées seulement.
SUMMARY_PUBLIC = ("status", "published_at", "access")
# pronostic complet : métadonnées vérifiables (ligne du journal), jamais le contenu
PREDICTION_PUBLIC = (
    "fixture_id",
    "status",
    "published_at",
    "as_of",
    "model_version",
    "ledger_seq",
    "ledger_hash",
    "replay",
    "access",
    "confidence_rule",
)


def _open(item: dict[str, Any], viewer: Viewer) -> bool:
    return viewer.vip or item.get("access") == "discovery"


def _summary(pred: dict[str, Any], viewer: Viewer) -> dict[str, Any]:
    if _open(pred, viewer):
        return {**pred, "locked": False}
    out = {k: pred[k] for k in SUMMARY_PUBLIC if k in pred}
    out["locked"] = True
    return out


def fixtures(parts: dict[str, Any], viewer: Viewer) -> dict[str, Any]:
    """Liste de matchs (`data` = liste) ou fiche d'un match (`data` = objet)."""
    data = parts["data"]
    for item in data if isinstance(data, list) else [data]:
        if item.get("prediction"):
            item["prediction"] = _summary(item["prediction"], viewer)
    return parts


def prediction(parts: dict[str, Any], viewer: Viewer) -> dict[str, Any]:
    data = parts["data"]
    if _open(data, viewer):
        parts["data"] = {**data, "locked": False}
        return parts
    out = {k: data[k] for k in PREDICTION_PUBLIC if k in data}
    out["locked"] = True  # probabilités, marchés et explications sont réservés
    parts["data"] = out
    return parts
