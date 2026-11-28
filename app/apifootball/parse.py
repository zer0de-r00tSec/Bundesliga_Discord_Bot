"""API-Football (v3) → reine Datenklassen. Kein Netzwerk, kein Discord, keine DB – gut testbar.

Ein Eintrag aus `GET /fixtures?ids=…` (gekürzt):
  fixture{id, date, status{short, elapsed, extra}, venue{name, city}, referee}
  league{id, season, round}
  teams{home{id, name, logo}, away{…}}
  goals{home, away}
  score{halftime, fulltime, extratime, penalty}{home, away}
  events[{time{elapsed, extra}, team{id}, player{name}, assist{name}, type, detail, comments}]
     type: "Goal" (Normal Goal | Own Goal | Penalty | Missed Penalty), "Card" (Yellow Card | Red card;
           Gelb-Rot = Rot nach Gelb), "subst" (Substitution n: player = raus, assist = rein),
           "Var" (Goal cancelled | Penalty confirmed)
  lineups: grid "Reihe:Spalte", Reihe 1 = Torwart, Spalte von links nach rechts (aus Sicht des Teams);
           Aktualisierung laut Doku alle 15 Minuten, bei manchen Wettbewerben erst nach dem Spiel
  Wettbewerbe ohne Livescore bleiben während des Spiels auf "NS" (Ergebnis kommt später).
  lineups[{team{id}, formation, coach{name}, startXI[{player{name, number, pos, grid}}], substitutes[…]}]
  statistics[{team{id}, statistics[{type, value}]}]
  players[{team{id}, players[{player{name}, statistics[{games{rating, minutes}}]}]}]
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from app.timeutil import parse_api_dt

# Status-Kürzel von API-Football
NOT_STARTED = {"TBD", "NS"}
LIVE = {"1H", "HT", "2H", "ET", "BT", "P", "LIVE", "INT", "SUSP"}
FINISHED = {"FT", "AET", "PEN"}
CANCELLED = {"PST", "CANC", "ABD", "AWD", "WO"}
AFTER_HALFTIME = {"HT", "2H", "ET", "BT", "P", "FT", "AET", "PEN"}


def _int(v) -> int | None:
    try:
        return int(v) if v is not None and v != "" else None
    except (TypeError, ValueError):
        return None


def _pair(d: dict | None) -> tuple[int, int] | None:
    d = d or {}
    h, a = _int(d.get("home")), _int(d.get("away"))
    return (h, a) if h is not None and a is not None else None


@dataclass
class AfTeam:
    id: int
    name: str
    logo: str | None = None


@dataclass
class AfEvent:
    kind: str                 # goal | own_goal | penalty_goal | penalty_miss | yellow | red | yellow_red | sub | var | other
    side: str | None          # home | away (Team laut API) | None
    elapsed: int | None
    extra: int | None
    player: str | None
    assist: str | None        # Torvorlage bzw. beim Wechsel der zweite Spieler
    detail: str = ""
    comments: str = ""
    shootout: bool = False    # Elfmeterschießen – zählt nicht zum Spielstand

    @property
    def minute_label(self) -> str:
        if self.elapsed is None:
            return "–"
        return f"{self.elapsed}+{self.extra}'" if self.extra else f"{self.elapsed}'"

    @property
    def sort_key(self) -> tuple[int, int]:
        return (self.elapsed if self.elapsed is not None else 999, self.extra or 0)


@dataclass
class AfPlayer:
    name: str
    number: int | None = None
    pos: str | None = None    # G | D | M | F
    grid: str | None = None   # "Reihe:Spalte", z.B. "1:1" = Torwart


@dataclass
class AfLineup:
    formation: str | None = None
    coach: str | None = None
    start: list[AfPlayer] = field(default_factory=list)
    bench: list[AfPlayer] = field(default_factory=list)


@dataclass
class AfFixture:
    id: int
    league_id: int | None
    season: int | None
    round: str | None
    kickoff_utc: datetime | None
    status: str                        # Kürzel, z.B. "2H"
    status_long: str
    elapsed: int | None
    extra: int | None
    home: AfTeam
    away: AfTeam
    goals: tuple[int, int] | None
    halftime: tuple[int, int] | None
    fulltime: tuple[int, int] | None
    extratime: tuple[int, int] | None
    penalty: tuple[int, int] | None
    venue: str | None = None
    city: str | None = None
    referee: str | None = None
    events: list[AfEvent] = field(default_factory=list)
    lineups: dict[str, AfLineup] = field(default_factory=dict)      # side → Aufstellung
    stats: dict[str, dict[str, object]] = field(default_factory=dict)  # side → {Typ: Wert}
    ratings: list[tuple[str, str, float]] = field(default_factory=list)  # (side, Spieler, Note)
    raw: dict = field(default_factory=dict)

    # ── Status ───────────────────────────────────────────────────────────────
    @property
    def started(self) -> bool:
        return self.status not in NOT_STARTED and self.status not in CANCELLED

    @property
    def live(self) -> bool:
        return self.status in LIVE

    @property
    def finished(self) -> bool:
        return self.status in FINISHED

    @property
    def halftime_reached(self) -> bool:
        return self.status in AFTER_HALFTIME

    @property
    def minute_label(self) -> str:
        """Live-Uhr für Konferenz/Listen: 67' · 45+2' · HZ · Ende."""
        if self.status == "HT":
            return "HZ"
        if self.status == "BT":
            return "Pause"
        if self.status == "P":
            return "11m"
        if self.finished:
            return "Ende"
        if self.elapsed is None:
            return "live"
        return f"{self.elapsed}+{self.extra}'" if self.extra else f"{self.elapsed}'"

    def side_of(self, team_id: int | None) -> str | None:
        if team_id is None:
            return None
        if team_id == self.home.id:
            return "home"
        if team_id == self.away.id:
            return "away"
        return None

    def team(self, side: str | None) -> AfTeam | None:
        return self.home if side == "home" else self.away if side == "away" else None

    def has_lineups(self) -> bool:
        return all(self.lineups.get(s) and self.lineups[s].start for s in ("home", "away"))

    def stat(self, side: str, *names: str) -> float | None:
        """Statistikwert als Zahl ('58%' → 58, '1.84' → 1.84, None → None)."""
        values = self.stats.get(side) or {}
        for n in names:
            v = values.get(n)
            if v is None:
                continue
            try:
                return float(str(v).rstrip("%").strip())
            except ValueError:
                continue
        return None


# ── Parsing ──────────────────────────────────────────────────────────────────

def _event_kind(ev_type: str, detail: str) -> str:
    t, d = (ev_type or "").lower(), (detail or "").lower()
    if t == "goal":
        if "missed" in d:
            return "penalty_miss"
        if "own" in d:
            return "own_goal"
        if "penalty" in d:
            return "penalty_goal"
        return "goal"
    if t == "card":
        if "second" in d or ("yellow" in d and "red" in d):
            return "yellow_red"
        if "red" in d:
            return "red"
        return "yellow"
    if t == "subst":
        return "sub"
    if t == "var":
        return "var"
    return "other"


def _players(rows) -> list[AfPlayer]:
    out = []
    for r in rows or []:
        p = (r or {}).get("player") or {}
        if p.get("name"):
            out.append(AfPlayer(p["name"], _int(p.get("number")), p.get("pos"), p.get("grid")))
    return out


def parse_fixture(raw: dict) -> AfFixture | None:
    fx = raw.get("fixture") or {}
    teams = raw.get("teams") or {}
    fid = _int(fx.get("id"))
    th, ta = teams.get("home") or {}, teams.get("away") or {}
    if not fid or _int(th.get("id")) is None or _int(ta.get("id")) is None:
        return None
    status = fx.get("status") or {}
    league = raw.get("league") or {}
    score = raw.get("score") or {}
    venue = fx.get("venue") or {}
    f = AfFixture(
        id=fid,
        league_id=_int(league.get("id")),
        season=_int(league.get("season")),
        round=league.get("round"),
        kickoff_utc=parse_api_dt(fx.get("date")),
        status=(status.get("short") or "NS").upper(),
        status_long=status.get("long") or "",
        elapsed=_int(status.get("elapsed")),
        extra=_int(status.get("extra")),
        home=AfTeam(_int(th["id"]), th.get("name") or "Heim", th.get("logo")),
        away=AfTeam(_int(ta["id"]), ta.get("name") or "Gast", ta.get("logo")),
        goals=_pair(raw.get("goals")),
        halftime=_pair(score.get("halftime")),
        fulltime=_pair(score.get("fulltime")),
        extratime=_pair(score.get("extratime")),
        penalty=_pair(score.get("penalty")),
        venue=venue.get("name"),
        city=venue.get("city"),
        referee=fx.get("referee"),
        raw=raw,
    )
    shootout_phase = f.status in {"P", "PEN"}
    for e in raw.get("events") or []:
        t = e.get("time") or {}
        kind = _event_kind(e.get("type"), e.get("detail"))
        comments = e.get("comments") or ""
        elapsed = _int(t.get("elapsed"))
        shootout = "shootout" in comments.lower() or (
            shootout_phase and kind in ("penalty_goal", "penalty_miss") and (elapsed or 0) >= 120
            and not t.get("extra"))
        f.events.append(AfEvent(
            kind=kind,
            side=f.side_of(_int((e.get("team") or {}).get("id"))),
            elapsed=elapsed,
            extra=_int(t.get("extra")),
            player=((e.get("player") or {}).get("name") or None),
            assist=((e.get("assist") or {}).get("name") or None),
            detail=e.get("detail") or "",
            comments=comments,
            shootout=shootout,
        ))
    f.events.sort(key=lambda ev: ev.sort_key)  # stabil: API-Reihenfolge bleibt bei gleicher Minute
    # Laut Doku gibt es nur "Yellow Card" und "Red card" – Gelb-Rot ist eine Rote Karte für einen
    # Spieler, der vorher schon Gelb gesehen hat
    booked: set[tuple] = set()
    for ev in f.events:
        who = (ev.side, (ev.player or "").strip().lower())
        if ev.kind == "yellow" and who[1]:
            booked.add(who)
        elif ev.kind == "red" and who in booked:
            ev.kind = "yellow_red"
    for lu in raw.get("lineups") or []:
        side = f.side_of(_int((lu.get("team") or {}).get("id")))
        if side:
            f.lineups[side] = AfLineup(
                formation=lu.get("formation"),
                coach=((lu.get("coach") or {}).get("name")),
                start=_players(lu.get("startXI")),
                bench=_players(lu.get("substitutes")),
            )
    for st in raw.get("statistics") or []:
        side = f.side_of(_int((st.get("team") or {}).get("id")))
        if side:
            f.stats[side] = {s.get("type"): s.get("value") for s in st.get("statistics") or [] if s.get("type")}
    for block in raw.get("players") or []:
        side = f.side_of(_int((block.get("team") or {}).get("id")))
        for p in block.get("players") or []:
            name = (p.get("player") or {}).get("name")
            for s in p.get("statistics") or []:
                rating = ((s or {}).get("games") or {}).get("rating")
                try:
                    if name and rating is not None:
                        f.ratings.append((side, name, float(rating)))
                except (TypeError, ValueError):
                    pass
                break
    f.ratings.sort(key=lambda r: -r[2])
    return f


def parse_round_matchday(round_name: str | None) -> int | None:
    """'Regular Season - 12' → 12 (Pokalrunden → None)."""
    if not round_name:
        return None
    tail = round_name.rsplit("-", 1)[-1].strip()
    return _int(tail)
