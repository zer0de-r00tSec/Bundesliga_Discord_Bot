"""Embeds und Push-Zeilen für die Live-Daten (Karten, Wechsel, VAR, Aufstellung, Statistik, Vorbericht).

Push-Benachrichtigungen zeigen bei reinen Embed-Posts den Titel → die Titel enthalten das Wichtigste.
Die push_*-Texte werden als DM-Text für Abos genutzt und – nur mit PUSH_CONTENT=true – als
zusätzliche Textzeile über den Posts.
"""
from __future__ import annotations

import discord

from app import formatters as fmt
from app import lineup_card, sprueche
from app.apifootball import narrator
from app.apifootball.narrator import Item
from app.apifootball.parse import AfFixture
from app.apifootball.service import Preview
from app.matchdata import GoalEvent, MatchSnapshot
from app.timeutil import discord_ts, fmt_local

COLOR = {
    "yellow": 0xF1C40F, "red": 0xE74C3C, "yellow_red": 0xE67E22, "sub": 0x95A5A6, "var": 0x9B59B6,
    "penalty_miss": 0x7F8C8D, "pulse": 0x3498DB, "pressure": 0xE67E22, "final10": 0x1ABC9C,
    "lineup": 0x2ECC71, "preview": 0x34495E,
}


def short(team) -> str:
    return getattr(team, "short", None) or getattr(team, "name", "?")


def scoreline(snap: MatchSnapshot, short_names: bool = True) -> str:
    h, a = snap.score
    hn, an = (short(snap.home), short(snap.away)) if short_names else (snap.home.name, snap.away.name)
    return f"{hn} {h}:{a}{fmt.result_suffix(snap)} {an}"


# ── Push-Zeilen ──────────────────────────────────────────────────────────────

def push_kickoff(snap: MatchSnapshot) -> str:
    return f"🟢 Anpfiff: {snap.home.name} – {snap.away.name}"


def push_goal(snap: MatchSnapshot, ev: GoalEvent) -> str:
    team = snap.home if ev.side == "home" else snap.away if ev.side == "away" else None
    head = f"⚽ TOR für {short(team)}!" if team else "⚽ TOR!"
    line = f"{head} {short(snap.home)} {ev.home}:{ev.away} {short(snap.away)}"
    who = []
    if ev.scorer:
        who.append(ev.scorer + (" (Elfmeter)" if ev.penalty else " (Eigentor)" if ev.own_goal else ""))
    if ev.minute is not None:
        who.append(f"({ev.minute_label})" if ev.scorer else ev.minute_label)
    return line + (" · " + " ".join(who) if who else "")


def push_correction(snap: MatchSnapshot) -> str:
    return f"⚠️ Tor zurückgenommen: {scoreline(snap)}"


def push_halftime(snap: MatchSnapshot) -> str:
    h, a = snap.halftime or snap.score
    return f"⏸ Halbzeit: {short(snap.home)} {h}:{a} {short(snap.away)}"


def push_fulltime(snap: MatchSnapshot) -> str:
    return f"🏁 Abpfiff: {scoreline(snap)}"


def push_item(snap: MatchSnapshot, item: Item) -> str:
    title = item.title if f"({item.minute})" in item.title else f"{item.title} ({item.minute})"
    return f"{title} · {scoreline(snap)}"


# ── Ereignis-Embeds ──────────────────────────────────────────────────────────

def embed_item(snap: MatchSnapshot, item: Item) -> discord.Embed:
    team = snap.home if item.side == "home" else snap.away if item.side == "away" else None
    color = COLOR.get(item.kind, fmt.COLOR_DEFAULT)
    if item.kind in ("pressure",) and team:
        color = fmt.team_color(team.name, color)
    e = fmt._base(item.title, color, f"{item.text}\n\n`{item.minute:>6}` · **{scoreline(snap, False)}**")
    e.set_footer(text=f"{fmt.snap_label(snap, short=True)} · {fmt.FOOTER}")
    return e


def embed_subs(snap: MatchSnapshot, items: list[Item]) -> discord.Embed:
    """Mehrere Wechsel derselben Seite/Minute in einem Post."""
    first = items[0]
    team = snap.home if first.side == "home" else snap.away
    lines = [f"⬆️ **{i.player_in or '?'}**  ⬇️ {i.player_out or '?'}" for i in items]
    title = f"🔁 {'Doppelwechsel' if len(items) == 2 else 'Dreifachwechsel' if len(items) == 3 else 'Wechsel'}" \
            f" bei {team.name}"
    e = fmt._base(title, COLOR["sub"], "\n".join(lines) + f"\n\n`{first.minute:>6}` · **{scoreline(snap, False)}**")
    e.set_footer(text=f"{fmt.snap_label(snap, short=True)} · {fmt.FOOTER}")
    return e


# ── Halbzeit / Abpfiff: Statistik dazu ───────────────────────────────────────

def add_stats(embed: discord.Embed, snap: MatchSnapshot, final: bool) -> discord.Embed:
    fx: AfFixture | None = getattr(snap.live, "fixture", None) if snap.live else None
    if fx is None:
        return embed
    table = narrator.stats_table(fx, short(snap.home), short(snap.away))
    if table:
        embed.add_field(name="📊 Statistik", value=table, inline=False)
    if final:
        best = narrator.best_player(fx, short(snap.home), short(snap.away))
        if best:
            embed.add_field(name="⭐ Spieler des Spiels", value=best, inline=True)
        assists = [g for g in snap.goals if g.assist]
        if assists:
            embed.add_field(name="🅰️ Vorlagen", value=fmt._cut("\n".join(
                f"`{g.minute_label:>6}` {g.assist} → {g.scorer or '?'}" for g in assists), 1024), inline=False)
    reds = [e for e in fx.events if e.kind in ("red", "yellow_red") and not e.shootout]
    if reds:
        embed.add_field(name="🟥 Platzverweise", value=fmt._cut("\n".join(
            f"`{e.minute_label:>6}` {e.player or '?'} ({short(snap.home) if e.side == 'home' else short(snap.away)})"
            for e in reds), 1024), inline=True)
    return embed


# ── Aufstellung ──────────────────────────────────────────────────────────────

async def post_lineup(snap: MatchSnapshot, fx: AfFixture) -> tuple[discord.Embed, discord.File | None]:
    line = sprueche.pick("aufstellung", seed=f"lu{snap.match_id}", heim=snap.home.name, gast=snap.away.name)
    hl, al = fx.lineups.get("home"), fx.lineups.get("away")
    title = f"📋 Aufstellungen: {snap.home.name} – {snap.away.name}"
    desc = f"*{line}*\nAnpfiff {discord_ts(snap.kickoff_utc, 't')} ({discord_ts(snap.kickoff_utc, 'R')})"
    e = fmt._base(title, COLOR["lineup"], desc)
    img = await lineup_card.card(fx, snap.home.name, snap.away.name, fmt.snap_label(snap),
                                 fmt.team_color(snap.home.name, 0xDDDDDD), fmt.team_color(snap.away.name, 0x444444),
                                 snap.home.id, snap.away.id)
    for side, team, lu in (("home", snap.home, hl), ("away", snap.away, al)):
        form = f" ({lu.formation})" if lu and lu.formation else ""
        if img is None:  # ohne Bild: Startelf als Text
            e.add_field(name=f"🏟 {team.name}{form}", value=fmt._cut(narrator.lineup_text(fx, side), 1024), inline=True)
        e.add_field(name=f"🪑 Bank {short(team)}", value=fmt._cut(narrator.bench_text(fx, side), 1024), inline=False)
    file = None
    if img:
        fname = f"aufstellung_{snap.match_id}.png"
        e.set_image(url=f"attachment://{fname}")
        file = discord.File(img, filename=fname)
    return e, file


def embed_lineup_text(snap: MatchSnapshot, fx: AfFixture) -> discord.Embed:
    """Aufstellung ohne Bild (für DMs): Startelf + Bank als Text."""
    e = fmt._base(f"📋 Aufstellungen: {snap.home.name} – {snap.away.name}", COLOR["lineup"],
                  f"Anpfiff {discord_ts(snap.kickoff_utc, 't')} ({discord_ts(snap.kickoff_utc, 'R')})")
    for side, team in (("home", snap.home), ("away", snap.away)):
        lu = fx.lineups.get(side)
        form = f" ({lu.formation})" if lu and lu.formation else ""
        e.add_field(name=f"🏟 {team.name}{form}", value=fmt._cut(narrator.lineup_text(fx, side), 1024), inline=True)
    for side, team in (("home", snap.home), ("away", snap.away)):
        e.add_field(name=f"🪑 Bank {short(team)}", value=fmt._cut(narrator.bench_text(fx, side), 1024), inline=False)
    return e


def push_lineup(snap: MatchSnapshot) -> str:
    return f"📋 Aufstellungen sind da: {snap.home.name} – {snap.away.name}"


# ── Vorbericht ───────────────────────────────────────────────────────────────

REASON_DE = {
    "knee injury": "Knieverletzung", "muscle injury": "Muskelverletzung", "ankle injury": "Sprunggelenk",
    "hamstring injury": "Oberschenkel", "thigh injury": "Oberschenkel", "calf injury": "Wade",
    "illness": "krank", "suspended": "gesperrt", "red card": "Rotsperre", "yellow cards": "Gelbsperre",
    "injury": "verletzt", "back injury": "Rücken", "groin injury": "Leiste", "foot injury": "Fuß",
    "knock": "angeschlagen", "inactive": "nicht im Kader", "missing fixture": "fällt aus",
    "questionable": "fraglich", "broken leg": "Beinbruch", "achilles tendon injury": "Achillessehne",
    "shoulder injury": "Schulter", "head injury": "Kopf", "rest": "geschont", "coach's decision": "Trainerentscheidung",
}


def _reason(r: str) -> str:
    return REASON_DE.get((r or "").strip().lower(), r or "?")


def embed_preview(snap: MatchSnapshot, fx: AfFixture | None, pv: Preview | None) -> discord.Embed:
    line = sprueche.pick("vorbericht", seed=f"vb{snap.match_id}", heim=snap.home.name, gast=snap.away.name)
    e = fmt._base(f"🗞 Vorbericht: {snap.home.name} – {snap.away.name}", COLOR["preview"],
                  f"*{line}*\nAnpfiff {discord_ts(snap.kickoff_utc, 'F')} ({discord_ts(snap.kickoff_utc, 'R')})")
    e.add_field(name="🏆 Wettbewerb", value=fmt.snap_label(snap), inline=True)
    venue = snap.stadium or (fx.venue if fx else None)
    if venue:
        e.add_field(name="🏟 Stadion", value=venue, inline=True)
    if fx and fx.referee:
        e.add_field(name="🧑‍⚖️ Schiedsrichter", value=fx.referee.split(",")[0], inline=True)
    if pv:
        for side, team in (("home", snap.home), ("away", snap.away)):
            rows = pv.injuries.get(side) or []
            val = "\n".join(f"• {n} – {_reason(r)}" for n, r in rows[:10]) or "✅ keine bekannten Ausfälle"
            e.add_field(name=f"🚑 Ausfälle {short(team)}", value=fmt._cut(val, 1024), inline=True)
        if pv.h2h:
            lines = []
            for h in sorted(pv.h2h, key=lambda x: x.kickoff_utc or snap.kickoff_utc, reverse=True)[:5]:
                g = h.goals or (0, 0)
                pen = f" (i.E. {h.penalty[0]}:{h.penalty[1]})" if h.penalty else ""
                lines.append(f"`{fmt_local(h.kickoff_utc, '%d.%m.%y')}` {h.home.name} **{g[0]}:{g[1]}**{pen} {h.away.name}")
            e.add_field(name="⚔️ Letzte direkte Duelle", value=fmt._cut("\n".join(lines), 1024), inline=False)
    return e


def push_preview(snap: MatchSnapshot) -> str:
    return f"🗞 Heute: {snap.home.name} – {snap.away.name} um {fmt_local(snap.kickoff_utc, '%H:%M')} Uhr"
