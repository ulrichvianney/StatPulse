"""Publication des hashes : création, idempotence, conflit, erreurs (transport simulé)."""

from __future__ import annotations

import base64
import json

import httpx
import pytest

from statpulse_providers import ProviderError
from statpulse_providers.github_ledger import GitHubLedgerPublisher, LedgerPublishConflict

TOKEN = "tok-secret-123"


def _repo() -> tuple[dict[str, bytes], list[httpx.Request], httpx.MockTransport]:
    files: dict[str, bytes] = {}
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        path = request.url.path.split("/contents/", 1)[1]
        if request.method == "GET":
            if path not in files:
                return httpx.Response(404, json={"message": "Not Found"})
            return httpx.Response(200, json={"content": base64.b64encode(files[path]).decode()})
        body = json.loads(request.content)
        if path in files:
            return httpx.Response(422, json={"message": "sha wasn't supplied"})
        files[path] = base64.b64decode(body["content"])
        return httpx.Response(201, json={"commit": {"sha": "c0ffee"}})

    return files, seen, httpx.MockTransport(handler)


async def test_publish_creates_once_then_confirms_identical_content() -> None:
    files, seen, transport = _repo()
    pub = GitHubLedgerPublisher("org/statpulse-ledger", TOKEN, transport=transport)
    first = await pub.publish("days/2025/2025-01-15.json", b"{}\n", "msg")
    assert first.created and first.commit_sha == "c0ffee"
    assert (
        first.url == "https://github.com/org/statpulse-ledger/blob/main/days/2025/2025-01-15.json"
    )
    again = await pub.publish("days/2025/2025-01-15.json", b"{}\n", "msg")
    assert not again.created and files["days/2025/2025-01-15.json"] == b"{}\n"
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"
    put = next(r for r in seen if r.method == "PUT")
    assert json.loads(put.content)["branch"] == "main"
    await pub.aclose()


async def test_existing_different_content_is_never_overwritten() -> None:
    files, seen, transport = _repo()
    files["days/2025/2025-01-15.json"] = b'{"last_hash": "autre"}\n'
    pub = GitHubLedgerPublisher("org/statpulse-ledger", TOKEN, transport=transport)
    with pytest.raises(LedgerPublishConflict):
        await pub.publish("days/2025/2025-01-15.json", b"{}\n", "msg")
    assert all(r.method == "GET" for r in seen)  # aucune écriture tentée
    await pub.aclose()


async def test_errors_never_leak_the_token() -> None:
    transport = httpx.MockTransport(lambda r: httpx.Response(403, json={"message": "no"}))
    pub = GitHubLedgerPublisher("org/statpulse-ledger", TOKEN, transport=transport)
    with pytest.raises(ProviderError) as exc:
        await pub.publish("days/x.json", b"{}", "msg")
    assert TOKEN not in str(exc.value)

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"refus {request.headers['authorization']}")

    pub2 = GitHubLedgerPublisher("org/r", TOKEN, transport=httpx.MockTransport(boom))
    with pytest.raises(ProviderError) as exc2:
        await pub2.publish("days/x.json", b"{}", "msg")
    assert TOKEN not in str(exc2.value)
    with pytest.raises(ValueError):
        GitHubLedgerPublisher("pas-un-depot", TOKEN)


async def test_unexpected_answers_are_provider_errors() -> None:
    answers = [
        httpx.Response(200, text="<html>"),  # pas du JSON
        httpx.Response(200, json=[{"name": "x"}]),  # un dossier
        httpx.Response(200, json={"type": "file", "content": "!!!"}),  # base64 invalide
    ]
    for answer in answers:
        transport = httpx.MockTransport(lambda request, a=answer: a)
        pub = GitHubLedgerPublisher("org/statpulse-ledger", TOKEN, transport=transport)
        with pytest.raises(ProviderError, match="réponse inattendue"):
            await pub.publish("days/2025/2025-01-15.json", b"{}\n", "msg")
        await pub.aclose()
