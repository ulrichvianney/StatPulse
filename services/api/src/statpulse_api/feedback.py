"""Retours envoyés depuis l'app : `POST /v1/me/feedback` (Compte → Donner un avis).

Le message, la version de l'app et la plateforme sont enregistrés ; le back-office les lit
(`/v1/admin/feedback`). La capture d'écran est facultative et n'est acceptée qu'avec l'accord
explicite de l'utilisateur (`consent`, demandé par l'app avant l'envoi). Elle est décodée puis
réencodée en JPEG, réduite à 2000 px au plus et sans aucune métadonnée (EXIF, XMP, profil ICC,
commentaire) : une photo jointe par erreur ne livre ni sa position ni son appareil, et le
back-office n'affiche que ce JPEG neuf.

Coût borné : 20 millions de pixels au plus (refusé avant décodage), deux réencodages à la fois
par processus, et un compteur d'essais par compte incrémenté avant le décodage (les captures
refusées comptent aussi). Le plafond de 10 retours par 24 h est recompté sous verrou du compte
juste avant l'insertion : des envois simultanés ne le dépassent pas.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import io
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_api import auth, schemas
from statpulse_api.runtime import attempt_limit, rate_limit, session_dep
from statpulse_core.clock import real_now
from statpulse_core.models import Feedback, User

router = APIRouter(prefix="/v1/me", tags=["comptes"], dependencies=[Depends(rate_limit)])
Session = Annotated[AsyncSession, Depends(session_dep)]
CurrentUser = Annotated[uuid.UUID, Depends(auth.required_user)]

MAX_PER_DAY = 10  # retours par compte sur 24 h glissantes
MAX_SCREENSHOT_ATTEMPTS = 20  # envois avec capture par compte et par jour, refusés compris
FORMATS = ("PNG", "JPEG", "WEBP")
# au-delà : refusé avant décodage (la plus grande capture d'iPad Pro fait environ 5,7 Mpx)
MAX_PIXELS = 20_000_000
MAX_SIDE = 2000
JPEG_QUALITY = 80
BACKGROUND = (0, 0, 0)  # sous les zones transparentes
# deux réencodages à la fois par processus : les autres attendent leur tour
_ENCODER = ThreadPoolExecutor(max_workers=2, thread_name_prefix="screenshot")


class ScreenshotError(ValueError):
    """Capture illisible, d'un format non pris en charge ou trop grande."""


def reencode(raw: bytes) -> bytes:
    """Image PNG, JPEG ou WebP -> JPEG neuf, orienté, réduit, sans aucune métadonnée."""
    try:
        with Image.open(io.BytesIO(raw), formats=FORMATS) as img:
            width, height = img.size
            if width * height > MAX_PIXELS:
                raise ScreenshotError("capture trop grande")
            # réduit avant tout (JPEG : décodage directement à la taille réduite), puis oriente
            img.thumbnail((MAX_SIDE, MAX_SIDE))
            # EXIF illisible : l'image reste telle quelle (et perd l'EXIF comme les autres)
            with contextlib.suppress(Exception):
                ImageOps.exif_transpose(img, in_place=True)
            upright = img
            if upright.mode in ("RGBA", "LA", "PA", "P") or "transparency" in upright.info:
                rgba = upright.convert("RGBA")
                rgb = Image.new("RGB", rgba.size, BACKGROUND)
                rgb.paste(rgba, mask=rgba.getchannel("A"))  # couleurs cachées non révélées
            else:
                rgb = upright.convert("RGB")
            rgb.info.clear()  # Pillow recopierait sinon le commentaire (COM, tEXt)
            out = io.BytesIO()
            rgb.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True)
    except ScreenshotError:
        raise
    except Image.DecompressionBombError as exc:
        raise ScreenshotError("capture trop grande") from exc
    except UnidentifiedImageError as exc:
        raise ScreenshotError(
            "capture illisible ou d'un format non pris en charge (PNG, JPEG, WebP)"
        ) from exc
    except Exception as exc:  # fichier malformé : jamais une erreur 500
        raise ScreenshotError("capture illisible") from exc
    return out.getvalue()


def prepare(data: str) -> bytes:
    """Base64 -> JPEG réencodé (exécuté hors de la boucle d'événements)."""
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ScreenshotError("capture illisible (base64 attendu)") from exc
    return reencode(raw)


async def _recent(session: AsyncSession, user_id: uuid.UUID, now: datetime) -> int:
    return int(
        await session.scalar(
            select(func.count())
            .select_from(Feedback)
            .where(Feedback.user_id == user_id, Feedback.created_at > now - timedelta(days=1))
        )
        or 0
    )


def _too_many() -> HTTPException:
    return HTTPException(429, f"au plus {MAX_PER_DAY} retours par 24 heures")


@router.post(
    "/feedback",
    response_model=schemas.FeedbackOut,
    status_code=201,
    operation_id="sendFeedback",
    responses={
        401: {"description": "Non authentifié"},
        422: {"description": "Valeur refusée (message, version, capture)"},
        429: {"description": f"Plus de {MAX_PER_DAY} retours sur 24 heures"},
    },
)
async def send_feedback(
    request: Request, body: schemas.FeedbackIn, user_id: CurrentUser, session: Session
) -> schemas.FeedbackOut:
    """Enregistre un retour ; la capture facultative exige `consent: true`."""
    await auth.load_user(session, user_id)
    if await _recent(session, user_id, real_now()) >= MAX_PER_DAY:  # avant tout décodage
        raise _too_many()
    await session.rollback()  # la connexion n'est pas gardée pendant le réencodage
    screenshot: bytes | None = None
    if body.screenshot is not None:
        await attempt_limit(
            request, f"rl-feedback:{user_id}", MAX_SCREENSHOT_ATTEMPTS, window_seconds=86400
        )
        loop = asyncio.get_running_loop()
        try:
            screenshot = await loop.run_in_executor(_ENCODER, prepare, body.screenshot.data)
        except ScreenshotError as exc:
            raise HTTPException(422, str(exc)) from exc
    # recompté sous verrou du compte : deux envois simultanés passent l'un après l'autre
    # (FOR NO KEY UPDATE : sessions et appareils du compte ne sont pas bloqués)
    user = await session.get(User, user_id, with_for_update={"key_share": True})
    if user is None:
        raise HTTPException(401, "compte introuvable", headers={"WWW-Authenticate": "Bearer"})
    now = real_now()
    if await _recent(session, user_id, now) >= MAX_PER_DAY:
        raise _too_many()
    row = Feedback(
        user_id=user_id,
        message=body.message,
        app_version=body.app_version,
        platform=body.platform,
        screenshot=screenshot,
        screenshot_consent_at=now if screenshot is not None else None,
        created_at=now,
    )
    session.add(row)
    await session.flush()
    out = schemas.FeedbackOut(id=row.id, created_at=now, screenshot=screenshot is not None)
    await session.commit()
    return out
