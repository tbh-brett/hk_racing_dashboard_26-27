#!/usr/bin/env python3
"""Read 神探賽馬 Horse Detective's race-day summary card from a saved image.

    python tools/read_threads_images.py                 # every new image
    python tools/read_threads_images.py --images D:/x   # another folder

THE CARD. An hour or two before a meeting the account posts one image: the
meeting in its title (「2026年12月2日跑馬地9場夜馬賽日心水」), each analyst's
key pick (「分析師重心: R1 5.悠然常勝」, 「王子重心: R7 4.領航君子」), then a
table of four picks for every race, number and Chinese name in each cell.

WHY A PERSON SAVES IT. Two routes that would fetch it on their own are shut:
Open RSS drops a post with no text (2 Dec 2026's, DgcVcnXlYzM, never reached
the feed though the posts either side of it did), and Threads' robots.txt
says "Collection of data on Threads through automated means is prohibited
unless you have express written permission from Threads". So the image comes
from whoever saw the post: saved into the folder below, from a phone through
OneDrive if that is easier (HKRD_IMAGES_DIR in .env names the folder). The
official route, the Threads API's profile_posts and its `media_url`, needs
Meta's App Review (`harvest_threads.py`).

HOW IT IS READ. Windows' own OCR, in Traditional Chinese (Hong Kong):
`tools/ocr_windows.ps1`. Free, on this PC, no model. Measured on the 2 Dec
card: every Chinese name came through and all 36 runners were found, but the
font's 4, 8 and 9 were dropped or read as "&", "R" read as "Q", and 喜樂之星
lost its first two characters. So this file only lays the words out into
lines and cells and keeps what it read; which runner a cell names is decided
in `extract_threads.summary_selections`, against the dashboard's card, where
a name is unique at a meeting and the number is checked rather than trusted.

OUTPUT: <out>/summaries.jsonl, one record per image, keyed on its sha1 so an
image is read once however often the folder is looked at.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from statistics import median

sys.path.insert(0, str(Path(__file__).resolve().parent))

import _dashboard as dash                                  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
OCR = Path(__file__).resolve().parent / "ocr_windows.ps1"
IMAGES = (".png", ".jpg", ".jpeg", ".webp")

_TITLE = re.compile(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_VENUES = (("跑馬地", "HV"), ("快活谷", "HV"), ("沙田", "ST"))
_KEY = "重心"
_CJK = re.compile(r"[\u4e00-\u9fff]")
# A race label as OCR gives it: R1, Rl, QI, Q7 -- the font's R reads as Q.
_RACE = re.compile(r"^[RQ]\s*([0-9Il]{1,2})$")


def words_from_tsv(text: str) -> list[tuple[int, int, int, int, str]]:
    out = []
    for line in text.splitlines():
        p = line.split("\t")
        if len(p) == 5 and p[4].strip():
            out.append((int(p[0]), int(p[1]), int(p[2]), int(p[3]), p[4]))
    return out


def layout(words: list[tuple[int, int, int, int, str]]
           ) -> list[list[dict]]:
    """Words into lines (by their middles), lines into cells (by the gaps).

    Both thresholds are in units of the text's own height, so a card saved
    at another size reads the same: a line is words whose middles are within
    half a character of each other, a cell break a gap wider than about two
    thirds of a character -- inside a cell the characters touch."""
    if not words:
        return []
    h = median(w[3] for w in words)
    ws = sorted(words, key=lambda w: (w[1] + w[3] / 2, w[0]))
    lines, cur = [], []
    for w in ws:
        mid = w[1] + w[3] / 2
        if cur and abs(mid - (cur[-1][1] + cur[-1][3] / 2)) > h / 2:
            lines.append(cur)
            cur = []
        cur.append(w)
    lines.append(cur)
    out = []
    for ln in lines:
        ln.sort()
        cells, text, x, last = [], "", None, None
        for w in ln:
            if last is not None and w[0] - last > 0.65 * h:
                cells.append({"x": x, "text": text})
                text, x = "", None
            text += w[4]
            x = w[0] if x is None else x
            last = w[0] + w[2]
        cells.append({"x": x, "text": text})
        out.append(cells)
    return out


def parse(lines: list[list[dict]]) -> dict:
    """The title's date and venue, the key picks under each analyst, and the
    table's rows of cells -- as read, nothing resolved."""
    rec: dict = {"race_date": None, "venue": None, "title": None,
                 "top": [], "rows": []}
    heads: list[tuple[int, str]] = []
    after_heads = False
    for cells in lines:
        text = "".join(c["text"] for c in cells)
        m = _TITLE.search(text)
        if m and rec["race_date"] is None:
            try:
                rec["race_date"] = dt.date(int(m[1]), int(m[2]),
                                           int(m[3])).isoformat()
            except ValueError:
                pass
            rec["title"] = text
            rec["venue"] = next((v for k, v in _VENUES if k in text), None)
            continue
        if _KEY in text:
            heads = [(c["x"], re.sub(r"[\s:：]|重心", "", c["text"]))
                     for c in cells if _KEY in c["text"]]
            after_heads = True
            continue
        named = [c for c in cells if _CJK.search(c["text"])]
        if after_heads:
            # The line under the headings: each key pick under the analyst
            # whose heading starts nearest to its left.
            after_heads = False
            race = None
            for c in cells:
                lab = _RACE.match(c["text"].strip())
                if lab:
                    race = lab.group(1)
                    continue
                if not _CJK.search(c["text"]):
                    continue
                left = [hd for hd in heads if hd[0] <= c["x"] + 40] or heads
                author = max(left, key=lambda hd: hd[0])[1] if left else None
                rec["top"].append({"author": author, "text": c["text"],
                                   "race_said": _race_no(race)})
                race = None
            continue
        if len(named) >= 2:
            rec["rows"].append([c for c in cells
                                if not _RACE.match(c["text"].strip())])
    return rec


def _race_no(label: str | None) -> int | None:
    if not label:
        return None
    digits = label.replace("I", "1").replace("l", "1")
    return int(digits) if digits.isdigit() else None


def ocr(image: Path) -> list[tuple[int, int, int, int, str]]:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "words.tsv"
        subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy",
                        "Bypass", "-File", str(OCR), "-Path", str(image),
                        "-Out", str(out)], check=True, capture_output=True,
                       timeout=120)
        return words_from_tsv(out.read_text(encoding="utf-8-sig"))


def read_new(folder: Path, out: Path) -> list[dict]:
    """Every image in `folder` not read before, read and appended."""
    store = out / "summaries.jsonl"
    seen = set()
    if store.exists():
        seen = {json.loads(x)["sha1"] for x in
                store.read_text(encoding="utf-8").splitlines() if x.strip()}
    new = []
    for img in sorted(p for p in folder.glob("*")
                      if p.suffix.lower() in IMAGES):
        sha = hashlib.sha1(img.read_bytes()).hexdigest()
        if sha in seen:
            continue
        rec = parse(layout(ocr(img)))
        rec.update(image=img.name, sha1=sha,
                   read_at=dt.datetime.now(dt.timezone.utc)
                   .isoformat(timespec="seconds"))
        out.mkdir(parents=True, exist_ok=True)
        with store.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        seen.add(sha)
        new.append(rec)
    return new


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--images", type=Path,
                    default=Path(dash.setting("HKRD_IMAGES_DIR")
                                 or REPO / "raw" / "threads" / "images"))
    ap.add_argument("--out", type=Path, default=REPO / "raw" / "threads")
    a = ap.parse_args(argv)
    a.images.mkdir(parents=True, exist_ok=True)
    try:
        new = read_new(a.images, a.out)
    except (subprocess.CalledProcessError, OSError) as exc:
        err = getattr(exc, "stderr", b"") or b""
        print(f"  could not read an image: {exc} {err.decode('utf-8', 'replace')[:300]}",
              file=sys.stderr)
        return 2
    print(f"  {a.images}: {len(new)} new summary image(s)")
    for r in new:
        picks = sum(len(row) for row in r["rows"])
        print(f"    {r['image']}  {r['race_date'] or 'no date in the title'}"
              f"  {r['venue'] or '??'}  {len(r['rows'])} rows, {picks} cells,"
              f" key picks: " + (", ".join(f"{t['author']} {t['text']}"
                                           for t in r["top"]) or "none"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
