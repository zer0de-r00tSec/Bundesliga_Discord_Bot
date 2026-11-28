"""Ein beendetes echtes Spiel von API-Football "nachspielen": Zwischenstände zu beliebigen Minuten erzeugen.

Für /test_live quelle:echt und tools/af_dump – so lässt sich der Ticker mit echten Daten testen,
auch mit dem Free-Plan (der nur ältere Saisons kennt). Ereignisse werden nach Minute gefiltert,
der Spielstand aus den Toren berechnet, Statistiken anteilig hochgerechnet (die API liefert nur Endwerte).
"""
from __future__ import annotations

import copy

GOAL_DETAILS_SCORING = ("normal goal", "own goal", "penalty")


def _minute(e: dict) -> int:
    t = e.get("time") or {}
    return (t.get("elapsed") or 0) + (t.get("extra") or 0)


def _is_shootout(e: dict) -> bool:
    return "shootout" in (e.get("comments") or "").lower()


def _scale(value, frac: float):
    if value is None:
        return None
    s = str(value)
    try:
        if s.endswith("%"):
            return s  # Prozentwerte (Ballbesitz, Passquote) bleiben
        if "." in s:
            return f"{float(s) * frac:.2f}"
        return round(int(s) * frac)
    except ValueError:
        return value


def slice_fixture(raw: dict, status: str, elapsed: int | None) -> dict:
    """Kopie von `raw` (beendetes Spiel), wie sie bei `status`/`elapsed` live ausgesehen hätte."""
    out = copy.deepcopy(raw)
    fx = out.setdefault("fixture", {})
    fx["status"] = {"long": status, "short": status, "elapsed": elapsed if status != "NS" else None, "extra": None}
    if status in ("FT", "AET", "PEN"):
        return out
    cut = {"NS": -1, "HT": 45 + 15}.get(status, elapsed or 0)
    if status == "HT":  # bis Halbzeit inkl. Nachspielzeit der 1. Hälfte
        events = [e for e in raw.get("events") or [] if (e.get("time") or {}).get("elapsed", 0) <= 45]
    else:
        events = [e for e in raw.get("events") or [] if _minute(e) <= cut]
    out["events"] = [] if status == "NS" else events
    home_id = ((raw.get("teams") or {}).get("home") or {}).get("id")

    def scoring(evs) -> list[dict]:
        return [e for e in evs if (e.get("type") or "").lower() == "goal"
                and (e.get("detail") or "").lower() in GOAL_DETAILS_SCORING and not _is_shootout(e)]

    def count(evs, own_for_team: bool) -> tuple[int, int]:
        h = a = 0
        for e in scoring(evs):
            team_home = (e.get("team") or {}).get("id") == home_id
            own = (e.get("detail") or "").lower() == "own goal"
            home_scores = team_home if (not own or own_for_team) else not team_home
            h, a = (h + 1, a) if home_scores else (h, a + 1)
        return h, a

    # Eigentor-Lesart so wählen, dass sie beim Endstand stimmt
    final = raw.get("goals") or {}
    target = (final.get("home"), final.get("away"))
    all_events = raw.get("events") or []
    own_for_team = count(all_events, True) == target and count(all_events, False) != target
    h, a = count(out["events"], own_for_team)
    out["goals"] = {"home": None, "away": None} if status == "NS" else {"home": h, "away": a}
    score = out.setdefault("score", {})
    if status in ("NS", "1H"):
        score["halftime"] = {"home": None, "away": None}
    score["fulltime"] = {"home": None, "away": None}
    score["extratime"] = {"home": None, "away": None}
    score["penalty"] = {"home": None, "away": None}
    frac = 0 if status == "NS" else min(1.0, max(0.05, (elapsed or 45) / 90))
    if status == "NS":
        out["statistics"] = []
    else:
        for block in out.get("statistics") or []:
            for st in block.get("statistics") or []:
                st["value"] = _scale(st.get("value"), frac)
    out["players"] = []  # Noten gibt es erst am Ende
    return out


def stages_for(raw: dict) -> list[tuple[str, int | None]]:
    """Sinnvolle Haltepunkte: Anstoß, jede Ereignis-Minute, Zwischenbilanzen, Halbzeit, Schluss."""
    minutes = sorted({_minute(e) for e in raw.get("events") or [] if not _is_shootout(e)})
    first = [m for m in minutes if m <= 45]
    second = [m for m in minutes if 45 < m <= 90]
    out: list[tuple[str, int | None]] = [("NS", None), ("1H", 1)]
    out += [("1H", m) for m in sorted(set(first) | {15, 30})]
    out.append(("HT", 45))
    out += [("2H", m) for m in sorted(set(second) | {60, 75, 81})]
    out.append(("FT", 90))
    return out
