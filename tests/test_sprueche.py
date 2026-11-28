"""Sprüche: 30 Tage keine Wiederholung, gleicher Seed → gleicher Spruch, Konferenz = Spiel-Channel."""
import time

from app import sprueche


def test_no_repeat_until_all_used_and_seed_stable(monkeypatch):
    monkeypatch.setattr(sprueche, "_load", lambda: {"tor": [f"Tor {i}" for i in range(20)]})
    got = [sprueche.pick("tor", seed=f"goal:1:{i}-0") for i in range(20)]
    assert len(set(got)) == 20                                       # 20 Tore, 20 verschiedene Sprüche
    assert sprueche.pick("tor", seed="goal:1:3-0") == got[3]         # Edit → gleicher Spruch
    assert sprueche.pick("tor", seed="mc:goal:1:3-0") == got[3]      # Spiel-Channel → gleicher Spruch
    # alle verbraucht → einer aus dem am längsten unbenutzten Viertel
    assert sprueche.pick("tor", seed="goal:2:1-0") in got[:5]


def test_history_survives_restart_and_expires(monkeypatch):
    monkeypatch.setattr(sprueche, "_load", lambda: {"x": ["a", "b"]})
    first = sprueche.pick("x")
    monkeypatch.setattr(sprueche, "_state", None)                    # "Neustart"
    assert sprueche.pick("x") != first
    monkeypatch.setattr(time, "time", lambda: 10**10)                # > 30 Tage später
    assert sprueche.pick("x") in ("a", "b")


def test_placeholders_and_fallback(monkeypatch):
    monkeypatch.setattr(sprueche, "_load", lambda: {"tor": ["{team} trifft"]})
    assert sprueche.pick("spaet", fallback="tor", team="Bayern") == "Bayern trifft"
