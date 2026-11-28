"""Echte Spieldaten von API-Football als JSON speichern (zum Prüfen/Nachbauen von Fehlern).

  python -m tools.af_dump --liga bl1 --saison 2024 --spieltag 12      # ganzer Spieltag (2 Anfragen)
  python -m tools.af_dump --fixture 1208021                            # ein Spiel (1 Anfrage)

Ergebnis: data/af_<…>.json – enthält Ereignisse, Aufstellungen, Statistik und Noten genau so,
wie die API sie liefert. Die Datei kann man weitergeben, um Darstellungsfehler nachzustellen.
"""
from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path

from app.apifootball.client import ApiFootballClient
from app.config import settings

OUT = Path(__file__).resolve().parent.parent / "data"


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--liga", default="bl1", help="OpenLigaDB-Kürzel (bl1, bl2, dfb, ffb1)")
    ap.add_argument("--saison", type=int, default=settings.current_season)
    ap.add_argument("--spieltag", type=int, help="Spieltag (Ligen); ohne = alle beendeten Spiele der Saison (Pokal)")
    ap.add_argument("--fixture", type=int, help="eine API-Football-Fixture-ID")
    args = ap.parse_args()
    if not settings.af_enabled:
        print("API_FOOTBALL_KEY fehlt in der .env")
        return 2
    c = ApiFootballClient(settings.api_football_key, settings.api_football_base_url, settings.api_football_daily_budget)
    try:
        if args.fixture:
            ids, name = [args.fixture], f"fixture_{args.fixture}"
        else:
            lid = settings.af_league_ids.get(args.liga)
            if not lid:
                print(f"Keine API-Football-ID für {args.liga} (API_FOOTBALL_LEAGUES)")
                return 2
            rnd = f"Regular Season - {args.spieltag}" if args.spieltag else None
            rows = await c.fixtures_of(lid, args.saison, rnd)
            ids = [r["fixture"]["id"] for r in rows if (r.get("fixture") or {}).get("status", {}).get("short") in
                   ("FT", "AET", "PEN")][:20]
            name = f"{args.liga}_{args.saison}_{args.spieltag or 'alle'}"
            print(f"{len(rows)} Spiele gefunden, {len(ids)} beendete werden geladen …")
        data = await c.fixtures_by_ids(ids) if ids else []
        OUT.mkdir(exist_ok=True)
        path = OUT / f"af_{name}.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        for r in data:
            t, g = r["teams"], r["goals"]
            print(f"  {r['fixture']['id']}: {t['home']['name']} {g['home']}:{g['away']} {t['away']['name']} "
                  f"· {len(r.get('events') or [])} Ereignisse, Aufstellung {'ja' if r.get('lineups') else 'nein'}, "
                  f"Statistik {'ja' if r.get('statistics') else 'nein'}")
        print(f"Gespeichert: {path}  (Anfragen heute: {c.requests_today}, übrig laut API: {c.remaining_day})")
    finally:
        await c.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
