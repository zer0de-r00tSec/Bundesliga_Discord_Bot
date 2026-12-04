"""Zufällige Sprüche aus app/assets/sprueche.yaml.

- Datei wird bei jeder Änderung automatisch neu geladen (kein Neustart nötig).
- Platzhalter: {team} {gegner} {heim} {gast} {sieger} {verlierer} {name} {stand} {minute} {n}
  Unbekannte Platzhalter bleiben einfach stehen, kaputte Zeilen werfen keinen Fehler.
- seed: gleicher Seed → gleicher Spruch (wichtig, wenn eine Tor-Nachricht später editiert wird).
  Konferenz und Spiel-Channel bekommen für dasselbe Ereignis denselben Spruch ("mc:"-Präfix zählt nicht).
- Keine Wiederholung: Ein Spruch wird erst nach SPERRE_TAGE (30) Tagen wieder benutzt. Sind in einer
  Kategorie alle gesperrt, kommt einer der am längsten nicht benutzten. Der Verlauf liegt in
  data/sprueche_verlauf.json (überlebt Neustarts; löschen = alles wieder frei).
"""
from __future__ import annotations

import json
import logging
import os
import random
import time
from pathlib import Path

try:
    import yaml
except Exception:  # pragma: no cover - PyYAML fehlt → Standardsprüche
    yaml = None

logger = logging.getLogger(__name__)

FILE = Path(__file__).resolve().parent / "assets" / "sprueche.yaml"
STATE_FILE = Path(__file__).resolve().parent.parent / "data" / "sprueche_verlauf.json"
SPERRE_TAGE = 30
MAX_SEEDS = 5000

DEFAULTS: dict[str, list[str]] = {
    "anpfiff": ["Der Ball rollt!"],
    "tor": ["Da zappelt das Netz!"],
    "halbzeit": ["Pause. Erstmal durchatmen."],
    "abpfiff_sieg": ["{sieger} holt sich die Punkte!"],
    "abpfiff_remis": ["Punkteteilung."],
    "tagesstart": ["Heute wird Fußball gespielt – alles andere ist egal. 🏟️"],
    "willkommen": ["**{name}** betritt die Kurve – willkommen!"],
    "karte_gelb": ["Gelb für {name}."],
    "karte_rot": ["Rot! {team} nur noch zu zehnt."],
    "karte_gelbrot": ["Gelb-Rot für {name}!"],
    "var": ["Der Videobeweis entscheidet."],
    "elfmeter_verschossen": ["Verschossen!"],
    "bilanz_dominanz": ["{team} hat das Spiel im Griff."],
    "bilanz_offen": ["Offener Schlagabtausch."],
    "bilanz_zaeh": ["Viel Mittelfeld, wenig Strafraum."],
    "druckphase": ["{team} macht Druck!"],
    "schluss_offen": ["Alles offen beim {stand}!"],
    "schluss_knapp": ["Geht für {team} noch was?"],
    "schluss_klar": ["Das Ding ist durch."],
    "aufstellung": ["Die Aufstellungen sind da!"],
    "vorbericht": ["Gleich geht's los – der Vorbericht."],
    "abo_willkommen": ["{team} ist abonniert! 📬"],
    "booster": ["Danke für den Boost, {name}!"],
    "boost_level": ["Level {n} erreicht – danke an alle Booster!"],
}

_cache: dict[str, list[str]] = {}
_mtime: float | None = None


class _Safe(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def _load() -> dict[str, list[str]]:
    global _cache, _mtime
    try:
        mtime = FILE.stat().st_mtime
    except OSError:
        return DEFAULTS
    if _mtime == mtime and _cache:
        return _cache
    if yaml is None:
        logger.warning("PyYAML fehlt (pip install pyyaml) – nutze Standardsprüche.")
        _mtime, _cache = mtime, DEFAULTS
        return _cache
    try:
        data = yaml.safe_load(FILE.read_text(encoding="utf-8")) or {}
        _cache = {str(k): [str(x).strip() for x in (v or []) if str(x).strip()]
                  for k, v in data.items() if isinstance(v, list)}
        _mtime = mtime
        logger.info("Sprüche geladen: %s", ", ".join(f"{k} ({len(v)})" for k, v in _cache.items()))
    except Exception as e:
        logger.error("sprueche.yaml fehlerhaft – nutze bisherigen Stand: %s", e)
        _mtime = mtime
        _cache = _cache or DEFAULTS
    return _cache


_state: dict | None = None


def _state_load() -> dict:
    global _state
    if _state is None:
        try:
            _state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            _state = {}
        _state.setdefault("used", {})
        _state.setdefault("seeds", {})
    return _state


def _state_save() -> None:
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(_state, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, STATE_FILE)
    except OSError as e:  # Verlauf ist nett, aber nicht lebenswichtig
        logger.debug("Sprüche-Verlauf nicht gespeichert: %s", e)


def _choose(cat: str, lines: list[str], now: float) -> str:
    used: dict[str, float] = _state_load()["used"].setdefault(cat, {})
    limit = SPERRE_TAGE * 86400
    free = [l for l in lines if now - used.get(l, 0) >= limit]
    if not free:  # alle in den letzten 30 Tagen benutzt → aus dem am längsten unbenutzten Viertel
        free = sorted(lines, key=lambda l: used.get(l, 0))[:max(1, len(lines) // 4)]
    line = random.choice(free)
    used[line] = now
    if len(used) > len(lines) * 2:  # gelöschte/geänderte Zeilen aufräumen
        for k in [k for k in used if k not in lines]:
            used.pop(k, None)
    return line


def pick(kind: str, seed=None, fallback: str | None = None, **values) -> str:
    """Spruch der Kategorie `kind` (fällt auf `fallback`-Kategorie zurück), 30 Tage ohne Wiederholung."""
    data = _load()
    cat = kind if data.get(kind) else (fallback if fallback and data.get(fallback) else kind)
    lines = data.get(cat) or DEFAULTS.get(kind) or DEFAULTS.get(fallback or "", [""])
    if not lines:
        return ""
    state = _state_load()
    key = str(seed)[3:] if seed is not None and str(seed).startswith("mc:") else (str(seed) if seed is not None else None)
    line = state["seeds"].get(f"{cat}|{key}") if key is not None else None
    if line not in lines:
        line = _choose(cat, lines, time.time())
        if key is not None:
            seeds = state["seeds"]
            seeds[f"{cat}|{key}"] = line
            if len(seeds) > MAX_SEEDS:
                for k in list(seeds)[: len(seeds) - MAX_SEEDS]:
                    seeds.pop(k, None)
        _state_save()
    try:
        return line.format_map(_Safe(values))
    except (ValueError, IndexError):
        return line


def counts() -> dict[str, int]:
    return {k: len(v) for k, v in _load().items()}
