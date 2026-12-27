"""Battement de cœur vers un service de surveillance externe — docs/adr/0015.

Protocole de Healthchecks.io, repris par d'autres services : une requête sur l'URL signale que
tout va bien, sur `<URL>/fail` qu'il y a un échec ; le corps (court) sert de message. Si les
battements cessent (worker ou serveur arrêtés), c'est le service externe qui alerte. L'URL
contient un jeton : elle n'apparaît jamais dans les logs. Un échec d'envoi ne lève jamais.
"""

from __future__ import annotations

import logging

import httpx

log = logging.getLogger(__name__)
MAX_BODY = 10_000


async def ping(
    url: str,
    *,
    fail: bool = False,
    message: str = "",
    transport: httpx.AsyncBaseTransport | None = None,
) -> bool:
    """Vrai si le service a accepté le battement (réponse 2xx)."""
    target = url.rstrip("/") + ("/fail" if fail else "")
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10), transport=transport) as client:
            response = await client.post(target, content=message[:MAX_BODY].encode())
    except httpx.HTTPError as exc:
        log.warning("battement de cœur non envoyé : %s", type(exc).__name__)
        return False
    if not response.is_success:
        log.warning("battement de cœur refusé : HTTP %s", response.status_code)
        return False
    return True
