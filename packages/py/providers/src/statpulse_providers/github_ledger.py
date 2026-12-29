"""Publication des hashes quotidiens dans un dépôt GitHub public (API « contents »).

Écriture seule, sans cache ni quota (ce n'est pas une source de données) ; le jeton n'a besoin
que de « Contents: read and write » sur ce seul dépôt (fine-grained token). Il n'apparaît dans
aucun log ni message d'erreur.

Un fichier déjà présent n'est **jamais** réécrit : identique, la publication est confirmée
(idempotence) ; différent, c'est une alerte (`LedgerPublishConflict`) — l'historique publié
fait foi contre la base.
"""

from __future__ import annotations

import base64
import binascii
from dataclasses import dataclass

import httpx

from statpulse_providers.errors import ProviderError

API = "https://api.github.com"


class LedgerPublishConflict(ProviderError):
    """Le dépôt public contient déjà, pour ce jour, un contenu différent."""


@dataclass(frozen=True)
class Published:
    path: str
    url: str
    commit_sha: str | None
    created: bool  # False : le fichier identique existait déjà


def _decoded(response: httpx.Response, path: str) -> bytes:
    """Contenu d'un fichier lu par l'API Contents ; toute autre forme est une erreur fournisseur."""
    try:
        body = response.json()
        if not isinstance(body, dict) or body.get("type") not in (None, "file"):
            raise ValueError("pas un fichier")
        # GitHub coupe le base64 par des sauts de ligne : on les retire, puis décodage strict
        return base64.b64decode("".join(str(body.get("content", "")).split()), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ProviderError(f"GitHub : réponse inattendue pour {path}") from exc


class GitHubLedgerPublisher:
    def __init__(
        self,
        repo: str,
        token: str,
        *,
        branch: str = "main",
        api_url: str = API,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if repo.count("/") != 1:
            raise ValueError("LEDGER_PUBLISH_REPO doit être de la forme propriétaire/dépôt")
        self.repo = repo
        self.branch = branch
        # répétition locale : faux GitHub (dépôt Git local) ; ses liens pointent sur lui
        self.web_url = "https://github.com" if api_url == API else api_url.rstrip("/")
        self.client = httpx.AsyncClient(
            base_url=api_url,
            timeout=httpx.Timeout(10, connect=5),
            transport=transport,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "statpulse-ledger-publisher",
            },
        )

    async def aclose(self) -> None:
        await self.client.aclose()

    def _url(self, path: str) -> str:
        return f"{self.web_url}/{self.repo}/blob/{self.branch}/{path}"

    async def publish(
        self, path: str, content: bytes, message: str, *, retry: bool = True
    ) -> Published:
        endpoint = f"/repos/{self.repo}/contents/{path}"
        try:
            current = await self.client.get(endpoint, params={"ref": self.branch})
            if current.status_code == 200:
                existing = _decoded(current, path)
                if existing != content:
                    raise LedgerPublishConflict(
                        f"{path} existe déjà dans {self.repo} avec un autre contenu"
                    )
                return Published(path, self._url(path), None, created=False)
            if current.status_code != 404:
                raise ProviderError(f"GitHub : lecture de {path} refusée ({current.status_code})")
            put = await self.client.put(
                endpoint,
                json={
                    "message": message,
                    "content": base64.b64encode(content).decode(),
                    "branch": self.branch,
                },
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"GitHub injoignable : {type(exc).__name__}") from exc
        if put.status_code == 422 and retry:  # créé entre-temps : relire et comparer, une fois
            return await self.publish(path, content, message, retry=False)
        if put.status_code not in (200, 201):
            raise ProviderError(f"GitHub : publication de {path} refusée ({put.status_code})")
        commit = (put.json().get("commit") or {}).get("sha")
        return Published(path, self._url(path), commit, created=True)
