"""Faits côté serveur pour `pnpm store:prereview` (#130), en JSON sur la sortie standard.

- `notifications` : textes des notifications envoyées par le worker, par langue ;
- `user_tables` : tables qui contiennent des données d'un utilisateur de l'app (table `users`, clé
  étrangère vers `users.id`, ou colonne d'identifiant ou d'adresse), avec leurs colonnes.
  La pré-revue les compare à l'inventaire de `docs/stores/questionnaires.md`.

Aucune connexion à la base : seuls les modèles SQLAlchemy sont lus.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from sqlalchemy import Table

import statpulse_core.models  # noqa: F401  (enregistre toutes les tables)
from statpulse_core.models.base import Base
from statpulse_worker.notifications import TEXTS

# colonnes qui désignent un utilisateur sans clé étrangère (événements reçus, traces)
PERSONAL_COLUMNS = {"user_id", "app_user_id", "email", "email_hash", "subject"}


def _personal(table: Table) -> bool:
    if table.name.startswith("admin_"):  # comptes du back-office : l'équipe, pas les utilisateurs
        return False
    if table.name == "users":
        return True
    if any(fk.column.table.name == "users" for fk in table.foreign_keys):
        return True
    return any(c.name in PERSONAL_COLUMNS for c in table.columns)


def facts() -> dict[str, Any]:
    tables = sorted(
        (t for t in Base.metadata.tables.values() if _personal(t)), key=lambda t: t.name
    )
    return {
        "notifications": {
            lang: {kind: list(texts) for kind, texts in kinds.items()}
            for lang, kinds in TEXTS.items()
        },
        "user_tables": {t.name: [c.name for c in t.columns] for t in tables},
    }


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]  # cp1252 sous Windows
    json.dump(facts(), sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
