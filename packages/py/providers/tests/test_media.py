"""Logos des équipes : hôte des images sans la clé, PNG contrôlé, quota respecté, erreurs jamais
gardées. Aucun appel réseau (respx), images synthétiques seulement (règle 11)."""

import gzip
import struct
import zlib
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
import pytest_asyncio
import respx
from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from statpulse_core.models import ProviderQuota, RawPayload
from statpulse_core.testing import synthetic_png
from statpulse_providers import (
    ApiSportsProvider,
    NetworkFailure,
    ProviderError,
    QuotaExceeded,
    QuotaGuard,
    RateLimited,
    RawPayloadStore,
    check_png,
)
from statpulse_providers.config import LOGO_MAX_BYTES
from statpulse_providers.media import PNG_END

MEDIA = "https://media.api-sports.io"
KEY = "cle-de-test-ne-doit-jamais-fuiter"


def _png_with_header(width: int, height: int) -> bytes:
    """PNG dont seul l'en-tête compte (dimensions hors limites)."""
    data = synthetic_png()
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    crc = struct.pack(">I", zlib.crc32(b"IHDR" + header) & 0xFFFFFFFF)
    return data[:16] + header + crc + data[33:]


# --- contrôle du format ---------------------------------------------------------------


def test_a_complete_png_is_accepted() -> None:
    data = synthetic_png(8, 6)
    media = check_png(data)
    assert media.content_type == "image/png"
    assert media.data == data
    assert len(media.sha256) == 64


@pytest.mark.parametrize(
    "data",
    [
        b"<svg xmlns='http://www.w3.org/2000/svg'></svg>",
        b"<html>Not found</html>",
        b"",
        synthetic_png()[:40],  # tronqué : pas de fin de fichier
        b"\x89PNG\r\n\x1a\n" + b"\x00" * 40,  # signature sans en-tête
        _png_with_header(0, 10),
        _png_with_header(2000, 10),
        _png_with_header(10, 5000),
    ],
)
def test_anything_else_is_refused(data: bytes) -> None:
    with pytest.raises(ProviderError):
        check_png(data)


def _flip_idat_byte(data: bytes) -> bytes:
    """Un octet des données d'image changé : le CRC du bloc IDAT ne correspond plus."""
    i = data.index(b"IDAT") + 4
    return data[:i] + bytes([data[i] ^ 0xFF]) + data[i + 1 :]


@pytest.mark.parametrize(
    "data",
    [
        # en-tête et fin de PNG valides, mais un contenu étranger au milieu
        synthetic_png()[:33] + b"<html><script>alert(1)</script></html>" + PNG_END,
        _flip_idat_byte(synthetic_png()),
        synthetic_png()[:33] + PNG_END,  # aucune donnée d'image
        synthetic_png() + PNG_END,  # des octets après la vraie fin
    ],
    ids=["html-au-milieu", "crc-faux", "sans-idat", "apres-iend"],
)
def test_every_chunk_is_checked(data: bytes) -> None:
    with pytest.raises(ProviderError):
        check_png(data)


def test_a_heavy_png_is_refused() -> None:
    with pytest.raises(ProviderError, match="octets"):
        check_png(synthetic_png(), max_bytes=50)


# --- téléchargement -------------------------------------------------------------------


class Env:
    def __init__(self, engine: AsyncEngine, provider: ApiSportsProvider) -> None:
        self.provider = provider
        self.sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def quota(self) -> ProviderQuota | None:
        async with self.sessions() as s:
            return (await s.execute(select(ProviderQuota))).scalar_one_or_none()

    async def payloads(self) -> int:
        async with self.sessions() as s:
            return int(await s.scalar(select(func.count()).select_from(RawPayload)) or 0)


@pytest_asyncio.fixture
async def env(migrated: tuple[AsyncEngine, str]) -> AsyncIterator[Env]:
    engine, _ = migrated
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    provider = ApiSportsProvider(
        SecretStr(KEY),
        store=RawPayloadStore(sessions),
        quota=QuotaGuard(sessions, "api_sports", default_limit=100, reserve_fraction=0.05),
    )
    yield Env(engine, provider)
    await provider.aclose()


@pytest.fixture
def media() -> Iterator[respx.MockRouter]:
    with respx.mock(base_url=MEDIA, assert_all_called=False) as router:
        yield router


async def test_logo_comes_from_the_media_host_without_the_key(
    env: Env, media: respx.MockRouter
) -> None:
    data = synthetic_png()
    route = media.get("/football/teams/33.png").mock(
        return_value=httpx.Response(200, content=data, headers={"content-type": "image/png"})
    )
    logo = await env.provider.team_logo(33)
    assert logo.data == data
    request = route.calls.last.request
    assert "x-apisports-key" not in request.headers
    assert KEY not in str(request.url) and KEY not in str(request.headers)
    # sans compression : le plafond porte sur les octets reçus
    assert request.headers["accept-encoding"] == "identity"
    # images non comptées par le fournisseur : rien d'enregistré, rien dans le cache JSON
    assert await env.quota() is None
    assert await env.payloads() == 0


async def test_logo_respects_the_quota_reserve(env: Env, media: respx.MockRouter) -> None:
    from datetime import UTC, datetime

    async with env.sessions() as s, s.begin():
        s.add(
            ProviderQuota(
                provider="api_sports",
                day=datetime.now(UTC).date(),
                calls_counted=95,
                daily_limit=100,
            )
        )
    route = media.get("/football/teams/33.png").mock(
        return_value=httpx.Response(200, content=synthetic_png())
    )
    with pytest.raises(QuotaExceeded):
        await env.provider.team_logo(33)
    assert route.call_count == 0


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (httpx.Response(404, content=b"not found"), ProviderError),
        (httpx.Response(429), RateLimited),
        (httpx.Response(302, headers={"location": "https://ailleurs.example/x.png"}),
         ProviderError),
        (httpx.Response(200, content=b"<svg/>", headers={"content-type": "image/svg+xml"}),
         ProviderError),
        (httpx.Response(200, content=synthetic_png() + b"\x00" * LOGO_MAX_BYTES), ProviderError),
    ],
)  # fmt: skip
async def test_bad_answers_raise_and_nothing_is_kept(
    env: Env, media: respx.MockRouter, response: httpx.Response, error: type[Exception]
) -> None:
    other = respx.get("https://ailleurs.example/x.png").mock(
        return_value=httpx.Response(200, content=synthetic_png())
    )
    media.get("/football/teams/33.png").mock(return_value=response)
    with pytest.raises(error):
        await env.provider.team_logo(33)
    assert other.call_count == 0  # redirection jamais suivie
    assert await env.payloads() == 0


@pytest.mark.parametrize(
    "body",
    [synthetic_png(), b"\x00" * 20 * LOGO_MAX_BYTES],
    ids=["png-compresse", "bombe-gzip"],
)
async def test_a_compressed_answer_is_refused_before_decoding(
    env: Env, media: respx.MockRouter, body: bytes
) -> None:
    # « identity » ignoré par le serveur : refusé avant toute décompression, même un vrai PNG
    media.get("/football/teams/33.png").mock(
        return_value=httpx.Response(
            200, content=gzip.compress(body), headers={"content-encoding": "gzip"}
        )
    )
    with pytest.raises(ProviderError, match="compressée"):
        await env.provider.team_logo(33)
    assert await env.payloads() == 0


async def test_network_cut_is_not_retried(env: Env, media: respx.MockRouter) -> None:
    route = media.get("/football/teams/33.png").mock(side_effect=httpx.ConnectError("reset"))
    with pytest.raises(NetworkFailure):
        await env.provider.team_logo(33)
    assert route.call_count == 1


async def test_the_identifier_is_always_a_number(env: Env, media: respx.MockRouter) -> None:
    bad: Any = "33/../../status"
    with pytest.raises(ValueError):
        await env.provider.team_logo(bad)
