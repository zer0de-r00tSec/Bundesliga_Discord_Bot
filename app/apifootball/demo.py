"""Beispiel-Fixture im Format von API-Football – für /test_live (Vorschau aller neuen Posts ohne API-Key)
und für die Tests. Namen und Zahlen sind ausgedacht, das Format entspricht der echten API."""
from __future__ import annotations

from datetime import datetime

HOME_XI = [  # 4-2-3-1
    ("M. Neuer", 1, "G", "1:1"),
    ("K. Laimer", 27, "D", "2:4"), ("D. Upamecano", 2, "D", "2:3"), ("Kim Min-Jae", 3, "D", "2:2"),
    ("A. Davies", 19, "D", "2:1"),
    ("J. Kimmich", 6, "M", "3:2"), ("L. Goretzka", 8, "M", "3:1"),
    ("M. Olise", 17, "M", "4:3"), ("J. Musiala", 42, "M", "4:2"), ("L. Díaz", 14, "M", "4:1"),
    ("H. Kane", 9, "F", "5:1"),
]
AWAY_XI = [  # 4-3-3
    ("G. Kobel", 1, "G", "1:1"),
    ("J. Ryerson", 26, "D", "2:4"), ("W. Anton", 4, "D", "2:3"), ("N. Schlotterbeck", 4, "D", "2:2"),
    ("R. Bensebaini", 5, "D", "2:1"),
    ("E. Can", 23, "M", "3:3"), ("P. Groß", 13, "M", "3:2"), ("F. Nmecha", 8, "M", "3:1"),
    ("K. Adeyemi", 27, "F", "4:3"), ("S. Guirassy", 9, "F", "4:2"), ("M. Beier", 14, "F", "4:1"),
]
HOME_BENCH = [("S. Ulreich", 26, "G"), ("S. Boey", 23, "D"), ("L. Karl", 45, "M"), ("S. Gnabry", 7, "F"),
              ("N. Jackson", 11, "F")]
AWAY_BENCH = [("A. Meyer", 33, "G"), ("Y. Couto", 20, "D"), ("J. Brandt", 10, "M"), ("C. Chukwuemeka", 17, "M"),
              ("S. Silva", 21, "F")]


def _team(tid, name):
    return {"id": tid, "name": name, "logo": f"https://media.api-sports.io/football/teams/{tid}.png"}


def _ev(minute, team, player, kind, detail, assist=None, extra=None, comments=None):
    return {"time": {"elapsed": minute, "extra": extra}, "team": team, "player": {"id": None, "name": player},
            "assist": {"id": None, "name": assist}, "type": kind, "detail": detail, "comments": comments}


def _xi(rows, grid=True):
    return [{"player": {"id": i, "name": n, "number": num, "pos": pos, "grid": g if grid else None}}
            for i, (n, num, pos, g) in enumerate(rows)]


def _bench(rows):
    return [{"player": {"id": 100 + i, "name": n, "number": num, "pos": pos, "grid": None}}
            for i, (n, num, pos) in enumerate(rows)]


def _stats(team, poss, shots, on, corners, fouls, xg, saves, yellow, red):
    return {"team": team, "statistics": [
        {"type": "Shots on Goal", "value": on}, {"type": "Total Shots", "value": shots},
        {"type": "Fouls", "value": fouls}, {"type": "Corner Kicks", "value": corners},
        {"type": "Offsides", "value": 2}, {"type": "Ball Possession", "value": f"{poss}%"},
        {"type": "Yellow Cards", "value": yellow}, {"type": "Red Cards", "value": red},
        {"type": "Goalkeeper Saves", "value": saves}, {"type": "Passes %", "value": "86%"},
        {"type": "expected_goals", "value": xg},
    ]}


def demo_raw(fixture_id: int = 990001, kickoff: datetime | None = None, home=(157, "Bayern München"),
             away=(165, "Borussia Dortmund"), status: str = "FT", elapsed: int | None = 90,
             grid: bool = True) -> dict:
    """Komplettes Spiel (Stand bei `status`): 3:1 mit Karten, Wechseln, VAR, verschossenem Elfmeter."""
    kickoff = kickoff or datetime(2026, 11, 14, 14, 30)
    th, ta = _team(*home), _team(*away)
    events = [
        _ev(12, th, "H. Kane", "Goal", "Normal Goal", assist="J. Musiala"),
        _ev(23, ta, "E. Can", "Card", "Yellow Card", comments="Foul"),
        _ev(31, ta, "S. Guirassy", "Var", "Goal cancelled"),
        _ev(38, ta, "S. Guirassy", "Goal", "Normal Goal", assist="K. Adeyemi"),
        _ev(45, th, "J. Kimmich", "Card", "Yellow Card", extra=2, comments="Argument"),
        _ev(58, th, "M. Olise", "Goal", "Normal Goal", assist="H. Kane"),
        _ev(61, ta, "F. Nmecha", "subst", "Substitution 1", assist="J. Brandt"),
        _ev(61, ta, "M. Beier", "subst", "Substitution 2", assist="C. Chukwuemeka"),
        _ev(66, th, "L. Díaz", "subst", "Substitution 1", assist="S. Gnabry"),
        _ev(71, ta, "E. Can", "Card", "Red card", comments="Foul"),  # Gelb-Rot = Rot nach Gelb
        _ev(77, ta, "S. Guirassy", "Goal", "Missed Penalty"),
        _ev(90, th, "J. Musiala", "Goal", "Penalty", extra=3),
    ]
    goals_at = {"1H": (1, 0), "HT": (1, 1), "2H": (2, 1), "FT": (3, 1)}
    cut = {"NS": 0, "1H": 31, "HT": 50, "2H": 72}.get(status)
    if status == "NS":
        events = []
    elif cut is not None:
        def minute(e):
            return e["time"]["elapsed"] + (e["time"]["extra"] or 0)
        events = [e for e in events if minute(e) <= (elapsed if status in ("1H", "2H") and elapsed else cut)]
    g = goals_at.get(status, (3, 1)) if status != "NS" else None
    if status in ("1H", "2H"):  # Stand aus den Events
        h = sum(1 for e in events if e["type"] == "Goal" and "Missed" not in e["detail"] and e["team"] is th)
        a = sum(1 for e in events if e["type"] == "Goal" and "Missed" not in e["detail"] and e["team"] is ta)
        g = (h, a)
    stats = []
    if status not in ("NS",):
        f = {"1H": 0.35, "HT": 0.5, "2H": 0.8}.get(status, 1.0)
        stats = [_stats(th, 61, round(17 * f), round(8 * f), round(9 * f), round(10 * f), f"{2.41 * f:.2f}",
                        round(3 * f), 1, 0),
                 _stats(ta, 39, round(8 * f), round(4 * f), round(3 * f), round(14 * f), f"{1.12 * f:.2f}",
                        round(5 * f), 1, 1)]
    ratings = []
    if status == "FT":
        ratings = [
            {"team": th, "players": [
                {"player": {"name": "H. Kane"}, "statistics": [{"games": {"rating": "8.1"}}]},
                {"player": {"name": "J. Musiala"}, "statistics": [{"games": {"rating": "8.6"}}]},
                {"player": {"name": "M. Olise"}, "statistics": [{"games": {"rating": "7.9"}}]}]},
            {"team": ta, "players": [
                {"player": {"name": "S. Guirassy"}, "statistics": [{"games": {"rating": "7.0"}}]},
                {"player": {"name": "G. Kobel"}, "statistics": [{"games": {"rating": "7.4"}}]}]},
        ]
    return {
        "fixture": {"id": fixture_id, "referee": "Felix Zwayer", "timezone": "UTC",
                    "date": kickoff.isoformat() + "+00:00",
                    "venue": {"id": 700, "name": "Allianz Arena", "city": "München"},
                    "status": {"long": status, "short": status, "elapsed": elapsed if status != "NS" else None,
                               "extra": None}},
        "league": {"id": 78, "name": "Bundesliga", "country": "Germany", "season": 2026,
                   "round": "Regular Season - 11"},
        "teams": {"home": th, "away": ta},
        "goals": {"home": g[0] if g else None, "away": g[1] if g else None},
        "score": {"halftime": {"home": 1, "away": 1} if status in ("HT", "2H", "FT") else {"home": None, "away": None},
                  "fulltime": {"home": 3, "away": 1} if status == "FT" else {"home": None, "away": None},
                  "extratime": {"home": None, "away": None}, "penalty": {"home": None, "away": None}},
        "events": events,
        "lineups": [
            {"team": th, "coach": {"name": "V. Kompany"}, "formation": "4-2-3-1",
             "startXI": _xi(HOME_XI, grid), "substitutes": _bench(HOME_BENCH)},
            {"team": ta, "coach": {"name": "N. Kovač"}, "formation": "4-3-3",
             "startXI": _xi(AWAY_XI, grid), "substitutes": _bench(AWAY_BENCH)},
        ],
        "statistics": stats,
        "players": ratings,
    }

