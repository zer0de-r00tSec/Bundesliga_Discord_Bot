"""HTTP-Client für API-Football v3 (https://www.api-football.com, Header x-apisports-key).

- Tageskontingent wird mitgezählt (Header x-ratelimit-requests-remaining) und zusätzlich durch
  API_FOOTBALL_DAILY_BUDGET hart begrenzt – lieber OpenLigaDB-Daten als ein gesperrter Key.
- API-Football antwortet auch bei Fehlern mit HTTP 200 und füllt "errors" → wird hier erkannt.
- Das Kontingent setzt sich um 00:00 UTC zurück.
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timezone
from typing import Any

import httpx

logger = logging.getLogger(__name__)

MAX_IDS = 20  # /fixtures?ids= nimmt höchstens 20 IDs


class ApiFootballError(Exception):
    pass


class BudgetExceeded(ApiFootballError):
    pass


def _is_ids_plan_error(e: Exception) -> bool:
    # z.B. "plan: Free plans do not have access to the Ids parameter."
    msg = str(e).lower()
    return "plan" in msg and "ids" in msg


def _utc_day() -> date:
    return datetime.now(timezone.utc).date()


class ApiFootballClient:
    def __init__(self, key: str, base_url: str = "https://v3.football.api-sports.io", daily_budget: int = 7000,
                 timeout: float = 15.0, transport=None):
        kwargs = dict(base_url=base_url, timeout=timeout,
                      headers={"x-apisports-key": key, "Accept": "application/json"})
        if transport is not None:
            kwargs["transport"] = transport
        self._client = httpx.AsyncClient(**kwargs)
        self.daily_budget = daily_budget
        self.day = _utc_day()
        self.requests_today = 0
        self.errors = 0
        self.remaining_day: int | None = None   # laut API
        self.limit_day: int | None = None
        self.remaining_minute: int | None = None
        self.last_error: str | None = None
        self.last_ok: float | None = None
        self.blocked_until: float = 0.0         # nach "zu viele Anfragen" kurz Pause
        self.multi_ids_ok: bool = True          # False, sobald der Plan ?ids= ablehnt (Free-Plan)

    async def close(self) -> None:
        await self._client.aclose()

    # ── Kontingent ───────────────────────────────────────────────────────────
    def _roll_day(self) -> None:
        today = _utc_day()
        if today != self.day:
            self.day, self.requests_today, self.remaining_day = today, 0, None

    @property
    def budget_left(self) -> int:
        self._roll_day()
        own = self.daily_budget - self.requests_today
        return min(own, self.remaining_day) if self.remaining_day is not None else own

    def low_budget(self, reserve: int = 300) -> bool:
        return self.budget_left < reserve

    def _read_headers(self, headers) -> None:
        def num(name):
            v = headers.get(name) or headers.get(name.lower())
            try:
                return int(v) if v is not None else None
            except ValueError:
                return None
        rd, ld, rm = (num("x-ratelimit-requests-remaining"), num("x-ratelimit-requests-limit"),
                      num("X-RateLimit-Remaining"))
        if rd is not None:
            self.remaining_day = rd
        if ld is not None:
            self.limit_day = ld
        if rm is not None:
            self.remaining_minute = rm

    # ── Anfrage ──────────────────────────────────────────────────────────────
    async def get(self, path: str, **params) -> list[Any]:
        self._roll_day()
        if time.monotonic() < self.blocked_until:
            raise ApiFootballError("kurz pausiert (Rate-Limit)")
        if self.budget_left <= 0:
            raise BudgetExceeded(f"Tageskontingent aufgebraucht ({self.requests_today} Anfragen heute)")
        self.requests_today += 1
        try:
            resp = await self._client.get(path, params={k: v for k, v in params.items() if v is not None})
        except Exception as e:
            self.errors += 1
            self.last_error = f"{type(e).__name__}: {e}"
            raise ApiFootballError(f"{path}: {self.last_error}") from e
        self._read_headers(resp.headers)
        if resp.status_code == 429:
            self.blocked_until = time.monotonic() + 60
            self.errors += 1
            self.last_error = "HTTP 429 (zu viele Anfragen)"
            raise ApiFootballError(self.last_error)
        if resp.status_code >= 400:
            self.errors += 1
            self.last_error = f"HTTP {resp.status_code}"
            raise ApiFootballError(f"{path}: {self.last_error}")
        data = resp.json() or {}
        errs = data.get("errors")
        if errs:  # z.B. {"token": "Error/Missing application key"} oder {"requests": "…limit…"}
            msg = "; ".join(f"{k}: {v}" for k, v in errs.items()) if isinstance(errs, dict) else str(errs)
            self.errors += 1
            self.last_error = msg
            if "limit" in msg.lower() or "requests" in msg.lower():
                self.blocked_until = time.monotonic() + 60
            raise ApiFootballError(msg)
        self.last_ok = time.time()
        self.last_error = None
        return data.get("response") or []

    # ── Endpunkte ────────────────────────────────────────────────────────────
    async def fixtures_by_ids(self, ids: list[int]) -> list[dict]:
        """Komplette Spiele inkl. Events, Aufstellungen, Statistik, Spielerwerte (max. 20 je Anfrage)."""
        out: list[dict] = []
        ids = list(dict.fromkeys(ids))
        if len(ids) == 1 or not self.multi_ids_ok:
            # Free-Plan kennt kein ?ids= → je Spiel ?id= (liefert dieselben Details, kostet je 1 Anfrage)
            for fid in ids:
                out += await self.get("/fixtures", id=fid)
            return out
        for i in range(0, len(ids), MAX_IDS):
            chunk = ids[i:i + MAX_IDS]
            try:
                out += await self.get("/fixtures", ids="-".join(str(x) for x in chunk))
            except ApiFootballError as e:
                if not _is_ids_plan_error(e):
                    raise
                logger.warning("API-Football: Plan erlaubt kein ?ids= – frage Spiele ab jetzt einzeln ab")
                self.multi_ids_ok = False
                self.errors = max(0, self.errors - 1)
                self.last_error = None
                return out + await self.fixtures_by_ids(ids[i:])
        return out

    async def fixtures_between(self, league: int, season: int, start: date, end: date) -> list[dict]:
        return await self.get("/fixtures", league=league, season=season, **{"from": start.isoformat(),
                                                                            "to": end.isoformat()})

    async def fixtures_of(self, league: int, season: int, round_name: str | None = None) -> list[dict]:
        """Spielplan einer Liga/Saison (optional eine Runde, z.B. 'Regular Season - 12') – ohne Details."""
        return await self.get("/fixtures", league=league, season=season, round=round_name)

    async def injuries(self, fixture_id: int) -> list[dict]:
        return await self.get("/injuries", fixture=fixture_id)

    async def head_to_head(self, team_a: int, team_b: int, last: int = 5) -> list[dict]:
        return await self.get("/fixtures/headtohead", h2h=f"{team_a}-{team_b}", last=last)

    async def account_status(self) -> dict:
        """/status zählt nicht gegen das Kontingent."""
        self._roll_day()
        try:
            resp = await self._client.get("/status")
            data = resp.json() or {}
        except Exception as e:
            raise ApiFootballError(str(e)) from e
        if data.get("errors"):
            raise ApiFootballError(str(data["errors"]))
        r = data.get("response") or {}
        return r if isinstance(r, dict) else {}

    async def leagues(self, country: str = "Germany", season: int | None = None) -> list[dict]:
        return await self.get("/leagues", country=country, season=season)
