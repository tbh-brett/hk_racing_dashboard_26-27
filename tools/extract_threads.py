"""神探賽馬 Horse Detective on Threads — its signed pre-race analysis.

`harvest_threads.py` keeps every post it has seen in raw/threads/posts.jsonl,
already sorted into two kinds:

  analysis       opens with the race, the number and the Chinese name, then
                 the reasoning — 「[王子] R10 10 金勝名駒 呢匹馬歷來跑13次…」.
                 A pick, and counted as one.
  result_claim   「R5 16倍Q✅」: a bet that landed, posted after the race. The
                 account posts its winners and never its losers, so these are
                 never counted as anything.

A post names no meeting. It is matched to one by the day it was published in
Hong Kong: the meeting day or up to two days before. Hong Kong meetings are
at least three days apart, so no post can fall to two of them. The one
analysis in the feed on 25 Sep 2026 went up at 11:49 on race day.

The number is the identity and the Chinese name only the checksum, which
`jobs/import_tips` tests against the card — so, like Fact Check, nothing is
sent until the dashboard holds the card's Chinese names.
"""
from __future__ import annotations

import datetime as dt
import json
import re
from pathlib import Path

SOURCE = "threads"
TIPSTER = "Horse Detective"
LEAD_DAYS = 2
_HK = dt.timezone(dt.timedelta(hours=8))
_HASHTAGS = re.compile(r"(\s*#\S+)+\s*$")


def read(folder: Path) -> list[dict]:
    store = folder / "posts.jsonl"
    if not store.exists():
        return []
    return [json.loads(line) for line in
            store.read_text(encoding="utf-8").splitlines() if line.strip()]


def hk_day(post: dict) -> str | None:
    stamp = post.get("published")
    if not stamp:
        return None
    return dt.datetime.fromisoformat(stamp).astimezone(_HK).date().isoformat()


def is_for(post: dict, race_date: str) -> bool:
    """An analysis post published on the meeting day or the two before."""
    day = hk_day(post)
    if post.get("kind") != "analysis" or not post.get("selections") or not day:
        return False
    # A post with a tick is a result, whatever it quotes: after a race the
    # account quote-posts the winner's analysis under 「第3✅」, and posts
    # stored before `harvest_threads` knew that still say "analysis".
    if "✅" in (post.get("text") or ""):
        return False
    lead = (dt.date.fromisoformat(race_date) - dt.date.fromisoformat(day)).days
    return 0 <= lead <= LEAD_DAYS


def _same_horse(s: dict, card) -> bool:
    """Whether a post's horse is the card's runner at that number.

    Two meetings can be two days apart (Sunday 19 and Tuesday 21 Oct 2026),
    so a post inside the window can be the meeting before's: 19 Oct's 「R3 6
    幸運威龍」 read against 21 Oct named another horse. Its own name says
    which meeting it was for."""
    from hkrd.derive import names
    x = next((r for r in card.runners if (r["race_no"], r["horse_no"])
              == (s["race_no"], s["horse_no"])), None)
    if x is None or not x.get("name_zh") or not s.get("name_zh"):
        return x is not None
    return names.similarity(s["name_zh"], x["name_zh"]) >= names.MATCH_AT


def selections(posts: list[dict], race_date: str, fetched_at: str,
               card=None) -> list[dict]:
    """One pick per horse the posts name, the latest post's words kept when
    two posts name the same horse — two rows on one key is a payload the
    import refuses, rightly. With the card, a horse that is not the card's
    runner at that number is another meeting's, and left out."""
    out: dict[tuple[int, int], dict] = {}
    for post in sorted(posts, key=lambda p: p.get("published") or ""):
        if not is_for(post, race_date):
            continue
        note = _HASHTAGS.sub("", post.get("text") or "").strip() or None
        for s in post["selections"]:
            if card is not None and not _same_horse(s, card):
                continue
            out[(s["race_no"], s["horse_no"])] = {
                "source": SOURCE, "tipster": TIPSTER,
                "race_no": s["race_no"], "horse_no": s["horse_no"],
                "pick_rank": None, "name_seen": s.get("name_zh"),
                "note": note, "caption_kind": None, "url": post.get("url"),
                "published_at": post.get("published"), "fetched_at": fetched_at}
    return [out[k] for k in sorted(out)]


# ── the race-day summary card, read off a saved image ───────────────────────
#
# `read_threads_images.py` keeps what OCR read, cell by cell. Here each cell
# is put on a runner. The NAME decides, because it is what OCR reads well and
# a horse runs once at a meeting: on 2 Dec 2026 every name came through while
# the font's 4, 8 and 9 were dropped or read as "&". The number, where one
# was read, is the checksum: a cell whose number names another runner is held.

_CELL = re.compile(r"^\D*?(?P<no>\d{1,2})?[^\d一-鿿]*"
                   r"(?P<name>[一-鿿]*)")


def read_summaries(folder: Path) -> list[dict]:
    store = folder / "summaries.jsonl"
    if not store.exists():
        return []
    return [json.loads(line) for line in
            store.read_text(encoding="utf-8").splitlines() if line.strip()]


def _split(text: str) -> tuple[int | None, str]:
    m = _CELL.match(text.strip())
    if not m:
        return None, ""
    return (int(m["no"]) if m["no"] else None), m["name"]


def _find(name: str, runners: list[dict]) -> dict | None:
    """The one runner `name` is, whole or as a fragment of two or more
    characters no other runner in `runners` shares."""
    if len(name) < 2:
        return None
    whole = [x for x in runners if x.get("name_zh") == name]
    if len(whole) == 1:
        return whole[0]
    part = [x for x in runners if x.get("name_zh")
            and (name in x["name_zh"] or x["name_zh"] in name)]
    return part[0] if len(part) == 1 else None


def _cells(row: list[dict]) -> list[tuple[int | None, str, str, bool]]:
    """(number, name, as read, number came from the cell before) per cell.

    A number OCR cut off from its name -- 「6,」 then 「之星」, 喜樂 lost
    between them -- is joined to the name after it, but only weakly: a race
    label that lost its R reads the same, so a joined number that disagrees
    is dropped, not held."""
    out, carry = [], None
    for c in row:
        no, name = _split(c["text"])
        if not name:
            carry = no
            continue
        weak = no is None and carry is not None
        out.append((no if no is not None else carry, name, c["text"], weak))
        carry = None
    return out


def summary_selections(records: list[dict], race_date: str, card,
                       fetched_at: str) -> tuple[list[dict], list[dict]]:
    """The picks on this meeting's summary card(s), and the cells held back.

    Each row is one race: its race is the one most of its cells name, so a
    row needs no label (OCR read 「R1」 as 「QI」 and lost 「R4」 entirely).
    A cell no runner fits, one that names a horse in another race, or one
    whose number disagrees with its name is held, never guessed at."""
    picks: dict[tuple[int, int], dict] = {}
    held: list[dict] = []

    def hold(text: str, reason: str, race: int | None = None) -> None:
        held.append({"source": SOURCE, "race_no": race, "reason": reason,
                     "raw": f"summary card: {text}", "url": None,
                     "fetched_at": fetched_at})

    def pick(x: dict, said: str, note: str) -> None:
        key = (x["race_no"], x["horse_no"])
        if key in picks and picks[key]["note"] != _TABLE_NOTE:
            return              # a key pick's note outranks the table's
        picks[key] = {
            "source": SOURCE, "tipster": TIPSTER, "race_no": x["race_no"],
            "horse_no": x["horse_no"], "pick_rank": None, "name_seen": said,
            "note": note, "caption_kind": None, "url": None,
            "published_at": None, "fetched_at": fetched_at}

    def checked(x: dict, no: int | None, weak: bool, text: str) -> bool:
        if no is None or no == x["horse_no"] or weak:
            return True
        hold(text, "number_mismatch", x["race_no"])
        return False

    for rec in records:
        if rec.get("race_date") != race_date:
            continue
        for row in rec.get("rows", []):
            cells = _cells(row)
            first = [(c, _find(c[1], card.named)) for c in cells]
            races = [x["race_no"] for _, x in first if x]
            if not races:
                for c in cells:
                    hold(c[2], "no_runner")
                continue
            race = max(set(races), key=races.count)
            mine = card.race(race)
            for (no, name, text, weak), x in first:
                x = x if x and x["race_no"] == race else _find(name, mine)
                if x is None:
                    hold(text, "no_runner", race)
                elif checked(x, no, weak, text):
                    pick(x, name, _TABLE_NOTE)
        for top in rec.get("top", []):
            no, name = _split(top["text"])
            x = _find(name, card.named)
            if x is None:
                hold(top["text"], "no_runner", top.get("race_said"))
            elif top.get("race_said") not in (None, x["race_no"]):
                hold(top["text"], "race_mismatch", top["race_said"])
            elif checked(x, no, False, top["text"]):
                pick(x, name, f"{top.get('author') or ''}重心 "
                     "(key pick on the race-day summary card)".strip())
    return [picks[k] for k in sorted(picks)], held


_TABLE_NOTE = "one of four for the race on the race-day summary card"
