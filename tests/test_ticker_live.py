"""Ticker mit API-Football: ganzer Spieltag durch den echten Ticker (Fake-DB, Fake-API, Fake-Discord)."""
from __future__ import annotations

import copy
from datetime import timedelta

import pytest

from app.apifootball.demo import demo_raw
from app.apifootball.service import AfService
from app.config import settings
from tests.fixtures import clone, goal, match, result
from tests.test_apifootball import FakeAfClient
from tests.test_match_channels import FakeChannels
from tests.test_ticker import KO, env, run  # noqa: F401  (Fixture wiederverwenden)

FID = 990001
CONF, MCH = 100, 501


class FakeNotifier:
    def __init__(self):
        self.calls: list[tuple[str, str, str]] = []
        self.seen: set[str] = set()

    async def has_subscribers(self, team_ids):
        return True

    async def publish(self, key, snap, kind, content, build):
        if key in self.seen:
            return 0
        self.seen.add(key)
        res = build()
        if hasattr(res, "__await__"):
            res = await res
        self.calls.append((key, kind, content))
        return 1


@pytest.fixture
def live(env, monkeypatch):
    monkeypatch.setattr(settings, "api_football_poll_seconds", 15)
    monkeypatch.setattr(settings, "api_football_lineup_minutes", 75)
    monkeypatch.setattr(settings, "api_football_preview_hours", 3)
    monkeypatch.setattr(settings, "discord_ticker_channel_id", CONF)
    c = FakeAfClient()
    svc = AfService(c)
    svc._loaded = True

    async def nosave(*a):
        pass

    svc._save = nosave
    raw = demo_raw(fixture_id=FID, kickoff=KO, status="NS", elapsed=None, home=(157, "Bayern München"),
                   away=(165, "Borussia Dortmund"))
    c.league_fixtures = [raw]
    c.raws[FID] = raw
    a = match(70001, 40, 7, KO)
    env.api.set(clone(a))
    notifier = FakeNotifier()
    t = env.make()
    t.af, t.notifier, t.channels = svc, notifier, FakeChannels({70001: MCH})

    def set_af(status, elapsed, **kw):
        c.raws[FID] = demo_raw(fixture_id=FID, kickoff=KO, status=status, elapsed=elapsed,
                               home=(157, "Bayern München"), away=(165, "Borussia Dortmund"), **kw)

    env.t, env.c, env.svc, env.notifier, env.set_af, env.match = t, c, svc, notifier, set_af, a
    return env


def sent_to(pub, ch, start=0):
    return [(e, f) for (c, e), f in list(zip(pub.sent, pub.files))[start:] if c == ch]


def titles(pub, ch, start=0):
    return [e.title for e, _ in sent_to(pub, ch, start)]


def contents(pub):
    return pub.contents


@pytest.fixture(autouse=True)
def capture_content(monkeypatch):
    """FakePub merkt sich zusätzlich die Push-Zeile (content)."""
    from tests import test_ticker

    orig = test_ticker.FakePub.send

    async def send(self, ch, embed, file=None, content=None):
        self.__dict__.setdefault("contents", [])
        msg = await orig(self, ch, embed, file, content)
        if msg:
            self.contents.append((ch, content))
        return msg

    monkeypatch.setattr(test_ticker.FakePub, "send", send)


def test_full_live_match_with_api_football(live):
    t, pub, store, svc = live.t, live.pub, live.store, live.svc

    # 2:30 h vorher: Zuordnung + Vorbericht im Spiel-Channel (+ Abo-DM)
    run(t, store, KO - timedelta(minutes=150))
    assert svc.map == {70001: (FID, False)}
    assert titles(pub, MCH) == ["🗞 Vorbericht: FC Bayern München – Borussia Dortmund"]
    assert ("pv:70001", "preview") in [(k, kd) for k, kd, _ in live.notifier.calls]

    # 70 Min. vorher: Aufstellung (Bild) im Spiel-Channel, nicht in der Konferenz
    run(t, store, KO - timedelta(minutes=70))
    lu = [(e, f) for e, f in sent_to(pub, MCH) if e.title.startswith("📋")]
    assert len(lu) == 1 and lu[0][1] is not None and lu[0][1].filename.startswith("aufstellung_")
    assert not any(x.startswith("📋") for x in titles(pub, CONF))

    # Anstoßzeit, API sagt noch "NS" → kein Anpfiff-Post (Anstoß verzögert)
    n = len(pub.sent)
    run(t, store, KO + timedelta(minutes=2))
    assert not any(x.startswith("🟢 Anpfiff") for x in titles(pub, CONF, n))

    # Anpfiff (verspätet um 2 Min.)
    live.set_af("1H", 1)
    run(t, store, KO + timedelta(minutes=3))
    assert titles(pub, CONF, n)[0].startswith("🟢 Anpfiff:") and titles(pub, MCH, n)[0].startswith("🟢 Anpfiff:")

    # 1. Halbzeit (31'): Tor mit Vorlage, Gelb nur im Spiel-Channel, VAR in beiden
    live.set_af("1H", 31)
    run(t, store, KO + timedelta(minutes=33))
    conf = titles(pub, CONF, n)
    assert any(x.startswith("⚽ TOOOR für FC Bayern München") for x in conf)
    assert any(x.startswith("📺 VAR") for x in conf) and not any(x.startswith("🟨") for x in conf)
    mch = titles(pub, MCH, n)
    assert any(x.startswith("🟨 Gelbe Karte – E. Can") for x in mch)
    # Zwischenbilanz 30' kommt, 15' ist zu lange her (Sprung im Test) → still übersprungen
    assert any(x.startswith("📊 30. Minute") for x in mch) and not any(x.startswith("📊 15. Minute") for x in mch)
    goal_post = next(e for e, _ in sent_to(pub, CONF, n) if e.title.startswith("⚽"))
    assert "Vorlage" in str(goal_post.fields) or "Vorlage" in (goal_post.description or "")
    assert all(c is None for _, c in pub.contents)                 # PUSH_CONTENT aus → kein Extra-Text
    assert goal_post.title.endswith("1:0 – H. Kane (12')")         # Titel = Push-Text
    dm = next(c for k, _, c in live.notifier.calls if k == "goal:70001:1-0")
    assert dm.startswith("⚽ TOR für") and "H. Kane" in dm and "12'" in dm
    assert ("goal:70001:1-0", "goal") in [(k, kd) for k, kd, _ in live.notifier.calls]

    # gleicher Stand nochmal → keine Duplikate
    n = len(pub.sent)
    run(t, store, KO + timedelta(minutes=33, seconds=20))
    assert [x for x in titles(pub, CONF, n) + titles(pub, MCH, n) if not x.startswith("📡")] == []

    # Halbzeitpfiff (echter Status, nicht geschätzt) mit Statistik
    live.set_af("HT", 45)
    run(t, store, KO + timedelta(minutes=48))
    ht = [e for e, _ in sent_to(pub, MCH, n) if e.title.startswith("⏸ Halbzeit")]
    assert len(ht) == 1 and any(f.name == "📊 Statistik" for f in ht[0].fields)
    assert any(x.startswith("⏸ Halbzeit") for x in titles(pub, CONF, n))

    # 2. Halbzeit bis 81': Tor, Doppelwechsel als EIN Post, Gelb-Rot in beiden, Schlussphase
    n = len(pub.sent)
    live.set_af("2H", 81)
    run(t, store, KO + timedelta(minutes=98))
    mch, conf = titles(pub, MCH, n), titles(pub, CONF, n)
    assert sum(1 for x in mch if x.startswith("🔁 Doppelwechsel bei Borussia Dortmund")) == 1
    assert sum(1 for x in mch if x.startswith("🔁 Wechsel bei FC Bayern München")) == 1
    assert any(x.startswith("🟨🟥 Gelb-Rot!") for x in conf) and any(x.startswith("🟨🟥 Gelb-Rot!") for x in mch)
    assert any(x.startswith("❌ Elfmeter verschossen") for x in conf)
    assert any(x.startswith("⏳ Noch 10 Minuten") for x in mch)
    assert ("x:70001:card:yellow_red:away:71:0:0", "red") in [(k, kd) for k, kd, _ in live.notifier.calls]
    # Zwischenbilanz 60' und 75' wurden nachgeholt (≤ 6 Min. zu spät) bzw. still markiert (zu spät)
    assert any(x.startswith("📊 75. Minute") for x in mch) and not any(x.startswith("📊 60. Minute") for x in mch)

    # Abpfiff: Statistik + Spieler des Spiels im Spiel-Channel
    n = len(pub.sent)
    live.set_af("FT", 90)
    run(t, store, KO + timedelta(minutes=115))
    ft = [e for e, _ in sent_to(pub, MCH, n) if e.title.startswith("🏁")]
    assert len(ft) == 1
    names = [f.name for f in ft[0].fields]
    assert "📊 Statistik" in names and "⭐ Spieler des Spiels" in names and "🅰️ Vorlagen" in names
    ft_conf = [e for e, _ in sent_to(pub, CONF, n) if e.title.startswith("🏁")]
    assert len(ft_conf) == 1 and "3 : 1" in ft_conf[0].description
    assert ("ft:70001", "ft") in [(k, kd) for k, kd, _ in live.notifier.calls]

    # Neustart: neuer Ticker → nichts doppelt
    n = len(pub.sent)
    t2 = live.make()
    t2.af, t2.notifier, t2.channels = svc, live.notifier, FakeChannels({70001: MCH})
    run(t2, store, KO + timedelta(minutes=117))
    assert [x for x in titles(pub, CONF, n) + titles(pub, MCH, n) if not x.startswith("📡")] == []


def test_api_outage_falls_back_to_openligadb_without_corrections(live):
    t, pub, store = live.t, live.pub, live.store
    run(t, store, KO - timedelta(minutes=150))
    live.set_af("1H", 1)
    run(t, store, KO + timedelta(minutes=1))
    live.set_af("1H", 20)
    run(t, store, KO + timedelta(minutes=20))
    assert any(x.startswith("⚽") for x in titles(pub, CONF))      # 1:0 von API-Football

    # API fällt aus, OpenLigaDB holt auf und hat sogar mehr Tore → OpenLigaDB übernimmt, keine Korrektur
    live.c.raws.clear()
    a = live.match
    a["goals"] = [goal(1, 1, 0, 12, "Kane"), goal(2, 1, 1, 38, "Guirassy")]
    a["matchResults"] = [result(1, 1, 1)]
    live.api.set(clone(a))
    run(t, store, KO + timedelta(minutes=41))
    ts = titles(pub, CONF)
    assert not any(x.startswith("⚠️ Korrektur") for x in ts)
    assert sum(1 for x in ts if x.startswith("⚽")) == 2


def test_late_join_marks_live_events_silently(live):
    t, pub, store = live.t, live.pub, live.store
    live.set_af("2H", 72)
    run(t, store, KO + timedelta(minutes=90))  # Bot startet erst in der 72. Minute
    conf, mch = titles(pub, CONF), titles(pub, MCH)
    assert conf[0].startswith("📡 Live dabei") and mch[0].startswith("📡 Live dabei")
    assert not any(x.startswith(("🟨", "🔁", "📺", "📊 ")) for x in conf + mch)
    n = len(pub.sent)
    run(t, store, KO + timedelta(minutes=90, seconds=20))
    assert [x for x in titles(pub, CONF, n) + titles(pub, MCH, n) if not x.startswith("📡")] == []
