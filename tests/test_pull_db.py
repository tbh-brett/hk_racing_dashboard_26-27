"""The production pull rebuilds the snapshot exactly, or leaves the old copy alone.

No network: the machine's half and the PC's half are run against each other on
small SQLite files.
"""
from __future__ import annotations

import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "pull_db", Path(__file__).resolve().parent.parent / "ops" / "pull_db.py")
pull_db = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pull_db)


def _database(path: Path, rows: int) -> Path:
    c = sqlite3.connect(path)
    c.execute("create table if not exists t (id integer primary key, v text)")
    c.executemany("insert or replace into t values (?, ?)",
                  [(i, f"row {i} " * 40) for i in range(rows)])
    c.commit()
    c.close()
    return path


def _pack(snapshot: Path, base: Path, out: Path) -> dict:
    out.mkdir()
    return pull_db.write_packs(snapshot, pull_db.fingerprints(base), out)


@pytest.fixture
def pair(tmp_path: Path) -> tuple[Path, Path]:
    """An old copy, and the same database after more was written to it."""
    old = _database(tmp_path / "old.db", 6000)
    new = tmp_path / "new.db"
    new.write_bytes(old.read_bytes())
    c = sqlite3.connect(new)
    c.execute("update t set v = 'changed' where id = 3000")
    c.executemany("insert into t values (?, ?)", [(i, f"new {i} " * 40) for i in range(6000, 7000)])
    c.commit()
    c.close()
    return old, new


def test_only_changed_blocks_travel_and_the_copy_is_exact(pair, tmp_path) -> None:
    old, new = pair
    manifest = _pack(new, old, tmp_path / "packs")
    sent = sum(len(p["blocks"]) for p in manifest["packs"])
    assert 0 < sent < len(list(pull_db.blocks(new))) / 2
    pull_db.assemble(old, manifest, tmp_path / "packs", tmp_path / "out.part")
    assert (tmp_path / "out.part").read_bytes() == new.read_bytes()


def test_no_earlier_copy_fetches_everything(pair, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(pull_db, "PACK_BLOCKS", 7)          # several packs
    _, new = pair
    missing = tmp_path / "none.db"
    manifest = _pack(new, missing, tmp_path / "packs")
    assert len(manifest["packs"]) > 1
    pull_db.assemble(missing, manifest, tmp_path / "packs", tmp_path / "out.part")
    assert (tmp_path / "out.part").read_bytes() == new.read_bytes()


def test_a_smaller_database_and_an_unchanged_one(pair, tmp_path) -> None:
    old, new = pair
    manifest = _pack(old, new, tmp_path / "shrunk")
    pull_db.assemble(new, manifest, tmp_path / "shrunk", tmp_path / "a.part")
    assert (tmp_path / "a.part").read_bytes() == old.read_bytes()
    manifest = _pack(new, new, tmp_path / "same")
    assert manifest["packs"] == []
    pull_db.assemble(new, manifest, tmp_path / "same", tmp_path / "b.part")
    assert (tmp_path / "b.part").read_bytes() == new.read_bytes()


def test_a_copy_that_does_not_match_production_is_refused(pair, tmp_path) -> None:
    old, new = pair
    manifest = _pack(new, old, tmp_path / "packs")
    touched = {i for p in manifest["packs"] for i in p["blocks"]}
    spare = next(i for i in range(5, 500) if i not in touched)
    data = bytearray(old.read_bytes())
    data[spare * pull_db.BLOCK] ^= 1                        # written to mid-pull
    old.write_bytes(data)
    with pytest.raises(pull_db.PullError, match="does not match"):
        pull_db.assemble(old, manifest, tmp_path / "packs", tmp_path / "out.part")


def test_swap_keeps_the_old_copy_and_its_log_together(tmp_path) -> None:
    out, prev = tmp_path / "hkrd-fly.db", tmp_path / "hkrd-fly.prev.db"
    for path, text in ((out, "old"), (Path(f"{out}-wal"), "old log"), (prev, "older"),
                       (Path(f"{prev}-shm"), "older shm"), (tmp_path / "p.part", "new")):
        path.write_text(text)
    pull_db.swap_in(tmp_path / "p.part", out)
    assert out.read_text() == "new" and prev.read_text() == "old"
    assert Path(f"{prev}-wal").read_text() == "old log"
    assert not Path(f"{out}-wal").exists() and not Path(f"{prev}-shm").exists()


def test_a_first_pull_leaves_an_older_copy_and_its_log(tmp_path) -> None:
    out, prev, part = tmp_path / "f.db", tmp_path / "f.prev.db", tmp_path / "f.db.part"
    for path, text in ((prev, "older"), (Path(f"{prev}-wal"), "older log"),
                       (Path(f"{out}-wal"), "log of a deleted copy"), (part, "new")):
        path.write_text(text)
    pull_db.swap_in(part, out)
    assert out.read_text() == "new" and not Path(f"{out}-wal").exists()
    assert prev.read_text() == "older" and Path(f"{prev}-wal").read_text() == "older log"


@pytest.mark.skipif(sys.platform != "win32", reason="an open file blocks a rename on Windows only")
def test_a_copy_in_use_is_named_and_nothing_is_lost(tmp_path) -> None:
    out, prev, part = tmp_path / "f.db", tmp_path / "f.prev.db", tmp_path / "f.db.part"
    out.write_text("old"), prev.write_text("older"), part.write_text("new")
    with open(out), pytest.raises(pull_db.PullError, match="open in another program"):
        pull_db.swap_in(part, out)
    assert (out.read_text(), prev.read_text(), part.read_text()) == ("old", "older", "new")


class _Script(pull_db.Fly):
    """Stands in for flyctl: each try runs the next Python snippet instead."""

    def __init__(self, tmp: Path, *snippets: str) -> None:
        self.app, self.tries = "x", 0
        for n, code in enumerate(snippets):
            (tmp / f"{n}.py").write_text(code)
        self.tmp = tmp


def test_a_stalled_or_damaged_download_is_fetched_again(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(pull_db, "STALL_SECONDS", 1.5)
    local = tmp_path / "got"
    write = "import sys,time; open(sys.argv[1], 'w').write({!r}); time.sleep({})"
    fly = _Script(tmp_path, write.format("go", 60), write.format("bad", 0), write.format("good", 0))
    real = pull_db.subprocess.Popen

    def popen(args, **kw):
        fly.tries += 1
        return real([sys.executable, str(tmp_path / f"{fly.tries - 1}.py"), args[5]], **kw)

    fly.exe = "fly"
    monkeypatch.setattr(pull_db.subprocess, "Popen", popen)
    good = tmp_path / "good"
    good.write_text("good")
    fly.get("/tmp/x", local, pull_db.file_hash(good))
    assert local.read_text() == "good" and fly.tries == 3
