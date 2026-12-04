"""Reine Parsing-Logik für OpenLigaDB-Match-JSON (ohne DB/Discord – gut testbar).

Struktur eines Spiels (gekürzt):
  matchID, matchDateTimeUTC, matchIsFinished, leagueShortcut, leagueSeason,
  group{groupOrderID, groupName}, team1/team2{teamId, teamName, shortName, teamIconUrl},
  matchResults[{resultTypeID (1=Halbzeit, 2=nach 90 Min., 4=nach Verlängerung, 5=Elfmeterschießen),
                pointsTeam1, pointsTeam2, resultName}],
  goals[{goalID, scoreTeam1, scoreTeam2, matchMinute, goalGetterName, isPenalty, isOwnGoal, isOvertime}],
  location{locationCity, locationStadium}, lastUpdateDateTime
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.timeutil import parse_api_dt

# OpenLigaDB legt das "Halbzeit"-Ergebnis schon beim Anpfiff mit 0:0 an – und pflegt es live oft
# gar nicht (bleibt 0:0, bis das Spiel längst vorbei ist). Eine Live-Minute gibt es nicht →
# Halbzeit über die Zeit; der Pausenstand wird aus Toren + live mitgeschriebenem Stand bestimmt.
HALFTIME_AFTER = timedelta(minutes=50)    # 45' + Nachspielzeit + verspäteter Anstoß
HALFTIME_LATEST = timedelta(minutes=75)   # danach läuft die 2. Hälfte längst → nicht mehr posten
# Bis hierhin ist Pause (2. Hälfte frühestens ~62' nach Anstoß) → Live-Stand == Pausenstand
HALFTIME_CAPTURE_UNTIL = timedelta(minutes=60)
FIRST_HALF_LAST_MINUTE = 45               # OpenLigaDB führt Nachspielzeit der 1. HZ als 45'

HALFTIME_TYPE = 1
FINAL_TYPE = 2
EXTRA_TIME_TYPE = 4
PENALTY_TYPE = 5
CUP_SHORTCUTS = {"dfb", "dfbf"}


@dataclass
class GoalEvent:
    home: int
    away: int
    side: str | None = None  # "home" | "away" | None (unbekannt)
    minute: int | None = None
    scorer: str | None = None
    penalty: bool = False
    own_goal: bool = False
    overtime: bool = False
    goal_id: int | None = None
    synthetic: bool = False  # nur aus Spielstand abgeleitet, noch ohne Tor-Details
    assist: str | None = None          # Torvorlage (nur API-Football)
    minute_extra: int | None = None    # Nachspielzeit-Minute (API-Football: 45+2 → minute 45, extra 2)

    @property
    def score_key(self) -> str:
        return f"{self.home}-{self.away}"

    @property
    def total(self) -> int:
        return self.home + self.away

    @property
    def minute_label(self) -> str:
        if self.minute is None:
            return "–"
        if self.minute_extra:
            return f"{self.minute}+{self.minute_extra}'"
        if self.minute > 90 and not self.overtime:
            return f"90+{self.minute - 90}'"
        return f"{self.minute}'"

    @property
    def tags(self) -> str:
        t = []
        if self.penalty:
            t.append("Elfmeter")
        if self.own_goal:
            t.append("Eigentor")
        if self.overtime:
            t.append("Verlängerung")
        return f" ({', '.join(t)})" if t else ""


@dataclass
class TeamInfo:
    id: int
    name: str
    short: str | None = None
    icon_url: str | None = None


@dataclass
class LiveInfo:
    """Echter Live-Status aus API-Football (OpenLigaDB kennt keine Spieluhr)."""
    status: str                    # NS, 1H, HT, 2H, ET, BT, P, FT, AET, PEN …
    elapsed: int | None = None
    extra: int | None = None
    clock: str = ""                # "67'", "45+2'", "HZ", "Ende"
    fixture: object = None         # AfFixture, Heim/Gast wie in OpenLigaDB ausgerichtet
    fetched_at: datetime | None = None

    @property
    def started(self) -> bool:
        return self.status not in ("NS", "TBD", "PST", "CANC", "ABD")

    @property
    def halftime_reached(self) -> bool:
        return self.status in ("HT", "2H", "ET", "BT", "P", "FT", "AET", "PEN")

    @property
    def minute(self) -> int | None:
        if self.elapsed is None:
            return None
        return self.elapsed + (self.extra or 0)


@dataclass
class MatchSnapshot:
    match_id: int
    league: str
    season: int
    matchday: int
    group_name: str | None
    kickoff_utc: datetime | None
    home: TeamInfo
    away: TeamInfo
    finished: bool
    score: tuple[int, int]
    has_score_data: bool
    halftime: tuple[int, int] | None
    goals: list[GoalEvent] = field(default_factory=list)
    extra_time: bool = False                      # Spiel ging in die Verlängerung
    penalties: tuple[int, int] | None = None      # Ergebnis Elfmeterschießen
    stadium: str | None = None
    city: str | None = None
    viewers: int | None = None
    last_update: datetime | None = None
    raw: dict = field(default_factory=dict)
    live: LiveInfo | None = None                  # gesetzt, wenn API-Football Daten liefert


def _int(v) -> int | None:
    try:
        return int(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def _result(raw: dict, type_id: int) -> tuple[int, int] | None:
    for r in raw.get("matchResults") or []:
        is_type = r.get("resultTypeID") == type_id
        name = (r.get("resultName") or "").lower()
        if not is_type and type_id == HALFTIME_TYPE and "halbzeit" in name:
            is_type = True
        if is_type:
            h, a = _int(r.get("pointsTeam1")), _int(r.get("pointsTeam2"))
            if h is not None and a is not None:
                return h, a
    return None


def halftime_result(raw: dict) -> tuple[int, int] | None:
    """Pausenstand: API-Wert und aus den Toren abgeleiteter Stand, der plausiblere gewinnt."""
    return merge_halftime(_result(raw, HALFTIME_TYPE), halftime_from_goals(raw), score=current_score(raw)[0])


def halftime_from_goals(raw: dict) -> tuple[int, int] | None:
    """Stand nach dem letzten Tor bis zur 45. Minute. None, wenn es dafür keine Tor-Minuten gibt."""
    goals = _sorted_goals(raw)
    if not goals:
        return None
    best: tuple[int, int] = (0, 0)
    for g in goals:
        minute = _int(g.get("matchMinute"))
        if minute is None:
            return None  # Minute fehlt → Zuordnung zur Halbzeit unklar
        if minute <= FIRST_HALF_LAST_MINUTE and not g.get("isOvertime"):
            h, a = _int(g["scoreTeam1"]), _int(g["scoreTeam2"])
            if h + a > sum(best):
                best = (h, a)
    return best


def merge_halftime(*cands: tuple[int, int] | None, score: tuple[int, int] | None = None) -> tuple[int, int] | None:
    """Mehrere Quellen für den Pausenstand zusammenführen.

    Tore verschwinden nicht → der Kandidat mit den meisten Toren gewinnt (bei Gleichstand der erste),
    solange er nicht über dem aktuellen Spielstand liegt (VAR-Korrektur / Datenmüll).
    """
    present = [c for c in cands if c is not None]
    if not present:
        return None
    valid = [c for c in present if score is None or (c[0] <= score[0] and c[1] <= score[1])]
    if not valid:
        return present[0]
    best = valid[0]
    for c in valid[1:]:
        if sum(c) > sum(best):
            best = c
    return best


def final_result(raw: dict) -> tuple[int, int] | None:
    """Endstand aus dem Spiel (nach Verlängerung, falls es eine gab – ohne Elfmeterschießen)."""
    return _result(raw, EXTRA_TIME_TYPE) or _result(raw, FINAL_TYPE)


def penalty_result(raw: dict) -> tuple[int, int] | None:
    return _result(raw, PENALTY_TYPE)


def _is_shootout_goal(raw: dict, g: dict) -> bool:
    """Elfmeterschießen-'Tore' stehen in goals[] mit laufendem Zähler, ohne Minute.
    Sie zählen nicht zum Spielstand."""
    if not g.get("isPenalty") or _int(g.get("matchMinute")) is not None:
        return False
    cup = (raw.get("leagueShortcut") or "").lower() in CUP_SHORTCUTS
    return cup or penalty_result(raw) is not None


def _sorted_goals(raw: dict) -> list[dict]:
    goals = [g for g in (raw.get("goals") or []) if _int(g.get("scoreTeam1")) is not None
             and _int(g.get("scoreTeam2")) is not None and not _is_shootout_goal(raw, g)]
    return sorted(
        goals,
        key=lambda g: (
            _int(g["scoreTeam1"]) + _int(g["scoreTeam2"]),
            _int(g.get("matchMinute")) if _int(g.get("matchMinute")) is not None else 999,
            _int(g.get("goalID")) or 0,
        ),
    )


def current_score(raw: dict) -> tuple[tuple[int, int], bool]:
    """(Spielstand, ob überhaupt Daten vorliegen).

    Bei beendeten Spielen ist das Endergebnis maßgeblich. Live wird der Stand mit
    den meisten Toren genommen (Tore werden manchmal vor/nach dem Ergebnis gepflegt).
    """
    final = final_result(raw)
    if raw.get("matchIsFinished") and final:
        return final, True

    candidates: list[tuple[int, int]] = []
    goals = _sorted_goals(raw)
    if goals:
        last = goals[-1]
        candidates.append((_int(last["scoreTeam1"]), _int(last["scoreTeam2"])))
    if final:
        candidates.append(final)
    ht = _result(raw, HALFTIME_TYPE)
    if ht:
        candidates.append(ht)
    if not candidates:
        return (0, 0), False
    # stabil: bei Gleichstand gewinnt die erste Quelle (Tore vor Ergebnis)
    best = candidates[0]
    for c in candidates[1:]:
        if sum(c) > sum(best):
            best = c
    return best, True


def goal_events(raw: dict) -> list[GoalEvent]:
    """Alle Tore chronologisch, inkl. Seite (wer hat getroffen).

    Ist der Spielstand höher als die erfassten Tore, wird ein 'synthetisches' Tor
    angehängt – so wird das Tor sofort gemeldet und später mit Schütze ergänzt.
    """
    events: list[GoalEvent] = []
    by_score: dict[tuple[int, int], GoalEvent] = {}
    prev = (0, 0)
    for g in _sorted_goals(raw):
        h, a = _int(g["scoreTeam1"]), _int(g["scoreTeam2"])
        if (h, a) == prev and not events:
            continue  # 0:0-"Tor" o.ä. Datenmüll
        side = None
        if h == prev[0] + 1 and a == prev[1]:
            side = "home"
        elif a == prev[1] + 1 and h == prev[0]:
            side = "away"
        scorer = (g.get("goalGetterName") or "").strip() or None
        ev = GoalEvent(
            home=h,
            away=a,
            side=side,
            minute=_int(g.get("matchMinute")),
            scorer=scorer,
            penalty=bool(g.get("isPenalty")),
            own_goal=bool(g.get("isOwnGoal")),
            overtime=bool(g.get("isOvertime")),
            goal_id=_int(g.get("goalID")),
        )
        existing = by_score.get((h, a))
        if existing:  # doppelt erfasst: Version mit mehr Infos behalten
            if not existing.scorer and ev.scorer:
                existing.scorer, existing.minute = ev.scorer, ev.minute or existing.minute
                existing.penalty, existing.own_goal = ev.penalty, ev.own_goal
            continue
        by_score[(h, a)] = ev
        events.append(ev)
        prev = (h, a)

    (sh, sa), has = current_score(raw)
    if has and sh + sa > sum(prev) and sh >= prev[0] and sa >= prev[1]:
        side = None
        if sh > prev[0] and sa == prev[1]:
            side = "home"
        elif sa > prev[1] and sh == prev[0]:
            side = "away"
        # Mehrere fehlende Tore einer Seite: Zwischenstände einzeln melden
        if side == "home":
            for h in range(prev[0] + 1, sh + 1):
                events.append(GoalEvent(home=h, away=sa, side="home", synthetic=True))
        elif side == "away":
            for a in range(prev[1] + 1, sa + 1):
                events.append(GoalEvent(home=sh, away=a, side="away", synthetic=True))
        else:
            events.append(GoalEvent(home=sh, away=sa, side=None, synthetic=True))
    return events


def halftime_reached(snap: MatchSnapshot, now: datetime) -> bool:
    """Ist die 1. Hälfte vorbei? Erst dann ist `snap.halftime` der echte Pausenstand."""
    if snap.live is not None and snap.live.started:  # echte Spieluhr statt Schätzung
        return snap.live.halftime_reached and snap.halftime is not None
    if snap.finished:
        return snap.halftime is not None
    if snap.halftime is None or not snap.kickoff_utc:
        return False
    return now - snap.kickoff_utc >= HALFTIME_AFTER


def halftime_postable(snap: MatchSnapshot, now: datetime) -> bool:
    """Halbzeit-Nachricht jetzt sinnvoll? (nicht zu früh, nicht mitten in der 2. Hälfte)"""
    if snap.finished or not halftime_reached(snap, now):
        return False
    if snap.live is not None and snap.live.started:
        # Pause läuft, oder die 2. Hälfte ist gerade erst angepfiffen (Bot kam kurz nach dem Pfiff dran)
        return snap.live.status == "HT" or (snap.live.status == "2H" and (snap.live.elapsed or 46) <= 52)
    return now - snap.kickoff_utc <= HALFTIME_LATEST


def parse_match(raw: dict, league_fallback: str | None = None, season_fallback: int | None = None) -> MatchSnapshot | None:
    mid = _int(raw.get("matchID"))
    t1, t2 = raw.get("team1") or {}, raw.get("team2") or {}
    hid, aid = _int(t1.get("teamId")), _int(t2.get("teamId"))
    if not mid or not hid or not aid:
        return None
    group = raw.get("group") or {}
    loc = raw.get("location") or {}
    score, has = current_score(raw)
    return MatchSnapshot(
        match_id=mid,
        league=(raw.get("leagueShortcut") or league_fallback or "").lower(),
        season=_int(raw.get("leagueSeason")) or season_fallback or 0,
        matchday=_int(group.get("groupOrderID")) or 0,
        group_name=group.get("groupName"),
        kickoff_utc=parse_api_dt(raw.get("matchDateTimeUTC")),
        home=TeamInfo(hid, t1.get("teamName") or "Heim", t1.get("shortName"), t1.get("teamIconUrl")),
        away=TeamInfo(aid, t2.get("teamName") or "Gast", t2.get("shortName"), t2.get("teamIconUrl")),
        finished=bool(raw.get("matchIsFinished")),
        score=score,
        has_score_data=has,
        halftime=halftime_result(raw),
        goals=goal_events(raw),
        extra_time=_result(raw, EXTRA_TIME_TYPE) is not None
        or any(bool(g.get("isOvertime")) for g in _sorted_goals(raw)),
        penalties=penalty_result(raw),
        stadium=loc.get("locationStadium"),
        city=loc.get("locationCity"),
        viewers=_int(raw.get("numberOfViewers")),
        last_update=parse_api_dt(raw.get("lastUpdateDateTime"), assume_utc=False),  # Ortszeit
        raw=raw,
    )
