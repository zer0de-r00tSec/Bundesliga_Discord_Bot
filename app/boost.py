"""Danke für Server-Boosts: öffentlicher Dank für neue Booster und Jubel beim Level-Aufstieg.

Erkannt wird ein Boost auf zwei Wegen (doppelt hält besser, ein Boost wird trotzdem nur einmal gefeiert):
  - on_member_update: `premium_since` springt von None auf ein Datum → erster Boost dieses Mitglieds
  - on_message: Discords System-Nachricht "hat den Server geboostet" (zählt auch weitere Boosts
    desselben Mitglieds; nur wenn im Server die Boost-Systemnachrichten an sind)
Level-Aufstiege kommen über on_guild_update (premium_tier steigt).

Die Booster-Rolle legt Discord selbst an ("Server Booster"); umbenennen (z.B. "Trikotsponsor")
und einfärben geht in den Servereinstellungen. BOOST_TITLE sollte zum Rollennamen passen.
"""
from __future__ import annotations

import logging
import time

import discord

from app import sprueche
from app.config import settings

logger = logging.getLogger(__name__)

TIER_BOOSTS = {1: 2, 2: 7, 3: 14}
TIER_PERKS = {
    1: "animiertes Server-Icon, mehr Emoji- und Sticker-Plätze, bessere Sprachqualität",
    2: "Server-Banner, noch mehr Emojis und Sticker, größere Uploads",
    3: "eigene Einladungs-URL, animiertes Banner, maximale Emojis und Sticker",
}
BOOST_COLOR = 0xF47FFF  # Discords Boost-Pink
DEDUPE_SECONDS = 600

BOOST_MESSAGE_TYPES = {
    getattr(discord.MessageType, n) for n in ("premium_guild_subscription", "premium_guild_tier_1",
                                               "premium_guild_tier_2", "premium_guild_tier_3")
    if hasattr(discord.MessageType, n)
}

_recent: dict[int, float] = {}  # user_id → Zeitpunkt des letzten Danke (gegen Doppel-Posts)


def progress_text(count: int, tier: int) -> str:
    """'7 Boosts · Level 2 erreicht ✅ – noch 7 bis Level 3' bzw. 'noch 2 bis Level 1'."""
    count = max(0, count or 0)
    nxt = next((t for t in (1, 2, 3) if count < TIER_BOOSTS[t]), None)
    head = f"{count} Boost{'s' if count != 1 else ''}"
    if tier:
        head += f" · Level {tier} ✅"
    if nxt is None:
        return head + " – höchstes Level erreicht! 🏆"
    missing = TIER_BOOSTS[nxt] - count
    return head + f" – noch {missing} bis Level {nxt}"


def bar(count: int, width: int = 14) -> str:
    """Fortschrittsbalken bis 14 Boosts (Level 3)."""
    filled = min(width, max(0, count or 0))
    return "🟪" * filled + "⬛" * (width - filled)


def _channel(bot: discord.Client, guild: discord.Guild):
    cid = settings.discord_boost_channel_id or settings.discord_welcome_channel_id
    return (bot.get_channel(cid) if cid else None) or guild.system_channel


def _seen_recently(user_id: int) -> bool:
    now = time.monotonic()
    last = _recent.get(user_id)
    _recent[user_id] = now
    return last is not None and now - last < DEDUPE_SECONDS


async def thank_booster(bot: discord.Client, member: discord.Member, source: str) -> bool:
    if not settings.boost_thanks or member.bot or member.guild.id != settings.discord_guild_id:
        return False
    if _seen_recently(member.id):
        return False
    ch = _channel(bot, member.guild)
    if ch is None:
        logger.info("Boost von %s – kein Channel für den Dank (DISCORD_BOOST_CHANNEL_ID setzen).", member)
        return False
    try:
        await ch.send(embed=thanks_embed(member), allowed_mentions=discord.AllowedMentions(users=False))
        logger.info("Boost-Dank für %s gepostet (%s).", member, source)
        return True
    except discord.HTTPException as ex:
        logger.warning("Boost-Dank für %s fehlgeschlagen: %s", member, ex)
        return False


def thanks_embed(member: discord.Member) -> discord.Embed:
    g = member.guild
    e = discord.Embed(
        title=f"💸 Neuer {settings.boost_title}!",
        description=f"{sprueche.pick('booster', name=f'**{member.display_name}**', team=settings.boost_title)}\n\n"
                    f"Danke für den Boost, {member.mention}! 💜",
        color=BOOST_COLOR,
    )
    e.set_thumbnail(url=member.display_avatar.url)
    e.add_field(name="🚀 Server-Boosts", value=f"{bar(g.premium_subscription_count)}\n"
                                              f"{progress_text(g.premium_subscription_count, g.premium_tier)}",
                inline=False)
    return e


async def on_member_update(bot: discord.Client, before: discord.Member, after: discord.Member) -> None:
    if before.premium_since is None and after.premium_since is not None:
        await thank_booster(bot, after, "Mitglied")


async def on_message(bot: discord.Client, message: discord.Message) -> None:
    if message.type in BOOST_MESSAGE_TYPES and isinstance(message.author, discord.Member):
        await thank_booster(bot, message.author, "Systemnachricht")


async def on_guild_update(bot: discord.Client, before: discord.Guild, after: discord.Guild) -> None:
    if not settings.boost_thanks or after.id != settings.discord_guild_id:
        return
    if (after.premium_tier or 0) <= (before.premium_tier or 0):
        return
    ch = _channel(bot, after)
    if ch is None:
        return
    e = level_embed(after, after.premium_tier)
    try:
        await ch.send(embed=e)
        logger.info("Boost-Level %s erreicht – Jubel gepostet.", after.premium_tier)
    except discord.HTTPException as ex:
        logger.warning("Level-Jubel fehlgeschlagen: %s", ex)


def level_embed(guild: discord.Guild, tier: int) -> discord.Embed:
    e = discord.Embed(
        title=f"🚀 LEVEL {tier} ERREICHT!",
        description=f"{sprueche.pick('boost_level', team=settings.boost_title, n=tier)}\n\n"
                    f"**Neu freigeschaltet:** {TIER_PERKS.get(tier, '')}",
        color=BOOST_COLOR,
    )
    count = guild.premium_subscription_count
    e.add_field(name="🚀 Server-Boosts", value=f"{bar(count)}\n{progress_text(count, tier)}", inline=False)
    return e
