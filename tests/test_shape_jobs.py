"""The simulation's jobs and their rules (racesim-SPEC §5, §9.3, §12).

jobs/sim_card with node stubbed out: the fingerprint ignores a v2 move under 0.01 and catches a
scratching or a new rider; `--next` never touches a race that has gone off, and a simulation that
finishes after the off is not kept; a tick while Fly throttles the machine (CPU steal) does nothing
and says so; tables a simulation names are never rewritten. query/shape_record: the record row is the last one before the off,
both on one clock; horses level at the first call share the lead, and a still taken at that call splits them.
jobs/import_sim_record: running it twice changes nothing. The card assembly (query/shape_sim)
round-trips the lab's 25 Oct card.
"""
from __future__ import annotations

import copy
import gzip
import json
import math
from pathlib import Path
from types import SimpleNamespace

import pytest

from hkrd.jobs import import_sim_record, sim_card
from hkrd.model import gate_season, sim_tables
from hkrd.query import shape_record, shape_sim
from hkrd.store import gbm as gbm_store
from hkrd.store import day as day_store
from hkrd.store import job_log, upsert
from hkrd.store import shape as shape_store
from hkrd.store import sim as store
from hkrd.store.connect import get_conn, init_db, transaction

FIX = Path(__file__).parent / "fixtures" / "shape"
ROOT = Path(__file__).resolve().parent.parent
DATE = "2026-10-25"
SETTINGS = sim_card.SETTINGS


def _card() -> dict:
    with gzip.open(FIX / "card_inputs_2026-10-25.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def _seed(db: Path, races: list[dict]) -> None:
    """A stored card exactly as the lab's card_inputs file describes it."""
    conn = get_conn(db)
    init_db(conn)
    now = "2026-10-22T04:20:13+00:00"
    with transaction(conn):
        for r in races:
            upsert.upsert_races(conn, [dict(race_date=DATE, race_no=r["no"], venue=r["venue"], course=r["course"],
                                            surface=r["surface"], going=r["going"], distance=r["distance"],
                                            race_class=r["cls"], race_name=r["name"], off_time=r["off"])])
            upsert.upsert_runners(conn, [dict(race_date=DATE, race_no=r["no"], horse_no=h["no"], horse_name=h["name"],
                                              draw=h["draw"], jockey=h["jockey"], trainer=h["trainer"],
                                              actual_weight=h["wt"], rating=h["rating"], gear=h["gear"])
                                         for h in r["runners"]])
            gbm_store.write_scores(conn, [dict(race_date=DATE, race_no=r["no"], horse_no=h["no"],
                                               horse_name=h["name"], p_win=h["p_win"],
                                               p_place=h["p_place"], contrib={}, facts={}, model_version="gbm-test",
                                               derive_version="t", inputs_key="k", scored_at=now)
                                          for h in r["runners"]])
            if r["par"]:
                conn.execute("INSERT OR REPLACE INTO standard_times (venue, surface, distance, class_key, standard_time, "
                             "sections, fetched_at) VALUES (?,?,?,?,?,?,?)",
                             (r["venue"], r["surface"], r["distance"], r["cls"], sum(r["par"]),
                              ";".join(str(x) for x in r["par"]), now))
            conn.executemany("INSERT INTO runner_projection (race_date, race_no, horse_no, style, settle_band, "
                             "field_size, derive_version) VALUES (?,?,?,?,?,?,?)",
                             [(DATE, r["no"], h["no"], h["prod_style"], h["prod_band"], len(r["runners"]), "t")
                              for h in r["runners"]])
        store.save_tables(conn, as_of=DATE, version=sim_tables.VERSION, trained_through="2026-10-21",
                          tables={"stub": True}, created_at=now)
    shape_store.write_shape_scores(conn, DATE, [r["no"] for r in races], [
        dict(race_date=DATE, race_no=r["no"], horse_no=h["no"], pred_early=h["pred_early"], p_lead=h["p_lead"],
             exp_lane=h["exp_lane"], p_nocover=h["p_nocover"], slow_rate=h["slow_rate"], n_prior=h["n_prior"],
             model_version="shape-test", inputs_key="k", scored_at=now) for r in races for h in r["runners"]])
    conn.close()


def _fake_result(race: dict) -> str:
    n = len(race["runners"])
    summary = [dict(no=h["no"], v2_win=h["p_win"], v2_place=h["p_place"], win=h["p_win"], top3=0.3, lead=1 / n,
                    front=0.3, mid=0.4, back=0.3, first_call_pos=5.0, nocover=0.1, wide3=0.2, held=0.05,
                    trip_cost=0.0, win_if_led=0.2, led_n=500, first_call_dist=[1 / n] * n) for h in race["runners"]]
    engine = [dict(no=h["no"], held=0.1, nocover_most=0.1, ground_lengths=1.0, run_share=0.2, round_share=0.1,
                   through_share=0.1, win=h["p_win"], top3=0.3) for h in race["runners"]]
    return json.dumps(dict(id=race["id"], anchor=dict(a=[0.0] * n, max_err=0.0002, passes=40, sims=10000),
                           summary=dict(sims=20000, runners=summary, pace={"Neutral": 1.0}, settle_sd=0.2, templates=10),
                           engine=engine, coupling={}, settle_sd=0.2, sigma=4.0, templates=["x"],
                           coupled_check=dict(runs=300, mean_win_gap_to_v2=0.01, mc_sd_mean=0.012)))


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    path = tmp_path / "t.db"
    _seed(path, [r for r in _card()["races"] if r["no"] in (1, 2)])
    calls: list[int] = []

    def fake(doc: dict) -> tuple[str, float]:
        calls.append(doc["race_no"])
        return _fake_result(next(r for r in doc["card"]["races"] if r["no"] == doc["race_no"])), 1.0
    monkeypatch.setattr(sim_card, "run_node", fake)
    monkeypatch.setattr(sim_card, "PROC_STAT", tmp_path / "no-proc-stat")
    return SimpleNamespace(db=path, calls=calls)


# ── the card assembly (§11.2) ─────────────────────────────────────────────────────────────────
def test_the_card_assembly_round_trips_the_labs_card(tmp_path: Path) -> None:
    lab = _card()
    _seed(tmp_path / "c.db", lab["races"])
    conn = get_conn(tmp_path / "c.db")
    got = shape_sim.race_inputs(shape_sim.card_inputs(conn, DATE))
    conn.close()
    assert got["races"] == lab["races"]
    assert (got["meta"]["races"], got["meta"]["runners"]) == (11, 142)


# ── the fingerprint (§5.2) ────────────────────────────────────────────────────────────────────
def _fp(race: dict) -> str:
    return shape_sim.fingerprint(race, versions=dict(engine="e", tables=[DATE, "t"], v2="v", shape="s"),
                                 settings=SETTINGS)


def test_the_fingerprint_ignores_a_v2_move_under_a_point_and_catches_a_change() -> None:
    race = _card()["races"][6]
    base = _fp(race)
    nudged = copy.deepcopy(race)
    nudged["runners"][0]["p_win"] = round(race["runners"][0]["p_win"] + 0.0004, 5)
    assert _fp(nudged) == base
    moved = copy.deepcopy(race)
    moved["runners"][0]["p_win"] = race["runners"][0]["p_win"] + 0.02
    assert _fp(moved) != base
    scratched = copy.deepcopy(race)
    scratched["runners"].pop()
    assert _fp(scratched) != base
    rider = copy.deepcopy(race)
    rider["runners"][1]["jockey"] = "Somebody Else"
    assert _fp(rider) != base


# ── which race, and when not (§5.3) ──────────────────────────────────────────────────────────
def test_a_refit_under_the_same_version_rescores_the_card() -> None:
    """11 Dec 2026: the shape models were refitted through the same meeting after the trips since
    19 Oct were re-read. Keyed on the version alone, the stored cards counted as unchanged and
    never saw the refit; the fit's own time is part of the key now."""
    import pandas as pd
    from hkrd.jobs import score_shape
    card = pd.DataFrame([{c: 1 for c in score_shape._FACTS}])
    v = "shape-1.1+2026-12-09"
    first = score_shape._key(card, v, "2026-12-10T04:10:00+00:00")
    assert first == score_shape._key(card, v, "2026-12-10T04:10:00+00:00")
    assert first != score_shape._key(card, v, "2026-12-11T09:00:00+00:00")


def test_next_simulates_one_race_a_tick_earliest_first_then_nothing(env: SimpleNamespace) -> None:
    out = sim_card.next_tick(env.db, today=DATE)
    assert "simulated 2026-10-25 R1" in out.did and len(out.checks) == 1
    out = sim_card.next_tick(env.db, today=DATE)
    assert "R2" in out.did
    out = sim_card.next_tick(env.db, today=DATE)
    assert out.did.startswith("nothing to simulate")
    assert env.calls == [1, 2]                                       


def test_a_races_page_carries_its_tracks_gate_this_season(env: SimpleNamespace) -> None:
    sim_card.next_tick(env.db, today=DATE)
    conn = get_conn(env.db)
    race = shape_sim.race(DATE, 1, conn=conn)
    assert race["gate"] is None and race["trip_facts"] is None                    # no record fitted yet
    track = gate_season.track_of(race["race"]["venue"], race["race"]["surface"], race["race"]["distance"])
    gate = dict(season=2026, label="2026/27", first="2019/20", last="2025/26", gap=6, min_races=40, trips={},
                tracks={track: dict(read="same", now=dict(share=0.54, races=127))})
    with transaction(conn):
        day_store.save_record(conn, fitted_at="2026-10-22T04:25:00+00:00", through="2026-10-21", record=dict(gate=gate))
    got = shape_sim.race(DATE, 1, conn=conn)["gate"]
    assert got["track"] == track and got["read"] == "same" and got["now"]["races"] == 127 and got["last"] == "2025/26"
    conn.close()


def test_a_race_that_has_gone_off_is_never_simulated(env: SimpleNamespace) -> None:
    conn = get_conn(env.db)
    with transaction(conn):
        upsert.upsert_market_close(conn, [dict(race_date=DATE, race_no=1, closed_at="2026-10-25T04:40:00+00:00")])
    conn.close()
    out = sim_card.next_tick(env.db, today=DATE)
    assert "R2" in out.did and env.calls == [2]                      


def test_a_simulation_that_finishes_after_the_off_is_not_kept(env: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    def slow(doc: dict) -> tuple[str, float]:
        conn = get_conn(env.db)
        with transaction(conn):
            upsert.upsert_market_close(conn, [dict(race_date=DATE, race_no=doc["race_no"], closed_at="x")])
        conn.close()
        return _fake_result(next(r for r in doc["card"]["races"] if r["no"] == doc["race_no"])), 1.0
    monkeypatch.setattr(sim_card, "run_node", slow)
    out = sim_card.next_tick(env.db, today=DATE)
    assert "went off while it was simulated" in out.did
    conn = get_conn(env.db)
    assert store.latest_sim(conn, DATE, 1) is None
    conn.close()


def _proc_stat(path: Path, steal_jiffies: int, boot: int = 1761200000) -> None:
    """/proc/stat as Fly's machine writes it: steal is the 8th number on the `cpu` line."""
    path.write_text("\n".join([f"cpu  1140 17283 610 18305 1252 0 62 {steal_jiffies} 0 0",
                               f"cpu0 570 8641 305 9152 626 0 31 {steal_jiffies // 2} 0 0",
                               f"btime {boot}", "processes 900", ""]))


def _tick_after(env: SimpleNamespace, stat: Path, first: tuple, second: tuple) -> sim_card.SimReport:
    """Two ticks fifteen minutes apart; the second as cron runs it, inside its own open job_runs row."""
    _proc_stat(stat, *first)
    reading = sim_card.next_tick(env.db, today=DATE).throttle
    conn = get_conn(env.db)
    with transaction(conn):
        job_log.record(conn, "sim_card", started_at="2026-10-23T06:52:00+00:00", ok=True, detail=reading)
    conn.close()
    _proc_stat(stat, *second)
    with job_log.running("sim_card", env.db) as o:
        out = sim_card.next_tick(env.db, today=DATE)
        o["ok"], o["detail"] = True, out.throttle
    return out


def test_a_throttled_tick_does_nothing_and_says_so(env: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    stat = tmp_path / "stat"
    monkeypatch.setattr(sim_card, "PROC_STAT", stat)
    # 90 s of CPU withheld since the last tick: Fly is throttling
    out = _tick_after(env, stat, (3000,), (12000,))
    assert "Fly is throttling" in out.did and "90 s of CPU withheld" in out.throttle
    assert env.calls == [1]


def test_a_quiet_quarter_hour_or_a_restart_is_not_throttling(env: SimpleNamespace, tmp_path: Path,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    stat = tmp_path / "stat"
    monkeypatch.setattr(sim_card, "PROC_STAT", stat)
    out = _tick_after(env, stat, (3000,), (3400,))                   # 4 s withheld: host noise
    assert "simulated 2026-10-25 R2" in out.did and "4.0 s withheld" in out.throttle
    # a deploy or a resize restarts the machine and sets the counter back: a new boot time, no comparison
    out = _tick_after(env, stat, (12000,), (500, 1761300000))
    assert "nothing to simulate" in out.did and "no earlier reading since the machine started" in out.throttle
                                         


def test_tables_a_simulation_names_are_never_rewritten(env: SimpleNamespace) -> None:
    sim_card.next_tick(env.db, today=DATE)
    conn = get_conn(env.db)
    with transaction(conn):
        wrote = store.save_tables(conn, as_of=DATE, version=sim_tables.VERSION, trained_through="x",
                                  tables={"changed": True}, created_at="now")
    assert wrote is False and store.tables_row(conn, DATE, sim_tables.VERSION)["tables"] == {"stub": True}
    conn.close()


# ── the record (§9.3) ────────────────────────────────────────────────────────────────────────
def _record_of(env: SimpleNamespace, sims: tuple[tuple[str, float], ...], closed_at: str) -> dict:
    """R1 simulated at each (simulated_at, horse 1's chance to lead), run with horse 1 leading at
    every call, its pool shut at `closed_at`: the meeting's record."""
    conn = get_conn(env.db)
    for at, p in sims:
        race = next(r for r in _card()["races"] if r["no"] == 1)
        res = json.loads(_fake_result(race))
        for s in res["summary"]["runners"]:
            s["lead"] = p if s["no"] == 1 else (1 - p) / (len(race["runners"]) - 1)
        rows = sim_card._runner_rows(res)
        with transaction(conn):
            store.write_sim(conn, dict(race_date=DATE, race_no=1, fingerprint=at, simulated_at=at, engine_version="e",
                                       tables_as_of=DATE, tables_version="t", v2_version="v", shape_version="s",
                                       settings_json=SETTINGS, cpu_seconds=1.0),
                            dict(card=dict(races=[race])), json.dumps(res), rows)
    with transaction(conn):
        upsert.upsert_market_close(conn, [dict(race_date=DATE, race_no=1, closed_at=closed_at)])
        upsert.upsert_runners(conn, [dict(race_date=DATE, race_no=1, horse_no=h["no"], horse_name=h["name"],
                                          place=str(i + 1), win_odds=5.0, running_positions=f"{i + 1} {i + 1} {i + 1}")
                                     for i, h in enumerate(race["runners"])])
    got = shape_record.record(conn=conn)
    conn.close()
    return got["meetings"][0]


def test_the_record_is_the_last_simulation_before_the_off(env: SimpleNamespace) -> None:
    rows = _record_of(env, (("2026-10-24T01:00:00+00:00", 0.9), ("2026-10-25T04:41:00+00:00", 0.1)),
                      closed_at="2026-10-25T04:40:00+00:00")
    # horse 1 led; the record row gave it 90% to lead, the row after the off 10%
    assert rows["races"] == 1 and rows["p_lead"]["calibration"][-1]["led"] == 1
    assert rows["p_lead"]["log_loss"] == pytest.approx(-math.log(0.9), abs=1e-3)


def test_the_close_is_hong_kong_time_and_the_simulation_utc(env: SimpleNamespace) -> None:
    """jobs/scrape_odds stamps the close on the machine's clock, Hong Kong (20:11:00 for a 20:10 off),
    and race_sim.simulated_at is UTC. Compared as written, a close at 12:40 HKT let a simulation made
    ten minutes after the off (04:50Z) pass as made before it, and become the record row."""
    rows = _record_of(env, (("2026-10-25T04:00:00+00:00", 0.9), ("2026-10-25T04:50:00+00:00", 0.1)),
                      closed_at="2026-10-25T12:40:00")
    assert rows["p_lead"]["log_loss"] == pytest.approx(-math.log(0.9), abs=1e-3)
    off = "2026-12-02T12:10:00+00:00"
    for closed_at, off_time in (("2026-12-02T20:10:00", "20:00"), (off, "20:00"), (None, "20:10")):
        assert shape_record._off(dict(race_date="2026-12-02", closed_at=closed_at, off_time=off_time)) == off
    assert shape_record._off(dict(race_date="2026-12-02", closed_at=None, off_time=None)) is None


def _lead_race(p_lead: list[float], first_times: list[float | None], still: int | None = None) -> dict[str, list]:
    """A four-horse race, listed 1-2-3-4 at the first call, scored on who led."""
    sim = dict(pace={}, runners=[
        dict(no=n, name=f"H{n}", p_lead=p, sim_win=.25, v2_win=.25, sim_top3=.75, v2_place=.75, first_call_pos=float(n),
             p_front_third=.3, p_back_third=.3, p_nocover=.1, p_wide3=.2, p_held=.05, first_call_dist=None, speed_map=None)
        for n, p in enumerate(p_lead, start=1)])
    ran = [dict(no=n, name=f"H{n}", first=n, first_time=t, place=n, comment=False, wide3=0, nocover=0, held=0,
                still_first=n == still) for n, t in enumerate(first_times, start=1)]
    return shape_record.score_race(sim, ran, base=dict(wide3=.2, nocover=.1, held=.05), band=None, band_base={},
                                   straight_course=False)


def test_horses_level_at_the_first_call_share_the_lead() -> None:
    """2 Dec 2026 Happy Valley R7: MASK WARRIOR and PARENTS' LOVE both clocked 12.62 to the first call,
    HKJC listed MASK WARRIOR, and the record marked the simulation's pick, PARENTS' LOVE, a miss."""
    p = [0.1, 0.6, 0.2, 0.1]
    rows = _lead_race(p, [12.62, 12.62, 12.80, 13.00])
    # the chance given to either, against a guess's two in four; the top pick led
    assert rows["lead_ll"] == pytest.approx([-math.log(0.7)]) and rows["lead_u"] == pytest.approx([math.log(2)])
    assert rows["top_led"] == [1] and [y for _, y in rows["lead_rows"]] == [1, 1, 0, 0]
    # a hundredth apart is not level, and a field without times is HKJC's call alone
    for times in ([12.62, 12.63, 12.80, 13.00], [None, None, None, None]):
        rows = _lead_race(p, times)
        assert rows["lead_ll"] == pytest.approx([-math.log(0.1)]) and rows["lead_u"] == pytest.approx([math.log(4)])
        assert rows["top_led"] == [0]
    # the still at the call splits the tie; a still that shows a horse not level with the leader changes nothing
    rows = _lead_race(p, [12.62, 12.62, 12.80, 13.00], still=2)
    assert rows["lead_ll"] == pytest.approx([-math.log(0.6)]) and rows["lead_u"] == pytest.approx([math.log(4)])
    assert _lead_race(p, [12.62, 12.62, 12.80, 13.00], still=3)["lead_ll"] == pytest.approx([-math.log(0.7)])
    assert _lead_race(p, [12.62, 12.80, 12.90, 13.00], still=2)["lead_ll"] == pytest.approx([-math.log(0.1)])


def test_the_still_splits_a_tie_only_where_it_was_taken_at_the_first_call(tmp_path: Path) -> None:
    from hkrd.store import aerial as aerial_store
    date = "2026-12-02"
    cases = {   # race: (distance, the horse on the first panel's leading disc, its number read as, margin)
        1: (1000, None),
        2: (1000, (2, 2, 0.122)),       # read clearly: horse 2 was in front
        3: (1000, (2, 2, 0.02)),        # a number not read clearly
        4: (1000, (2, 7, 0.20)),        # read clearly as a number that is not the horse it was matched to
        5: (1800, (2, 2, 0.122)),       # the first panel 780 m out is 800 m past this race's first call
    }
    secs = {1000: ("12.62; 21.61; 24.21", "12.62; 21.37; 24.35", "12.90; 21.50; 23.90"),
            1800: ("13.61; 22.61; 24.64; 25.33; 28.32", "13.61; 22.40; 24.50; 25.10; 24.30",
                   "13.90; 22.50; 24.60; 25.20; 24.40")}
    conn = get_conn(tmp_path / "a.db")
    init_db(conn)
    with transaction(conn):
        for no, (dist, still) in cases.items():
            upsert.upsert_races(conn, [dict(race_date=date, race_no=no, venue="HV", surface="Turf", distance=dist,
                                            race_class="3", course="A")])
            calls = len(secs[dist][0].split(";"))
            upsert.upsert_runners(conn, [dict(race_date=date, race_no=no, horse_no=h, horse_name=f"H{h}", place=str(h),
                                              win_odds=4.0, section_times=secs[dist][h - 1],
                                              running_positions=" ".join([str(h)] * calls)) for h in (1, 2, 3)])
            if still is None:
                continue
            front, digit, margin = still
            order = [front] + [h for h in (1, 2, 3) if h != front]
            aerial_store.save_read(conn, date, no, looked_at="2026-12-11T00:00:00+00:00", read=dict(
                version="aerial-1.1", panels=[dict(panel=1, to_finish_m=780, direction=1, discs=[
                    dict(disc=i, x=480.0 - 20 * i, y=250.0, lateral_px=30.0 + 36 * (i - 1), blob_n=1,
                         digit=digit if i == 1 else h, digit_score=margin if i == 1 else 0.2)
                    for i, h in enumerate(order, start=1)])]))
            aerial_store.save_positions(conn, date, no, [
                dict(horse_no=h, panel=1, to_finish_m=780, disc=i, lane=i, lateral_px=30.0 + 36 * (i - 1),
                     by_number=int((digit if i == 1 else h) == h), cost=0.0, derive_version="aerial-1.1")
                for i, h in enumerate(order, start=1)])
    got = {no: shape_record.led(shape_record._ran(conn, date, no)) for no in cases}
    conn.close()
    assert got == {1: {1, 2}, 2: {2}, 3: {1, 2}, 4: {1, 2}, 5: {1, 2}}


def test_importing_the_19_oct_record_twice_changes_nothing(tmp_path: Path) -> None:
    db = tmp_path / "r.db"
    path = ROOT / "ops" / "records" / "sim_2026-10-19.json.gz"
    assert import_sim_record.run(path, db).endswith("11 races written, 0 already held")
    assert import_sim_record.run(path, db).endswith("0 races written, 11 already held")
    conn = get_conn(db)
    n = conn.execute("SELECT count(*) FROM runner_sim WHERE race_date = '2026-10-19'").fetchone()[0]
    conn.close()
    assert n == 145


# ── a fresh deploy: nothing is fitted on a trip table still being built ──────────────────────
def test_nothing_is_fitted_before_the_trip_table_covers_the_archive(tmp_path: Path) -> None:
    from hkrd.jobs import fit_shape, fit_sim_tables
    db = tmp_path / "f.db"
    conn = get_conn(db)
    init_db(conn)
    with transaction(conn):
        upsert.upsert_races(conn, [dict(race_date="2026-10-21", race_no=1, venue="HV", surface="Turf",
                                        distance=1200, race_class="4", course="A")])
        upsert.upsert_runners(conn, [dict(race_date="2026-10-21", race_no=1, horse_no=n, horse_name=f"H{n}",
                                          place=n, win_odds=4.0, running_positions=f"{n} {n} {n}") for n in (1, 2, 3)])
    conn.close()
    tables = fit_sim_tables.fit(DATE, db)
    assert not tables.written and "rebuild_trip" in tables.note
    shape = fit_shape.run(db, today="2026-10-23")
    assert not shape.version and "rebuild_trip" in shape.skipped
    conn = get_conn(db)
    assert store.tables_row(conn, DATE, sim_tables.VERSION) is None
    assert shape_store.latest_shape_version(conn) is None
    conn.close()
