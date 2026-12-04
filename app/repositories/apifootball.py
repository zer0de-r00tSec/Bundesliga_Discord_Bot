"""Zuordnung OpenLigaDB-Spiel → API-Football-Fixture."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert as mysql_insert

from app.db import AsyncSessionLocal
from app.models import AfFixtureMap
from app.timeutil import utcnow


async def load_map(match_ids: list[int] | None = None) -> dict[int, tuple[int, bool]]:
    async with AsyncSessionLocal() as session:
        q = select(AfFixtureMap)
        if match_ids is not None:
            if not match_ids:
                return {}
            q = q.where(AfFixtureMap.match_id.in_(match_ids))
        rows = (await session.execute(q)).scalars().all()
        return {r.match_id: (r.fixture_id, bool(r.swapped)) for r in rows}


async def save_map(match_id: int, fixture_id: int, swapped: bool, league: str) -> None:
    async with AsyncSessionLocal() as session:
        async with session.begin():
            stmt = mysql_insert(AfFixtureMap).values(match_id=match_id, fixture_id=fixture_id, swapped=swapped,
                                                     league_id=league, created_at=utcnow())
            await session.execute(stmt.on_duplicate_key_update(
                fixture_id=stmt.inserted.fixture_id, swapped=stmt.inserted.swapped))
