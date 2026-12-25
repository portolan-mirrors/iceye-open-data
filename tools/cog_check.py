#!/usr/bin/env python3
"""Keep sources/cogs.parquet: a COG check of every upstream GeoTIFF.

    python3 tools/cog_check.py                 # check what is new or changed
    python3 tools/cog_check.py --workers 16

ICEYE calls every product a Cloud-Optimized GeoTIFF. tools/build.py gives a
GeoTIFF asset the COG media type only when this table says rio-cogeo's
validator passed it, and the GeoTIFF media type otherwise. The table has one
row per GeoTIFF (.tif or .tiff) under data/: key, ETag, whether it is a valid COG, and
the validator's first error. A row is reused while the key and ETag match
sources/listing.json (tools/fetch_upstream.py), so a sync checks only new
and replaced files. The validator reads the TIFF header with HTTP range
requests, not the whole file.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import site_config as cfg  # noqa: E402

LISTING = ROOT / "sources" / "listing.json"
TABLE = ROOT / "sources" / "cogs.parquet"


def read_table(path: Path | None = None) -> dict[str, dict]:
    path = path or TABLE
    if not path.exists():
        return {}
    import pyarrow.parquet as pq
    return {r["key"]: r for r in pq.read_table(path).to_pylist()}


def write_table(rows: list[dict], path: Path | None = None) -> None:
    path = path or TABLE
    import pyarrow as pa
    import pyarrow.parquet as pq
    rows = sorted(rows, key=lambda r: r["key"])
    table = pa.table({
        "key": pa.array([r["key"] for r in rows], pa.string()),
        "etag": pa.array([r["etag"] for r in rows], pa.string()),
        "is_cog": pa.array([r["is_cog"] for r in rows], pa.bool_()),
        "error": pa.array([r["error"] for r in rows], pa.string())})
    tmp = path.with_suffix(".tmp")
    pq.write_table(table, tmp, compression="zstd")
    tmp.replace(path)


class Unreadable(Exception):
    """The file could not be read. Not a verdict: it is checked again."""


def head_etag(key: str) -> str:
    """The object's current ETag, from an anonymous HEAD request."""
    req = urllib.request.Request(cfg.UPSTREAM_BASE + key, method="HEAD")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.headers.get("ETag", "").strip('"')
    except OSError as exc:
        raise Unreadable(f"{key}: HEAD failed: {exc}") from exc


def validate(key: str, etag: str, head=head_etag) -> tuple[bool, str | None]:
    """Validate the object, and only the version with the listed ETag: the
    ETag is checked before and after the read, so a file replaced meanwhile
    is reported unreadable and checked again on the next run."""
    from rio_cogeo.cogeo import cog_validate
    url = cfg.UPSTREAM_BASE + key
    if head(key) != etag:
        raise Unreadable(f"{key}: changed since the listing")
    try:
        ok, errors, _warnings = cog_validate(url, quiet=True)
    except Exception as exc:  # noqa: BLE001 - re-raised as not checked
        raise Unreadable(f"{key}: {exc}") from exc
    if head(key) != etag:
        raise Unreadable(f"{key}: replaced during the check")
    return bool(ok), (errors[0][:500] if errors else None)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args()
    if not LISTING.exists():
        sys.exit(f"{LISTING} is missing; run tools/fetch_upstream.py")
    # Header reads only: do not let GDAL list each product directory. The
    # bucket is public: never sign with a profile from the environment,
    # whose expired session would fail every read.
    os.environ.setdefault("GDAL_DISABLE_READDIR_ON_OPEN", "EMPTY_DIR")
    os.environ["AWS_NO_SIGN_REQUEST"] = "YES"
    for var in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE", "AWS_ACCESS_KEY_ID",
                "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        os.environ.pop(var, None)
    tifs = [r for r in json.loads(LISTING.read_text())
            if r["key"].startswith("data/") and cfg.is_geotiff(r["key"])]
    old = read_table()
    done = [old[r["key"]] for r in tifs
            if r["key"] in old and old[r["key"]]["etag"] == r["etag"]]
    todo = [r for r in tifs
            if not (r["key"] in old and old[r["key"]]["etag"] == r["etag"])]
    print(f"{len(tifs)} GeoTIFFs; {len(done)} checked before; {len(todo)} to check",
          flush=True)

    failed: list[str] = []

    def work(r: dict) -> dict | None:
        try:
            ok, err = validate(r["key"], r["etag"])
        except Unreadable as exc:
            failed.append(str(exc)[:300])
            return None
        return {"key": r["key"], "etag": r["etag"], "is_cog": ok, "error": err}

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        new = [row for row in pool.map(work, todo) if row is not None]
    rows = done + new
    if new or len(old) != len(rows):
        write_table(rows)
    bad = [r for r in rows if not r["is_cog"]]
    print(f"{len(rows) - len(bad)} valid COGs, {len(bad)} not", flush=True)
    for r in bad[:10]:
        print(f"  not a COG: {r['key']}: {r['error']}")
    for msg in failed[:10]:
        print(f"  unreadable, not recorded: {msg}")
    if failed:
        print(f"{len(failed)} files could not be read; rerun to check them")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
