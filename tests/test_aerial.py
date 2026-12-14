"""HKJC's aerial view: ingest/aerial (reading a still), derive/aerial (naming the horses and their
lanes), store/aerial, jobs/scrape_aerial and the race shape's AS RUN lanes.

The still in tests/fixtures/aerial is 6 Dec 2026 Sha Tin race 3 as HKJC published it; Brett and
I read its 400 m panel by eye, and these tests hold the reader to that reading.
"""
from __future__ import annotations

import io
from datetime import date as Date
from pathlib import Path

import pytest
from PIL import Image

from hkrd.derive import aerial as derive_aerial
from hkrd.ingest import aerial as ingest_aerial
from hkrd.jobs import scrape_aerial
from hkrd.store import aerial as store
from hkrd.store import upsert
from hkrd.store.connect import get_conn, init_db, transaction

STILL = Path(__file__).parent / "fixtures" / "aerial" / "20261206R3_Aerial_L.jpg"
# the 400 m panel by eye: saddle number -> (x, y)
BY_EYE = {9: (320, 602), 10: (395, 602), 4: (512, 597), 11: (343, 637), 12: (550, 634), 7: (362, 668),
          6: (437, 674), 3: (561, 672), 8: (452, 703), 5: (558, 709), 1: (459, 737), 2: (607, 749)}
# the official result: each runner's section times (400 m each) and the finishing order
SECTIONS = {1: "24.31; 22.34; 23.20", 2: "24.59; 22.50; 23.01", 3: "24.63; 22.34; 23.10", 4: "24.51; 22.26; 24.54",
            5: "24.39; 22.50; 24.31", 6: "23.87; 22.66; 23.64", 7: "23.67; 22.58; 24.44", 8: "24.15; 22.42; 23.22",
            9: "23.39; 22.74; 26.54", 10: "23.83; 22.42; 24.00", 11: "23.39; 22.78; 24.12", 12: "24.83; 22.10; 23.60"}
ORDER = (8, 1, 3, 2, 6, 10, 11, 12, 7, 5, 4, 9)


def test_a_still_lives_under_its_season_folder() -> None:
    assert ingest_aerial.season_folder("2026-12-06") == "26_27" and ingest_aerial.season_folder("2027-07-10") == "26_27"
    assert ingest_aerial.url("2026-12-06", 3).endswith("/RaceResult/26_27/20261206/20261206R3_Aerial_L.jpg")


def test_the_reader_finds_every_disc_the_rail_and_the_numbers() -> None:
    read = ingest_aerial.read(STILL.read_bytes(), "ST")
    p2 = read["panels"][1]
    assert p2["to_finish_m"] == 400 and p2["rail"] is not None and len(p2["discs"]) == 12
    # in running order: the first disc is the furthest ahead -- Boltz (9), on the rail
    first = p2["discs"][0]
    assert abs(first["x"] - 320) < 6 and 20 < first["lateral_px"] < 36
    # the numbers it reads clearly are the right ones
    for d in p2["discs"]:
        if d["digit"] is not None and d["digit_score"] >= 0.05:
            x, y = BY_EYE[d["digit"]]
            assert abs(d["x"] - x) < 14 and abs(d["y"] - y) < 14, d
    # Boltz finished last and off the right of the finish panel: eleven discs there
    assert len(read["panels"][3]["discs"]) == 11


AWT_STILL = Path(__file__).parent / "fixtures" / "aerial" / "20260927R1_Aerial_L.jpg"   # 27 Sep 2026, all-weather 1200


def test_the_all_weather_rail_is_read_from_its_band() -> None:
    old = ingest_aerial.read(AWT_STILL.read_bytes(), "ST")
    new = ingest_aerial.read(AWT_STILL.read_bytes(), "ST", awt=True)
    # the 1.0 reader measured from the next rail out: nobody within 80 px of "the rail"
    assert min(d["lateral_px"] for d in old["panels"][0]["discs"]) > 80
    # read from the band, the horses on the fence are where turf horses on the fence are
    for p in new["panels"]:
        lat = sorted(d["lateral_px"] for d in p["discs"])
        assert 18 < lat[0] < 40, (p["panel"], lat[:4])
    # 800 m out: 9, 6 and 3 run along the band (by eye)
    on_rail = {d["digit"] for d in new["panels"][0]["discs"] if d["lateral_px"] < 50}
    assert {9, 6, 3} <= on_rail
    assert new["version"] == ingest_aerial.READ_VERSION >= ingest_aerial.AWT_FROM


def test_an_all_weather_still_read_by_the_old_reader_is_read_again(db) -> None:
    conn = get_conn(db)
    try:
        with transaction(conn):
            conn.execute("INSERT INTO aerial_read (race_date, race_no, status, read_version, looked_at) "
                         "VALUES ('2026-12-06', 3, 'read', 'aerial-1.0', '2026-12-10T00:00:00+00:00')")
        args = dict(since="2026-12-01", until="2026-12-17", retry_before="2026-12-19T00:00:00+00:00")
        assert [r["race_no"] for r in store.to_look_for(conn, **args, awt_from=ingest_aerial.AWT_FROM)] == [4]  # turf: kept
        with transaction(conn):
            conn.execute("UPDATE races SET surface = 'AWT' WHERE race_date = '2026-12-06' AND race_no = 3")
        assert [r["race_no"] for r in store.to_look_for(conn, **args, awt_from=ingest_aerial.AWT_FROM)] == [3, 4]
        assert [r["race_no"] for r in store.to_look_for(conn, **args)] == [4]
    finally:
        conn.close()


def test_a_half_size_still_is_read_on_the_same_scale() -> None:
    im = Image.open(STILL).resize((400, 900))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=95)
    small = ingest_aerial.read(buf.getvalue(), "ST")["panels"][1]["discs"]
    assert len(small) == 12 and abs(small[0]["x"] - 320) < 8


def test_a_runner_is_timed_to_any_point_from_its_sections() -> None:
    secs = [24.0, 23.0, 23.5]                                  # 1200 m: marks at 400, 800, 1200 m from the start
    assert derive_aerial.time_at(secs, 1200, 800) == pytest.approx(24.0)
    assert derive_aerial.time_at(secs, 1200, 400) == pytest.approx(47.0)
    assert derive_aerial.time_at(secs, 1200, 600) == pytest.approx(35.5)   # half way through the second
    assert derive_aerial.time_at(secs, 1200, 0) == pytest.approx(70.5)
    assert derive_aerial.time_at([], 1200, 400) is None


def test_a_lane_is_counted_out_from_the_rail() -> None:
    assert derive_aerial.lane(30, "ST") == 1 and derive_aerial.lane(64, "ST") == 2 and derive_aerial.lane(130, "ST") == 4
    assert derive_aerial.lane(68, "HV") == 2 and derive_aerial.lane(None, "HV") is None


def test_a_field_drawn_off_the_rail_is_measured_from_its_innermost_horse() -> None:
    # 9 Dec 2026 HV race 6 at 780 m: the rail row at 43-52 px from the rail line, the one-off row at 70-91
    rail_row, one_off = [43.0, 46.5, 50.0, 50.9, 51.6], [69.8, 72.1, 81.1, 85.1, 87.0, 90.7]
    shift = derive_aerial.rail_shift(rail_row + one_off, "HV", 1)
    assert round(shift, 1) == 11.0
    assert [derive_aerial.lane(v, "HV", shift) for v in rail_row] == [1] * 5
    assert [derive_aerial.lane(v, "HV", shift) for v in one_off] == [2] * 6
    assert [derive_aerial.lane(v, "HV") for v in (50.9, 87.0)] == [2, 3]        # what a fixed rail read
    # a usual panel, a panel near the finish and one with nobody within a lane of the rail are left alone
    assert derive_aerial.rail_shift([31.0, 66.0], "HV", 1) == 0.0
    assert derive_aerial.rail_shift([45.0, 80.0], "HV", 3) == 0.0
    assert derive_aerial.rail_shift([70.0, 100.0], "HV", 2) == 0.0


def test_two_horses_running_level_are_told_apart_by_their_numbers() -> None:
    runners = [{"horse_no": 1, "place": 1, "section_times": "24.0; 23.0; 23.0"},
               {"horse_no": 2, "place": 2, "section_times": "24.0; 23.0; 23.2"},
               {"horse_no": 3, "place": 3, "section_times": "24.5; 23.5; 23.4"}]
    # at 400 m out 1 and 2 are level; the outer disc reads 1, the inner 2
    discs = [{"panel": 2, "disc": 1, "to_finish_m": 400, "along_px": -300, "lateral_px": 30, "digit": 2, "digit_margin": 0.2},
             {"panel": 2, "disc": 2, "to_finish_m": 400, "along_px": -301, "lateral_px": 64, "digit": 1, "digit_margin": 0.2},
             {"panel": 2, "disc": 3, "to_finish_m": 400, "along_px": -400, "lateral_px": 30, "digit": None, "digit_margin": None}]
    rows = {r["horse_no"]: r for r in derive_aerial.assign(discs, runners, 1200, "ST")}
    assert rows[2]["lane"] == 1 and rows[1]["lane"] == 2 and rows[3]["disc"] == 3
    assert rows[1]["by_number"] == 1 and rows[3]["by_number"] == 0


class _Resp:
    def __init__(self, status: int, body: bytes, ctype: str) -> None:
        self.status_code, self.content, self.headers = status, body, {"content-type": ctype}

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise AssertionError(f"HTTP {self.status_code}")


class _HKJC:
    """Race 3's still is published; race 4's is not yet (HKJC answers with a page)."""
    def __init__(self) -> None:
        self.asked: list[str] = []

    def get(self, url: str, **_: object) -> _Resp:
        self.asked.append(url)
        if url.endswith("R3_Aerial_L.jpg"):
            return _Resp(200, STILL.read_bytes(), "image/jpeg")
        return _Resp(200, b"<html>not here</html>", "text/html; charset=utf-8")


@pytest.fixture()
def db(tmp_path):
    path = tmp_path / "a.db"
    conn = get_conn(path)
    init_db(conn)
    with transaction(conn):
        for rn in (3, 4):
            upsert.upsert_races(conn, [{"race_date": "2026-12-06", "race_no": rn, "venue": "ST", "surface": "Turf",
                                        "course": "C+3", "distance": 1200, "race_class": "4"}])
        upsert.upsert_runners(conn, [{"race_date": "2026-12-06", "race_no": 3, "horse_no": n, "horse_name": f"H{n}",
                                      "place": str(p), "finish_time": "1:10.00", "win_odds": "5.0",
                                      "section_times": SECTIONS[n], "running_positions": "1 1 1"}
                                     for p, n in enumerate(ORDER, start=1)])
        upsert.upsert_runners(conn, [{"race_date": "2026-12-06", "race_no": 4, "horse_no": 1, "horse_name": "X",
                                      "place": "1", "finish_time": "1:10.00", "win_odds": "5.0"}])
    conn.close()
    return path


def test_the_job_reads_what_is_published_and_comes_back_for_the_rest(db) -> None:
    hk = _HKJC()
    rep = scrape_aerial.run(db, today=Date(2026, 12, 20), session=hk, pause=0)
    assert (rep.looked, rep.read, rep.missing, rep.errors) == (2, 1, 1, [])
    assert rep.discs == 46 and rep.positions > 0
    conn = get_conn(db)
    try:
        assert {r["race_no"]: r for r in store.races_read(conn)}.keys() == {3}
        pos = {p["horse_no"]: p for p in store.positions(conn, "2026-12-06", 3) if p["panel"] == 2}
        discs = {d["disc"]: d for d in store.discs(conn, "2026-12-06", 3) if d["panel"] == 2}
        # every horse on the disc read by eye
        for h, (x, y) in BY_EYE.items():
            d = discs[pos[h]["disc"]]
            assert abs(d["x"] - x) < 14 and abs(d["y"] - y) < 14, (h, d)
        assert pos[9]["lane"] == 1 and pos[10]["lane"] == 1 and pos[4]["lane"] == 1 and pos[2]["lane"] >= 4
    finally:
        conn.close()
    # the read race is not asked for again; the missing one waits for its retry
    again = scrape_aerial.run(db, today=Date(2026, 12, 20), session=hk, pause=0)
    assert again.looked == 0
