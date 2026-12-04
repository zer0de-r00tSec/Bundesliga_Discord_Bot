"""Vereins-Abos: Slash-Commands + Abo-Center (dauerhafte Nachricht mit Auswahlmenüs).

User:   /abo <verein> [umfang]  ·  /abos  ·  /abo_entfernen <verein|alle>
Admin:  /abo_center  → postet im aktuellen Channel ein Panel: je Liga ein Auswahlmenü + "Meine Abos"
Die Menüs funktionieren auch nach einem Neustart (persistente Views mit festen custom_ids).
"""
from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from app import formatters as fmt
from app import sprueche
from app.config import CUP_LEAGUES, LEAGUE_NAMES, settings
from app.db import AsyncSessionLocal
from app.fuzzy import find_team
from app.models import Team
from app.notifier import FOOTER
from app.repositories import subscriptions as sub_repo
from app.repositories.matches import get_team_next_match
from app.repositories.teams import get_all_teams
from app.timeutil import discord_ts

logger = logging.getLogger(__name__)

UMFANG = [
    app_commands.Choice(name="Alles (Vorbericht, Aufstellung, Tore, Karten, Halbzeit, Endstand)", value="alles"),
    app_commands.Choice(name="Nur Tore & Endstand", value="tore"),
]
LEVEL_TEXT = {"alles": "alles", "tore": "nur Tore & Endstand"}
PANEL_LEAGUES_MAX = 4  # + 1 Zeile Buttons = 5 Discord-Zeilen


def panel_leagues() -> list[str]:
    return [lg for lg in settings.league_list if lg not in CUP_LEAGUES][:PANEL_LEAGUES_MAX]


async def league_teams() -> dict[str, list[Team]]:
    out: dict[str, list[Team]] = {}
    async with AsyncSessionLocal() as session:
        for lg in panel_leagues():
            out[lg] = await get_all_teams(session, [lg], settings.current_season)
    return out


async def _team_names(ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    async with AsyncSessionLocal() as session:
        names = {}
        for tid in ids:
            t = await session.get(Team, tid)
            names[tid] = t.name if t else f"Team {tid}"
        return names


async def welcome_dm(bot, user: discord.abc.User, team_names: list[str], level: str) -> bool:
    """Bestätigung per DM – zeigt gleich, ob DMs überhaupt ankommen."""
    e = fmt._base("📬 Vereins-Abo aktiv", fmt.team_color(team_names[0] if len(team_names) == 1 else None,
                                                         fmt.COLOR_DEFAULT),
                  sprueche.pick("abo_willkommen", team=", ".join(team_names)))
    e.add_field(name="Abonniert", value=fmt._cut("\n".join(f"• {n}" for n in team_names), 1024), inline=True)
    e.add_field(name="Umfang", value=LEVEL_TEXT.get(level, level), inline=True)
    e.set_footer(text=FOOTER)
    notifier = getattr(bot, "notifier", None)
    if notifier is not None:
        return await notifier.send_dm(user.id, None, e)
    try:
        await user.send(embed=e)
        return True
    except discord.HTTPException:
        return False


DM_HINT = ("\n⚠️ **Ich kann dir keine Direktnachrichten schicken.** Rechtsklick auf den Server → "
           "*Privatsphäre-Einstellungen* → **Direktnachrichten** erlauben, sonst kommt nichts an.")


async def my_subs_embed(user_id: int) -> discord.Embed:
    subs = await sub_repo.user_subscriptions(user_id)
    e = fmt._base("📬 Deine Vereins-Abos", fmt.COLOR_DEFAULT)
    if not subs:
        e.description = "Noch keine. `/abo <verein>` oder im Abo-Center auswählen."
        return e
    lines = []
    async with AsyncSessionLocal() as session:
        for s in subs:
            t = await session.get(Team, s.team_id)
            nxt = await get_team_next_match(session, s.team_id)
            line = f"**{t.name if t else s.team_id}** · {LEVEL_TEXT.get(s.level, s.level)}"
            if nxt:
                line += f"\n└ nächstes Spiel {discord_ts(nxt.kickoff_utc, 'R')}: {nxt.home_team.name} – {nxt.away_team.name}"
            lines.append(line)
    e.description = fmt._cut("\n".join(lines), 4096)
    return e


# ── Abo-Center (persistente Komponenten) ─────────────────────────────────────

class LeagueSelect(discord.ui.Select):
    def __init__(self, league: str, teams: list[Team], row: int | None = None):
        options = [discord.SelectOption(label=t.name[:100], value=str(t.id)) for t in teams[:25]]
        if not options:
            options = [discord.SelectOption(label="(noch keine Vereine – /sync)", value="0")]
        super().__init__(custom_id=f"abo:sel:{league}", placeholder=f"⚽ {LEAGUE_NAMES.get(league, league)} – Vereine wählen",
                         min_values=1, max_values=len(options), options=options, row=row)
        self.league = league

    async def callback(self, interaction: discord.Interaction):
        ids = [int(v) for v in self.values if v.isdigit() and int(v)]
        if not ids:
            await interaction.response.send_message("Noch keine Vereine geladen – ein Admin muss `/sync` ausführen.",
                                                    ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        existing = {s.team_id: s.level for s in await sub_repo.user_subscriptions(interaction.user.id)}
        level = next(iter(existing.values()), "alles")
        for tid in ids:
            await sub_repo.subscribe(interaction.user.id, tid, existing.get(tid, level))
        names = list((await _team_names(ids)).values())
        ok = await welcome_dm(interaction.client, interaction.user, names, level)
        await interaction.followup.send(
            f"✅ Abonniert: **{', '.join(names)}** ({LEVEL_TEXT[level]}). Die Meldungen kommen per DM."
            + ("" if ok else DM_HINT) + "\nVerwalten: Button **Meine Abos** oder `/abos`.", ephemeral=True)
        logger.info("Abo-Center: %s abonniert %s", interaction.user, names)


class RemoveSelect(discord.ui.Select):
    def __init__(self, options: list[discord.SelectOption]):
        super().__init__(placeholder="🗑 Abos entfernen …", min_values=1, max_values=len(options), options=options)

    async def callback(self, interaction: discord.Interaction):
        n = 0
        for v in self.values:
            n += await sub_repo.unsubscribe(interaction.user.id, int(v))
        await interaction.response.edit_message(content=f"🗑 {n} Abo(s) entfernt.", embed=await my_subs_embed(
            interaction.user.id), view=await MySubsView.build(interaction.user.id))


class MySubsView(discord.ui.View):
    """Ephemere Verwaltung: Abos entfernen, Umfang umschalten."""

    @classmethod
    async def build(cls, user_id: int) -> "MySubsView":
        v = cls(timeout=600)
        subs = await sub_repo.user_subscriptions(user_id)
        if subs:
            names = await _team_names([s.team_id for s in subs])
            v.add_item(RemoveSelect([discord.SelectOption(label=names[s.team_id][:100], value=str(s.team_id))
                                     for s in subs[:25]]))
            level = subs[0].level
            other = "tore" if level == "alles" else "alles"
            v.add_item(LevelButton(other))
        return v


class LevelButton(discord.ui.Button):
    def __init__(self, target: str):
        label = "🔕 Nur noch Tore & Endstand" if target == "tore" else "🔔 Wieder alles bekommen"
        super().__init__(label=label, style=discord.ButtonStyle.secondary)
        self.target = target

    async def callback(self, interaction: discord.Interaction):
        await sub_repo.set_level(interaction.user.id, self.target)
        await interaction.response.edit_message(content=f"✅ Umfang: **{LEVEL_TEXT[self.target]}**",
                                                embed=await my_subs_embed(interaction.user.id),
                                                view=await MySubsView.build(interaction.user.id))


class PanelButton(discord.ui.Button):
    def __init__(self, action: str, label: str, style):
        super().__init__(label=label, style=style, custom_id=f"abo:{action}", row=4)
        self.action = action

    async def callback(self, interaction: discord.Interaction):
        uid = interaction.user.id
        if self.action == "mine":
            await interaction.response.send_message(embed=await my_subs_embed(uid), view=await MySubsView.build(uid),
                                                    ephemeral=True)
        elif self.action == "test":
            await interaction.response.defer(ephemeral=True, thinking=True)
            subs = await sub_repo.user_subscriptions(uid)
            names = list((await _team_names([s.team_id for s in subs])).values()) or ["(noch kein Verein)"]
            ok = await welcome_dm(interaction.client, interaction.user, names, subs[0].level if subs else "alles")
            await interaction.followup.send("✅ Test-DM verschickt – schau in deine Direktnachrichten." if ok
                                            else DM_HINT.strip(), ephemeral=True)
        elif self.action == "clear":
            n = await sub_repo.unsubscribe(uid)
            await interaction.response.send_message(f"🗑 {n} Abo(s) gelöscht. Keine DMs mehr vom Ticker.",
                                                    ephemeral=True)


class AboPanel(discord.ui.View):
    def __init__(self, teams: dict[str, list[Team]]):
        super().__init__(timeout=None)
        for i, (lg, ts) in enumerate(teams.items()):
            self.add_item(LeagueSelect(lg, ts, row=i))
        self.add_item(PanelButton("mine", "📬 Meine Abos", discord.ButtonStyle.primary))
        self.add_item(PanelButton("test", "🧪 Test-DM", discord.ButtonStyle.secondary))
        self.add_item(PanelButton("clear", "🗑 Alle löschen", discord.ButtonStyle.danger))


def panel_embed() -> discord.Embed:
    e = fmt._base("📬 Dein Verein, deine Benachrichtigungen", 0x2ECC71,
                  "Wähl deinen Verein – der Stadion-Reporter schickt dir dessen Spiele **direkt per DM**:\n"
                  "🗞 Vorbericht · 📋 Aufstellung · 🟢 Anpfiff · ⚽ Tore · 🟥 Platzverweise · ⏸ Halbzeit · 🏁 Endstand\n\n"
                  "Mehrere Vereine gehen auch. Zu viel? Unter **Meine Abos** auf *nur Tore & Endstand* stellen.")
    e.add_field(name="Wichtig", value="Direktnachrichten von Server-Mitgliedern müssen erlaubt sein "
                                      "(Server → Privatsphäre-Einstellungen). Teste es mit **🧪 Test-DM**.",
                inline=False)
    return e


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AboCog(bot))
    try:
        bot.add_view(AboPanel(await league_teams()))  # Menüs nach Neustart wieder bedienbar
    except Exception:
        logger.exception("Abo-Center konnte nicht registriert werden")


async def _team_ac(interaction: discord.Interaction, current: str):
    from app.commands import team_autocomplete
    return await team_autocomplete(interaction, current)


class AboCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @app_commands.command(name="abo", description="Verein abonnieren – seine Spiele kommen per DM")
    @app_commands.describe(verein="Vereinsname oder Kürzel", umfang="Was soll ankommen? (Standard: alles)")
    @app_commands.autocomplete(verein=_team_ac)
    @app_commands.choices(umfang=UMFANG)
    async def cmd_abo(self, interaction: discord.Interaction, verein: str,
                      umfang: app_commands.Choice[str] | None = None):
        if not settings.subscriptions_enabled:
            await interaction.response.send_message("Vereins-Abos sind auf diesem Server aus.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with AsyncSessionLocal() as session:
            team = await find_team(session, verein)
        if not team:
            await interaction.followup.send(f"❌ Kein Verein gefunden für **{verein}**.", ephemeral=True)
            return
        level = umfang.value if umfang else "alles"
        await sub_repo.subscribe(interaction.user.id, team.id, level)
        ok = await welcome_dm(self.bot, interaction.user, [team.name], level)
        await interaction.followup.send(
            f"✅ **{team.name}** abonniert ({LEVEL_TEXT[level]}). Die Meldungen kommen per DM."
            + ("" if ok else DM_HINT), ephemeral=True)

    @app_commands.command(name="abos", description="Deine Vereins-Abos anzeigen und verwalten")
    async def cmd_abos(self, interaction: discord.Interaction):
        uid = interaction.user.id
        await interaction.response.send_message(embed=await my_subs_embed(uid), view=await MySubsView.build(uid),
                                                ephemeral=True)

    @app_commands.command(name="abo_entfernen", description="Vereins-Abo beenden")
    @app_commands.describe(verein="Verein (leer lassen + alle:True = alles löschen)", alle="Alle Abos löschen")
    @app_commands.autocomplete(verein=_team_ac)
    async def cmd_abo_entfernen(self, interaction: discord.Interaction, verein: str | None = None,
                                alle: bool = False):
        if alle:
            n = await sub_repo.unsubscribe(interaction.user.id)
            await interaction.response.send_message(f"🗑 {n} Abo(s) gelöscht.", ephemeral=True)
            return
        if not verein:
            await interaction.response.send_message("Welcher Verein? Oder `alle:True`.", ephemeral=True)
            return
        async with AsyncSessionLocal() as session:
            team = await find_team(session, verein)
        n = await sub_repo.unsubscribe(interaction.user.id, team.id) if team else 0
        await interaction.response.send_message(
            f"🗑 Abo für **{team.name}** beendet." if n else "Dieses Abo gab es nicht.", ephemeral=True)

    @app_commands.command(name="abo_center", description="Abo-Center (Auswahlmenüs) in diesen Channel posten (Admin)")
    async def cmd_abo_center(self, interaction: discord.Interaction):
        from app.commands import is_admin

        if not is_admin(interaction):
            await interaction.response.send_message("❌ Kein Zugriff – nur für Admins.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        teams = await league_teams()
        if not any(teams.values()):
            await interaction.followup.send("Keine Vereine in der DB – erst `/sync`.", ephemeral=True)
            return
        view = AboPanel(teams)
        self.bot.add_view(view)
        try:
            msg = await interaction.channel.send(embed=panel_embed(), view=view)
        except discord.HTTPException as e:
            await interaction.followup.send(f"❌ Posten fehlgeschlagen: {e}", ephemeral=True)
            return
        await interaction.followup.send(f"✅ Abo-Center gepostet: {msg.jump_url}\nTipp: Nachricht anpinnen.",
                                        ephemeral=True)
