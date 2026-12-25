#!/usr/bin/env python3
"""Download ICEYE's static STAC and list its bucket into sources/.

    python3 tools/fetch_upstream.py

Writes, all ignored by git:

- sources/listing.json: every object in s3://iceye-open-data-catalog with
  its ETag, size and LastModified (about 11,400 rows, 12 LIST requests).
  tools/build.py takes file sizes from it and checks that every asset href
  names an object that exists. tools/sync.py hashes it to detect change.
- sources/upstream/: catalog.json, collections/*.json and the item JSON
  under stac-items/ (about 800 small files). A file is downloaded again only
  when its ETag moved, and a file that left the bucket is removed.
- sources/checksums.parquet, sources/cogs.parquet and
  sources/visuals.parquet: the published tables of tools/checksums.py,
  tools/cog_check.py and tools/visuals.py, when no local copy exists, so a
  fresh checkout or a CI runner hashes, checks and draws only what is new.
- sources/fetched_at.txt: the UTC time of the listing.

The bucket is public: every read is anonymous and in us-west-2.
"""
from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import site_config as cfg  # noqa: E402

SOURCES = ROOT / "sources"
UPSTREAM = SOURCES / "upstream"
LISTING = SOURCES / "listing.json"
ETAGS = UPSTREAM / ".etags.json"
FETCHED = SOURCES / "fetched_at.txt"
TABLES = ("checksums.parquet", "cogs.parquet", "visuals.parquet")


def s3_client():
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config
    # Anonymous, on AWS itself: never a Source Cooperative endpoint that a
    # publish step may have left in the environment.
    return boto3.session.Session().client(
        "s3", region_name="us-west-2",
        endpoint_url="https://s3.us-west-2.amazonaws.com",
        config=Config(signature_version=UNSIGNED, max_pool_connections=32,
                      retries={"max_attempts": 10, "mode": "standard"}))


def list_bucket(s3) -> list[dict]:
    rows = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=cfg.BUCKET):
        for o in page.get("Contents", []):
            rows.append({"key": o["Key"], "etag": o["ETag"].strip('"'),
                         "size": o["Size"],
                         "last_modified": o["LastModified"].astimezone(
                             timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    if not rows:
        sys.exit("the upstream listing is empty; refusing to continue")
    return sorted(rows, key=lambda r: r["key"])


def is_stac(key: str) -> bool:
    """The STAC JSON this build reads: the root, the collections and items."""
    if key == "catalog.json":
        return True
    if key.startswith("collections/") and key.endswith(".json"):
        return True
    # stac-items/summary/ holds GeoJSON and HTML maps, not items.
    return (key.startswith("stac-items/") and key.endswith(".json")
            and not key.startswith("stac-items/summary/"))


def fetch_stac(s3, rows: list[dict]) -> int:
    old = json.loads(ETAGS.read_text()) if ETAGS.exists() else {}
    want = {r["key"]: r["etag"] for r in rows if is_stac(r["key"])}
    todo = [k for k, e in want.items()
            if old.get(k) != e or not (UPSTREAM / k).exists()]

    def get(key: str) -> None:
        # IfMatch binds the read to the listed version, so a file replaced
        # after the listing fails here instead of being stored under the
        # old ETag.
        body = s3.get_object(Bucket=cfg.BUCKET, Key=key,
                             IfMatch=f'"{want[key]}"')["Body"].read()
        json.loads(body)  # a truncated or non-JSON file stops the fetch
        path = UPSTREAM / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)

    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(get, todo))
    for key in set(old) - set(want):
        (UPSTREAM / key).unlink(missing_ok=True)
    ETAGS.write_text(json.dumps(want, indent=1, sort_keys=True) + "\n")
    return len(todo)


def fetch_table(name: str) -> None:
    """The published copy of a table, unless a local one exists. Only a 404
    means there is none yet; any other failure stops the fetch, so an
    outage cannot start a full rehash of 7 TB."""
    path = SOURCES / name
    if path.exists():
        return
    url = f"{cfg.PUBLIC_BASE}/{name}"
    try:
        with urllib.request.urlopen(url, timeout=120) as resp:
            data = resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            print(f"no published {name} yet")
            return
        raise
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def main() -> int:
    SOURCES.mkdir(exist_ok=True)
    UPSTREAM.mkdir(exist_ok=True)
    s3 = s3_client()
    when = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = list_bucket(s3)
    n = fetch_stac(s3, rows)
    LISTING.write_text(json.dumps(rows, indent=0) + "\n")
    for name in TABLES:
        fetch_table(name)
    FETCHED.write_text(when + "\n")
    print(f"{len(rows)} objects listed; {n} STAC files downloaded at {when}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
