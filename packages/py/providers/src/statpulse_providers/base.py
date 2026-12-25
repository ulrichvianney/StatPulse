"""Interface commune des fournisseurs de données."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from datetime import timedelta
from typing import Any


class Provider(ABC):
    """Un fournisseur expose `fetch` : cache brut, quota et réseau y sont gérés.

    Un futur connecteur (autre fournisseur) implémente cette interface sans toucher
    au code d'ingestion qui ne dépend que de `name` et de `fetch`.
    """

    name: str

    @abstractmethod
    async def fetch(
        self,
        endpoint: str,
        params: Mapping[str, Any] | None = None,
        *,
        max_age: timedelta | None = None,
    ) -> dict[str, Any]:
        """Corps JSON de la réponse (depuis le cache brut si disponible et assez récent)."""
