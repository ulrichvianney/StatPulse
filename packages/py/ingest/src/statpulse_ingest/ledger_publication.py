"""Publication externe des jours scellés du journal de production (ADR 0010).

Un fichier par jour, `days/AAAA/AAAA-MM-JJ.json`, au contenu déterministe : le relire et le
comparer au hash en base suffit à vérifier que l'historique n'a pas été réécrit. La chaîne démo
n'est jamais publiée.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from statpulse_core.models import LedgerDailyHash, LedgerEntry, LedgerPublication
from statpulse_core.settings import Settings
from statpulse_engine import ledger
from statpulse_providers.github_ledger import API, GitHubLedgerPublisher

Sessions = async_sessionmaker[AsyncSession]
BATCH = 10  # jours publiés au plus par exécution (rattrapage progressif, sous la limite de temps)
# Fait partie du contenu publié : NE JAMAIS LE MODIFIER (les fichiers déjà publiés divergeraient).
VERIFY_TEXT = "Recalculer la chaîne (sha256) jusqu'à last_seq doit redonner last_hash."


# même clé que le verrou de la tâche `publish_hashes` du worker (scheduled.lock_key)
LOCK_KEY = int.from_bytes(
    hashlib.sha256(b"statpulse:task:publish_hashes").digest()[:8], "big", signed=True
)


@asynccontextmanager
async def publication_lock(sessions: Sessions) -> AsyncIterator[bool]:
    """Verrou de la commande manuelle, partagé avec la tâche planifiée (connexion dédiée)."""
    engine: AsyncEngine = sessions.kw["bind"]
    async with engine.connect() as raw:
        conn = await raw.execution_options(isolation_level="AUTOCOMMIT")
        sql = text("SELECT pg_try_advisory_lock(:k)").bindparams(k=LOCK_KEY)
        got = bool((await conn.execute(sql)).scalar())
        try:
            yield got
        finally:
            if got:
                await conn.execute(text("SELECT pg_advisory_unlock(:k)").bindparams(k=LOCK_KEY))


class PublicationDisabled(Exception):
    """Dépôt ou jeton non configuré, ou serveur de démonstration (aucune publication)."""


def day_path(day: date) -> str:
    return f"days/{day.year:04d}/{day.isoformat()}.json"


def day_document(day: date, last_seq: int, last_hash: str, entries: int) -> bytes:
    """Contenu publié (déterministe : aucune heure de publication, clés triées)."""
    doc = {
        "schema": 1,
        "chain": "production",
        "day": day.isoformat(),
        "last_seq": last_seq,
        "last_hash": last_hash,
        "entries_that_day": entries,
        "genesis_hash": ledger.genesis_hash("normal"),
        "verify": VERIFY_TEXT,
    }
    return (json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode()


def build_publisher(settings: Settings) -> GitHubLedgerPublisher:
    if settings.server_role == "demo":
        # docs/adr/0020 : rien de la démonstration ne part vers le dépôt public des hashes
        raise PublicationDisabled(
            "publication des hashes désactivée sur le serveur de démonstration"
        )
    token = settings.ledger_publish_token
    if not settings.ledger_publish_repo or token is None or not token.get_secret_value():
        raise PublicationDisabled("LEDGER_PUBLISH_REPO et LEDGER_PUBLISH_TOKEN non configurés")
    if settings.ledger_publish_repo.count("/") != 1:
        raise PublicationDisabled("LEDGER_PUBLISH_REPO doit être de la forme propriétaire/dépôt")
    return GitHubLedgerPublisher(
        settings.ledger_publish_repo,
        token.get_secret_value(),
        branch=settings.ledger_publish_branch,
        api_url=settings.ledger_publish_api_url or API,
    )


async def pending(session: AsyncSession, limit: int = BATCH) -> list[LedgerDailyHash]:
    """Jours scellés de la production pas encore publiés, du plus ancien au plus récent."""
    if await ledger.chain_mode(session) != "normal":
        return []  # la démo n'a rien à publier
    stmt = (
        select(LedgerDailyHash)
        .where(~LedgerDailyHash.day.in_(select(LedgerPublication.day)))
        .order_by(LedgerDailyHash.day)
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars())


async def _entries(session: AsyncSession, day: date) -> int:
    start, end = ledger_day_bounds(day)
    count = await session.execute(
        select(func.count())
        .select_from(LedgerEntry)
        .where(LedgerEntry.created_at >= start, LedgerEntry.created_at < end)
    )
    return int(count.scalar_one())


def ledger_day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time(0), tzinfo=UTC)
    return start, start + timedelta(days=1)


async def publish_pending(sessions: Sessions, publisher: GitHubLedgerPublisher) -> dict[str, Any]:
    """Publie les jours scellés en attente ; un conflit arrête tout (alerte à traiter)."""
    async with sessions() as session:
        days = await pending(session)
        docs = [
            (d.day, day_document(d.day, d.last_seq, d.last_hash, await _entries(session, d.day)))
            for d in days
        ]
    published = 0
    already = 0
    for (day, content), sealed in zip(docs, days, strict=True):
        result = await publisher.publish(
            day_path(day), content, f"Journal StatPulse : hash scellé du {day.isoformat()}"
        )
        async with sessions() as session, session.begin():
            # une publication concurrente (commande manuelle) a pu l'enregistrer : sans effet
            await session.execute(
                insert(LedgerPublication)
                .values(
                    day=day,
                    last_hash=sealed.last_hash,
                    path=result.path,
                    url=result.url,
                    commit_sha=result.commit_sha,
                )
                .on_conflict_do_nothing(index_elements=["day"])
            )
        published += int(result.created)
        already += int(not result.created)
    return {"published": published, "already_present": already, "days": len(docs)}
