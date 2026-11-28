"""Aus API-Football-Ereignissen und -Statistiken deutsche Ticker-Texte bauen (rein, testbar).

- event_items():   Karten, Wechsel, VAR, verschossene Elfmeter – je Ereignis ein stabiler Schlüssel
- pulse():         Zwischenbilanz zu festen Minuten (15', 30', 60', 75') mit Ballbesitz/Schüssen/Ecken
- pressure():      "Druckphase" – ein Team schießt in kurzer Zeit mehrfach aufs Tor
- final_phase():   "Noch 10 Minuten …" ab der 80. Minute
- stats_table():   kompakte Statistik für Halbzeit/Abpfiff

Alle Sprüche kommen aus app/assets/sprueche.yaml (Kategorien siehe dort), mit Standardtexten als Netz.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app import sprueche
from app.apifootball.parse import AfEvent, AfFixture

PULSE_MINUTES = (15, 30, 60, 75)
PRESSURE_WINDOW = 6       # Spielminuten
PRESSURE_SHOTS = 3        # so viele Schüsse in dem Fenster …
PRESSURE_GAP = 15         # … und höchstens eine Druckphase je Team pro 15 Minuten


@dataclass
class Item:
    key: str                     # ohne Präfix/Match-ID, z.B. "card:home:23:0:0"
    kind: str                    # yellow | red | yellow_red | sub | var | penalty_miss | pulse | pressure | final10
    side: str | None
    minute: str
    title: str
    text: str
    group: str = ""              # Wechsel derselben Minute/Seite werden zu einem Post zusammengefasst
    player: str | None = None
    player_in: str | None = None
    player_out: str | None = None
    extra: dict = field(default_factory=dict)


def _names(snap_home: str, snap_away: str, side: str | None) -> tuple[str, str]:
    if side == "home":
        return snap_home, snap_away
    if side == "away":
        return snap_away, snap_home
    return "", ""


CARD_ICON = {"yellow": "🟨", "red": "🟥", "yellow_red": "🟨🟥"}
CARD_TITLE = {"yellow": "Gelbe Karte", "red": "Rote Karte!", "yellow_red": "Gelb-Rot!"}


def _sub_players(fx: AfFixture) -> dict[int, tuple[str | None, str | None]]:
    """Index des Wechsel-Events → (raus, rein). API-Football ist bei player/assist nicht immer
    konsistent – deshalb wird mitgezählt, wer gerade auf dem Platz steht."""
    on = {s: {p.name for p in (fx.lineups.get(s).start if fx.lineups.get(s) else [])} for s in ("home", "away")}
    out: dict[int, tuple[str | None, str | None]] = {}
    for i, e in enumerate(fx.events):
        if e.kind != "sub":
            continue
        pitch = on.get(e.side or "", set())
        p, a = e.player, e.assist
        if p in pitch and a not in pitch:
            off, new = p, a
        elif a in pitch and p not in pitch:
            off, new = a, p
        else:
            off, new = p, a  # Doku: player = raus, assist = rein
        pitch.discard(off)
        if new:
            pitch.add(new)
        out[i] = (off, new)
    return out


def event_items(fx: AfFixture, home: str, away: str, seed: int) -> list[Item]:
    items: list[Item] = []
    seen: dict[tuple, int] = {}
    subs = _sub_players(fx)
    for i, e in enumerate(fx.events):
        if e.shootout or e.kind not in ("yellow", "red", "yellow_red", "sub", "var", "penalty_miss"):
            continue
        base = (e.kind, e.side, e.elapsed, e.extra or 0)
        n = seen.get(base, 0)
        seen[base] = n + 1
        prefix = f"card:{e.kind}" if e.kind in CARD_ICON else e.kind
        key = f"{prefix}:{e.side}:{e.elapsed}:{e.extra or 0}:{n}"
        team, other = _names(home, away, e.side)
        vals = dict(team=team, gegner=other, name=e.player or "?", heim=home, gast=away)
        sd = f"{seed}{key}"
        if e.kind in CARD_ICON:
            kat = {"yellow": "karte_gelb", "red": "karte_rot", "yellow_red": "karte_gelbrot"}[e.kind]
            c = (e.comments or "").strip()
            why = f" ({COMMENT_DE.get(c.lower(), c)})" if c and "shootout" not in c.lower() else ""
            items.append(Item(key, e.kind, e.side, e.minute_label,
                              f"{CARD_ICON[e.kind]} {CARD_TITLE[e.kind]} – {e.player or team} ({e.minute_label})",
                              f"**{e.player or '?'}** ({team}){why}\n*{sprueche.pick(kat, seed=sd, **vals)}*",
                              player=e.player))
        elif e.kind == "sub":
            off, new = subs.get(i, (e.player, e.assist))
            items.append(Item(key, "sub", e.side, e.minute_label, f"🔁 Wechsel bei {team}",
                              f"⬆️ **{new or '?'}**  ⬇️ {off or '?'}", group=f"sub:{e.side}:{e.elapsed}:{e.extra or 0}",
                              player_in=new, player_out=off))
        elif e.kind == "var":
            d = (e.detail or "Überprüfung").strip()
            de = VAR_DE.get(d.lower(), d)
            items.append(Item(key, "var", e.side, e.minute_label, f"📺 VAR: {de} ({e.minute_label})",
                              f"{team}{' · ' + e.player if e.player else ''}\n"
                              f"*{sprueche.pick('var', seed=sd, **vals)}*", player=e.player))
        elif e.kind == "penalty_miss":
            items.append(Item(key, "penalty_miss", e.side, e.minute_label,
                              f"❌ Elfmeter verschossen – {team} ({e.minute_label})",
                              f"**{e.player or '?'}** scheitert vom Punkt!\n"
                              f"*{sprueche.pick('elfmeter_verschossen', seed=sd, **vals)}*", player=e.player))
    return items


COMMENT_DE = {
    "foul": "Foul", "argument": "Meckern", "time wasting": "Zeitspiel", "professional foul": "taktisches Foul",
    "handball": "Handspiel", "unsportsmanlike conduct": "Unsportlichkeit", "roughing": "grobes Foulspiel",
    "simulation": "Schwalbe", "violent conduct": "Tätlichkeit", "serious foul play": "grobes Foulspiel",
    "holding": "Halten", "tripping": "Beinstellen", "pushing": "Stoßen", "elbowing": "Ellbogencheck",
    "dangerous play": "gefährliches Spiel", "delay of game": "Spielverzögerung", "dissent": "Meckern",
    "excessive celebration": "übertriebener Jubel", "entering field": "unerlaubtes Betreten",
    "leaving field": "unerlaubtes Verlassen", "off the ball foul": "Foul abseits des Balls",
    "persistent fouling": "wiederholtes Foulspiel", "spitting": "Spucken", "bad behavior": "Unsportlichkeit",
}

VAR_DE = {
    "goal cancelled": "Tor aberkannt", "goal disallowed": "Tor aberkannt",
    "goal disallowed - offside": "Tor aberkannt (Abseits)", "goal disallowed - foul": "Tor aberkannt (Foul)",
    "goal disallowed - handball": "Tor aberkannt (Handspiel)", "goal confirmed": "Tor zählt!",
    "penalty confirmed": "Elfmeter bestätigt", "penalty cancelled": "Elfmeter zurückgenommen",
    "penalty disallowed": "Elfmeter zurückgenommen", "card upgrade": "Karte verschärft",
    "card reviewed": "Karte überprüft", "red card cancelled": "Rote Karte zurückgenommen",
    "goal under review": "Tor wird überprüft",
}


# ── Statistik ────────────────────────────────────────────────────────────────

def _num(fx: AfFixture, side: str, *names: str) -> float | None:
    return fx.stat(side, *names)


def _fmt(v: float | None, pct: bool = False, dec: bool = False) -> str:
    if v is None:
        return "–"
    if pct:
        return f"{v:.0f}%"
    if dec:
        return f"{v:.2f}"
    return f"{v:.0f}"


STAT_ROWS = (
    ("Ballbesitz", ("Ball Possession",), "pct"),
    ("Schüsse", ("Total Shots",), ""),
    ("aufs Tor", ("Shots on Goal",), ""),
    ("xG", ("expected_goals",), "dec"),
    ("Ecken", ("Corner Kicks",), ""),
    ("Fouls", ("Fouls",), ""),
    ("Abseits", ("Offsides",), ""),
    ("Paraden", ("Goalkeeper Saves",), ""),
    ("Passquote", ("Passes %",), "pct"),
)


def stats_table(fx: AfFixture, home: str, away: str) -> str | None:
    """Kompakte Statistik als Code-Block (für Halbzeit/Abpfiff). None, wenn es keine Daten gibt."""
    if not fx.stats.get("home") or not fx.stats.get("away"):
        return None
    hn, an = home[:12], away[:12]
    lines = [f"{'':<11}{hn:>12}  {an:<12}"]
    for label, names, kind in STAT_ROWS:
        h, a = _num(fx, "home", *names), _num(fx, "away", *names)
        if h is None and a is None:
            continue
        hs, as_ = _fmt(h, kind == "pct", kind == "dec"), _fmt(a, kind == "pct", kind == "dec")
        lines.append(f"{label:<11}{hs:>12}  {as_:<12}")
    cards = card_counts(fx)
    if any(cards.values()):
        def c(s):
            y, r = cards[f"{s}_y"], cards[f"{s}_r"]
            return (f"{y}x🟨" if y else "") + (f" {r}x🟥" if r else "") or "–"
        lines.append(f"{'Karten':<11}{c('home'):>11}  {c('away'):<12}")
    if len(lines) <= 1:
        return None
    return "```\n" + "\n".join(lines) + "\n```"


def possession_bar(fx: AfFixture, width: int = 16) -> str | None:
    h = _num(fx, "home", "Ball Possession")
    if h is None:
        return None
    filled = round(width * h / 100)
    return f"`{h:.0f}%` {'█' * filled}{'░' * (width - filled)} `{100 - h:.0f}%`"


def card_counts(fx: AfFixture) -> dict[str, int]:
    out = {"home_y": 0, "home_r": 0, "away_y": 0, "away_r": 0}
    for e in fx.events:
        if e.side not in ("home", "away") or e.shootout:
            continue
        if e.kind == "yellow":
            out[f"{e.side}_y"] += 1
        elif e.kind in ("red", "yellow_red"):
            out[f"{e.side}_r"] += 1
    return out


def best_player(fx: AfFixture, home: str, away: str) -> str | None:
    """'Jamal Musiala (Bayern) – Note 8.4' (API-Football-Rating, 10 = Weltklasse)."""
    if not fx.ratings:
        return None
    side, name, rating = fx.ratings[0]
    team = home if side == "home" else away if side == "away" else ""
    return f"**{name}**" + (f" ({team})" if team else "") + f" – Note {rating:.1f}"


# ── Ticker-Texte während des Spiels ──────────────────────────────────────────

def _score_phrase(fx: AfFixture, home: str, away: str) -> str:
    h, a = fx.goals or (0, 0)
    if h == a:
        return "noch torlos" if h == 0 else f"{h}:{a} unentschieden"
    lead = home if h > a else away
    return f"{lead} führt {h}:{a}"


def pulse(fx: AfFixture, minute: int, home: str, away: str, seed: int) -> Item | None:
    """Zwischenbilanz zur Minute `minute` (eine der PULSE_MINUTES)."""
    ph, sh, oh = _num(fx, "home", "Ball Possession"), _num(fx, "home", "Total Shots"), _num(fx, "home", "Shots on Goal")
    pa, sa, oa = _num(fx, "away", "Ball Possession"), _num(fx, "away", "Total Shots"), _num(fx, "away", "Shots on Goal")
    ch, ca = _num(fx, "home", "Corner Kicks"), _num(fx, "away", "Corner Kicks")
    if ph is None and sh is None:
        return None
    sh, sa, oh, oa = sh or 0, sa or 0, oh or 0, oa or 0
    pa = pa if pa is not None else (100 - ph if ph is not None else None)
    # Wer ist tonangebend? Schüsse wiegen mehr als Ballbesitz
    dom = (sh - sa) * 2 + (oh - oa) * 3 + ((ph or 50) - (pa or 50)) / 5
    vals = dict(heim=home, gast=away, stand=_score_phrase(fx, home, away), minute=minute)
    if abs(dom) >= 8:
        side = "home" if dom > 0 else "away"
        vals.update(team=home if side == "home" else away, gegner=away if side == "home" else home)
        kat = "bilanz_dominanz"
    elif sh + sa <= 4:
        side, kat = None, "bilanz_zaeh"
    else:
        side, kat = None, "bilanz_offen"
    parts = []
    if ph is not None:
        parts.append(f"Ballbesitz **{ph:.0f}:{pa:.0f}** %")
    parts.append(f"Schüsse **{sh:.0f}:{sa:.0f}** ({oh:.0f}:{oa:.0f} aufs Tor)")
    if ch is not None or ca is not None:
        parts.append(f"Ecken **{(ch or 0):.0f}:{(ca or 0):.0f}**")
    text = f"*{sprueche.pick(kat, seed=f'{seed}p{minute}', **vals)}*\n" + " · ".join(parts)
    return Item(f"pulse:{minute}", "pulse", side, f"{minute}'", f"📊 {minute}. Minute – {vals['stand']}", text)


@dataclass
class StatPoint:
    minute: int
    shots: tuple[float, float]


def pressure(history: list[StatPoint], fx: AfFixture, home: str, away: str, seed: int,
             last_posted: dict[str, int]) -> Item | None:
    """Druckphase: ≥ PRESSURE_SHOTS Schüsse eines Teams in den letzten PRESSURE_WINDOW Minuten,
    der Gegner höchstens einen. `last_posted`: side → Minute der letzten Druckphase (wird aktualisiert)."""
    if len(history) < 2 or not fx.live:
        return None
    now = history[-1]
    past = [p for p in history if p.minute <= now.minute - PRESSURE_WINDOW + 1]
    if not past:
        return None
    ref = past[-1]
    dh, da = now.shots[0] - ref.shots[0], now.shots[1] - ref.shots[1]
    for side, mine, theirs in (("home", dh, da), ("away", da, dh)):
        if mine >= PRESSURE_SHOTS and theirs <= 1:
            if now.minute - last_posted.get(side, -99) < PRESSURE_GAP:
                continue
            last_posted[side] = now.minute
            team, other = _names(home, away, side)
            vals = dict(team=team, gegner=other, n=int(mine), stand=_score_phrase(fx, home, away))
            return Item(f"pressure:{side}:{now.minute}", "pressure", side, f"{now.minute}'",
                        f"🔥 {team} drückt!",
                        f"**{int(mine)} Schüsse** in den letzten {PRESSURE_WINDOW} Minuten – {vals['stand']}.\n"
                        f"*{sprueche.pick('druckphase', seed=f'{seed}{side}{now.minute}', **vals)}*")
    return None


def final_phase(fx: AfFixture, home: str, away: str, seed: int) -> Item | None:
    """Ab der 80. Minute einmal: Wie steht's, wer braucht noch was?"""
    if fx.status != "2H" or (fx.elapsed or 0) < 80:
        return None
    h, a = fx.goals or (0, 0)
    diff = abs(h - a)
    if diff == 0:
        kat = "schluss_offen"
        team, other = home, away
    elif diff == 1:
        kat = "schluss_knapp"
        team, other = (away, home) if h > a else (home, away)   # team = wer zurückliegt
    else:
        kat = "schluss_klar"
        team, other = (home, away) if h > a else (away, home)   # team = wer führt
    vals = dict(team=team, gegner=other, heim=home, gast=away, stand=f"{h}:{a}")
    return Item("final10", "final10", None, f"{fx.elapsed}'", f"⏳ Noch 10 Minuten – {home} {h}:{a} {away}",
                f"*{sprueche.pick(kat, seed=f'{seed}f10', **vals)}*")


def lineup_text(fx: AfFixture, side: str) -> str:
    lu = fx.lineups.get(side)
    if not lu or not lu.start:
        return "–"
    order = {"G": 0, "D": 1, "M": 2, "F": 3}
    start = sorted(lu.start, key=lambda p: (order.get(p.pos or "", 4), p.grid or ""))
    lines = [" · ".join(f"{p.name}" for p in start if (p.pos or "") == pos) for pos in ("G", "D", "M", "F")]
    lines = [l for l in lines if l]
    if not lines:
        lines = [", ".join(p.name for p in start)]
    txt = "\n".join(lines)
    if lu.coach:
        txt += f"\n🧑‍💼 {lu.coach}"
    return txt


def bench_text(fx: AfFixture, side: str, limit: int = 12) -> str:
    lu = fx.lineups.get(side)
    if not lu or not lu.bench:
        return "–"
    names = [p.name for p in lu.bench[:limit]]
    return ", ".join(names) + (" …" if len(lu.bench) > limit else "")


def last_events(fx: AfFixture, n: int = 3) -> list[AfEvent]:
    return [e for e in fx.events if not e.shootout][-n:]
