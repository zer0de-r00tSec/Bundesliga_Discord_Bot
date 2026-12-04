"""Vereins-Abos: Abonnenten bekommen die Spiele ihres Vereins per Direktnachricht (DM).

- Was ankommt, hängt am Umfang des Abos:
    alles → Vorbericht, Aufstellung, Anpfiff, Tore, Platzverweise, Halbzeit, Abpfiff (+ Korrekturen)
    tore  → nur Tore, Korrekturen und Endstand
- Jede Meldung wird genau einmal verschickt (Schlüssel dm:{event} in posted_events, auch nach Neustart).
- Versand läuft im Hintergrund über eine Warteschlange, gedrosselt auf DM_PER_SECOND.
- Hat jemand DMs vom Server gesperrt, wird er für die Laufzeit übersprungen (kein Dauer-Fehler im Log).
"""
from __future__ import annotations

import asyncio
import inspect
import logging

import discord

from app.config import settings
from app.repositories import events as ev_repo
from app.repositories import subscriptions as sub_repo

logger = logging.getLogger(__name__)

KINDS = {
    "alles": {"preview", "lineup", "ko", "goal", "correction", "red", "ht", "ft"},
    "tore": {"goal", "correction", "ft"},
}
FOOTER = "📬 Dein Vereins-Abo · /abo zum Verwalten"


class Notifier:
    def __init__(self, bot: discord.Client):
        self.bot = bot
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=max(100, settings.dm_max_queue))
        self._task: asyncio.Task | None = None
        self._seen: set[str] = set()
        self.blocked: set[int] = set()
        self.sent = 0
        self.failed = 0

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._worker(), name="abo-dms")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def has_subscribers(self, team_ids: list[int]) -> bool:
        return bool(await sub_repo.subscribers(team_ids))

    async def publish(self, key: str, snap, kind: str, content: str, build) -> int:
        """Meldung an alle Abonnenten von Heim- und Gastteam. Gibt die Anzahl der Empfänger zurück."""
        if key in self._seen:
            return 0
        self._seen.add(key)
        dm_key = f"dm:{key}"
        if await ev_repo.is_posted(dm_key):
            return 0
        subs = await sub_repo.subscribers([snap.home.id, snap.away.id])
        users = {s.user_id for s in subs if kind in KINDS.get(s.level, KINDS["alles"])} - self.blocked
        # erst merken, dann senden: nach einem Neustart lieber eine DM zu wenig als doppelt
        await ev_repo.mark_posted(dm_key, snap.match_id, 0, None)
        if not users:
            return 0
        res = build()
        if inspect.isawaitable(res):
            res = await res
        if isinstance(res, tuple):  # (Embed, Bild) → Bild gibt es in DMs nicht
            res = res[0]
            res.set_image(url=None)
        res.set_footer(text=FOOTER)
        n = 0
        for uid in users:
            try:
                self.queue.put_nowait((uid, content, res))
                n += 1
            except asyncio.QueueFull:
                logger.error("DM-Warteschlange voll – %d Abonnenten verpassen '%s'", len(users) - n, key)
                break
        logger.info("Abo %s: %d DMs eingereiht", key, n)
        self.start()
        return n

    async def _worker(self) -> None:
        delay = 1 / max(0.5, settings.dm_per_second)
        while True:
            uid, content, embed = await self.queue.get()
            try:
                await self.send_dm(uid, content, embed)
            except Exception:  # pragma: no cover - darf den Worker nie beenden
                logger.exception("DM an %s fehlgeschlagen", uid)
            await asyncio.sleep(delay)

    async def send_dm(self, user_id: int, content: str | None, embed: discord.Embed | None) -> bool:
        if user_id in self.blocked:
            return False
        try:
            user = self.bot.get_user(user_id) or await self.bot.fetch_user(user_id)
            await user.send(content=content, embed=embed)
            self.sent += 1
            return True
        except discord.Forbidden:
            self.blocked.add(user_id)
            logger.info("User %s nimmt keine DMs an – Abo-Nachrichten werden übersprungen.", user_id)
        except discord.HTTPException as e:
            self.failed += 1
            logger.warning("DM an %s fehlgeschlagen: %s", user_id, e)
        return False
