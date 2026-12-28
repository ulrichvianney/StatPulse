"""Images servies par l'API : logos des équipes (`/v1/teams/{id}/logo`).

L'app n'appelle jamais le fournisseur : les logos sont téléchargés une fois par le serveur
(`statpulse logos fetch`, passe de nuit), contrôlés, gardés en base et servis ici. Tant que le
drapeau `team_logos_enabled` n'est activé nulle part, la route répond 404. Compteur de débit à
part (`API_MEDIA_RATE_LIMIT_PER_MINUTE`) : une liste de matchs affiche des dizaines de logos.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from statpulse_api.runtime import media_rate_limit, not_modified, session_dep
from statpulse_core.models import TeamLogo
from statpulse_ingest.logos import logos_enabled

router = APIRouter(prefix="/v1", tags=["référentiel"], dependencies=[Depends(media_rate_limit)])
Session = Annotated[AsyncSession, Depends(session_dep)]

# L'URL porte la version de l'image (`?v=` : début de son empreinte) : une version donnée ne
# change jamais, elle peut être gardée sans limite. Sans version (ou périmée), une heure.
IMMUTABLE = "public, max-age=31536000, immutable"
SHORT = "public, max-age=3600"


@router.get(
    "/teams/{team_id}/logo",
    operation_id="getTeamLogo",
    response_class=Response,
    responses={
        200: {"content": {"image/png": {}}, "description": "Logo PNG"},
        304: {"description": "Version déjà connue du client"},
        404: {"description": "Pas de logo (ou logos désactivés)"},
    },
)
async def get_team_logo(
    request: Request,
    session: Session,
    team_id: Annotated[int, Path(ge=1)],
    v: Annotated[str | None, Query(max_length=64, description="Version (dans logo_url)")] = None,
) -> Response:
    """Logo PNG d'une équipe, si les logos sont activés et qu'il a été téléchargé."""
    if not await logos_enabled(session):
        raise HTTPException(404, "logos désactivés")
    sha = await session.scalar(select(TeamLogo.sha256).where(TeamLogo.team_id == team_id))
    if sha is None:
        raise HTTPException(404, "pas de logo pour cette équipe")
    headers = {
        "ETag": f'"{sha}"',
        "Cache-Control": IMMUTABLE if v == sha[:12] else SHORT,
        "X-Content-Type-Options": "nosniff",
    }
    if not_modified(request, headers["ETag"]):
        return Response(status_code=304, headers=headers)
    data = await session.scalar(select(TeamLogo.data).where(TeamLogo.team_id == team_id))
    if data is None:  # supprimé entre les deux lectures
        raise HTTPException(404, "pas de logo pour cette équipe")
    return Response(data, media_type="image/png", headers=headers)
