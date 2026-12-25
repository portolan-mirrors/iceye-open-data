#!/usr/bin/env python3
"""Write each collection's derived files next to its collection.json.

    .venv/bin/python tools/build_indexes.py

Run it after tools/build.py and tools/overviews.py. Per collection in
build/catalog/ it writes:

- items.parquet: every item JSON as one stac-geoparquet row (PORTO-FMT-040),
  with absolute links. The item JSON stays normative; the build checks one
  row per item.
- footprints.pmtiles: one polygon and one centre point per item, in the
  layers "scenes" and "scene_centres", which the styles read. It is a
  collection asset (`footprints`) as well as a `pmtiles` link, because a
  browser draws assets, not links.
- overview.tif: copied from build/overviews/ when tools/overviews.py built
  it from the same items, and declared as the collection's overview asset.

Then it sets file:size and file:checksum on every asset the collection
hosts itself (the index, the tiles, the overview, the thumbnail, the
styles). Needs stac-geoparquet and pyarrow (requirements.txt) and tippecanoe
on PATH.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urljoin

import pyarrow.parquet as pq
from stac_geoparquet.arrow import parse_stac_items_to_arrow, to_parquet

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import docs  # noqa: E402
import site_config as cfg  # noqa: E402

OUT = ROOT / "build" / "catalog"
OVERVIEWS = ROOT / "build" / "overviews"
CHANGES = ROOT / "build" / "sync-collections.json"


def child_docs(directory: Path, doc: dict) -> list[tuple[Path, dict]]:
    out = []
    for link in doc["links"]:
        if link["rel"] == "child":
            path = directory / link["href"]
            out.append((path.parent, json.loads(path.read_text())))
    return out


def load_items(cdir: Path) -> list[tuple[Path, dict]]:
    """(item path, item) for every item under the collection's year and date
    subcatalogs, in link order."""
    coll = json.loads((cdir / "collection.json").read_text())
    items = []
    for ydir, ycat in child_docs(cdir, coll):
        for ddir, dcat in child_docs(ydir, ycat):
            for link in dcat["links"]:
                if link["rel"] == "item":
                    path = ddir / link["href"]
                    items.append((path, json.loads(path.read_text())))
    return items


def absolute_links(path: Path, item: dict) -> dict:
    """A copy of the item whose links resolve from anywhere, plus a self
    link: a row of items.parquet sits far from the item's own directory."""
    base = f"{cfg.PUBLIC_BASE}/{path.relative_to(OUT).as_posix()}"
    out = dict(item)
    links = [{"rel": "self", "href": base, "type": "application/geo+json"}]
    for link in item["links"]:
        link = dict(link)
        if "://" not in link["href"]:
            link["href"] = urljoin(base, link["href"])
        links.append(link)
    out["links"] = links
    return out


def write_items_parquet(cdir: Path, items: list[tuple[Path, dict]]) -> pq.ParquetFile:
    out = cdir / "items.parquet"
    table = parse_stac_items_to_arrow([absolute_links(p, i) for p, i in items])
    to_parquet(table, out)
    pf = pq.ParquetFile(out)
    if pf.metadata.num_rows != len(items):
        raise SystemExit(f"{out}: {pf.metadata.num_rows} rows for {len(items)} items")
    return pf


def describe_table(coll: dict, pf: pq.ParquetFile) -> None:
    """Put the item index's columns, from the file written, on its asset
    and on the collection (table extension), described as in the root
    agent guide. The collection's table is its item index, and clients
    such as the catalog grader read table:columns there."""
    schema = pf.schema_arrow
    columns = [
        {"name": f.name, "type": str(f.type).split("<")[0],
         "description": docs.column_note(f.name)}
        for f in schema]
    for obj in (coll["assets"]["items"], coll):
        obj["table:row_count"] = pf.metadata.num_rows
        obj["table:primary_geometry"] = "geometry"
        obj["table:columns"] = columns
    if cfg.TABLE_EXT not in coll["stac_extensions"]:
        coll["stac_extensions"].append(cfg.TABLE_EXT)


def centroid(geom: dict) -> list[float]:
    ring = geom["coordinates"][0][:-1]
    return [sum(p[0] for p in ring) / len(ring),
            sum(p[1] for p in ring) / len(ring)]


def features(items: list[tuple[Path, dict]]) -> list[tuple[dict, dict]]:
    out = []
    for _, it in sorted(items, key=lambda pi: pi[1]["id"]):
        props = cfg.tile_properties(it)
        if it["geometry"]["type"] != "Polygon":
            raise SystemExit(f"{it['id']}: footprint is a {it['geometry']['type']}")
        out.append((
            {"type": "Feature", "properties": props, "geometry": it["geometry"]},
            {"type": "Feature", "properties": props,
             "geometry": {"type": "Point", "coordinates": centroid(it["geometry"])}},
        ))
    return out


def write_footprints(cdir: Path, items: list[tuple[Path, dict]]) -> int:
    feats = features(items)
    with tempfile.TemporaryDirectory() as tmp:
        polys = Path(tmp) / "scenes.geojsonl"
        points = Path(tmp) / "centres.geojsonl"
        with polys.open("w") as fp, points.open("w") as fc:
            for poly, point in feats:
                fp.write(json.dumps(poly) + "\n")
                fc.write(json.dumps(point) + "\n")
        # tippecanoe records its command line in the archive metadata. Run it
        # in the temp dir with relative paths, so the same items give the
        # same bytes and an unchanged collection is not re-uploaded.
        subprocess.run([
            "tippecanoe", "-q", "--force", "-o", "footprints.pmtiles",
            "-Z0", "-z12", "-r1", "--no-feature-limit", "--no-tile-size-limit",
            "-L", f"scenes:{polys.name}", "-L", f"scene_centres:{points.name}",
        ], check=True, cwd=tmp)
        shutil.move(Path(tmp) / "footprints.pmtiles", cdir / "footprints.pmtiles")
    write_footprints_parquet(cdir, [poly for poly, _ in feats])
    return len(feats)


def write_footprints_parquet(cdir: Path, polys: list[dict]) -> None:
    """footprints.parquet: the GeoParquet the PMTiles' `scenes` layer is cut
    from, one polygon per scene with the same properties. A PMTiles asset
    must name the GeoParquet it renders (PORTO-FMT-062, rashid PTL-AST-009);
    items.parquet is the item index, not the rendered layer."""
    import geopandas as gpd
    gdf = gpd.GeoDataFrame.from_features(polys, crs="EPSG:4326")
    gdf.to_parquet(cdir / "footprints.parquet", index=False, compression="zstd",
                   write_covering_bbox=True)


def overview_title(pixel_m: int) -> str:
    """The overview asset's title. tools/overviews.py compares a published
    overview's title with it, so a mosaic drawn by an earlier method is not
    reused."""
    return f"Overview mosaic of the scenes, beta0 dB ({pixel_m} m, {cfg.OVERVIEW_METHOD})"


def add_footprints_asset(coll: dict) -> None:
    """Declare footprints.pmtiles as an asset, beside its pmtiles link."""
    coll["assets"]["footprints"] = {
        "href": "./footprints.pmtiles",
        "type": "application/vnd.pmtiles",
        "title": "Scene footprints and centres (PMTiles)",
        "description": (
            "Vector tiles, zoom 0 to 12: one polygon per scene in the layer "
            "`scenes` and its centre point in `scene_centres`, with the "
            "properties the styles colour by. The styles read them."),
        "roles": ["visual"],
    }
    coll["assets"]["footprints-parquet"] = {
        "href": "./footprints.parquet",
        "type": "application/vnd.apache.parquet",
        "title": "Scene footprints (GeoParquet)",
        "description": (
            "One polygon per scene with the properties the styles colour by: the "
            "GeoParquet the `scenes` layer of footprints.pmtiles is cut from. For "
            "every item field, query items.parquet."),
        "roles": ["data"],
    }


def stretch_note(items: list[tuple[Path, dict]]) -> str:
    """How the scenes in the mosaic were stretched, counted from the items."""
    own = sum(1 for _, it in items
              if "own p2 to p98" in it["assets"].get("visual", {}).get("description", ""))
    if not own:
        return "stretched over the collection's fixed range, so scenes meet without a brightness step"
    return (f"stretched over the collection's fixed range, except {own} whose own 2nd to 98th "
            "percentile was used (more than a quarter of their pixels fall outside it), "
            "which can differ in brightness from their neighbours")


def add_overview(cdir: Path, coll: dict, digest: str, note: str) -> bool:
    """Copy the overview COG in when it was built from these items."""
    cid = coll["id"]
    tif, meta = OVERVIEWS / f"{cid}.tif", OVERVIEWS / f"{cid}.json"
    if not (tif.exists() and meta.exists()):
        print(f"warning: {cid}: no overview; run tools/overviews.py", file=sys.stderr)
        return False
    info = json.loads(meta.read_text())
    if info.get("overview_digest") != digest:
        print(f"warning: {cid}: the overview was built from other scenes; "
              "run tools/overviews.py", file=sys.stderr)
        return False
    shutil.copy2(tif, cdir / "overview.tif")
    coll["assets"]["overview"] = {
        "href": "./overview.tif",
        "type": cfg.COG_TYPE,
        "title": overview_title(info["pixel_m"]),
        "description": (
            f"The {info['scenes']} scenes' visuals (calibrated beta0 in dB, "
            f"{note}) averaged to {info['pixel_m']} m Web "
            "Mercator pixels and mosaicked, newest on top, as 8-bit RGBA: "
            "the grey value in the red, green and blue bands, transparency "
            "in the fourth. A sparse COG over the scenes' whole extent. Each "
            "item's `visual` asset is the scene at full display resolution; "
            "its GRD is the data."),
        "roles": ["visual", "overview"],
        "gsd": info["pixel_m"],
        "start_datetime": info["start_datetime"],
        "end_datetime": info["end_datetime"],
    }
    return True


def stamp_assets(cdir: Path, coll: dict) -> None:
    """Set file:size and file:checksum on the collection's own assets."""
    for asset in coll["assets"].values():
        href = asset["href"]
        if "://" in href:
            continue
        f = cdir / href
        if not f.exists():
            # Only before the first tools/thumbnails.sh run. tests/test_links.py
            # fails on the missing file, so it cannot be published.
            print(f"warning: {cdir.name}: asset {href} is missing", file=sys.stderr)
            continue
        data = f.read_bytes()
        asset["file:size"] = len(data)
        asset["file:checksum"] = "1220" + hashlib.sha256(data).hexdigest()


def main() -> int:
    changes = json.loads(CHANGES.read_text())
    done = 0
    for cid in cfg.COLLECTIONS:
        cdir = OUT / cfg.collection_path(cid)
        path = cdir / "collection.json"
        coll = json.loads(path.read_text())
        items = load_items(cdir)
        if len(items) != changes[cid]["items"]:
            raise SystemExit(f"{cid}: {len(items)} item files, the build "
                             f"made {changes[cid]['items']}")
        describe_table(coll, write_items_parquet(cdir, items))
        write_footprints(cdir, items)
        add_footprints_asset(coll)
        add_overview(cdir, coll, changes[cid]["overview_digest"], stretch_note(items))
        stamp_assets(cdir, coll)
        path.write_text(json.dumps(coll, indent=2, ensure_ascii=False) + "\n")
        print(f"{cid}: {len(items)} items")
        done += 1
    if done != len(changes):
        raise SystemExit(f"indexed {done} collections, the build made {len(changes)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
