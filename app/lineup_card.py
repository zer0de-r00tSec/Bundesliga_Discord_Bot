"""Aufstellungs-Karte: Spielfeld mit beiden Startelfs in ihrer Formation (Bild für den Spiel-Channel).

Positionen kommen aus API-Football (`grid` = "Reihe:Spalte", Reihe 1 = Torwart). Fehlt das Raster,
werden die Spieler nach Position (Tor/Abwehr/Mittelfeld/Sturm) verteilt.
Läuft im Thread (Pillow), Wappen aus dem Cache des image_composer.
"""
from __future__ import annotations

import asyncio
import io
import logging

from PIL import Image, ImageDraw

from app.apifootball.parse import AfFixture, AfPlayer
from app.image_composer import _crest, _font, _placeholder

logger = logging.getLogger(__name__)

W, H = 1000, 860
BG = (30, 31, 34, 255)
WHITE = (242, 243, 245, 255)
GRAY = (148, 155, 164, 255)
GREEN = (46, 204, 113, 255)
GRASS_A = (34, 110, 58, 255)
GRASS_B = (30, 100, 52, 255)
LINE = (220, 235, 225, 170)

PX0, PY0, PX1, PY1 = 40, 190, W - 40, 790   # Spielfeld
CREST = 84
POS_ROW = {"G": 1, "D": 2, "M": 3, "F": 4}


def _rgb(color: int) -> tuple[int, int, int, int]:
    return ((color >> 16) & 255, (color >> 8) & 255, color & 255, 255)


def _dist(a, b) -> float:
    return sum((x - y) ** 2 for x, y in zip(a[:3], b[:3])) ** 0.5


def _text_on(fill) -> tuple:
    r, g, b = fill[:3]
    return (20, 20, 20, 255) if (r * 299 + g * 587 + b * 114) / 1000 > 150 else WHITE


def _short(name: str) -> str:
    """'Jamal Musiala' → 'Musiala', 'J. Musiala' → 'Musiala', 'Kim Min-Jae' → 'Min-Jae'."""
    parts = (name or "?").replace(".", ". ").split()
    return parts[-1] if parts else "?"


def _rows(players: list[AfPlayer], formation: str | None = None) -> dict[int, list[AfPlayer]]:
    rows: dict[int, list[tuple[int, AfPlayer]]] = {}
    gridded = all(p.grid and ":" in p.grid for p in players)
    if not gridded and formation and len(players) == 11:
        # kein Raster, aber Formation ("4-2-3-1") → Spieler in API-Reihenfolge auf die Reihen verteilen
        try:
            sizes = [1] + [int(x) for x in formation.split("-")]
        except ValueError:
            sizes = []
        if sum(sizes) == 11:
            out, i = {}, 0
            for r, n in enumerate(sizes, 1):
                out[r] = players[i:i + n]
                i += n
            return out
    for i, p in enumerate(players):
        if gridded:
            r, c = p.grid.split(":", 1)
            try:
                rows.setdefault(int(r), []).append((int(c), p))
                continue
            except ValueError:
                gridded = False
        rows.setdefault(POS_ROW.get((p.pos or "M").upper(), 3), []).append((i, p))
    return {r: [p for _, p in sorted(v, key=lambda x: x[0])] for r, v in rows.items()}


def _pitch(d: ImageDraw.ImageDraw) -> None:
    stripes = 12
    sw = (PX1 - PX0) / stripes
    for i in range(stripes):
        d.rectangle([PX0 + i * sw, PY0, PX0 + (i + 1) * sw, PY1], fill=GRASS_A if i % 2 else GRASS_B)
    w = 3
    d.rectangle([PX0, PY0, PX1, PY1], outline=LINE, width=w)
    mx, my = (PX0 + PX1) // 2, (PY0 + PY1) // 2
    d.line([mx, PY0, mx, PY1], fill=LINE, width=w)
    d.ellipse([mx - 70, my - 70, mx + 70, my + 70], outline=LINE, width=w)
    d.ellipse([mx - 5, my - 5, mx + 5, my + 5], fill=LINE)
    bh, bw, sh, sw2 = 330, 130, 160, 50  # Strafraum / Torraum
    for x0, sign in ((PX0, 1), (PX1, -1)):
        d.rectangle([min(x0, x0 + sign * bw), my - bh // 2, max(x0, x0 + sign * bw), my + bh // 2],
                    outline=LINE, width=w)
        d.rectangle([min(x0, x0 + sign * sw2), my - sh // 2, max(x0, x0 + sign * sw2), my + sh // 2],
                    outline=LINE, width=w)


def _team_on_pitch(d: ImageDraw.ImageDraw, players: list[AfPlayer], side: str, fill,
                   formation: str | None = None) -> None:
    rows = _rows(players, formation)
    if not rows:
        return
    n = max(rows)
    half = (PX1 - PX0) / 2
    txt = _text_on(fill)
    f_num, f_name = _font(19), _font(16, False)
    for r, ps in rows.items():
        frac = (r - 0.55) / n if n > 1 else 0.1        # Torwart nah am Tor, Sturm nah an der Mittellinie
        x = PX0 + 34 + frac * (half - 60) if side == "home" else PX1 - 34 - frac * (half - 60)
        k = len(ps)
        for i, p in enumerate(ps):
            span = min(1.0, 0.35 + 0.17 * k)  # Doppel-Sechs enger als Viererkette
            yf = 0.5 + ((i + 0.5) / k - 0.5) * span
            if side == "away":
                yf = 1 - yf  # gespiegelt, damit linke Seite gegen rechte Seite spielt
            y = PY0 + 50 + yf * (PY1 - PY0 - 120)
            rad = 21
            d.ellipse([x - rad + 2, y - rad + 3, x + rad + 2, y + rad + 3], fill=(0, 0, 0, 110))
            d.ellipse([x - rad, y - rad, x + rad, y + rad], fill=fill, outline=WHITE, width=2)
            d.text((x, y), str(p.number) if p.number is not None else "", font=f_num, fill=txt, anchor="mm")
            name = _short(p.name)
            tw = d.textlength(name, font=f_name)
            d.rounded_rectangle([x - tw / 2 - 6, y + rad + 3, x + tw / 2 + 6, y + rad + 25], 8, fill=(0, 0, 0, 150))
            d.text((x, y + rad + 14), name, font=f_name, fill=WHITE, anchor="mm")


def render_lineup(fx: AfFixture, home: str, away: str, league: str, home_color: int, away_color: int,
                  home_id: int | None = None, away_id: int | None = None) -> bytes:
    img = Image.new("RGBA", (W, H), BG)
    d = ImageDraw.Draw(img, "RGBA")
    d.text((44, 30), "AUFSTELLUNG", font=_font(34), fill=GREEN)
    d.text((W - 44, 36), league, font=_font(22, False), fill=GRAY, anchor="ra")

    hc, ac = _rgb(home_color), _rgb(away_color)
    if _dist(hc, ac) < 120:  # zu ähnliche Vereinsfarben → Gast in Weiß
        ac = (235, 235, 235, 255) if _dist(hc, (235, 235, 235)) > 120 else (40, 40, 40, 255)

    for side, name, tid, color in (("home", home, home_id, hc), ("away", away, away_id, ac)):
        lu = fx.lineups.get(side)
        x = 44 if side == "home" else W - 44 - CREST
        crest = (_crest(tid, CREST) if tid else None) or _placeholder(name, CREST)
        img.alpha_composite(crest, (x, 88))
        tx = x + CREST + 16 if side == "home" else x - 16
        anchor = "la" if side == "home" else "ra"
        d.text((tx, 96), name, font=_font(28), fill=WHITE, anchor=anchor)
        form = (lu.formation if lu and lu.formation else "") or ""
        d.text((tx, 136), form, font=_font(24, False), fill=color if _dist(color, BG) > 80 else WHITE, anchor=anchor)

    _pitch(d)
    for side, color in (("home", hc), ("away", ac)):
        lu = fx.lineups.get(side)
        if lu and lu.start:
            _team_on_pitch(d, lu.start, side, color, lu.formation)

    coaches = []
    for side in ("home", "away"):
        lu = fx.lineups.get(side)
        coaches.append(f"Trainer: {lu.coach}" if lu and lu.coach else "")
    d.text((44, PY1 + 24), coaches[0], font=_font(20, False), fill=GRAY)
    d.text((W - 44, PY1 + 24), coaches[1], font=_font(20, False), fill=GRAY, anchor="ra")

    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()


async def card(fx: AfFixture, home: str, away: str, league: str, home_color: int, away_color: int,
               home_id: int | None = None, away_id: int | None = None) -> io.BytesIO | None:
    try:
        data = await asyncio.to_thread(render_lineup, fx, home, away, league, home_color, away_color,
                                       home_id, away_id)
    except Exception as e:
        logger.warning("Aufstellungs-Karte (Fixture %s) fehlgeschlagen: %s", fx.id, e)
        return None
    return io.BytesIO(data)
