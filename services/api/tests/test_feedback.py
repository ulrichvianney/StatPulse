"""Retours de la bêta : envoi depuis l'app, capture réencodée sans métadonnées, plafond,
suppression avec le compte, lecture dans le back-office et tableau de bord de la bêta.

Images fabriquées par le test (Pillow) ; données synthétiques uniquement.
"""

from __future__ import annotations

import base64
import io
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
import pytest_asyncio
from engine_db_support import aware, load_fixtures, load_reference
from engine_support import Synthetic
from PIL import ExifTags, Image
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from statpulse_api.feedback import MAX_PER_DAY, MAX_SIDE, ScreenshotError, reencode
from statpulse_api.main import create_app
from statpulse_api.runtime import MemoryStore
from statpulse_core import admin_accounts, admin_security
from statpulse_core.models import Feedback, RefreshToken, User
from statpulse_core.settings import Settings
from statpulse_engine import service

ADULT = (date.today() - timedelta(days=365 * 30)).isoformat()
KEY = "k" * 40
PASSWORD = "un mot de passe assez long"
AS_OF = datetime(2024, 11, 4, tzinfo=UTC)
TOKEN = "ExponentPushToken[abcdefghij0123456789]"


def settings() -> Settings:
    values: dict[str, Any] = {
        "database_url": None,
        "redis_url": None,
        "jwt_secret": "j" * 48,
        "admin_secret_key": KEY,
        "admin_cookie_secure": False,  # client de test en http
        "admin_login_rate_limit_per_minute": 1000,
        "auth_rate_limit_per_minute": 1000,
    }
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


Clients = tuple[httpx.AsyncClient, httpx.AsyncClient, AsyncEngine]


@pytest_asyncio.fixture
async def api(migrated: tuple[AsyncEngine, str]) -> AsyncIterator[Clients]:
    """Un client pour l'app (jeton Bearer), un autre pour le back-office (cookie de session)."""
    engine, _ = migrated
    app = create_app(engine=engine, mode="normal", settings=settings(), store=MemoryStore())
    transport = httpx.ASGITransport(app=app)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=transport, base_url="http://test") as client,
        httpx.AsyncClient(transport=transport, base_url="http://test") as admin,
    ):
        yield client, admin, engine


async def _register(client: httpx.AsyncClient, email: str = "a@example.com") -> dict[str, str]:
    r = await client.post(
        "/v1/auth/register",
        json={"email": email, "password": "un-mot-de-passe", "birth_date": ADULT, "country": "SN"},
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def _admin(admin: httpx.AsyncClient, engine: AsyncEngine, role: str = "viewer") -> None:
    email = f"{role}@example.org"
    enrollment = admin_accounts.new_enrollment(email)
    async with AsyncSession(engine) as session, session.begin():
        await admin_accounts.create(
            session, email=email, password=PASSWORD, role=role, enrollment=enrollment, key=KEY
        )
    code = admin_security.totp_at(enrollment.secret, admin_security.current_step())
    r = await admin.post(
        "/v1/admin/auth/login", json={"email": email, "password": PASSWORD, "code": code}
    )
    assert r.status_code == 200, r.text


def _image(
    fmt: str = "PNG",
    size: tuple[int, int] = (40, 80),
    *,
    mode: str = "RGB",
    orientation: int | None = None,
    gps: bool = False,
) -> bytes:
    img = Image.new(mode, size, "red" if mode != "1" else 0)
    exif = Image.Exif()
    if gps:
        exif[ExifTags.Base.Make] = "Fabricant"
        exif[ExifTags.Base.Model] = "Téléphone"
        exif[ExifTags.IFD.GPSInfo] = {
            ExifTags.GPS.GPSLatitudeRef: "N",
            ExifTags.GPS.GPSLatitude: (14.0, 41.0, 0.0),
        }
    if orientation is not None:
        exif[ExifTags.Base.Orientation] = orientation
    buf = io.BytesIO()
    img.save(buf, fmt, **({"exif": exif} if len(exif) else {}))
    return buf.getvalue()


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode()


def _body(message: str = "Le score probable n'apparaît pas", **extra: Any) -> dict[str, Any]:
    return {"message": message, "app_version": "1.0.0 (12)", "platform": "android", **extra}


async def _rows(engine: AsyncEngine) -> list[Feedback]:
    async with AsyncSession(engine) as session:
        rows = await session.execute(select(Feedback).order_by(Feedback.id))  # sans la capture
        return list(rows.scalars())


async def _screenshot(engine: AsyncEngine, feedback_id: int) -> bytes | None:
    async with AsyncSession(engine) as session:
        data: bytes | None = await session.scalar(
            select(Feedback.screenshot).where(Feedback.id == feedback_id)
        )
        return data


# --------------------------------------------------------------------------- réencodage


def test_reencoded_screenshot_keeps_the_picture_and_drops_every_metadata() -> None:
    source = _image("JPEG", (40, 80), orientation=6, gps=True)
    exif = Image.open(io.BytesIO(source)).getexif()
    assert exif[ExifTags.Base.Make] == "Fabricant" and exif.get_ifd(ExifTags.IFD.GPSInfo)

    out = Image.open(io.BytesIO(reencode(source)))
    assert out.format == "JPEG"
    assert out.size == (80, 40)  # orientation appliquée à l'image, puis oubliée
    assert not out.getexif() and "exif" not in out.info
    pixel = out.getpixel((40, 20))
    assert isinstance(pixel, tuple) and pixel[0] > 200  # toujours rouge


def test_reencode_reduces_converts_and_refuses_what_it_cannot_read() -> None:
    big = Image.open(io.BytesIO(reencode(_image("PNG", (3000, 1000)))))
    assert max(big.size) == MAX_SIDE and big.size == (2000, 667)
    transparent = Image.open(io.BytesIO(reencode(_image("PNG", (30, 30), mode="RGBA"))))
    assert transparent.mode == "RGB"
    assert Image.open(io.BytesIO(reencode(_image("WEBP")))).format == "JPEG"

    with pytest.raises(ScreenshotError, match="format"):
        reencode(_image("GIF"))
    with pytest.raises(ScreenshotError, match="illisible"):
        reencode(b"\x89PNG pas vraiment une image")
    with pytest.raises(ScreenshotError, match="trop grande"):
        reencode(_image("PNG", (8000, 7000), mode="1"))  # 56 millions de pixels


# --------------------------------------------------------------------------- envoi


async def test_feedback_requires_an_account(api: Clients) -> None:
    client, _, _ = api
    assert (await client.post("/v1/me/feedback", json=_body())).status_code == 401


async def test_message_alone_then_with_an_accepted_screenshot(api: Clients) -> None:
    client, _, engine = api
    user = await _register(client)

    r = await client.post("/v1/me/feedback", json=_body("  Très clair, merci  "), headers=user)
    assert r.status_code == 201, r.text
    assert r.json()["screenshot"] is False

    shot = {"data": _b64(_image("PNG", gps=True)), "consent": True}
    r = await client.post("/v1/me/feedback", json=_body(screenshot=shot), headers=user)
    assert r.status_code == 201, r.text
    assert r.json()["screenshot"] is True

    first, second = await _rows(engine)
    assert first.message == "Très clair, merci" and first.screenshot_consent_at is None
    assert (first.app_version, first.platform) == ("1.0.0 (12)", "android")
    assert await _screenshot(engine, first.id) is None
    assert second.screenshot_consent_at is not None
    stored = await _screenshot(engine, second.id)
    assert stored is not None
    image = Image.open(io.BytesIO(stored))
    assert image.format == "JPEG" and not image.getexif()


@pytest.mark.parametrize(
    "change",
    [
        {"message": "   "},
        {"message": "nul \x00 refusé"},
        {"message": "x" * 4001},
        {"app_version": "1.0.0; DROP"},
        {"platform": "web"},
        {"screenshot": {"data": "aGVsbG8=", "consent": False}},  # pas d'accord : refusé
        {"screenshot": {"data": "aGVsbG8="}},  # accord absent
        {"screenshot": {"data": "pas du base64 !", "consent": True}},
        {"screenshot": {"data": "aGVsbG8=", "consent": True}},  # « hello » : pas une image
    ],
)
async def test_refused_values_write_nothing(api: Clients, change: dict[str, Any]) -> None:
    client, _, engine = api
    user = await _register(client)
    r = await client.post("/v1/me/feedback", json={**_body(), **change}, headers=user)
    assert r.status_code == 422, r.text
    assert await _rows(engine) == []


async def test_at_most_ten_feedbacks_per_day(api: Clients) -> None:
    client, _, engine = api
    user = await _register(client)
    for i in range(MAX_PER_DAY):
        r = await client.post("/v1/me/feedback", json=_body(f"retour {i}"), headers=user)
        assert r.status_code == 201
    assert (await client.post("/v1/me/feedback", json=_body(), headers=user)).status_code == 429
    other = await _register(client, "b@example.com")  # plafond par compte
    assert (await client.post("/v1/me/feedback", json=_body(), headers=other)).status_code == 201

    async with AsyncSession(engine) as session, session.begin():  # 24 h glissantes
        await session.execute(
            update(Feedback).values(created_at=Feedback.created_at - timedelta(hours=25))
        )
    assert (await client.post("/v1/me/feedback", json=_body(), headers=user)).status_code == 201


async def test_feedback_is_deleted_with_the_account(api: Clients) -> None:
    client, _, engine = api
    user = await _register(client)
    shot = {"data": _b64(_image()), "consent": True}
    await client.post("/v1/me/feedback", json=_body(screenshot=shot), headers=user)
    assert (await client.delete("/v1/me", headers=user)).status_code == 204
    assert await _rows(engine) == []


# --------------------------------------------------------------------------- back-office


async def test_back_office_reads_feedback_and_its_screenshot(api: Clients) -> None:
    client, admin, engine = api
    for path in ("/v1/admin/feedback", "/v1/admin/feedback/1/screenshot", "/v1/admin/beta"):
        assert (await admin.get(path)).status_code == 401  # pas de session
    user = await _register(client, "testeur@example.com")
    await client.post("/v1/me/feedback", json=_body("sans capture"), headers=user)
    shot = {"data": _b64(_image("JPEG", gps=True)), "consent": True}
    await client.post(
        "/v1/me/feedback", json=_body("avec capture", platform="ios", screenshot=shot), headers=user
    )
    await _admin(admin, engine)

    rows = (await admin.get("/v1/admin/feedback")).json()
    assert [r["message"] for r in rows] == ["avec capture", "sans capture"]
    newest, oldest = rows
    assert newest["email"] == "testeur@example.com" and newest["platform"] == "ios"
    assert newest["has_screenshot"] is True and newest["screenshot_consent_at"] is not None
    assert oldest["has_screenshot"] is False
    page = (await admin.get("/v1/admin/feedback", params={"before_id": newest["id"]})).json()
    assert [r["id"] for r in page] == [oldest["id"]]

    r = await admin.get(f"/v1/admin/feedback/{newest['id']}/screenshot")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert r.headers["cache-control"] == "no-store"
    assert not Image.open(io.BytesIO(r.content)).getexif()
    assert (await admin.get(f"/v1/admin/feedback/{oldest['id']}/screenshot")).status_code == 404
    assert (await admin.get("/v1/admin/feedback/999999/screenshot")).status_code == 404


async def test_beta_dashboard_counts_testers_predictions_and_feedback(
    api: Clients, synth: Synthetic
) -> None:
    client, admin, engine = api
    async with AsyncSession(engine) as session, session.begin():
        ref = await load_reference(session, synth)
        await load_fixtures(session, synth, ref, before=AS_OF)
        week = [
            int(r["match_id"])
            for r in synth.rows
            if AS_OF <= aware(r["kickoff"]) < AS_OF + timedelta(days=7)
            and r["competition"] == "SYN1"
        ][:2]
        await load_fixtures(session, synth, ref, match_ids=set(week), unplayed=True)
        live = await service.compute(session, ref.fixture_ids[week[0]], AS_OF)
        await service.publish(session, live, now=AS_OF)
        replayed = await service.compute(session, ref.fixture_ids[week[1]], AS_OF, replay=True)
        await service.publish(session, replayed, now=AS_OF, replay=True)  # exclu des chiffres

    a = await _register(client, "a@example.com")
    await _register(client, "b@example.com")
    device = {"expo_token": TOKEN, "platform": "android", "locale": "fr", "timezone": "UTC"}
    assert (await client.post("/v1/me/devices", json=device, headers=a)).status_code == 200
    shot = {"data": _b64(_image()), "consent": True}
    await client.post("/v1/me/feedback", json=_body(screenshot=shot), headers=a)
    await client.post("/v1/me/feedback", json=_body(), headers=a)
    async with AsyncSession(engine) as session, session.begin():
        # b ne s'est pas connecté depuis 10 jours ; un retour ancien de a
        b = select(User.id).where(User.email == "b@example.com")
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id.in_(b))
            .values(created_at=func.now() - timedelta(days=10))
        )
        oldest = await session.scalar(select(func.min(Feedback.id)))
        await session.execute(
            update(Feedback)
            .where(Feedback.id == oldest)
            .values(created_at=func.now() - timedelta(days=8))
        )
    await _admin(admin, engine)

    r = await admin.get("/v1/admin/beta")
    assert r.status_code == 200, r.text
    beta = r.json()
    assert beta["mode"] == "normal"
    assert beta["testers"] == {
        "accounts": 2,
        "active_24h": 1,
        "active_7d": 1,
        "with_device": 1,
        "vip": 0,
    }
    predictions = beta["predictions"]
    assert predictions["published"] == 1 and predictions["published_7d"] == 0  # 2024
    assert predictions["cancelled"] == 0
    assert datetime.fromisoformat(predictions["last_published_at"]) == AS_OF
    assert predictions["last_sealed_day"] is None and predictions["last_external_day"] is None
    record = beta["track_record"]
    assert record["settled"] == 0 and record["enough_data"] is False
    assert record["min_settled"] == 200  # message « volume insuffisant » dans le back-office
    assert beta["feedback"] == {"total": 2, "last_7d": 1, "with_screenshot": 1}
