"""API-Football im Ticker: Spiele zuordnen, gezielt abfragen, Daten bereitstellen.

Abfrage-Plan (spart Kontingent):
  - Zuordnung:   1 Anfrage je Liga, wenn neue Spiele ins Fenster kommen (Ergebnis wird in der DB gemerkt)
  - Aufstellung: ab API_FOOTBALL_LINEUP_MINUTES vor Anpfiff alle 5 Min., bis sie da ist
  - Live:        alle API_FOOTBALL_POLL_SECONDS EINE Anfrage für alle laufenden Spiele (bis 20 je Anfrage)
  - Abpfiff:     danach noch einmal nach 3 Min. (Noten/Statistik werden nachgepflegt), dann Ruhe
  - Vorbericht:  2 Anfragen je Spiel (Ausfälle + direkter Vergleich), einmal
Wird das Tageskontingent knapp, wird langsamer abgefragt; ist es leer, läuft der Ticker mit OpenLigaDB weiter.
"""
from __future__ import annotations

import dataclasses
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.apifootball import mapping
from app.apifootball.client import ApiFootballClient, ApiFootballError, BudgetExceeded
from app.apifootball.merge import merge, orient, prefer_af
from app.apifootball.narrator import StatPoint
from app.apifootball.parse import AfFixture, parse_fixture
from app.config import settings
from app.matchdata import MatchSnapshot

logger = logging.getLogger(__name__)

LINEUP_EVERY = timedelta(minutes=5)
MAP_RETRY = timedelta(minutes=20)
FINAL_REFETCH = timedelta(minutes=3)
FRESH_MIN = timedelta(seconds=90)
OL_LEAD_GRACE = timedelta(minutes=4)
NO_LIVESCORE_AFTER = timedelta(minutes=12)   # Anstoß so lange vorbei, API noch "NS" → kein Livescore   # so lange darf OpenLigaDB "vorne" sein, bevor API-Football gilt


@dataclass
class Preview:
    injuries: dict[str, list[tuple[str, str]]] = field(default_factory=dict)  # side → [(Name, Grund)]
    h2h: list[AfFixture] = field(default_factory=list)


def _name(team) -> str:
    return getattr(team, "name", None) or "?"


class AfService:
    def __init__(self, client: ApiFootballClient | None):
        self.client = client
        self.map: dict[int, tuple[int, bool]] = {}
        self.fixtures: dict[int, AfFixture] = {}
        self.fetched: dict[int, datetime] = {}
        self.history: dict[int, list[StatPoint]] = {}
        self.pressure_posted: dict[int, dict[str, int]] = {}
        self.done: set[int] = set()
        self._final_seen: dict[int, datetime] = {}
        self._map_tried: dict[str, datetime] = {}
        self._previews: dict[int, Preview] = {}
        self._ol_lead: dict[int, tuple[tuple[int, int], datetime]] = {}
        self._loaded = False
        self._last_warn = 0.0
        self.last_error: str | None = None
        self.mapped_total = 0

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def _warn(self, msg: str, *args) -> None:
        """Fehler höchstens alle 5 Min. als WARNING (sonst DEBUG) – das Log soll lesbar bleiben."""
        if time.monotonic() - self._last_warn > 300:
            self._last_warn = time.monotonic()
            logger.warning(msg, *args)
        else:
            logger.debug(msg, *args)

    # ── Zuordnung ────────────────────────────────────────────────────────────
    async def _ensure_loaded(self) -> None:
        if self._loaded:
            return
        try:
            from app.repositories import apifootball as repo
            self.map.update(await repo.load_map())
            logger.info("API-Football: %d bekannte Spiel-Zuordnungen geladen.", len(self.map))
        except Exception:
            logger.exception("API-Football-Zuordnungen konnten nicht geladen werden")
        self._loaded = True

    async def _save(self, mid: int, fid: int, swapped: bool, league: str) -> None:
        try:
            from app.repositories import apifootball as repo
            await repo.save_map(mid, fid, swapped, league)
        except Exception:
            logger.exception("Zuordnung %s → %s nicht gespeichert (nur im Speicher)", mid, fid)

    async def ensure_mapping(self, matches: list, now: datetime) -> None:
        leagues = settings.af_league_ids
        todo: dict[str, list] = {}
        for m in matches:
            if m.match_id in self.map or m.league_id not in leagues or not m.kickoff_utc:
                continue
            todo.setdefault(m.league_id, []).append(m)
        for league, ms in todo.items():
            tried = self._map_tried.get(league)
            if tried and now - tried < MAP_RETRY:
                continue
            self._map_tried[league] = now
            days = sorted({m.kickoff_utc.date() for m in ms})
            try:
                raws = await self.client.fixtures_between(leagues[league], ms[0].season,
                                                          days[0] - timedelta(days=1), days[-1] + timedelta(days=1))
            except BudgetExceeded as e:
                self._warn("API-Football: %s – Zuordnung %s übersprungen", e, league)
                continue
            except ApiFootballError as e:
                self.last_error = str(e)
                self._warn("API-Football: Spiele %s nicht ladbar: %s", league, e)
                continue
            cands = []
            for raw in raws:
                fx = parse_fixture(raw)
                if fx:
                    cands.append(mapping.AfCandidate(fx.id, fx.kickoff_utc, fx.home.name, fx.away.name))
            ol = [mapping.OlMatch(m.match_id, m.kickoff_utc, _name(m.home_team), _name(m.away_team)) for m in ms]
            found = mapping.match_fixtures(ol, cands)
            for a in found:
                self.map[a.match_id] = (a.fixture_id, a.swapped)
                self.mapped_total += 1
                await self._save(a.match_id, a.fixture_id, a.swapped, league)
            missing = [m for m in ms if m.match_id not in self.map]
            logger.info("API-Football %s: %d/%d Spiele zugeordnet%s", league, len(found), len(ms),
                        f" – ohne Treffer: {', '.join(f'{_name(m.home_team)}–{_name(m.away_team)}' for m in missing)}"
                        if missing else "")
            if not missing:
                self._map_tried.pop(league, None)

    # ── Abfragen ─────────────────────────────────────────────────────────────
    def _interval(self) -> timedelta:
        secs = max(5, settings.api_football_poll_seconds)
        if self.client.low_budget():
            secs *= 4  # Kontingent knapp → langsamer
        return timedelta(seconds=secs - 1)

    def due_ids(self, matches: list, now: datetime) -> list[int]:
        due = []
        lineup_lead = timedelta(minutes=settings.api_football_lineup_minutes)
        max_dur = timedelta(minutes=settings.match_max_duration_minutes)
        for m in matches:
            ref = self.map.get(m.match_id)
            if not ref or not m.kickoff_utc:
                continue
            fid = ref[0]
            if fid in self.done:
                continue
            fx, last = self.fixtures.get(fid), self.fetched.get(fid)
            age = now - last if last else timedelta.max
            ko = m.kickoff_utc
            if ko - lineup_lead <= now < ko - timedelta(minutes=2):
                if (fx is None or not fx.has_lineups()) and age >= LINEUP_EVERY:
                    due.append(fid)
            elif ko - timedelta(minutes=2) <= now <= ko + max_dur:
                if fx is not None and fx.finished:
                    seen = self._final_seen.setdefault(fid, now)
                    if now - seen >= FINAL_REFETCH and age >= FINAL_REFETCH:
                        due.append(fid)
                        self.done.add(fid)  # letzte Abfrage: Noten + Endstatistik
                elif fx is not None and fx.status in ("PST", "CANC", "ABD"):
                    continue
                elif age >= self._interval():
                    due.append(fid)
        return due

    async def refresh(self, matches: list, now: datetime) -> None:
        """Pro Ticker-Tick aufrufen. Fehler werden geloggt, nie geworfen."""
        if not self.enabled:
            return
        await self._ensure_loaded()
        try:
            await self.ensure_mapping(matches, now)
        except Exception:
            logger.exception("API-Football-Zuordnung fehlgeschlagen")
        ids = self.due_ids(matches, now)
        if not ids:
            return
        try:
            raws = await self.client.fixtures_by_ids(ids)
        except BudgetExceeded as e:
            self._warn("API-Football: %s – Ticker nutzt OpenLigaDB", e)
            return
        except ApiFootballError as e:
            self.last_error = str(e)
            self._warn("API-Football: Live-Abfrage fehlgeschlagen: %s", e)
            for fid in ids:  # nicht sofort erneut, sonst wird das Kontingent verheizt
                self.fetched.setdefault(fid, now)
            return
        for raw in raws:
            fx = parse_fixture(raw)
            if fx:
                self.store(fx, now)
        logger.debug("API-Football: %d Spiele geladen (%s), Kontingent übrig %s",
                     len(raws), ",".join(map(str, ids)), self.client.budget_left)

    def store(self, fx: AfFixture, now: datetime) -> None:
        self.fixtures[fx.id] = fx
        self.fetched[fx.id] = now
        if fx.live and fx.elapsed is not None:
            hs, as_ = fx.stat("home", "Total Shots"), fx.stat("away", "Total Shots")
            if hs is not None or as_ is not None:
                minute = fx.elapsed + (fx.extra or 0)
                hist = self.history.setdefault(fx.id, [])
                if not hist or hist[-1].minute != minute:
                    hist.append(StatPoint(minute, (hs or 0, as_ or 0)))
                    del hist[:-40]

    # ── Daten für den Ticker ─────────────────────────────────────────────────
    def fixture_for(self, match_id: int) -> AfFixture | None:
        """Fixture mit Heim/Gast wie in OpenLigaDB (oder None)."""
        ref = self.map.get(match_id)
        if not ref:
            return None
        fx = self.fixtures.get(ref[0])
        return orient(fx, ref[1]) if fx else None

    def fixture_id(self, match_id: int) -> int | None:
        ref = self.map.get(match_id)
        return ref[0] if ref else None

    def is_fresh(self, match_id: int, now: datetime) -> bool:
        fid = self.fixture_id(match_id)
        last = self.fetched.get(fid) if fid else None
        limit = max(FRESH_MIN, timedelta(seconds=settings.api_football_poll_seconds * 6))
        return bool(last and now - last <= limit) or (fid in self.done)

    def enrich(self, snap: MatchSnapshot, now: datetime) -> MatchSnapshot:
        if not self.enabled:
            return snap
        fx = self.fixture_for(snap.match_id)
        if fx is None:
            return snap
        if not prefer_af(snap, fx, self.is_fresh(snap.match_id, now)):
            return snap
        # Laut Doku haben nicht alle Wettbewerbe Livescore – die bleiben dann auf "NS".
        # Ist der Anstoß schon NO_LIVESCORE_AFTER vorbei, nur OpenLigaDB nutzen statt ewig zu warten.
        if not fx.started and snap.kickoff_utc and now - snap.kickoff_utc > NO_LIVESCORE_AFTER:
            return snap
        return self._fastest(snap, merge(snap, fx, self.fetched.get(fx.id)), now)

    def _fastest(self, ol: MatchSnapshot, merged: MatchSnapshot, now: datetime) -> MatchSnapshot:
        """Die schnellere Quelle gewinnt: Kennt OpenLigaDB schon ein Tor mehr, wird es sofort gemeldet.
        API-Football hat dann OL_LEAD_GRACE Zeit, nachzuziehen (Schütze/Vorlage kommen per Edit).
        Zieht sie nicht nach, war's ein Eingabefehler bei OpenLigaDB → API-Football gilt (Korrektur-Post)."""
        mid = ol.match_id
        oh, oa = ol.score
        ah, aa = merged.score
        if (not ol.has_score_data or merged.finished or (oh, oa) == (ah, aa) or oh < ah or oa < aa):
            self._ol_lead.pop(mid, None)
            return merged
        first = self._ol_lead.get(mid)
        if first is None or first[0] != (oh, oa):
            first = self._ol_lead[mid] = ((oh, oa), now)
            logger.info("OpenLigaDB schneller bei Spiel %s: %d:%d (API-Football %d:%d)", mid, oh, oa, ah, aa)
        if now - first[1] > OL_LEAD_GRACE:
            return merged
        extra = [g for g in ol.goals if g.total > ah + aa and g.home >= ah and g.away >= aa]
        return dataclasses.replace(merged, score=(oh, oa), goals=merged.goals + extra)

    def stat_history(self, match_id: int) -> list[StatPoint]:
        fid = self.fixture_id(match_id)
        hist = self.history.get(fid, []) if fid else []
        ref = self.map.get(match_id)
        if ref and ref[1]:  # vertauscht → Schüsse ebenfalls drehen
            return [StatPoint(p.minute, (p.shots[1], p.shots[0])) for p in hist]
        return hist

    def pressure_state(self, match_id: int) -> dict[str, int]:
        return self.pressure_posted.setdefault(match_id, {})

    async def preview(self, match_id: int) -> Preview | None:
        """Ausfälle + direkter Vergleich (2 Anfragen, einmal je Spiel)."""
        if not self.enabled:
            return None
        if match_id in self._previews:
            return self._previews[match_id]
        ref = self.map.get(match_id)
        fx = self.fixture_for(match_id)
        if not ref or fx is None:
            return None
        pv = Preview()
        try:
            for row in await self.client.injuries(ref[0]):
                side = fx.side_of((row.get("team") or {}).get("id"))
                p = row.get("player") or {}
                if side and p.get("name"):
                    reason = p.get("reason") or p.get("type") or ""
                    pv.injuries.setdefault(side, []).append((p["name"], reason))
            for raw in await self.client.head_to_head(fx.home.id, fx.away.id, last=5):
                h = parse_fixture(raw)
                if h and h.finished:
                    pv.h2h.append(h)
        except ApiFootballError as e:
            self._warn("API-Football: Vorbericht %s unvollständig: %s", match_id, e)
        self._previews[match_id] = pv
        return pv

    def next_wake(self, matches: list, now: datetime) -> float | None:
        """Sekunden bis zur nächsten geplanten Abfrage vor Anpfiff (Aufstellung/Vorbericht)."""
        if not self.enabled:
            return None
        marks = []
        for m in matches:
            if not m.kickoff_utc or m.kickoff_utc <= now:
                continue
            for lead in (timedelta(minutes=settings.api_football_lineup_minutes),
                         timedelta(hours=settings.api_football_preview_hours)):
                t = m.kickoff_utc - lead
                if t > now:
                    marks.append((t - now).total_seconds())
            fid = self.fixture_id(m.match_id)
            fx = self.fixtures.get(fid) if fid else None
            lead = timedelta(minutes=settings.api_football_lineup_minutes)
            if m.kickoff_utc - lead <= now and (fx is None or not fx.has_lineups()):
                marks.append(LINEUP_EVERY.total_seconds())
        return max(5.0, min(marks)) if marks else None

    def status(self) -> dict:
        c = self.client
        return {
            "requests_today": c.requests_today if c else 0,
            "budget_left": c.budget_left if c else 0,
            "remaining_api": c.remaining_day if c else None,
            "limit_api": c.limit_day if c else None,
            "mapped": len(self.map),
            "live": sum(1 for f in self.fixtures.values() if f.live),
            "last_error": self.last_error or (c.last_error if c else None),
        }
