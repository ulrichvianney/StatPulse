"""Alertes d'exploitation par Telegram (API Bot, `sendMessage`) — docs/adr/0015.

Ce n'est pas un fournisseur de données : pas de cache brut ni de quota, mais l'appel externe
passe par ce paquet (règle 5). Le jeton du bot fait partie de l'URL : il n'apparaît jamais dans
une erreur (seul le type de l'exception est repris, sans chaînage).
"""

from __future__ import annotations

import httpx

from statpulse_providers.errors import ProviderError

TELEGRAM_API = "https://api.telegram.org"
MAX_TEXT = 4000  # limite Telegram : 4 096 caractères par message


class TelegramClient:
    def __init__(
        self, token: str, chat_id: str, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._token = token
        self._chat_id = chat_id
        self.client = httpx.AsyncClient(timeout=httpx.Timeout(15, connect=5), transport=transport)

    async def aclose(self) -> None:
        await self.client.aclose()

    async def send(self, text: str) -> None:
        url = f"{TELEGRAM_API}/bot{self._token}/sendMessage"
        body = {"chat_id": self._chat_id, "text": text[:MAX_TEXT], "disable_web_page_preview": True}
        try:
            response = await self.client.post(url, json=body)
        except httpx.HTTPError as exc:
            # pas de `from exc` : le message d'origine peut contenir l'URL, donc le jeton
            raise ProviderError(f"Telegram injoignable : {type(exc).__name__}") from None
        if response.status_code != 200:
            raise ProviderError(f"Telegram : message refusé ({response.status_code})")
