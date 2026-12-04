"""Boost-Dank: Fortschritt, Dank genau einmal, Level-Aufstieg."""
import asyncio
import types

import discord

from app import boost
from app.config import settings


def test_progress_text_and_bar():
    assert boost.progress_text(0, 0) == "0 Boosts – noch 2 bis Level 1"
    assert boost.progress_text(1, 0) == "1 Boost – noch 1 bis Level 1"
    assert boost.progress_text(7, 2) == "7 Boosts · Level 2 ✅ – noch 7 bis Level 3"
    assert boost.progress_text(15, 3).endswith("höchstes Level erreicht! 🏆")
    assert boost.bar(3).count("🟪") == 3 and len(boost.bar(3)) == 14


class Ch:
    def __init__(self):
        self.sent = []
        self.id = 55

    async def send(self, **kw):
        self.sent.append(kw)
        return types.SimpleNamespace(id=len(self.sent))


def setup(monkeypatch):
    ch = Ch()
    monkeypatch.setattr(settings, "boost_thanks", True)
    monkeypatch.setattr(settings, "discord_guild_id", 1)
    monkeypatch.setattr(boost, "_recent", {})
    guild = types.SimpleNamespace(id=1, premium_subscription_count=3, premium_tier=1, system_channel=ch)
    bot = types.SimpleNamespace(get_channel=lambda cid: None)
    member = types.SimpleNamespace(id=9, bot=False, guild=guild, display_name="Max", mention="<@9>",
                                   display_avatar=types.SimpleNamespace(url="x"), premium_since=None)
    return ch, guild, bot, member


def test_first_boost_thanked_once(monkeypatch):
    ch, guild, bot, member = setup(monkeypatch)
    after = types.SimpleNamespace(**{**vars(member), "premium_since": "2026-12-04"})
    asyncio.run(boost.on_member_update(bot, member, after))
    asyncio.run(boost.thank_booster(bot, after, "Systemnachricht"))   # gleicher Boost, 2. Weg
    assert len(ch.sent) == 1
    e = ch.sent[0]["embed"]
    assert e.title == "💸 Neuer Trikotsponsor!" and "Max" in e.description
    assert "3 Boosts · Level 1 ✅ – noch 4 bis Level 2" in e.fields[0].value


def test_level_up_cheered(monkeypatch):
    ch, guild, bot, _ = setup(monkeypatch)
    before = types.SimpleNamespace(id=1, premium_tier=1)
    after = types.SimpleNamespace(id=1, premium_tier=2, premium_subscription_count=7, system_channel=ch)
    asyncio.run(boost.on_guild_update(bot, before, after))
    asyncio.run(boost.on_guild_update(bot, after, after))                # kein Aufstieg → nichts
    assert len(ch.sent) == 1 and ch.sent[0]["embed"].title == "🚀 LEVEL 2 ERREICHT!"
    assert "Server-Banner" in ch.sent[0]["embed"].description
