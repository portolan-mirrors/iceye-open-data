#!/usr/bin/env python3
"""Keep sources/checksums.parquet: the sha2-256 of every upstream file.

    python3 tools/checksums.py                 # hash what is new or changed
    python3 tools/checksums.py --workers 16    # S3 streams at once

Each item asset gets `file:checksum` from this table (tools/build.py). The
table has one row per object under data/ (directory markers aside), with its
key, ETag, size and sha256 hex digest. A row is reused while the key, ETag
and size match the bucket listing, so only new and replaced objects are
read. ICEYE uploaded almost every large file in parts, so its ETags are not
MD5 digests and cannot stand in for a checksum. The first run streams the
whole archive (about 7.3 TB, a few hours in us-west-2), and a weekly sync
streams only the week's new products.

The bytes are read anonymously and streamed through the hash. Nothing is
written to disk but the table. tools/fetch_upstream.sh downloads the
published copy (`<public_base>/checksums.parquet`) first, so a fresh
checkout or a CI runner starts from the last published table.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import threading
import time
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TABLE = ROOT / "sources" / "checksums.parquet"
BUCKET = "iceye-open-data-catalog"
PREFIXES = ("data/",)
CHUNK = 8 * 1024 * 1024


def s3_client():
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config
    return boto3.session.Session().client(
        "s3", region_name="us-west-2", endpoint_url="https://s3.us-west-2.amazonaws.com",
        config=Config(signature_version=UNSIGNED, max_pool_connections=64,
                      retries={"max_attempts": 10, "mode": "standard"},
                      read_timeout=300))


def listing(s3) -> list[dict]:
    rows = []
    for prefix in PREFIXES:
        for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
            for o in page.get("Contents", []):
                if o["Key"].endswith("/"):
                    continue
                rows.append({"key": o["Key"], "etag": o["ETag"].strip('"'),
                             "size": o["Size"]})
    if not rows:
        sys.exit("the upstream listing is empty")
    return rows


def listed_at(path: Path | None = None) -> str | None:
    """The `listed_at` of a complete table, or None."""
    path = path or TABLE
    if not path.exists():
        return None
    import pyarrow.parquet as pq
    meta = pq.read_schema(path).metadata or {}
    value = meta.get(b"listed_at")
    return value.decode() if value else None


def read_table(path: Path | None = None) -> dict[str, dict]:
    path = path or TABLE
    if not path.exists():
        return {}
    import pyarrow.parquet as pq
    return {r["key"]: r for r in pq.read_table(path).to_pylist()}


def write_table(rows: list[dict], path: Path | None = None,
                listed_at: str | None = None) -> None:
    """Write the table. `listed_at`, the time of the listing that every row
    was checked against, goes in the schema metadata only when the run hashed
    every listed object: then an object missing from the table was added or
    replaced after that time (tests/test_generated.py relies on this)."""
    path = path or TABLE
    import pyarrow as pa
    import pyarrow.parquet as pq
    rows = sorted(rows, key=lambda r: r["key"])
    table = pa.table({
        "key": [r["key"] for r in rows], "etag": [r["etag"] for r in rows],
        "size": pa.array([r["size"] for r in rows], pa.int64()),
        "sha256": [r["sha256"] for r in rows]})
    if listed_at:
        table = table.replace_schema_metadata({"listed_at": listed_at})
    tmp = path.with_suffix(".tmp")
    pq.write_table(table, tmp, compression="zstd")
    tmp.replace(path)


def sha256_of(s3, key: str, size: int, etag: str | None = None,
              attempts: int = 5) -> str:
    """Stream one object through sha256. With `etag`, the GET is bound to
    the listed version (IfMatch), so an object replaced between the listing
    and the read fails instead of recording new bytes under the old ETag."""
    for attempt in range(1, attempts + 1):
        try:
            h = hashlib.sha256()
            n = 0
            kw = {"IfMatch": f'"{etag}"'} if etag else {}
            body = s3.get_object(Bucket=BUCKET, Key=key, **kw)["Body"]
            for chunk in body.iter_chunks(CHUNK):
                h.update(chunk)
                n += len(chunk)
            if n != size:
                raise IOError(f"read {n} of {size} bytes")
            return h.hexdigest()
        except Exception as exc:  # noqa: BLE001 - retried, then raised
            if attempt == attempts:
                raise
            print(f"  retry {key}: {exc}", flush=True)
            time.sleep(2 ** attempt)
    raise AssertionError("unreachable")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--max-tb", type=float, default=None,
                    help="refuse to start when more than this many TB need hashing")
    ap.add_argument("--save-every", type=int, default=200,
                    help="write the table after this many new hashes")
    args = ap.parse_args()

    s3 = s3_client()
    started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    objects = listing(s3)
    old = read_table()
    done, todo = [], []
    for o in objects:
        prev = old.get(o["key"])
        if prev and prev["etag"] == o["etag"] and prev["size"] == o["size"]:
            done.append(prev)
        else:
            todo.append(o)
    total = sum(o["size"] for o in todo)
    print(f"{len(objects)} objects; {len(done)} hashed before; "
          f"{len(todo)} to hash ({total / 1e12:.2f} TB)", flush=True)
    if args.max_tb is not None and total > args.max_tb * 1e12:
        sys.exit(f"{total / 1e12:.2f} TB to hash is over --max-tb {args.max_tb}. "
                 "Is the published checksums.parquet missing? Bootstrap by hand "
                 "(README.md) instead of on a runner.")
    if not todo:
        # Objects that left the bucket drop out. An unchanged table is not
        # rewritten, so its bytes (and the published copy) stay the same.
        if len(old) != len(done) or listed_at() is None:
            write_table(done, listed_at=started)
        return 0

    lock = threading.Lock()
    state = {"bytes": 0, "since_save": 0, "failed": []}
    start = time.time()

    def work(o):
        o = dict(o, sha256=sha256_of(s3, o["key"], o["size"], o["etag"]))
        with lock:
            done.append(o)
            state["bytes"] += o["size"]
            state["since_save"] += 1
            if state["since_save"] >= args.save_every:
                write_table(done)
                state["since_save"] = 0
                rate = state["bytes"] / (time.time() - start)
                left = (total - state["bytes"]) / rate if rate else 0
                print(f"  {state['bytes'] / 1e12:.2f}/{total / 1e12:.2f} TB, "
                      f"{rate / 1e9:.2f} GB/s, about {left / 3600:.1f} h left", flush=True)

    # Biggest first, so the long reads overlap and the tail is short.
    todo.sort(key=lambda o: -o["size"])
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(work, o): o for o in todo}
        for f in as_completed(futures):
            try:
                f.result()
            except Exception as exc:  # noqa: BLE001 - reported below
                state["failed"].append(futures[f]["key"])
                print(f"  FAILED {futures[f]['key']}: {exc}", flush=True)
    write_table(done, listed_at=None if state["failed"] else started)
    print(f"hashed {len(todo) - len(state['failed'])} objects in "
          f"{(time.time() - start) / 60:.0f} min", flush=True)
    if state["failed"]:
        print(f"{len(state['failed'])} objects failed; rerun to retry them")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
