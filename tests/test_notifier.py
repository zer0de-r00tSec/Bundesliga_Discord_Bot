"""Vereins-Abos: wer bekommt welche DM, nichts doppelt, gesperrte DMs werden übersprungen."""
from __future__ import annotations

import asyncio
import types

import discord

from app import notifier as nt
from app.matchdata import parse_match
from tests.fixtures import match


class Repo:
    def __init__(self, subs):
        self.subs = subs
        self.posted: set[str] = set()

    async def is_posted(self, key):
        return key in self.posted

    async def mark_posted(self, key, mid, ch, msg):
        self.posted.add(key)

    async def subscribers(self, team_ids):
        return [s for s in self.subs if s.team_id in team_ids]


def sub(uid, tid, level="alles"):
    return types.SimpleNamespace(user_id=uid, team_id=tid, level=level)


def setup(monkeypatch, subs):
    repo = Repo(subs)
    monkeypatch.setattr(nt, "ev_repo", repo)
    monkeypatch.setattr(nt, "sub_repo", repo)
    n = nt.Notifier(bot=None)
    n.start = lambda: None  # kein Hintergrund-Task im Test
    return n, repo


def test_levels_and_dedupe(monkeypatch):
    n, repo = setup(monkeypatch, [sub(1, 40), sub(2, 7, "tore"), sub(3, 6), sub(1, 7)])
    snap = parse_match(match(70001, 40, 7))
    build = lambda: discord.Embed(title="x")  # noqa: E731

    assert asyncio.run(n.publish("ko:70001", snap, "ko", "🟢", build)) == 1          # User 1 (2× abonniert)
    assert asyncio.run(n.publish("goal:70001:1-0", snap, "goal", "⚽", build)) == 2  # 1 + "tore"-User 2
    assert asyncio.run(n.publish("goal:70001:1-0", snap, "goal", "⚽", build)) == 0  # doppelt
    n2 = nt.Notifier(bot=None)
    n2.start = lambda: None
    assert asyncio.run(n2.publish("goal:70001:1-0", snap, "goal", "⚽", build)) == 0  # nach Neustart (DB)
    assert "dm:goal:70001:1-0" in repo.posted and n.queue.qsize() == 3
    uid, content, embed = n.queue.get_nowait()
    assert content == "🟢" and embed.footer.text == nt.FOOTER


def test_image_is_dropped_for_dms_and_blocked_users_skipped(monkeypatch):
    n, repo = setup(monkeypatch, [sub(1, 40), sub(2, 40)])
    n.blocked.add(2)
    snap = parse_match(match(70002, 40, 7))

    async def build():
        e = discord.Embed(title="⚽")
        e.set_image(url="attachment://tor.png")
        return e, object()

    assert asyncio.run(n.publish("goal:70002:1-0", snap, "goal", "⚽", build)) == 1
    _, _, embed = n.queue.get_nowait()
    assert embed.image.url is None


def test_forbidden_dm_blocks_user(monkeypatch):
    class User:
        async def send(self, **kw):
            raise discord.Forbidden(types.SimpleNamespace(status=403, reason="Forbidden"), "nope")

    bot = types.SimpleNamespace(get_user=lambda uid: User())
    n = nt.Notifier(bot)
    assert asyncio.run(n.send_dm(5, "x", None)) is False and 5 in n.blocked
    assert asyncio.run(n.send_dm(5, "x", None)) is False
