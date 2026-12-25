#!/usr/bin/env python3
"""Offline checks of tools/checksums.py with a fake bucket.

Covers: rows reused while key, ETag and size match; a same-size object with
a new ETag hashed again; removed keys dropped; directory markers and keys
outside data/ skipped; a
short read retried and then reported; the --max-tb guard; and the digests
themselves.

Needs pyarrow and boto3 (for the session it replaces).

Run: python3 tests/test_checksums.py
"""
import hashlib
import io
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import checksums as ck  # noqa: E402

errors: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


class Body:
    def __init__(self, data: bytes, short: bool):
        self.data, self.short = data, short

    def iter_chunks(self, size):
        data = self.data[:-1] if self.short else self.data
        for i in range(0, len(data), 3):
            yield data[i:i + 3]


class FakeS3:
    def __init__(self, objects: dict[str, tuple[bytes, str]], short: dict[str, int]):
        self.objects, self.short, self.gets = objects, short, []

    def get_paginator(self, name):
        objs = self.objects

        class P:
            def paginate(self, Bucket, Prefix):
                keys = sorted(k for k in objs if k.startswith(Prefix))
                # Two pages, so a later page counts.
                half = len(keys) // 2
                for part in (keys[:half], keys[half:]):
                    yield {"Contents": [{"Key": k, "ETag": f'"{objs[k][1]}"',
                                         "Size": len(objs[k][0])} for k in part]}
        return P()

    def get_object(self, Bucket, Key, IfMatch=None):
        self.gets.append(Key)
        if IfMatch is not None and IfMatch != f'"{self.objects[Key][1]}"':
            raise IOError("412 Precondition Failed")
        short = self.short.get(Key, 0) > 0
        if short:
            self.short[Key] -= 1
        return {"Body": Body(self.objects[Key][0], short)}


def run(fake: FakeS3, table: Path, *argv: str) -> int:
    ck.s3_client = lambda: fake
    ck.TABLE = table
    ck.time.sleep = lambda *_: None
    sys.argv = ["checksums.py", "--workers", "2", *argv]
    out = io.StringIO()
    with redirect_stdout(out):
        try:
            return ck.main()
        except SystemExit as exc:
            return 1 if exc.code else 0


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


with tempfile.TemporaryDirectory() as tmp:
    table = Path(tmp) / "checksums.parquet"
    objs = {"data/a.tif": (b"aaaa", "e1"), "data/b.json": (b"bb", "e2"),
            "data/spot/": (b"", "e3"),
            "collections/iceye-sar.json": (b"skip", "e4")}
    fake = FakeS3(dict(objs), {})
    check(run(fake, table) == 0, "first run succeeds")
    rows = ck.read_table(table)
    check(set(rows) == {"data/a.tif", "data/b.json"},
          f"markers and STAC skipped, data kept: {sorted(rows)}")
    check(rows["data/a.tif"]["sha256"] == sha(b"aaaa"), "streamed digest")
    first = ck.listed_at(table)
    check(first is not None, "a complete run records listed_at")

    # Unchanged: nothing is read again.
    fake = FakeS3(dict(objs), {})
    run(fake, table)
    check(fake.gets == [], f"unchanged rows are reused, read {fake.gets}")

    # Same size, new ETag: hashed again. A removed key drops out.
    objs2 = dict(objs)
    objs2["data/a.tif"] = (b"AAAA", "e9")
    del objs2["data/b.json"]
    fake = FakeS3(objs2, {})
    run(fake, table)
    rows = ck.read_table(table)
    check(fake.gets == ["data/a.tif"], f"only the replaced object is read: {fake.gets}")
    check(rows["data/a.tif"]["sha256"] == sha(b"AAAA"), "new digest recorded")
    check("data/b.json" not in rows, "removed key dropped")

    # A short read is retried; one that keeps failing is reported, the run
    # fails, and the good rows are still saved for the next run.
    objs3 = dict(objs2)
    objs3["data/d.tif"] = (b"dddd", "e5")
    objs3["data/e.tif"] = (b"eeee", "e6")
    fake = FakeS3(objs3, {"data/d.tif": 1, "data/e.tif": 99})
    check(run(fake, table) == 1, "a persistent short read fails the run")
    check(ck.listed_at(table) is None, "an incomplete table records no listed_at")
    rows = ck.read_table(table)
    check(rows.get("data/d.tif", {}).get("sha256") == sha(b"dddd"), "a retried read succeeds")
    check("data/e.tif" not in rows, "a failed object is not recorded")
    fake = FakeS3(objs3, {})
    check(run(fake, table) == 0 and fake.gets == ["data/e.tif"], "the rerun hashes only the failure")
    check(ck.listed_at(table) is not None, "the completing rerun records listed_at")
    before = table.read_bytes()
    run(FakeS3(objs3, {}), table)
    check(table.read_bytes() == before, "an unchanged table is not rewritten")

    # Replaced between the listing and the read: the GET is bound to the
    # listed ETag, so the new bytes are never recorded under the old one.
    fake = FakeS3({"data/r.tif": (b"rrrr", "old")}, {})
    real_get = fake.get_object

    def swapped(Bucket, Key, IfMatch=None):
        fake.objects[Key] = (b"RRRR", "new")
        return real_get(Bucket, Key, IfMatch)
    fake.get_object = swapped
    rtable = Path(tmp) / "race.parquet"
    check(run(fake, rtable) == 1, "a replaced object fails the run")
    check("data/r.tif" not in ck.read_table(rtable), "no digest recorded under a stale ETag")

    # The guard refuses a bootstrap-sized job.
    fake = FakeS3({"data/z.tif": (b"z" * 10, "e7")}, {})
    check(run(fake, Path(tmp) / "new.parquet", "--max-tb", "0.000000000001") == 1,
          "--max-tb stops a large job")
    check(fake.gets == [], "nothing read when the guard stops")

for e in errors:
    print(f"error  {e}")
if errors:
    raise SystemExit(1)
print("OK: the checksum table reuses, rehashes and reports as documented")
