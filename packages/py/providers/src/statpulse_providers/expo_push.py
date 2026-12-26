"""Envoi de notifications par le service Expo Push (https://exp.host/--/api/v2/push/send).

Par lots de 100 messages au plus (limite d'Expo). Chaque message reçoit un ticket : `ok`, ou
`error` avec un code (`DeviceNotRegistered` : le jeton n'est plus valide, l'appareil est à
oublier). Ce n'est pas un fournisseur de données : pas de cache brut ni de quota, mais l'appel
externe passe par ce paquet (règle 5). Le jeton d'accès n'apparaît jamais dans une erreur.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import httpx

from statpulse_providers.errors import ProviderError

PUSH_URL = "https://exp.host/--/api/v2/push/send"
BATCH = 100
TOKEN_PATTERN = re.compile(r"^(ExponentPushToken|ExpoPushToken)\[[A-Za-z0-9_-]{10,100}\]$")


def valid_token(token: str) -> bool:
    return bool(TOKEN_PATTERN.match(token))


@dataclass(frozen=True)
class PushMessage:
    to: str
    title: str
    body: str
    data: dict[str, Any] = field(default_factory=dict)

    def as_json(self) -> dict[str, Any]:
        return {
            "to": self.to,
            "title": self.title,
            "body": self.body,
            "data": self.data,
            "sound": "default",
            "priority": "high",
            "channelId": "default",
        }


@dataclass(frozen=True)
class Ticket:
    token: str
    ok: bool
    error: str | None = None  # DeviceNotRegistered, MessageTooBig, MessageRateExceeded...

    @property
    def device_gone(self) -> bool:
        return self.error == "DeviceNotRegistered"


class ExpoPushClient:
    def __init__(
        self,
        access_token: str | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(15, connect=5), transport=transport, headers=headers
        )

    async def aclose(self) -> None:
        await self.client.aclose()

    async def send(self, messages: list[PushMessage]) -> list[Ticket]:
        tickets: list[Ticket] = []
        for start in range(0, len(messages), BATCH):
            tickets += await self._batch(messages[start : start + BATCH])
        return tickets

    async def _batch(self, batch: list[PushMessage]) -> list[Ticket]:
        try:
            response = await self.client.post(PUSH_URL, json=[m.as_json() for m in batch])
        except httpx.HTTPError as exc:
            raise ProviderError(f"Expo Push injoignable : {type(exc).__name__}") from exc
        if response.status_code != 200:
            raise ProviderError(f"Expo Push : lot refusé ({response.status_code})")
        try:
            data = response.json().get("data")
        except (ValueError, AttributeError) as exc:
            raise ProviderError("Expo Push : réponse illisible") from exc
        if not isinstance(data, list) or len(data) != len(batch):
            raise ProviderError("Expo Push : nombre de tickets inattendu")
        tickets = []
        for message, ticket in zip(batch, data, strict=True):
            ok = isinstance(ticket, dict) and ticket.get("status") == "ok"
            error = None
            if not ok:
                details = ticket.get("details") if isinstance(ticket, dict) else None
                details = details if isinstance(details, dict) else {}
                error = str(details.get("error") or "unknown")[:60]
            tickets.append(Ticket(message.to, ok, error))
        return tickets
