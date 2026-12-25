#!/usr/bin/env python3
"""Checks on the generated catalog in build/catalog/, before it publishes.

- Every asset of every item carries file:size and a sha2-256 file:checksum
  (PTL-AST-003). A missing one means tools/checksums.py has not hashed a
  new file yet. With ALLOW_UNHASHED=1 (ci.yml only: a pull request builds
  against today's upstream but the published checksum table) an asset may
  lack a checksum when its object under data/ was added or replaced after
  the listing that table was completed from; the sync, which publishes,
  never sets it.
- No catalog or collection lists 20 or more items or collections directly
  (PORTO-CORE-078): the year and date subcatalogs must keep it that way.
- Every scene with a GRD has a `visual` asset, and every collection its item
  index, an overview COG with the visual and
  overview roles and an interval (PORTO-FMT-067, PORTO-FMT-072), a
  thumbnail, and styles with exactly one default.
- Every `match` label in a style is a value the collection's items have,
  and every style has at least two (the legend rule).
- Every collection and catalog has `updated` set, and the root's is the
  newest below it.

Run after tools/build.py, tools/overviews.py and tools/build_indexes.py:
    python3 tests/test_generated.py
"""
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build  # noqa: E402
import site_config as cfg  # noqa: E402

CAT = ROOT / "build" / "catalog"
SHA256 = re.compile(r"1220[0-9a-f]{64}")
FANOUT = 20


def load(path: Path) -> dict:
    return json.loads(path.read_text())


def walk(path: Path, errors: list[str], items: list[dict] | None = None) -> list[dict]:
    """Every item under the catalog or collection at path, checking fan-out."""
    items = [] if items is None else items
    doc = load(path)
    flat = [x for x in doc["links"] if x["rel"] == "item"]
    children = [x for x in doc["links"] if x["rel"] == "child"]
    leaf_children = [x for x in children if x["href"].endswith("collection.json")]
    if len(flat) + len(leaf_children) >= FANOUT:
        errors.append(f"{path.relative_to(CAT)}: {len(flat) + len(leaf_children)} "
                      "ungrouped children")
    for x in flat:
        items.append(load(path.parent / x["href"]))
    for x in children:
        walk(path.parent / x["href"], errors, items)
    return items


def unhashed_allowed() -> set[str]:
    """Bucket keys that may lack a checksum when ALLOW_UNHASHED=1: objects under
    data/ (the prefix tools/checksums.py hashes) that the published table
    does not cover at their listed ETag and that were modified after the
    listing the table was completed from (its `listed_at`). Without a
    complete table, none."""
    if os.environ.get("ALLOW_UNHASHED") != "1":
        return set()
    import checksums  # pyarrow, only when the exemption is asked for
    since = checksums.listed_at(ROOT / "sources" / "checksums.parquet")
    if since is None:
        print("note   no complete published checksum table; nothing is excused")
        return set()
    sums = checksums.read_table(ROOT / "sources" / "checksums.parquet")
    listing = json.loads((ROOT / "sources" / "listing.json").read_text())
    return {r["key"] for r in listing
            if r["key"].startswith("data/") and r["last_modified"] >= since
            and (r["key"] not in sums or sums[r["key"]]["etag"] != r["etag"])}


def check_item_assets(items: list[dict], allowed: set[str]) -> list[str]:
    bad = []
    excused = 0
    for it in items:
        for key, a in it["assets"].items():
            if not isinstance(a.get("file:size"), int) or a["file:size"] <= 0:
                bad.append(f"{it['id']} {key}: no file:size")
            if not SHA256.fullmatch(str(a.get("file:checksum", ""))):
                if build.upstream_key(a["href"]) in allowed:
                    excused += 1
                else:
                    bad.append(f"{it['id']} {key}: no sha2-256 file:checksum")
            if not a.get("description") or not a.get("title"):
                bad.append(f"{it['id']} {key}: no title or description")
    if excused:
        print(f"note   {excused} assets new since the published checksum table "
              "have no checksum yet (ALLOW_UNHASHED=1); the sync hashes them")
    return bad


def match_labels(expr) -> list:
    if not (isinstance(expr, list) and expr and expr[0] == "match"):
        return []
    return expr[2:-1:2]


def check_collection(cdir: Path, items: list[dict]) -> list[str]:
    coll = load(cdir / "collection.json")
    cid = coll["id"]
    errors = []
    assets = coll["assets"]
    # ALLOW_STALE_VISUALS=1 (ci.yml only): a pull request that changes the
    # visual settings builds against the published visuals table, whose rows
    # are then out of date, so its scenes have no `visual` and the collection
    # no overview until the change is rendered and published by hand. Only a
    # collection with such a scene is excused; sync.yml never sets it.
    allow = os.environ.get("ALLOW_STALE_VISUALS") == "1"
    unvisual = [it["id"] for it in items
                if "grd-cog" in it["assets"] and "visual" not in it["assets"]]
    for key in ("items", "overview", "thumbnail"):
        if key not in assets and not (key == "overview" and allow and unvisual):
            errors.append(f"{cid}: no `{key}` asset")
    if unvisual and not allow:
        errors.append(f"{cid}: {len(unvisual)} scenes with a GRD and no visual, "
                      f"e.g. {unvisual[0]}")
    ov = assets.get("overview", {})
    if ov and not ({"visual", "overview"} <= set(ov.get("roles", []))
                   and ov.get("type") == cfg.COG_TYPE
                   and ov.get("start_datetime") and ov.get("end_datetime")):
        errors.append(f"{cid}: the overview lacks the COG type, roles or interval")
    styles = {k: a for k, a in assets.items() if "style" in a.get("roles", [])}
    defaults = [k for k, a in styles.items() if "default" in a["roles"]]
    if len(defaults) != 1:
        errors.append(f"{cid}: {len(defaults)} default styles")
    values = cfg.style_values([cfg.tile_properties(it) for it in items])
    for key, a in styles.items():
        doc = load(cdir / a["href"])
        fill = next(x for x in doc["layers"] if x["type"] == "fill")
        color = fill["paint"]["fill-color"]
        labels = match_labels(color)
        if labels:
            field = color[1][1]
            extra = [v for v in labels if v not in values.get(field, [])]
            if extra:
                errors.append(f"{cid} {key}: legend lists {extra}, absent from the data")
            if len(labels) < 2:
                errors.append(f"{cid} {key}: one category paints every item alike")
    for key, a in assets.items():
        if "://" not in a["href"] and not SHA256.fullmatch(str(a.get("file:checksum", ""))):
            errors.append(f"{cid}: asset {key} has no file:checksum")
    if not coll.get("updated"):
        errors.append(f"{cid}: no `updated`")
    return errors


def main() -> int:
    root = CAT / "catalog.json"
    if not root.exists():
        print("error  build/catalog/catalog.json is missing; run tools/build.py")
        return 1
    errors: list[str] = []
    all_items = walk(root, errors)
    errors += check_item_assets(all_items, unhashed_allowed())
    newest = []
    for cid in cfg.COLLECTIONS:
        cdir = CAT / cfg.collection_path(cid)
        items = [it for it in all_items if it["collection"] == cid]
        if not items:
            errors.append(f"{cid}: no items")
            continue
        errors += check_collection(cdir, items)
        newest.append(load(cdir / "collection.json").get("updated") or "")
    if newest and load(root).get("updated") != max(newest):
        errors.append("the root's `updated` is not the newest collection's")
    for e in errors[:50]:
        print(f"error  {e}")
    if len(errors) > 50:
        print(f"... and {len(errors) - 50} more")
    if errors:
        return 1
    print(f"OK: {len(all_items)} items, every asset sized and checksummed; "
          f"{len(cfg.COLLECTIONS)} collections with index, overview, "
          "thumbnail and styles")
    return 0


if __name__ == "__main__":
    sys.exit(main())
