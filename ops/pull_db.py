"""Pull a consistent copy of the production database, fetching only what changed.

Run through `ops/pull-db.ps1` (or the .bat); standard library only.

WHY NOT ONE DOWNLOAD. Until 31 Dec 2026 the whole file came down in a single
`fly ssh sftp get`: 113 MB in October, 942 MB by 28 December. The transfer can
freeze without ever failing (at 494 MB and at 39 MB on 31 Dec), and a frozen or
cut-off file was accepted because it was not empty. Between the pulls of 21 and
28 December 125 MB of the 942 had changed, which is 38 MB zipped.

So: the PC sends a fingerprint of every 16 KB block it already holds; the
machine takes the same online backup as before and packs the blocks that
differ; each pack comes down on its own, is checked, and is fetched again if it
stalls or arrives wrong. The new file is rebuilt beside the old one and takes
its place only when its hash equals the snapshot's. With no earlier copy every
block differs, and the same path fetches the whole file.

This file is both halves. `pack` runs on the machine, from a copy uploaded to
/tmp each time, so the two halves always match and no deploy is needed.

Production is only read. Nothing is written outside /tmp there, and that is
deleted at the end; what an interrupted run leaves is cleared by the next one.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
import zlib
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

BLOCK = 16 * 1024
DIGEST = 8                      # a fingerprint; the whole-file hash is the proof
PACK_BLOCKS = 1024              # 16 MB of blocks, about 5 MB zipped
PREFIX = "/tmp/hkrd-pull-"
STALE_SECONDS = 2 * 3600        # an interrupted run's leftovers on the machine
STALL_SECONDS = 25              # connecting takes about 4 s; a freeze never ends
TRIES = 5
WORKERS = 4


class PullError(RuntimeError):
    """The pull stopped; the copy already on this PC is untouched."""


# ── both halves ──────────────────────────────────────────────────────────────

def blocks(path: Path) -> Iterator[bytes]:
    with open(path, "rb") as f:
        while chunk := f.read(BLOCK):
            yield chunk


def fingerprint(block: bytes) -> bytes:
    return hashlib.blake2b(block, digest_size=DIGEST).digest()


def fingerprints(path: Path) -> bytes:
    """Every block's fingerprint in order; empty when there is no earlier copy."""
    return b"".join(map(fingerprint, blocks(path))) if path.exists() else b""


def file_hash(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "blake2b").hexdigest()


# ── on the machine ───────────────────────────────────────────────────────────

def write_packs(snapshot: Path, have: bytes, out: Path) -> dict:
    """Zip the blocks of `snapshot` that `have` does not hold into `out`."""
    whole = hashlib.blake2b()
    packs: list[dict] = []
    waiting: list[tuple[int, bytes]] = []

    def flush() -> None:
        if not waiting:
            return
        data = zlib.compress(b"".join(b for _, b in waiting), 6)
        name = f"pack-{len(packs):04d}"
        (out / name).write_bytes(data)
        packs.append({"name": name, "bytes": len(data), "blocks": [i for i, _ in waiting],
                      "hash": hashlib.blake2b(data).hexdigest()})
        waiting.clear()

    for i, block in enumerate(blocks(snapshot)):
        whole.update(block)
        if have[i * DIGEST:(i + 1) * DIGEST] != fingerprint(block):
            waiting.append((i, block))
            if len(waiting) == PACK_BLOCKS:
                flush()
    flush()
    return {"size": snapshot.stat().st_size, "hash": whole.hexdigest(), "packs": packs}


def pack(db: str, have_path: str, have_hash: str, out_dir: str) -> None:
    """The machine's half: back the live database up, then pack what differs."""
    for old in Path("/tmp").glob(Path(PREFIX).name + "*"):
        if time.time() - old.stat().st_mtime > STALE_SECONDS:
            shutil.rmtree(old) if old.is_dir() else old.unlink()
    if file_hash(Path(have_path)) != have_hash:
        sys.exit("the list of blocks arrived damaged")
    out = Path(out_dir)
    shutil.rmtree(out, ignore_errors=True)      # a retry starts clean
    out.mkdir()
    snapshot = out / "snapshot.db"
    source = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    copy = sqlite3.connect(snapshot)
    source.backup(copy)                         # a reader; one consistent moment
    copy.close()
    source.close()
    manifest = out / "manifest.json"
    manifest.write_text(json.dumps(write_packs(snapshot, Path(have_path).read_bytes(), out)))
    snapshot.unlink()
    print("PACKED", file_hash(manifest))


# ── on the PC ────────────────────────────────────────────────────────────────

def find_fly() -> str:
    local = Path.home() / ".fly" / "bin" / "fly.exe"
    found = shutil.which("fly") or shutil.which("flyctl") or (str(local) if local.exists() else None)
    if not found:
        raise PullError("flyctl is not installed, or not on PATH in this window.")
    return found


class Fly:
    """flyctl, with a limit on every wait.

    A console session is judged by what it printed, never by its exit code: on
    Windows `fly ssh console` can end with "The handle is invalid", success or
    not. A download is judged by its hash. Only an upload is taken at its word.
    """

    def __init__(self, app: str) -> None:
        self.exe, self.app = find_fly(), app

    def run(self, *args: str, timeout: int) -> tuple[int, str]:
        try:
            done = subprocess.run([self.exe, "ssh", *args, "-a", self.app], timeout=timeout,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT)
        except subprocess.TimeoutExpired:
            return 1, f"no answer in {timeout} seconds"
        return done.returncode, done.stdout.decode("utf-8", "replace")

    def put(self, local: Path, remote: str) -> None:
        said = ""
        for _ in range(3):
            code, said = self.run("sftp", "put", str(local), remote, timeout=60)
            if code == 0:
                return
            # flyctl refuses to overwrite, so a half-sent file goes first.
            self.run("console", "-C", f"rm -f {remote}", timeout=60)
        raise PullError(f"the upload failed:\n{said}")

    def get(self, remote: str, local: Path, expected: str) -> None:
        """Fetch one file until its hash is right; a stalled transfer is stopped."""
        why = ""
        for _ in range(TRIES):
            local.unlink(missing_ok=True)
            with tempfile.TemporaryFile() as log:
                proc = subprocess.Popen([self.exe, "ssh", "sftp", "get", remote, str(local),
                                         "-a", self.app], stdin=subprocess.DEVNULL,
                                        stdout=log, stderr=subprocess.STDOUT)
                try:
                    stalled = self._watch(proc, local)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait()
                log.seek(0)
                said = log.read().decode("utf-8", "replace").strip()
            if local.exists() and file_hash(local) == expected:
                return
            why = f"no data for {STALL_SECONDS} s" if stalled else said or "arrived damaged"
        raise PullError(f"{remote} failed {TRIES} times; the last: {why}")

    @staticmethod
    def _watch(proc: subprocess.Popen, local: Path) -> bool:
        """Wait for a download; True when it stopped growing and never ended."""
        size, moved = -1, time.monotonic()
        while proc.poll() is None:
            now = local.stat().st_size if local.exists() else -1
            if now != size:
                size, moved = now, time.monotonic()
            elif time.monotonic() - moved > STALL_SECONDS:
                return True
            time.sleep(0.2)
        return False


def assemble(base: Path, manifest: dict, packs: Path, out: Path) -> None:
    """Rebuild the snapshot from the old copy and the packs, and prove it."""
    def fetched() -> Iterator[tuple[int, bytes]]:
        for p in manifest["packs"]:
            data = zlib.decompress((packs / p["name"]).read_bytes())
            for n, i in enumerate(p["blocks"]):
                yield i, data[n * BLOCK:(n + 1) * BLOCK]

    whole, new = hashlib.blake2b(), fetched()
    index, block = next(new, (-1, b""))
    old = open(base, "rb") if base.exists() else None
    try:
        with open(out, "wb") as f:
            for i in range(-(-manifest["size"] // BLOCK)):
                if i == index:
                    chunk = block
                    index, block = next(new, (-1, b""))
                elif old:
                    old.seek(i * BLOCK)
                    chunk = old.read(BLOCK)
                else:
                    raise PullError("the machine left out a block this PC does not have.")
                whole.update(chunk)
                f.write(chunk)
    finally:
        if old:
            old.close()
    if whole.hexdigest() != manifest["hash"]:
        raise PullError("the rebuilt copy does not match production's. Was the old copy "
                        "being written to? Run this again.")


def swap_in(part: Path, out: Path) -> None:
    """Keep the old copy as .prev.db and put the new one in its place.

    The -wal and -shm go with the file they belong to: left behind, SQLite
    would replay the old copy's log over the new one.
    """
    prev = out.with_name(out.stem + ".prev.db")
    replacing = out.exists()
    try:
        for side in ("", "-wal", "-shm"):
            if not replacing:                   # nothing to keep; .prev.db stays
                Path(f"{out}{side}").unlink(missing_ok=True)
            elif Path(f"{out}{side}").exists():
                os.replace(f"{out}{side}", f"{prev}{side}")
            else:
                Path(f"{prev}{side}").unlink(missing_ok=True)
        os.replace(part, out)
    except PermissionError as e:
        raise PullError(f"{e.filename} is open in another program. The new copy is complete, "
                        f"at {part}: close that program and run this again.") from e


def summary(out: Path) -> None:
    c = sqlite3.connect(f"file:{out.as_posix()}?mode=ro", uri=True)
    try:
        print("  races   ", *c.execute("select min(race_date), max(race_date), count(*) from races")
              .fetchone())
        print("  trials  ", *c.execute("select max(trial_date), count(distinct trial_date) "
                                       "from trials").fetchone())
        print("  integrity", c.execute("pragma quick_check").fetchone()[0])
    finally:
        c.close()


def pull(app: str, out: Path, db: str = "/data/hkrd.db") -> None:
    fly, start = Fly(app), time.monotonic()
    remote = PREFIX + uuid.uuid4().hex[:8]
    part = out.with_name(out.name + ".part")
    with tempfile.TemporaryDirectory(prefix="hkrd-pull-") as tmp:
        work = Path(tmp)
        try:
            print("  1/4  compare: what this PC already has", flush=True)
            have = work / "have"
            have.write_bytes(fingerprints(out))
            with ThreadPoolExecutor(2) as pool:
                list(pool.map(lambda a: fly.put(*a), [(Path(__file__), f"{remote}.py"),
                                                      (have, f"{remote}.have")]))

            print("  2/4  snapshot on the machine (a read, at nice 19)", flush=True)
            _, said = fly.run("console", "-C", f"nice -n 19 python {remote}.py pack {db} "
                           f"{remote}.have {file_hash(have)} {remote}", timeout=600)
            told = [line.split()[1] for line in said.splitlines() if line.startswith("PACKED ")]
            if not told:
                raise PullError(f"the snapshot did not complete:\n{said}")
            fly.get(f"{remote}/manifest.json", work / "manifest.json", told[0])
            manifest = json.loads((work / "manifest.json").read_text())

            packs = manifest["packs"]
            total, got = sum(p["bytes"] for p in packs), 0
            print(f"  3/4  download {total / 1e6:.0f} MB of changes "
                  f"(the whole file is {manifest['size'] / 1e6:.0f} MB)", flush=True)
            with ThreadPoolExecutor(WORKERS) as pool:
                jobs = {pool.submit(fly.get, f"{remote}/{p['name']}", work / p["name"], p["hash"]): p
                        for p in packs}
                try:
                    for job in as_completed(jobs):
                        job.result()
                        got += jobs[job]["bytes"]
                        print(f"\r       {got / 1e6:.0f} of {total / 1e6:.0f} MB", end="", flush=True)
                except BaseException:
                    pool.shutdown(wait=False, cancel_futures=True)
                    raise
                finally:
                    print()

            print("  4/4  rebuild the copy and check it against production's", flush=True)
            assemble(out, manifest, work, part)
        finally:
            fly.run("console", "-C", f"sh -c 'rm -rf {remote} {remote}.py {remote}.have'", timeout=60)
    swap_in(part, out)
    print(f"  {out}  {out.stat().st_size / 1e6:.0f} MB in {time.monotonic() - start:.0f} s", flush=True)
    summary(out)


def main() -> int:
    if sys.argv[1:2] == ["pack"]:
        pack(*sys.argv[2:])
        return 0
    ap = argparse.ArgumentParser(description="Pull a copy of the production database.")
    ap.add_argument("--app", default="hkrd")
    ap.add_argument("--out", type=Path, default=Path("hkrd-fly.db"))
    args = ap.parse_args()
    try:
        pull(args.app, args.out)
    except PullError as e:
        print(f"\n  {e}\n  The copy already on this PC was not touched.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
