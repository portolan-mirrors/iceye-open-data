#!/usr/bin/env python3
"""Every collection with items has a stac-geoparquet index next to it.

For each collection.json under build/catalog/ that has items (item links in
its own tree), checks:
- `items.parquet` exists beside it, and the collection links it as an asset;
- the file is stac-geoparquet: it has `type`, `stac_version`, `id`,
  `geometry`, `bbox` and `assets` columns;
- it holds one row per item JSON in the collection's tree, with the same ids.

A single-file collection carries its data at collection level and has no
items (PORTO-CORE-017, rashid PTL-COL-001). It is exempt, and this test
says so instead of failing. Capella has none today.

Collections sit one level down, under their grouping catalog
(`<group>/<collection>/collection.json`).

Run after tools/build.py and tools/build_indexes.py:
    python3 tests/test_item_indexes.py
"""
import json
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urljoin

import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import site_config as cfg  # noqa: E402

CAT = ROOT / "build" / "catalog"
REQUIRED = {"type", "stac_version", "id", "geometry", "bbox", "assets"}


def item_ids(cdir: Path) -> Counter:
    ids = Counter()
    for p in cdir.rglob("*.json"):
        if p.name in ("collection.json", "catalog.json"):
            continue
        d = json.loads(p.read_text())
        if d.get("type") == "Feature":
            ids[d["id"]] += 1
    return ids


def check_collection(cpath: Path, exempt: list | None = None,
                     root: Path = CAT) -> list[str]:
    cdir = cpath.parent
    coll = json.loads(cpath.read_text())
    ids = item_ids(cdir)
    if not ids:
        if exempt is not None:
            exempt.append(cdir.name)
        return []
    errors = []
    index = cdir / "items.parquet"
    if not index.exists():
        return [f"{cdir.name}: has {len(ids)} items but no items.parquet"]
    # Each href resolved against the collection's published URL must be the
    # index this test reads, so a link to some other file cannot pass.
    rel = cdir.relative_to(root).as_posix()
    base = f"{cfg.PUBLIC_BASE}/{rel}/collection.json"
    want = f"{cfg.PUBLIC_BASE}/{rel}/items.parquet"
    href = coll.get("assets", {}).get("items", {}).get("href")
    if href is None:
        errors.append(f"{cdir.name}: collection.json has no `items` asset")
    elif urljoin(base, str(href)) != want:
        errors.append(f"{cdir.name}: the `items` asset ({href}) does not resolve to {want}")
    schema = pq.read_schema(index)
    missing = REQUIRED - set(schema.names)
    if missing:
        errors.append(f"{cdir.name}: items.parquet lacks {sorted(missing)}")
    if "id" not in schema.names:
        return errors
    got = Counter(pq.read_table(index, columns=["id"]).column("id").to_pylist())
    dupes = sorted(k for k, n in got.items() if n > 1)
    if dupes:
        errors.append(f"{cdir.name}: items.parquet repeats {len(dupes)} id(s), e.g. {dupes[0]}")
    if set(got) != set(ids):
        errors.append(f"{cdir.name}: items.parquet ids differ from the item JSON "
                      f"({len(set(got) - set(ids))} extra, {len(set(ids) - set(got))} missing)")
    twice = sorted(k for k, n in ids.items() if n > 1)
    if twice:
        errors.append(f"{cdir.name}: {len(twice)} item id(s) appear in more than one item file")
    return errors


def self_test() -> list[str]:
    """The checks catch what they claim to, on small fake trees."""
    import tempfile
    import pyarrow as pa

    def tree(tmp: Path, name: str, rows: list[str], href: str, items=("A", "B")) -> Path:
        cdir = tmp / name
        (cdir / "x").mkdir(parents=True)
        for i in items:
            (cdir / "x" / f"{i}.json").write_text(json.dumps({"type": "Feature", "id": i}))
        (cdir / "collection.json").write_text(json.dumps(
            {"type": "Collection", "assets": {"items": {"href": href}}}))
        cols = {c: [None] * len(rows) for c in REQUIRED - {"id"}}
        pq.write_table(pa.table({"id": rows, **{c: pa.array(v, pa.string())
                                              for c, v in cols.items()}}), cdir / "items.parquet")
        return cdir / "collection.json"

    bad = []
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        if check_collection(tree(tmp, "ok", ["A", "B"], "./items.parquet"), root=tmp):
            bad.append("a good index failed")
        if not check_collection(tree(tmp, "dup", ["A", "A", "B"], "./items.parquet"), root=tmp):
            bad.append("a repeated row passed")
        if not check_collection(tree(tmp, "far", ["A", "B"],
                                     "https://example.org/far/items.parquet"), root=tmp):
            bad.append("an asset pointing elsewhere passed")
        renamed = tree(tmp, "renamed", ["A", "B"], "./items.parquet")
        c = json.loads(renamed.read_text())
        c["assets"] = {"index": c["assets"]["items"], "items": {"href": "./other.parquet"}}
        renamed.write_text(json.dumps(c))
        if not check_collection(renamed, root=tmp):
            bad.append("a wrong `items` href passed behind another asset")
        if not check_collection(tree(tmp, "short", ["A"], "./items.parquet"), root=tmp):
            bad.append("a missing row passed")
        abs_ok = tree(tmp, "absok", ["A", "B"], f"{cfg.PUBLIC_BASE}/absok/items.parquet")
        if check_collection(abs_ok, root=tmp):
            bad.append("a canonical absolute link failed")
        ex: list = []
        empty = tmp / "single"
        empty.mkdir()
        (empty / "collection.json").write_text("{}")
        if check_collection(empty / "collection.json", ex, root=tmp) or ex != ["single"]:
            bad.append("a collection without items was not exempt")
    return bad


def main() -> int:
    bad = self_test()
    if bad:
        for b in bad:
            print(f"error  self-test: {b}")
        return 1
    colls = sorted(CAT.glob("*/*/collection.json"))
    if not colls:
        print(f"error  no collections under {CAT}; run tools/build.py first")
        return 1
    exempt: list[str] = []
    errors = [e for c in colls for e in check_collection(c, exempt)]
    for name in exempt:
        print(f"exempt {name}: no items (a single-file collection)")
    for e in errors:
        print(f"error  {e}")
    if errors:
        return 1
    print(f"OK: {len(colls) - len(exempt)} collections with items, each with a "
          f"stac-geoparquet item index; {len(exempt)} exempt (no items)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
