"""Rôle de la base sur le serveur : production ou démo (docs/adr/0020).

Le VPS fait tourner la même pile en démonstration (`STATPULSE_MODE=demo`, base dédiée) puis en
production. La base porte son rôle dans `server_role` (une ligne, jamais modifiée) :

- `claim` l'écrit au déploiement (`statpulse server claim --role …`, lancé par
  `server/deploy.sh` après les migrations). Une base de démonstration ne devient jamais la
  base de production, ni l'inverse ; une base non marquée qui contient déjà des données de
  l'autre usage est refusée.
- `ensure` le vérifie au démarrage de l'API et du worker du serveur : une pile démo branchée
  sur la base de production (ou l'inverse) ne démarre pas.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

Role = Literal["production", "demo"]
ROLES: tuple[Role, ...] = ("production", "demo")
LABEL: dict[str, str] = {"production": "production", "demo": "démonstration"}


class RoleError(Exception):
    """Base absente, non marquée, ou marquée pour l'autre usage."""


@dataclass(frozen=True)
class Contents:
    """Ce que contient une base : de quoi juger qu'elle n'a servi qu'à un seul usage."""

    role: str | None
    demo_rows: dict[str, int]  # lignes de chaque table du schéma démo et de `demo_clock`
    production_ledger: int  # lignes du journal de production
    users: int

    @property
    def demo_total(self) -> int:
        return sum(self.demo_rows.values())


def _quoted(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


async def _schemas(session: AsyncSession) -> tuple[str, str]:
    """Schéma principal et schéma démo, nommés comme par la migration 0009 : `public` et `demo`
    sur le serveur, `<schéma>` et `<schéma>_demo` dans les tests. Une session démo
    (`search_path = demo, public`) donne le même résultat qu'une session normale."""
    first = str(await session.scalar(text("SELECT current_schema()")))
    if first == "demo":
        return "public", "demo"
    if first.endswith("_demo"):
        return first.removesuffix("_demo"), first
    return first, ("demo" if first == "public" else f"{first}_demo")


async def _exists(session: AsyncSession, schema: str, table: str) -> bool:
    found = await session.scalar(
        text("SELECT to_regclass(:name) IS NOT NULL"),
        {"name": f"{_quoted(schema)}.{_quoted(table)}"},
    )
    return bool(found)


async def _count(session: AsyncSession, schema: str, table: str) -> int:
    if not await _exists(session, schema, table):
        return 0
    sql = f"SELECT count(*) FROM {_quoted(schema)}.{_quoted(table)}"
    return int(await session.scalar(text(sql)) or 0)


async def current(session: AsyncSession) -> str | None:
    """Rôle écrit dans la base (`None` : base non marquée ou sans la table)."""
    base, _ = await _schemas(session)
    if not await _exists(session, base, "server_role"):
        return None
    sql = f"SELECT role FROM {_quoted(base)}.server_role WHERE id = 1"
    role = await session.scalar(text(sql))
    return str(role) if role is not None else None


async def contents(session: AsyncSession) -> Contents:
    base, demo = await _schemas(session)
    demo_rows: dict[str, int] = {}
    tables = await session.scalars(
        text("SELECT tablename FROM pg_tables WHERE schemaname = :s ORDER BY tablename"),
        {"s": demo},
    )
    for table in list(tables):
        demo_rows[f"{demo}.{table}"] = await _count(session, demo, table)
    if await _exists(session, base, "demo_clock"):
        demo_rows[f"{base}.demo_clock"] = await _count(session, base, "demo_clock")
    return Contents(
        await current(session),
        demo_rows,
        await _count(session, base, "prediction_ledger"),
        await _count(session, base, "users"),
    )


async def claim(session: AsyncSession, role: Role) -> bool:
    """Marque la base pour `role` ; vrai si la marque vient d'être écrite, faux si elle y était.

    Refus (`RoleError`) : base marquée pour l'autre usage ; base non marquée qui contient des
    données de démonstration (pour la production) ou un journal de production (pour la démo).
    À appeler dans une transaction (`session.begin()`), migrations appliquées.
    """
    if role not in ROLES:
        raise RoleError(f"rôle inconnu : {role} (production ou demo)")
    base, _ = await _schemas(session)
    if not await _exists(session, base, "server_role"):
        raise RoleError(
            "table server_role absente : appliquer les migrations (alembic upgrade head)"
        )
    # verrou : deux réservations simultanées ne peuvent pas écrire deux rôles
    await session.execute(text(f"LOCK TABLE {_quoted(base)}.server_role IN EXCLUSIVE MODE"))
    found = await current(session)
    if found == role:
        return False
    if found is not None:
        raise RoleError(
            f"cette base est celle de la {LABEL[found]} : refusée pour la {LABEL[role]}"
        )
    seen = await contents(session)
    if role == "production" and seen.demo_total:
        raise RoleError(
            f"base non marquée qui contient des données de démonstration ({seen.demo_total} "
            "ligne(s)) : la production démarre sur une base neuve (server/switch-to-production.sh)"
        )
    if role == "demo" and seen.production_ledger:
        raise RoleError(
            f"base non marquée qui contient un journal de production ({seen.production_ledger} "
            "ligne(s)) : la démonstration n'y écrit jamais"
        )
    await session.execute(
        text(f"INSERT INTO {_quoted(base)}.server_role (id, role) VALUES (1, :role)"),
        {"role": role},
    )
    return True


async def check(session: AsyncSession, role: Role) -> None:
    """Refuse (`RoleError`) une base qui n'est pas marquée pour `role`."""
    found = await current(session)
    if found == role:
        return
    if found is None:
        raise RoleError(
            f"base non marquée pour la {LABEL[role]} : server/deploy.sh la marque après les "
            "migrations (statpulse server claim)"
        )
    raise RoleError(
        f"cette base est celle de la {LABEL[found]} : la pile de {LABEL[role]} refuse de démarrer"
    )


async def ensure(engine: AsyncEngine, role: Role | None) -> None:
    """Vérification de démarrage (API, worker) ; sans effet hors du serveur (`role` vide)."""
    if role is None:
        return
    async with engine.connect() as conn:
        session = AsyncSession(bind=conn)
        try:
            await check(session, role)
        finally:
            await session.close()
