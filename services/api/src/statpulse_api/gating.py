"""Masquage des contenus VIP selon le lecteur (règle 4 : décidé côté serveur uniquement).

Appliqué après le cache, sur la réponse complète : le cache est commun à tous, le masquage est
propre à chaque lecteur. Une liste blanche de champs (et non une liste noire) garantit qu'un
champ VIP ajouté plus tard au schéma ne fuit pas vers un compte gratuit, et aucun paramètre de
requête n'intervient dans la décision.
"""

from __future__ import annotations

from typing import Any

from statpulse_api.auth import Viewer

# résumé : toujours visibles ; le 1N2 seulement en « découverte » (la confiance est VIP)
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
DISCOVERY_EXTRA = ("probabilities",)


def _summary(pred: dict[str, Any], viewer: Viewer) -> dict[str, Any]:
    if viewer.vip:
        return {**pred, "locked": False}
    keep = SUMMARY_PUBLIC + (DISCOVERY_EXTRA if pred["access"] == "discovery" else ())
    out = {k: pred[k] for k in keep if k in pred}
    out["locked"] = pred["access"] != "discovery"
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
    if viewer.vip:
        parts["data"] = {**data, "locked": False}
        return parts
    keep = PREDICTION_PUBLIC + (DISCOVERY_EXTRA if data["access"] == "discovery" else ())
    out = {k: data[k] for k in keep if k in data}
    out["locked"] = True  # le reste du pronostic (marchés, explications) est réservé
    parts["data"] = out
    return parts
