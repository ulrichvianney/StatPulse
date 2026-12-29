"""Faux GitHub : le publieur de production y crée chaque jour une fois, dans un vrai dépôt Git."""

from __future__ import annotations

import http.client
import shutil
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from rehearsal_standins.github import LedgerRepos, serve
from statpulse_core.settings import Settings
from statpulse_ingest.ledger_publication import build_publisher
from statpulse_providers.github_ledger import LedgerPublishConflict

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git absent")


@pytest.fixture
def standin(tmp_path: Path) -> Iterator[tuple[str, Path]]:
    root = tmp_path / "ledger"
    httpd = serve(LedgerRepos(root), "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", root
    httpd.shutdown()
    httpd.server_close()


async def test_production_publisher_writes_one_commit_per_day(standin: tuple[str, Path]) -> None:
    base, root = standin
    settings = Settings(  # type: ignore[call-arg]
        _env_file=None,
        ledger_publish_repo="statpulse/statpulse-ledger",
        ledger_publish_token=SecretStr("jeton-de-repetition"),
        ledger_publish_api_url=base,
    )
    publisher = build_publisher(settings)
    try:
        first = await publisher.publish(
            "2026/12/2026-12-29.json", b'{"day": 1}\n', "Jour 2026-12-29"
        )
        assert first.created and first.commit_sha and first.url.startswith(base)
        again = await publisher.publish(
            "2026/12/2026-12-29.json", b'{"day": 1}\n', "Jour 2026-12-29"
        )
        assert not again.created  # identique : confirmé, rien de réécrit
        with pytest.raises(LedgerPublishConflict):
            await publisher.publish("2026/12/2026-12-29.json", b'{"day": 2}\n', "autre")
    finally:
        await publisher.aclose()
    _check_repo(base, root)


def _check_repo(base: str, root: Path) -> None:
    repo = root / "statpulse" / "statpulse-ledger"
    log = subprocess.run(
        ["git", "-C", str(repo), "log", "--oneline"], capture_output=True, text=True
    )
    assert log.stdout.count("\n") == 1 and "Jour 2026-12-29" in log.stdout
    assert (repo / "2026/12/2026-12-29.json").read_bytes() == b'{"day": 1}\n'
    commits = httpx.get(
        base + "/__standin/log", params={"repo": "statpulse/statpulse-ledger"}
    ).json()
    assert [c["files"] for c in commits] == ["2026/12/2026-12-29.json"]


def test_token_is_required_and_paths_are_confined(standin: tuple[str, Path]) -> None:
    base, root = standin
    url = base + "/repos/o/r/contents/a.json"
    assert httpx.get(url).status_code == 401
    auth = {"Authorization": "Bearer x"}
    assert httpx.get(url, headers=auth).status_code == 404
    escape = httpx.put(
        base + "/repos/o/r/contents/..%2F..%2Fevil.json", headers=auth, json={"content": "e30="}
    )
    assert escape.status_code in (404, 422)
    assert not (root.parent / "evil.json").exists()


def test_owner_and_repository_cannot_escape_the_root(standin: tuple[str, Path]) -> None:
    base, root = standin
    auth = {"Authorization": "Bearer x"}
    for owner_repo in ("../evil", "../..", "./x", "o/..", "-o/r"):
        url = f"{base}/repos/{owner_repo}/contents/a.json"
        put = httpx.put(url, headers=auth, json={"content": "e30=", "message": "m"})
        assert put.status_code in (404, 422), owner_repo
        assert httpx.get(url, headers=auth).status_code == 404, owner_repo
    assert not (root.parent / "evil").exists()
    log = httpx.get(base + "/__standin/log", params={"repo": "../.."})
    assert log.json() == []
    # httpx normalise « .. » : la défense elle-même est vérifiée sans client HTTP
    repos = LedgerRepos(root)
    for owner, name in (("..", "evil"), ("o", ".."), (".", "x"), ("o", "r/../..")):
        with pytest.raises(ValueError):
            repos.repo(owner, name, create=True)
        with pytest.raises(ValueError):
            repos.read(owner, name, "a.json")
    assert not (root.parent / "evil").exists()
    # chemin brut, sans normalisation, jusqu'au serveur
    host, port = base.removeprefix("http://").split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=5)
    conn.request("PUT", "/repos/o/r/contents/../../../x", body=b"{}", headers=auth)
    assert conn.getresponse().status in (404, 422)
    conn.close()
    conn = http.client.HTTPConnection(host, int(port), timeout=5)
    conn.putrequest("PUT", "/repos/o/r/contents/a.json")
    conn.putheader("Authorization", "Bearer x")
    conn.putheader("Content-Length", "-1")
    conn.endheaders()
    assert conn.getresponse().status == 400  # refusé, sans bloquer le fil
    conn.close()


def test_failed_commit_leaves_no_file_and_bad_bodies_answer(standin: tuple[str, Path]) -> None:
    base, root = standin
    auth = {"Authorization": "Bearer x"}
    url = base + "/repos/o/r/contents/a.json"
    with httpx.Client(headers=auth) as client:  # même connexion, réutilisée
        assert client.put(url, json=["pas", "un", "objet"]).status_code == 422
        assert (
            client.put(url, content=b"{", headers={"Content-Type": "application/json"}).status_code
            == 422
        )
        assert client.put(url, json={"content": "e30=", "message": "nul\x00"}).status_code == 422
        assert client.get(url).status_code == 404  # rien laissé sans commit
        assert client.put(url, json={"content": "e30=", "message": "ok"}).status_code == 201
