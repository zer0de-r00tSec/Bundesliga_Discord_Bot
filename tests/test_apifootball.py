"""API-Football: Parsing, Zuordnung zu OpenLigaDB, Zusammenführen, Ticker-Texte, Abfrage-Plan."""
from __future__ import annotations

import asyncio
import copy
import types
from datetime import datetime, timedelta

import pytest

from app.apifootball import mapping, narrator
from app.apifootball.demo import demo_raw
from app.apifootball.merge import goal_events, merge, orient, prefer_af
from app.apifootball.parse import parse_fixture, parse_round_matchday
from app.apifootball.service import AfService
from app.config import settings
from app.matchdata import halftime_postable, halftime_reached, parse_match
from tests.fixtures import goal, match, result

KO = datetime(2026, 11, 14, 14, 30)


def fx_at(status="FT", elapsed=90, **kw):
    return parse_fixture(demo_raw(kickoff=KO, status=status, elapsed=elapsed, **kw))


# ── Parsing ──────────────────────────────────────────────────────────────────

def test_parse_full_fixture():
    fx = fx_at()
    assert fx.finished and not fx.live and fx.goals == (3, 1) and fx.halftime == (1, 1)
    kinds = [e.kind for e in fx.events]
    assert kinds.count("goal") == 3 and kinds.count("penalty_goal") == 1
    assert kinds.count("yellow") == 2 and kinds.count("yellow_red") == 1 and kinds.count("sub") == 3
    assert kinds.count("var") == 1 and kinds.count("penalty_miss") == 1
    assert fx.has_lineups() and fx.lineups["home"].formation == "4-2-3-1"
    assert fx.stat("home", "Ball Possession") == 61 and fx.stat("away", "expected_goals") == 1.12
    assert fx.ratings[0][1] == "J. Musiala" and fx.ratings[0][0] == "home"
    assert fx.kickoff_utc == KO


def test_minute_labels_and_status():
    assert fx_at("2H", 67).minute_label == "67'"
    assert fx_at("HT", 45).minute_label == "HZ"
    assert fx_at("FT").minute_label == "Ende"
    assert parse_round_matchday("Regular Season - 12") == 12
    assert parse_round_matchday("2nd Round") is None


# ── Tore zusammenführen ──────────────────────────────────────────────────────

def test_goal_events_running_score_assist_and_stoppage_time():
    goals = goal_events(fx_at())
    assert [g.score_key for g in goals] == ["1-0", "1-1", "2-1", "3-1"]
    assert goals[0].scorer == "H. Kane" and goals[0].assist == "J. Musiala"
    assert goals[-1].penalty and goals[-1].minute_label == "90+3'" and goals[-1].assist is None
    assert not any(g.synthetic for g in goals)


def test_goal_cancelled_by_var_is_dropped_and_missing_goal_is_synthetic():
    raw = demo_raw(kickoff=KO, status="2H", elapsed=72)
    raw["goals"] = {"home": 1, "away": 1}          # API: Olise-Tor (58') per VAR zurückgenommen
    goals = goal_events(parse_fixture(raw))
    assert [g.score_key for g in goals] == ["1-0", "1-1"]

    raw["goals"] = {"home": 3, "away": 1}          # Spielstand schneller als die Events
    goals = goal_events(parse_fixture(raw))
    assert goals[-1].score_key == "3-1" and goals[-1].synthetic and goals[-1].side == "home"


def test_own_goal_side_follows_score():
    raw = demo_raw(kickoff=KO, status="1H", elapsed=20)
    raw["events"] = [{"time": {"elapsed": 10, "extra": None}, "team": raw["teams"]["away"],
                      "player": {"name": "W. Anton"}, "assist": {"name": None}, "type": "Goal",
                      "detail": "Own Goal", "comments": None}]
    raw["goals"] = {"home": 1, "away": 0}
    g = goal_events(parse_fixture(raw))
    assert len(g) == 1 and g[0].side == "home" and g[0].own_goal and g[0].scorer == "W. Anton"
    raw["events"][0]["team"] = raw["teams"]["home"]  # andere Lesart der API → trotzdem Heimtor
    g = goal_events(parse_fixture(raw))
    assert g[0].side == "home" and not any(x.synthetic for x in g)


def test_shootout_goals_do_not_count():
    raw = demo_raw(kickoff=KO, status="PEN", elapsed=120)
    raw["events"] = [e for e in raw["events"] if e["type"] != "Goal"][:2] + [
        {"time": {"elapsed": 120, "extra": None}, "team": raw["teams"]["home"], "player": {"name": "X"},
         "assist": {"name": None}, "type": "Goal", "detail": "Penalty", "comments": "Penalty Shootout"}]
    raw["goals"] = {"home": 0, "away": 0}
    raw["score"]["penalty"] = {"home": 4, "away": 3}
    fx = parse_fixture(raw)
    assert goal_events(fx) == [] and fx.penalty == (4, 3)


def test_orient_swaps_everything():
    fx = orient(fx_at(), True)
    assert fx.home.name == "Borussia Dortmund" and fx.goals == (1, 3) and fx.halftime == (1, 1)
    assert fx.lineups["home"].formation == "4-3-3" and fx.stat("away", "Ball Possession") == 61
    assert [g.score_key for g in goal_events(fx)] == ["0-1", "1-1", "1-2", "1-3"]


def _ol_snap(goals=None, results=None, finished=False):
    return parse_match(match(70001, 40, 7, KO, goals=goals, results=results, finished=finished))


def test_merge_uses_api_football_and_real_clock():
    snap = _ol_snap()  # OpenLigaDB weiß noch nichts
    m = merge(snap, fx_at("2H", 61), KO)
    assert m.score == (2, 1) and m.has_score_data and m.live.clock == "61'"
    assert m.halftime == (1, 1) and [g.score_key for g in m.goals] == ["1-0", "1-1", "2-1"]
    assert not m.finished and m.match_id == 70001 and m.home.name == "FC Bayern München"
    now = KO + timedelta(minutes=80)
    assert halftime_reached(m, now) and not halftime_postable(m, now)  # 2. Hälfte läuft schon

    ht = merge(snap, fx_at("HT", 45), KO)
    assert halftime_postable(ht, KO + timedelta(minutes=48))
    assert merge(snap, fx_at("FT"), KO).finished


def test_halftime_not_reached_in_first_half_with_api():
    m = merge(_ol_snap(results=[result(1, 1, 0)]), fx_at("1H", 44), KO)
    assert not halftime_reached(m, KO + timedelta(minutes=55))  # Zeit allein reicht nicht mehr


def test_merge_not_started_keeps_openligadb_but_sets_status():
    m = merge(_ol_snap(), fx_at("NS", None), KO)
    assert m.live.status == "NS" and not m.live.started and m.score == (0, 0)


def test_prefer_af_only_when_fresh_or_not_behind():
    snap = _ol_snap(goals=[goal(1, 1, 0, 12, "Kane"), goal(2, 1, 1, 38, "G")], results=[result(1, 1, 1)])
    old = fx_at("1H", 20)  # API-Stand 1:0, veraltet
    assert prefer_af(snap, old, fresh=True)
    assert not prefer_af(snap, old, fresh=False)


# ── Zuordnung ────────────────────────────────────────────────────────────────

def test_mapping_real_names_same_kickoff():
    ko2 = KO + timedelta(hours=3)
    ol = [
        mapping.OlMatch(1, KO, "Borussia Dortmund", "Borussia Mönchengladbach"),
        mapping.OlMatch(2, KO, "TSG Hoffenheim", "1. FC Heidenheim 1846"),
        mapping.OlMatch(3, KO, "1. FSV Mainz 05", "Bayer 04 Leverkusen"),
        mapping.OlMatch(4, KO, "1. FC Union Berlin", "FC St. Pauli"),
        mapping.OlMatch(5, ko2, "FC Bayern München", "1. FC Köln"),
        mapping.OlMatch(6, KO, "Hamburger SV", "SV Werder Bremen"),
    ]
    af = [
        mapping.AfCandidate(11, KO, "Union Berlin", "FC St. Pauli"),
        mapping.AfCandidate(12, KO, "Borussia Dortmund", "Borussia Mönchengladbach"),
        mapping.AfCandidate(13, KO, "1899 Hoffenheim", "1. FC Heidenheim"),
        mapping.AfCandidate(14, KO, "FSV Mainz 05", "Bayer Leverkusen"),
        mapping.AfCandidate(15, ko2, "Bayern München", "1. FC Köln"),
        mapping.AfCandidate(16, KO, "Hamburger SV", "Werder Bremen"),
        mapping.AfCandidate(17, KO, "Borussia Mönchengladbach", "Borussia Dortmund"),  # Rückspiel-Falle
    ]
    got = {a.match_id: (a.fixture_id, a.swapped) for a in mapping.match_fixtures(ol, af)}
    assert got == {1: (12, False), 2: (13, False), 3: (14, False), 4: (11, False), 5: (15, False), 6: (16, False)}


def test_mapping_detects_swapped_and_women_and_rejects_far_kickoff():
    ol = [mapping.OlMatch(1, KO, "VfL Wolfsburg (Frauen)", "FC Bayern München Frauen"),
          mapping.OlMatch(2, KO, "Eintracht Frankfurt", "SC Freiburg")]
    af = [mapping.AfCandidate(21, KO, "Bayern München W", "Wolfsburg W"),
          mapping.AfCandidate(22, KO + timedelta(days=7), "Eintracht Frankfurt", "SC Freiburg")]
    got = mapping.match_fixtures(ol, af)
    assert [(a.match_id, a.fixture_id, a.swapped) for a in got] == [(1, 21, True)]


# ── Ticker-Texte ─────────────────────────────────────────────────────────────

def test_event_items_cards_subs_var_penalty():
    fx = fx_at()
    items = narrator.event_items(fx, "Bayern", "Dortmund", seed=1)
    kinds = [i.kind for i in items]
    assert kinds.count("yellow") == 2 and kinds.count("yellow_red") == 1 and kinds.count("sub") == 3
    assert kinds.count("var") == 1 and kinds.count("penalty_miss") == 1
    assert len({i.key for i in items}) == len(items)            # Schlüssel eindeutig …
    assert [i.key for i in narrator.event_items(fx, "Bayern", "Dortmund", 2)] == [i.key for i in items]  # … und stabil
    sub = next(i for i in items if i.kind == "sub" and i.side == "home")
    assert sub.player_out == "L. Díaz" and sub.player_in == "S. Gnabry"
    var = next(i for i in items if i.kind == "var")
    assert "aberkannt" in var.title
    gr = next(i for i in items if i.kind == "yellow_red")
    assert gr.minute == "71'" and "E. Can" in gr.title
    k = next(i for i in items if i.kind == "yellow" and i.side == "home")
    assert k.minute == "45+2'"


def test_sub_direction_fixed_when_api_swaps_player_and_assist():
    raw = demo_raw(kickoff=KO)
    for e in raw["events"]:
        if e["type"] == "subst" and e["player"]["name"] == "L. Díaz":
            e["player"]["name"], e["assist"]["name"] = "S. Gnabry", "L. Díaz"
    items = narrator.event_items(parse_fixture(raw), "Bayern", "Dortmund", 1)
    sub = next(i for i in items if i.kind == "sub" and i.side == "home")
    assert sub.player_out == "L. Díaz" and sub.player_in == "S. Gnabry"


def test_stats_table_pulse_final_phase_best_player():
    fx = fx_at()
    t = narrator.stats_table(fx, "Bayern", "Dortmund")
    assert t.startswith("```") and "Ballbesitz" in t and "61%" in t and "xG" in t and "🟥" in t
    p = narrator.pulse(fx_at("2H", 60), 60, "Bayern", "Dortmund", 1)
    assert p and p.key == "pulse:60" and "Ballbesitz" in p.text and "Bayern führt 2:1" in p.title
    assert p.side == "home"  # Bayern klar besser
    assert narrator.final_phase(fx_at("2H", 72), "Bayern", "Dortmund", 1) is None
    f10 = narrator.final_phase(fx_at("2H", 81), "Bayern", "Dortmund", 1)
    assert f10 and f10.key == "final10" and "2:1" in f10.title
    assert narrator.best_player(fx, "Bayern", "Dortmund").startswith("**J. Musiala** (Bayern)")
    assert narrator.stats_table(fx_at("NS", None), "A", "B") is None


def test_pressure_detection_with_gap():
    fx = fx_at("2H", 70)
    hist = [narrator.StatPoint(60, (8, 4)), narrator.StatPoint(63, (9, 4)), narrator.StatPoint(66, (12, 5))]
    state: dict[str, int] = {}
    it = narrator.pressure(hist, fx, "Bayern", "Dortmund", 1, state)
    assert it and it.side == "home" and "4 Schüsse" in it.text and state == {"home": 66}
    hist.append(narrator.StatPoint(68, (15, 5)))
    assert narrator.pressure(hist, fx, "Bayern", "Dortmund", 1, state) is None  # erst nach 15 Min. wieder


# ── Abfrage-Plan ─────────────────────────────────────────────────────────────

class FakeAfClient:
    def __init__(self):
        self.calls: list[tuple] = []
        self.raws: dict[int, dict] = {}
        self.league_fixtures: list[dict] = []
        self.requests_today = 0
        self.remaining_day = None
        self.limit_day = None
        self.last_error = None

    @property
    def budget_left(self):
        return 7000 - self.requests_today

    def low_budget(self, reserve=300):
        return self.budget_left < reserve

    async def fixtures_between(self, league, season, start, end):
        self.calls.append(("between", league, season))
        self.requests_today += 1
        return self.league_fixtures

    async def fixtures_by_ids(self, ids):
        self.calls.append(("ids", tuple(ids)))
        self.requests_today += 1
        return [copy.deepcopy(self.raws[i]) for i in ids if i in self.raws]

    async def injuries(self, fid):
        return [{"team": {"id": 165}, "player": {"name": "N. Süle", "reason": "Knee Injury"}}]

    async def head_to_head(self, a, b, last=5):
        return [demo_raw(fixture_id=5, kickoff=KO - timedelta(days=200))]


def _row(mid, ko, home="FC Bayern München", away="Borussia Dortmund"):
    return types.SimpleNamespace(match_id=mid, league_id="bl1", season=2026, kickoff_utc=ko, is_finished=False,
                                 home_team=types.SimpleNamespace(name=home), away_team=types.SimpleNamespace(name=away))


@pytest.fixture
def svc(monkeypatch):
    monkeypatch.setattr(settings, "api_football_poll_seconds", 15)
    monkeypatch.setattr(settings, "api_football_lineup_minutes", 75)
    c = FakeAfClient()
    s = AfService(c)
    s._loaded = True  # keine DB

    async def nosave(*a):
        pass

    s._save = nosave
    return s, c


def test_service_maps_once_and_polls_on_schedule(svc):
    s, c = svc
    raw = demo_raw(fixture_id=990001, kickoff=KO, status="NS", elapsed=None)
    c.league_fixtures = [raw]
    c.raws[990001] = raw
    rows = [_row(70001, KO)]

    asyncio.run(s.refresh(rows, KO - timedelta(minutes=120)))   # zu früh: nur Zuordnung
    assert s.map == {70001: (990001, False)} and c.calls == [("between", 78, 2026)]

    asyncio.run(s.refresh(rows, KO - timedelta(minutes=70)))    # Aufstellungsfenster
    assert c.calls[-1] == ("ids", (990001,))
    assert s.fixture_for(70001).has_lineups()
    n = len(c.calls)
    asyncio.run(s.refresh(rows, KO - timedelta(minutes=60)))    # Aufstellung da → bis Anpfiff Ruhe
    assert len(c.calls) == n

    c.raws[990001] = demo_raw(fixture_id=990001, kickoff=KO, status="1H", elapsed=3)
    asyncio.run(s.refresh(rows, KO + timedelta(minutes=3)))
    asyncio.run(s.refresh(rows, KO + timedelta(minutes=3, seconds=5)))   # < Intervall → keine Anfrage
    asyncio.run(s.refresh(rows, KO + timedelta(minutes=3, seconds=20)))
    assert [x for x in c.calls if x[0] == "ids"].__len__() == 3

    snap = s.enrich(_ol_snap(), KO + timedelta(minutes=3, seconds=21))
    assert snap.live and snap.live.status == "1H"

    # Abpfiff: noch einmal nach 3 Min., dann Ruhe
    c.raws[990001] = demo_raw(fixture_id=990001, kickoff=KO, status="FT")
    t = KO + timedelta(minutes=110)
    asyncio.run(s.refresh(rows, t))
    calls = len(c.calls)
    asyncio.run(s.refresh(rows, t + timedelta(minutes=1)))
    assert len(c.calls) == calls
    asyncio.run(s.refresh(rows, t + timedelta(minutes=4)))
    assert len(c.calls) == calls + 1
    asyncio.run(s.refresh(rows, t + timedelta(minutes=10)))
    assert len(c.calls) == calls + 1 and 990001 in s.done


def test_service_stale_data_falls_back_to_openligadb(svc):
    s, c = svc
    s.map[70001] = (990001, False)
    s.store(parse_fixture(demo_raw(fixture_id=990001, kickoff=KO, status="1H", elapsed=20)), KO + timedelta(minutes=20))
    ol = _ol_snap(goals=[goal(1, 1, 0, 12, "Kane"), goal(2, 1, 1, 38, "G")], results=[result(1, 1, 1)])
    assert s.enrich(ol, KO + timedelta(minutes=20, seconds=30)).live is not None      # frisch
    assert s.enrich(ol, KO + timedelta(minutes=40)).live is None                      # veraltet + OLDB weiter


def test_service_preview(svc):
    s, c = svc
    s.map[70001] = (990001, False)
    s.store(parse_fixture(demo_raw(fixture_id=990001, kickoff=KO, status="NS", elapsed=None)), KO)
    pv = asyncio.run(s.preview(70001))
    assert pv.injuries == {"away": [("N. Süle", "Knee Injury")]} and len(pv.h2h) == 1


def test_openligadb_faster_goal_wins_then_api_takes_over(svc):
    s, c = svc
    s.map[70001] = (990001, False)
    t0 = KO + timedelta(minutes=40)
    s.store(parse_fixture(demo_raw(fixture_id=990001, kickoff=KO, status="1H", elapsed=20)), t0)  # API: 1:0
    ol = _ol_snap(goals=[goal(1, 1, 0, 12, "Kane"), goal(2, 1, 1, 38, "Guirassy")], results=[result(1, 1, 1)])
    m = s.enrich(ol, t0)
    assert m.score == (1, 1) and [g.score_key for g in m.goals] == ["1-0", "1-1"]
    assert m.goals[0].assist == "J. Musiala" and m.goals[1].scorer == "Guirassy"   # API-Tor + OLDB-Tor
    # API zieht nach → API-Daten (mit Vorlage)
    s.store(parse_fixture(demo_raw(fixture_id=990001, kickoff=KO, status="1H", elapsed=39)), t0 + timedelta(minutes=1))
    m = s.enrich(ol, t0 + timedelta(minutes=1))
    assert m.score == (1, 1) and m.goals[1].assist == "K. Adeyemi"
    # OLDB-Fehler: API bleibt 4 Min. lang bei 1:1 → API gilt
    bad = _ol_snap(goals=[goal(1, 1, 0, 12, "Kane"), goal(2, 1, 1, 38, "G"), goal(3, 2, 1, 40, "X")],
                   results=[result(1, 2, 1)])
    t1 = t0 + timedelta(minutes=2)
    s.store(parse_fixture(demo_raw(fixture_id=990001, kickoff=KO, status="1H", elapsed=41)), t1)
    assert s.enrich(bad, t1).score == (2, 1)
    s.store(parse_fixture(demo_raw(fixture_id=990001, kickoff=KO, status="HT", elapsed=45)), t1 + timedelta(minutes=5))
    assert s.enrich(bad, t1 + timedelta(minutes=5)).score == (1, 1)


def test_replay_slices_real_match():
    from app.apifootball.replay import slice_fixture, stages_for
    raw = demo_raw(kickoff=KO, status="FT")
    st = stages_for(raw)
    assert st[0] == ("NS", None) and ("HT", 45) in st and st[-1] == ("FT", 90) and ("2H", 71) in st
    ns = parse_fixture(slice_fixture(raw, "NS", None))
    assert not ns.started and ns.events == [] and ns.has_lineups() and not ns.stats
    m40 = parse_fixture(slice_fixture(raw, "1H", 40))
    assert m40.goals == (1, 1) and m40.live and m40.stat("home", "Total Shots") == round(17 * 40 / 90)
    ht = parse_fixture(slice_fixture(raw, "HT", 45))
    assert ht.goals == (1, 1) and any(e.extra == 2 for e in ht.events)       # 45+2 gehört zur 1. Hälfte
    m70 = parse_fixture(slice_fixture(raw, "2H", 70))
    assert m70.goals == (2, 1) and not m70.ratings
    assert parse_fixture(slice_fixture(raw, "FT", 90)).goals == (3, 1)


def test_doc_card_values_and_no_livescore_competitions(svc):
    raw = demo_raw(kickoff=KO)
    reds = [e for e in raw["events"] if e["type"] == "Card" and e["detail"] == "Red card"]
    assert reds  # Demo nutzt die Werte aus der Doku
    fx = parse_fixture(raw)
    assert [e.kind for e in fx.events if e.player == "E. Can"] == ["yellow", "yellow_red"]
    raw["events"].append({"time": {"elapsed": 80, "extra": None}, "team": raw["teams"]["home"],
                          "player": {"name": "M. Olise"}, "assist": {"name": None}, "type": "Card",
                          "detail": "Red card", "comments": None})
    olise = [e.kind for e in parse_fixture(raw).events if e.player == "M. Olise" and e.elapsed == 80]
    assert olise == ["red"]   # ohne vorherige Gelbe = glatt Rot

    s, c = svc
    s.map[70001] = (990001, False)
    s.store(parse_fixture(demo_raw(fixture_id=990001, kickoff=KO, status="NS", elapsed=None)), KO + timedelta(minutes=5))
    assert s.enrich(_ol_snap(), KO + timedelta(minutes=5)).live.status == "NS"     # Anstoß verzögert?
    s.store(parse_fixture(demo_raw(fixture_id=990001, kickoff=KO, status="NS", elapsed=None)), KO + timedelta(minutes=20))
    assert s.enrich(_ol_snap(), KO + timedelta(minutes=20)).live is None           # kein Livescore → OpenLigaDB


def test_fixtures_by_ids_free_plan_fallback():
    """Free-Plan lehnt ?ids= ab → einzelne ?id=-Abfragen, danach gar nicht mehr ?ids= versuchen."""
    import httpx
    from app.apifootball.client import ApiFootballClient

    calls = []

    def handler(request):
        params = dict(request.url.params)
        calls.append(params)
        if "ids" in params:
            return httpx.Response(200, json={"errors": {"plan": "Free plans do not have access to the Ids parameter."},
                                             "response": []})
        return httpx.Response(200, json={"errors": [], "response": [{"fixture": {"id": int(params["id"])}}]})

    c = ApiFootballClient("k", transport=httpx.MockTransport(handler))
    assert asyncio.run(c.fixtures_by_ids([5])) == [{"fixture": {"id": 5}}]
    assert calls == [{"id": "5"}]
    calls.clear()
    out = asyncio.run(c.fixtures_by_ids([1, 2]))
    assert [r["fixture"]["id"] for r in out] == [1, 2]
    assert calls == [{"ids": "1-2"}, {"id": "1"}, {"id": "2"}]
    assert c.multi_ids_ok is False and c.last_error is None
    calls.clear()
    asyncio.run(c.fixtures_by_ids([3, 4]))
    assert calls == [{"id": "3"}, {"id": "4"}]
