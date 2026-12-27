"""Aides de test partagées : migrations Alembic dans un schéma isolé, images synthétiques."""

import struct
import zlib
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncEngine

ROOT = Path(__file__).resolve().parents[5]


async def run_alembic(engine: AsyncEngine, schema: str, action: str, revision: str) -> None:
    """Exécute `alembic <action> <revision>` dans `schema`, sur une connexion injectée."""
    async with engine.connect() as conn:
        await conn.execute(text(f'SET search_path TO "{schema}"'))
        await conn.commit()
        cfg = Config(str(ROOT / "alembic.ini"))
        cfg.set_main_option("script_location", str(ROOT / "packages/py/core/alembic"))

        def apply(sync_conn: Connection) -> None:
            cfg.attributes["connection"] = sync_conn
            getattr(command, action)(cfg, revision)

        await conn.run_sync(apply)
        await conn.commit()


def synthetic_png(
    width: int = 4, height: int = 4, rgb: tuple[int, int, int] = (16, 32, 48)
) -> bytes:
    """PNG uni fabriqué en mémoire (jamais un vrai logo : règle 11)."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(kind + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)  # 8 bits, RVB
    rows = b"".join(b"\x00" + bytes(rgb) * width for _ in range(height))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )
