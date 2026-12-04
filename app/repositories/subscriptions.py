"""Vereins-Abos (DM-Benachrichtigungen)."""
from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.dialects.mysql import insert as mysql_insert

from app.db import AsyncSessionLocal
from app.models import TeamSubscription
from app.timeutil import utcnow

LEVELS = ("alles", "tore")


async def subscribe(user_id: int, team_id: int, level: str = "alles") -> None:
    level = level if level in LEVELS else "alles"
    async with AsyncSessionLocal() as session:
        async with session.begin():
            stmt = mysql_insert(TeamSubscription).values(user_id=user_id, team_id=team_id, level=level,
                                                         created_at=utcnow())
            await session.execute(stmt.on_duplicate_key_update(level=stmt.inserted.level))


async def unsubscribe(user_id: int, team_id: int | None = None) -> int:
    """Ein Abo (team_id) oder alle Abos eines Users löschen. Gibt die Anzahl zurück."""
    async with AsyncSessionLocal() as session:
        async with session.begin():
            q = delete(TeamSubscription).where(TeamSubscription.user_id == user_id)
            if team_id is not None:
                q = q.where(TeamSubscription.team_id == team_id)
            res = await session.execute(q)
            return res.rowcount or 0


async def user_subscriptions(user_id: int) -> list[TeamSubscription]:
    async with AsyncSessionLocal() as session:
        rows = await session.execute(select(TeamSubscription).where(TeamSubscription.user_id == user_id))
        return list(rows.scalars().all())


async def subscribers(team_ids: list[int]) -> list[TeamSubscription]:
    if not team_ids:
        return []
    async with AsyncSessionLocal() as session:
        rows = await session.execute(select(TeamSubscription).where(TeamSubscription.team_id.in_(team_ids)))
        return list(rows.scalars().all())


async def set_level(user_id: int, level: str) -> int:
    """Umfang für alle Abos eines Users setzen ('alles' | 'tore')."""
    from sqlalchemy import update

    level = level if level in LEVELS else "alles"
    async with AsyncSessionLocal() as session:
        async with session.begin():
            res = await session.execute(update(TeamSubscription).where(TeamSubscription.user_id == user_id)
                                        .values(level=level))
            return res.rowcount or 0


async def count() -> tuple[int, int]:
    """(Abos gesamt, verschiedene User)."""
    async with AsyncSessionLocal() as session:
        rows = (await session.execute(select(TeamSubscription.user_id))).scalars().all()
        return len(rows), len(set(rows))
