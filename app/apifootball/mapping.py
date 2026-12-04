"""Spiele aus OpenLigaDB den Fixtures von API-Football zuordnen (rein, ohne Netzwerk).

Beide Quellen haben eigene IDs und schreiben Vereinsnamen unterschiedlich
("FC Bayern München" ↔ "Bayern München", "1. FC Köln" ↔ "1. FC Köln", "Bor. Mönchengladbach" …).
Zugeordnet wird über Anstoßzeit (± MAX_KICKOFF_DIFF) + Ähnlichkeit beider Teamnamen.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from difflib import SequenceMatcher

MAX_KICKOFF_DIFF = timedelta(hours=3)
MIN_SCORE = 115          # Summe beider Teamnamen (je 0–100)

_STOP = {
    "fc", "sv", "sc", "vfl", "vfb", "tsg", "tsv", "fsv", "bv", "sg", "spvgg", "ssv", "ev", "e", "v", "1", "de",
    "frauen", "women", "w", "fem", "ii", "u23", "ac", "cf", "club", "1899", "04", "05", "07", "09", "1846",
    "1860", "1896", "1900", "1903", "1904", "1907", "1909", "1910", "1919", "96", "98",
}
_ALIASES = {
    "munich": "munchen", "cologne": "koln", "monchengladbach": "gladbach", "mgladbach": "gladbach",
    "bor": "borussia", "hamburger": "hamburg", "hsv": "hamburg", "nurnberg": "nurnberg",
    "nuremberg": "nurnberg", "dusseldorf": "dusseldorf", "furth": "furth", "pauli": "pauli",
    "kaiserslautern": "kaiserslautern", "lautern": "kaiserslautern",
}


def norm(name: str | None) -> str:
    s = unicodedata.normalize("NFKD", (name or "").lower().replace("ß", "ss"))
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"[^a-z0-9]+", " ", s)
    tokens = [_ALIASES.get(t, t) for t in s.split()]
    tokens = [t for t in tokens if t not in _STOP]
    return " ".join(tokens)


def similarity(a: str | None, b: str | None) -> float:
    """0–100. Robust gegen Präfixe ('FC', '1.') und Zusätze ('Frauen', 'W')."""
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 100.0
    ta, tb = set(na.split()), set(nb.split())
    ratio = SequenceMatcher(None, na, nb).ratio() * 100
    overlap = len(ta & tb) / max(1, min(len(ta), len(tb))) * 100
    # "bayern munchen" vs "bayern": alle Wörter des kürzeren Namens stecken im längeren
    contained = 92.0 if (ta <= tb or tb <= ta) else 0.0
    # nur gemeinsame generische Wörter ("borussia") reichen nicht
    if ta & tb and all(len(t) <= 3 or t in {"borussia", "eintracht", "union", "fortuna", "arminia",
                                              "hertha", "werder", "bayer", "rot", "weiss"} for t in ta & tb):
        overlap *= 0.5
    return max(ratio, overlap * 0.95, contained)


@dataclass
class OlMatch:
    match_id: int
    kickoff_utc: datetime | None
    home: str
    away: str


@dataclass
class AfCandidate:
    fixture_id: int
    kickoff_utc: datetime | None
    home: str
    away: str


@dataclass
class Assignment:
    match_id: int
    fixture_id: int
    swapped: bool      # Heim/Gast in API-Football vertauscht
    score: float


def match_fixtures(ol: list[OlMatch], af: list[AfCandidate]) -> list[Assignment]:
    """Beste eindeutige Zuordnung (gierig nach Punktzahl)."""
    pairs: list[Assignment] = []
    for m in ol:
        for c in af:
            if m.kickoff_utc and c.kickoff_utc and abs(m.kickoff_utc - c.kickoff_utc) > MAX_KICKOFF_DIFF:
                continue
            straight = similarity(m.home, c.home) + similarity(m.away, c.away)
            swapped = similarity(m.home, c.away) + similarity(m.away, c.home)
            best, sw = (straight, False) if straight >= swapped else (swapped, True)
            if m.kickoff_utc and c.kickoff_utc and m.kickoff_utc == c.kickoff_utc:
                best += 5  # exakt gleiche Anstoßzeit = starkes Indiz
            if best >= MIN_SCORE:
                pairs.append(Assignment(m.match_id, c.fixture_id, sw, best))
    pairs.sort(key=lambda p: -p.score)
    used_m, used_f, out = set(), set(), []
    for p in pairs:
        if p.match_id in used_m or p.fixture_id in used_f:
            continue
        used_m.add(p.match_id)
        used_f.add(p.fixture_id)
        out.append(p)
    return out
