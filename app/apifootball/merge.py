"""OpenLigaDB-Snapshot + API-Football-Fixture → ein Snapshot mit den besseren Daten (rein, testbar).

OpenLigaDB bleibt das Rückgrat (IDs, Spielplan, Channels, Tabelle). Liefert API-Football ein
zugeordnetes Fixture, kommen Spielstand, Tore (mit Vorlage, Minute inkl. Nachspielzeit),
Halbzeit-/Abpfiff-Status, Verlängerung und Elfmeterschießen von dort – schneller und mit echter Uhr.
Die Tor-Schlüssel bleiben "goal:{id}:{h}-{a}" → Wechsel der Quelle erzeugt keine Duplikate.
"""
from __future__ import annotations

import dataclasses
from datetime import datetime

from app.apifootball.parse import AfEvent, AfFixture
from app.matchdata import GoalEvent, LiveInfo, MatchSnapshot

GOAL_KINDS = ("goal", "own_goal", "penalty_goal")
_FLIP = {"home": "away", "away": "home"}


def _rev(p: tuple[int, int] | None) -> tuple[int, int] | None:
    return (p[1], p[0]) if p else None


def orient(fx: AfFixture, swapped: bool) -> AfFixture:
    """Heim/Gast so drehen, dass sie zu OpenLigaDB passen (selten nötig, z.B. Pokal auf neutralem Platz)."""
    if not swapped:
        return fx
    return dataclasses.replace(
        fx,
        home=fx.away, away=fx.home,
        goals=_rev(fx.goals), halftime=_rev(fx.halftime), fulltime=_rev(fx.fulltime),
        extratime=_rev(fx.extratime), penalty=_rev(fx.penalty),
        events=[dataclasses.replace(e, side=_FLIP.get(e.side, e.side)) for e in fx.events],
        lineups={_FLIP[k]: v for k, v in fx.lineups.items()},
        stats={_FLIP[k]: v for k, v in fx.stats.items()},
        ratings=[(_FLIP.get(s, s), n, r) for s, n, r in fx.ratings],
    )


def _credited_side(e: AfEvent, own_goal_for_team: bool) -> str | None:
    if e.kind != "own_goal":
        return e.side
    # Eigentor: API-Football nennt mal das Team des Spielers, mal das begünstigte Team
    return e.side if own_goal_for_team else _FLIP.get(e.side)


def goal_events(fx: AfFixture) -> list[GoalEvent]:
    """Tore chronologisch mit laufendem Spielstand. Abgeglichen mit fx.goals:
    zu viele Tor-Events (VAR) → die letzten fallen weg, zu wenige → 'synthetisches' Tor (Details folgen)."""
    evs = [e for e in fx.events if e.kind in GOAL_KINDS and not e.shootout and e.side]
    target = fx.goals or (0, 0)

    def counts(og_for_team: bool) -> tuple[int, int]:
        sides = [_credited_side(e, og_for_team) for e in evs]
        return sides.count("home"), sides.count("away")

    og_for_team = counts(False) != target and counts(True) == target
    credited = [(e, _credited_side(e, og_for_team)) for e in evs]

    # VAR / Datenfehler: mehr Tor-Events als Tore → letzte Events der Seite verwerfen
    for side, limit in (("home", target[0]), ("away", target[1])):
        idx = [i for i, (_, s) in enumerate(credited) if s == side]
        for i in reversed(idx[limit:] if len(idx) > limit else []):
            credited.pop(i)

    out: list[GoalEvent] = []
    h = a = 0
    for e, side in credited:
        if side == "home":
            h += 1
        elif side == "away":
            a += 1
        else:
            continue
        out.append(GoalEvent(
            home=h, away=a, side=side, minute=e.elapsed, minute_extra=e.extra,
            scorer=e.player, assist=e.assist if e.kind == "goal" else None,
            penalty=e.kind == "penalty_goal", own_goal=e.kind == "own_goal",
            overtime=(e.elapsed or 0) > 90,
        ))
    # Spielstand schon weiter als die Events → sofort melden, Schütze kommt per Edit
    for side in ("home", "away"):
        while (h if side == "home" else a) < target[0 if side == "home" else 1]:
            if side == "home":
                h += 1
            else:
                a += 1
            out.append(GoalEvent(home=h, away=a, side=side, synthetic=True))
    return out


def merge(snap: MatchSnapshot, fx: AfFixture | None, fetched_at: datetime | None = None) -> MatchSnapshot:
    """Neuer Snapshot. `fx` muss schon mit orient() ausgerichtet sein."""
    if fx is None:
        return snap
    live = LiveInfo(status=fx.status, elapsed=fx.elapsed, extra=fx.extra, clock=fx.minute_label,
                    fixture=fx, fetched_at=fetched_at)
    if not fx.started:  # Anpfiff verzögert / noch nicht angepfiffen / abgesagt
        return dataclasses.replace(snap, live=live)
    goals = goal_events(fx)
    if fx.goals:
        score = fx.goals
    else:
        score = (goals[-1].home, goals[-1].away) if goals else (0, 0)
    halftime = fx.halftime or (fx.goals if fx.status == "HT" else None) or snap.halftime
    extra_time = fx.extratime is not None or fx.status in ("ET", "BT", "P", "AET", "PEN") or snap.extra_time
    return dataclasses.replace(
        snap,
        score=score,
        has_score_data=True,
        goals=goals,
        halftime=halftime if fx.halftime_reached else snap.halftime,
        finished=snap.finished or fx.finished,
        extra_time=extra_time,
        penalties=fx.penalty or snap.penalties,
        stadium=snap.stadium or fx.venue,
        city=snap.city or fx.city,
        live=live,
    )


def prefer_af(snap: MatchSnapshot, fx: AfFixture, fresh: bool) -> bool:
    """Soll das (evtl. ältere) API-Football-Fixture benutzt werden?

    Frisch → immer. Veraltet (API hakt) → nur solange OpenLigaDB nicht schon mehr Tore kennt;
    sonst würde ein Hin- und Herspringen zwischen den Quellen Korrektur-Meldungen auslösen.
    """
    if fresh:
        return True
    af_total = sum(fx.goals) if fx.goals else 0
    return not (snap.has_score_data and sum(snap.score) > af_total)
