"""Images des fournisseurs (logos des équipes) : contrôle du format avant tout stockage.

Seul un PNG complet est accepté : signature, en-tête IHDR lisible, dimensions raisonnables,
blocs enchaînés jusqu'au IEND final, chacun avec son CRC exact, au moins un bloc d'image
(IDAT) et taille plafonnée. Un SVG, un HTML d'erreur, un fichier tronqué ou un contenu
étranger glissé entre deux blocs est refusé, jamais enregistré ni servi.
"""

import hashlib
import zlib
from dataclasses import dataclass

from statpulse_providers.config import LOGO_MAX_BYTES, LOGO_MAX_SIDE
from statpulse_providers.errors import ProviderError

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_END = b"\x00\x00\x00\x00IEND\xaeB`\x82"  # dernier bloc, toujours vide


@dataclass(frozen=True)
class MediaFile:
    content_type: str
    data: bytes
    sha256: str


def png_size(data: bytes) -> tuple[int, int]:
    """(largeur, hauteur) d'un PNG ; ProviderError si l'en-tête n'est pas celui d'un PNG."""
    if not data.startswith(PNG_SIGNATURE):
        raise ProviderError("image : ce n'est pas un PNG")
    # 8 octets de signature, puis le bloc IHDR : longueur (13), type, largeur, hauteur
    if len(data) < 33 or data[8:12] != b"\x00\x00\x00\x0d" or data[12:16] != b"IHDR":
        raise ProviderError("image : en-tête PNG illisible")
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def check_png(data: bytes, *, max_bytes: int = LOGO_MAX_BYTES) -> MediaFile:
    """Le PNG s'il est complet et raisonnable, sinon ProviderError (jamais stocké)."""
    if len(data) > max_bytes:
        raise ProviderError(f"image : plus de {max_bytes} octets")
    width, height = png_size(data)
    if not (0 < width <= LOGO_MAX_SIDE and 0 < height <= LOGO_MAX_SIDE):
        raise ProviderError(f"image : dimensions refusées ({width} × {height})")
    if not data.endswith(PNG_END):
        raise ProviderError("image : PNG incomplet")
    _check_chunks(data)
    return MediaFile("image/png", data, hashlib.sha256(data).hexdigest())


def _check_chunks(data: bytes) -> None:
    """Blocs du PNG parcourus jusqu'au IEND final : longueur, type et CRC de chacun."""
    pos = len(PNG_SIGNATURE)
    image = False
    while True:
        if pos + 12 > len(data):
            raise ProviderError("image : bloc PNG tronqué")
        length = int.from_bytes(data[pos : pos + 4], "big")
        kind = data[pos + 4 : pos + 8]
        end = pos + 12 + length
        if not kind.isalpha() or end > len(data):
            raise ProviderError("image : bloc PNG illisible")
        crc = int.from_bytes(data[end - 4 : end], "big")
        if zlib.crc32(data[pos + 4 : end - 4]) & 0xFFFFFFFF != crc:
            raise ProviderError("image : CRC d'un bloc PNG faux")
        image = image or kind == b"IDAT"
        if kind == b"IEND":
            if end != len(data):
                raise ProviderError("image : données après la fin du PNG")
            break
        pos = end
    if not image:
        raise ProviderError("image : PNG sans données d'image")
