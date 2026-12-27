"""Retours envoyés depuis l'app : `POST /v1/me/feedback` (Compte → Donner un avis).

Le message, la version de l'app et la plateforme sont enregistrés ; le back-office les lit
(`/v1/admin/feedback`). La capture d'écran est facultative et n'est acceptée qu'avec l'accord
explicite de l'utilisateur (`consent`, demandé par l'app avant l'envoi). Elle est décodée puis
réencodée en JPEG, réduite à 2000 px au plus et sans aucune métadonnée : une photo jointe par
erreur ne livre ni sa position ni son appareil, et le back-office n'affiche que ce JPEG neuf.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import io
import uuid
import warnings
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_api import auth, schemas
from statpulse_api.runtime import rate_limit, session_dep
from statpulse_core.clock import real_now
from statpulse_core.models import Feedback

router = APIRouter(prefix="/v1/me", tags=["comptes"], dependencies=[Depends(rate_limit)])
Session = Annotated[AsyncSession, Depends(session_dep)]
CurrentUser = Annotated[uuid.UUID, Depends(auth.required_user)]

MAX_PER_DAY = 10  # retours par compte sur 24 h glissantes
FORMATS = {"PNG", "JPEG", "WEBP"}
MAX_PIXELS = 50_000_000  # au-delà : refusé avant décodage (bombe de décompression)
MAX_SIDE = 2000
JPEG_QUALITY = 80


class ScreenshotError(ValueError):
    """Capture illisible, d'un format non pris en charge ou trop grande."""


def reencode(raw: bytes) -> bytes:
    """Image PNG, JPEG ou WebP -> JPEG neuf, orienté, réduit, sans EXIF ni autre métadonnée."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(raw)) as img:
                if img.format not in FORMATS:
                    raise ScreenshotError("format de capture non pris en charge (PNG, JPEG, WebP)")
                width, height = img.size
                if width * height > MAX_PIXELS:
                    raise ScreenshotError("capture trop grande")
                img.load()
                upright = ImageOps.exif_transpose(img)
                upright.thumbnail((MAX_SIDE, MAX_SIDE))
                rgb = upright.convert("RGB")  # transparence et palettes : fond noir, sans perte
    except ScreenshotError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ScreenshotError("capture trop grande") from exc
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ScreenshotError("capture illisible") from exc
    out = io.BytesIO()
    rgb.save(out, "JPEG", quality=JPEG_QUALITY, optimize=True)  # aucune métadonnée recopiée
    return out.getvalue()


def _decode(data: str) -> bytes:
    try:
        return base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise HTTPException(422, "capture illisible (base64 attendu)") from exc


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
    body: schemas.FeedbackIn, user_id: CurrentUser, session: Session
) -> schemas.FeedbackOut:
    """Enregistre un retour ; la capture facultative exige `consent: true`."""
    await auth.load_user(session, user_id)
    now = real_now()
    recent = await session.scalar(
        select(func.count())
        .select_from(Feedback)
        .where(Feedback.user_id == user_id, Feedback.created_at > now - timedelta(days=1))
    )
    if int(recent or 0) >= MAX_PER_DAY:
        raise HTTPException(429, f"au plus {MAX_PER_DAY} retours par 24 heures")
    screenshot: bytes | None = None
    if body.screenshot is not None:
        try:
            screenshot = await asyncio.to_thread(reencode, _decode(body.screenshot.data))
        except ScreenshotError as exc:
            raise HTTPException(422, str(exc)) from exc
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
