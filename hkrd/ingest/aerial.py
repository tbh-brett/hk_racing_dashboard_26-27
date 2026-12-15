"""HKJC's aerial view of a race, read from the still it publishes with the result.

Since the 2026/27 season the results page carries an "Aerial Virtual Image" for every race: one
800 x 1800 picture of four panels, each a bird's-eye view of the field at one point, a blue disc
with the saddle number for every horse. HKJC publishes it about a week after the meeting. The
Aerial Virtual Replay beside it is a rendered video, not data; the positions behind both come
from a third party's tracking, which HKJC says mobile phones at the course can disturb -- they
are a measurement, not a ground truth beyond question.

    panel   Happy Valley                     Sha Tin
    1       ~780 m out, rail below, ->       ~800 m out, on the bend, rail below-left, ->
    2       410 m out, home turn, rail below 400 m out, the straight, rail above, <-
    3       210 m out, rail above, <-        210 m out, rail above, <-
    4       the finish, rail above, <-       the finish, rail above, <-

What this module reads, and only this: where each disc is, how far it is from the inner rail,
and which number it most looks like. It returns plain rows and does not know the database
exists. Naming the horses -- which disc is which runner -- needs the race's sectional times and
is derive/aerial's job.

The rail is found as a thin bright line (brighter than the pixels four rows above and below,
long, and not inside a disc), fitted with a quadratic so a bend measures as well as a straight.
A disc's distance from the rail is the shortest distance to that curve. Discs that touch merge
into one blob; a blob of two or three discs' area is split into that many by k-means.

The Sha Tin straight 1000 has no inner rail in the sense the others do: its stills are fetched
and their discs kept, but no rail distance is claimed for them.

The all-weather track's inner rail is drawn differently: a thick white band, not a thin line, so
the line filter skips it and the 1.0 reader measured every all-weather horse from the next rail out
-- 31 races, every runner three wide or wider at every mark, a nearest disc 82 px off the "rail".
From aerial-1.1 an all-weather still (`awt`) also offers each long thick band as two lines, its two
edges; the edge facing the field is the rail's face. A turf still reads exactly as before.
"""
from __future__ import annotations

import io
from datetime import date as Date
from typing import Any

import numpy as np
import requests
from PIL import Image
from scipy import ndimage

from hkrd.ingest import aerial_digits

__all__ = ["READ_VERSION", "AWT_FROM", "url", "season_folder", "fetch", "read", "LAYOUT", "TO_FINISH"]

READ_VERSION = "aerial-1.1"      # 1.1: the all-weather rail band (turf reads unchanged)
AWT_FROM = "aerial-1.1"          # an all-weather still read before this is read again
URL = ("https://racing.hkjc.com/general/-/media/Sites/JCRW/RaceResult/{season}/{ymd}/"
       "{ymd}R{race_no}_Aerial_L.jpg")
WIDTH, HEIGHT, PANEL_H = 800, 1800, 450
DISC_AREA = 1000          # blue pixels in one disc (the white number is not blue)
MIN_BLOB = 300
TOP_TEXT = 95             # the disclaimer across the top of panel 1
MIN_RAIL_W = 250          # pixels: a rail crosses most of the panel
# (inner rail side, the way the field runs across the panel: +1 to the right)
LAYOUT = {("HV", 1): ("below", 1), ("HV", 2): ("below", 1), ("HV", 3): ("above", -1), ("HV", 4): ("above", -1),
          ("ST", 1): ("below", 1), ("ST", 2): ("above", -1), ("ST", 3): ("above", -1), ("ST", 4): ("above", -1)}
# metres to the finish at each panel, as the panels' own labels give them (Sha Tin's first has none)
TO_FINISH = {"HV": (780, 410, 210, 0), "ST": (800, 400, 210, 0)}


def season_folder(d: str) -> str:
    """'2026-12-06' -> '26_27': a season runs from September."""
    y, m = int(d[:4]), int(d[5:7])
    start = y if m >= 9 else y - 1
    return f"{start % 100:02d}_{(start + 1) % 100:02d}"


def url(d: str, race_no: int) -> str:
    ymd = d.replace("-", "")
    return URL.format(season=season_folder(d), ymd=ymd, race_no=race_no)


def fetch(d: str, race_no: int, *, session: requests.Session | None = None, timeout: float = 30) -> bytes | None:
    """The still's bytes, or None while HKJC has not published it (it answers with a page, not a 404
    status, for some missing stills -- so the content type decides)."""
    s = session or requests.Session()
    r = s.get(url(d, race_no), timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.content if r.headers.get("content-type", "").startswith("image") else None


def _blue(a: np.ndarray) -> np.ndarray:
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return (b > 150) & (r < 90) & (b - r > 90) & (b - g > 40)


def _split(ys: np.ndarray, xs: np.ndarray, k: int) -> list[tuple[float, float]]:
    """k disc centres inside one merged blob: k-means from points spread along its long axis."""
    pts = np.column_stack([xs, ys]).astype(float)
    centre = pts.mean(axis=0)
    _, _, vt = np.linalg.svd(pts - centre, full_matrices=False)
    proj = (pts - centre) @ vt[0]
    cent = np.array([pts[np.argmin(np.abs(proj - q))] for q in np.quantile(proj, np.linspace(0.1, 0.9, k))])
    for _ in range(20):
        lab = np.argmin(((pts[:, None, :] - cent[None, :, :]) ** 2).sum(axis=2), axis=1)
        new = np.array([pts[lab == j].mean(axis=0) if (lab == j).any() else cent[j] for j in range(k)])
        if np.allclose(new, cent):
            break
        cent = new
    return [(float(x), float(y)) for x, y in cent]


def _discs(a: np.ndarray, blue: np.ndarray) -> list[dict[str, Any]]:
    # the disclaimer's white letters cut through discs under it: rejoin the pieces before counting,
    # but measure each blob by its own blue pixels
    lab, _ = ndimage.label(ndimage.binary_closing(blue, structure=np.ones((3, 3)), iterations=2))
    out = []
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        m = (lab[sl] == i) & blue[sl]
        area = int(m.sum())
        if area < MIN_BLOB:
            continue
        ys, xs = np.nonzero(m)
        ys, xs = ys + sl[0].start, xs + sl[1].start
        k = max(1, int(round(area / DISC_AREA)))
        # one disc: the middle of its outline (the mean of its blue pixels leans away from the
        # white number inside it); several: k-means
        centres = ([((xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2)] if k == 1 else _split(ys, xs, k))
        for x, y in centres:
            out.append({"x": round(x, 1), "y": round(y, 1), "blob_area": area, "blob_n": k})
    return out


def _rails(a: np.ndarray, blue: np.ndarray) -> list[dict[str, Any]]:
    """Every long thin bright line: its pixels and the panel it lies in."""
    gray = a.mean(axis=2)
    sat = a.max(axis=2) - a.min(axis=2)
    ridge = (gray - np.maximum(np.roll(gray, 4, axis=0), np.roll(gray, -4, axis=0)) > 25) & (gray > 170) & (sat < 60)
    ridge &= ~ndimage.binary_fill_holes(ndimage.binary_dilation(blue, iterations=4))
    ridge[:TOP_TEXT] = False
    lab, _ = ndimage.label(ndimage.binary_dilation(ridge, structure=np.ones((3, 3))))
    out = []
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        if sl[1].stop - sl[1].start < MIN_RAIL_W:
            continue
        ys, xs = np.nonzero(lab[sl] == i)
        ys, xs = ys + sl[0].start, xs + sl[1].start
        out.append({"panel": int(np.median(ys)) // PANEL_H + 1, "xs": xs, "ys": ys, "y_med": float(np.median(ys))})
    return out


def _bands(a: np.ndarray, blue: np.ndarray) -> list[dict[str, Any]]:
    """Every long thick white band (the all-weather rail), as two lines: its top and bottom edges."""
    gray = a.mean(axis=2)
    sat = a.max(axis=2) - a.min(axis=2)
    band = (gray > 215) & (sat < 40) & ~ndimage.binary_dilation(blue, iterations=4)
    band[:TOP_TEXT] = False
    lab, _ = ndimage.label(band)
    out = []
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        if sl[1].stop - sl[1].start < MIN_RAIL_W:
            continue
        m = lab[sl] == i
        cols = np.nonzero(m.any(axis=0))[0]
        top = m[:, cols].argmax(axis=0)
        bottom = m.shape[0] - 1 - m[::-1, cols].argmax(axis=0)
        if np.median(bottom - top) < 5:        # a thin line: _rails has it
            continue
        xs = cols + sl[1].start
        for ys in (top + sl[0].start, bottom + sl[0].start):
            out.append({"panel": int(np.median(ys)) // PANEL_H + 1, "xs": xs, "ys": ys, "y_med": float(np.median(ys))})
    return out


def _fit(xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    return np.polyfit(xs, ys, 2 if np.ptp(xs) >= 300 else 1)


def _inner_rail(rails: list[dict[str, Any]], panel: int, side: str, discs: list[dict[str, Any]]) -> np.ndarray | None:
    """The curve y(x) of the inner rail: of the lines lying on the rail's side of the field --
    judged at each disc's own x, which a diagonal bend needs -- the one nearest it (a running rail
    is drawn double; its face is the line nearer the horses). Pieces of that line broken by a disc
    or a label are joined before the final fit."""
    dx = np.array([d["x"] for d in discs]); dy = np.array([d["y"] for d in discs])
    best, best_gap = None, None
    for r in (r for r in rails if r["panel"] == panel):
        poly = _fit(r["xs"], r["ys"])
        gap = float(np.median(np.polyval(poly, dx) - dy))
        if (side == "below" and gap > 0) or (side == "above" and gap < 0):
            if best is None or abs(gap) < abs(best_gap):
                best, best_gap = (r, poly), gap
    if best is None:
        return None
    r0, poly = best
    pieces = [r for r in rails if r["panel"] == panel
              and np.median(np.abs(np.polyval(poly, r["xs"]) - r["ys"])) < 6]
    return _fit(np.concatenate([r["xs"] for r in pieces]), np.concatenate([r["ys"] for r in pieces]))


def _distance(poly: np.ndarray, x: float, y: float) -> float:
    grid = np.arange(0, WIDTH, 2.0)
    return float(np.min(np.hypot(grid - x, np.polyval(poly, grid) - y)))


def read(image: bytes, venue: str, *, straight: bool = False, awt: bool = False) -> dict[str, Any]:
    """Every disc in the still, by panel: where it is, how far from the inner rail, and the number
    it most looks like with how clearly. `straight` (the Sha Tin 1000) claims no rail distance;
    `awt` (an all-weather race) looks for the rail as a band as well as a line."""
    im = Image.open(io.BytesIO(image)).convert("RGB")
    if im.size != (WIDTH, HEIGHT):
        # some stills are published at half size: read every one on the same scale
        if abs(im.size[0] / im.size[1] - WIDTH / HEIGHT) > 0.01:
            raise ValueError(f"aerial still is {im.size[0]}x{im.size[1]}, not the {WIDTH}x{HEIGHT} shape")
        im = im.resize((WIDTH, HEIGHT), Image.Resampling.LANCZOS)
    a = np.asarray(im).astype(int)
    blue = _blue(a)
    discs = _discs(a, blue)
    rails = _rails(a, blue) + (_bands(a, blue) if awt else [])
    panels = []
    for p in range(1, 5):
        mine = [d for d in discs if (p - 1) * PANEL_H <= d["y"] < p * PANEL_H]
        side, direction = LAYOUT[(venue, p)]
        poly = None if straight or not mine else _inner_rail(rails, p, side, mine)
        for d in mine:
            d["lateral_px"] = None if poly is None else round(_distance(poly, d["x"], d["y"]), 1)
            # a disc split out of a merged blob has only an estimated centre: search around it
            d["digit"], d["digit_score"] = aerial_digits.classify(a, d["x"], d["y"], search=0 if d["blob_n"] == 1 else 6)
        # discs numbered in running order across the panel: the first is the furthest ahead
        mine.sort(key=lambda d: -direction * d["x"])
        for i, d in enumerate(mine, start=1):
            d["disc"] = i
        panels.append({"panel": p, "to_finish_m": TO_FINISH[venue][p - 1], "direction": direction,
                       "rail": None if poly is None else [round(float(c), 6) for c in poly], "discs": mine})
    return {"version": READ_VERSION, "panels": panels}


def today_season(today: Date | None = None) -> str:
    """The folder of the season a date falls in, for jobs that walk the current one."""
    return season_folder((today or Date.today()).isoformat())


def crop(a: np.ndarray, x: float, y: float, half: int = aerial_digits.HALF) -> np.ndarray:
    """The square around a disc centre (used to build the number patterns)."""
    xi, yi = int(round(x)), int(round(y))
    return a[max(0, yi - half): yi + half, max(0, xi - half): xi + half]
