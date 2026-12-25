#!/usr/bin/env python3
"""Build the published catalog in build/catalog/ from ICEYE's static STAC.

    python3 tools/fetch_upstream.py   # sources/upstream/, sources/listing.json
    python3 tools/checksums.py        # sources/checksums.parquet (sha256)
    python3 tools/cog_check.py        # sources/cogs.parquet (COG validation)
    python3 tools/visuals.py          # sources/visuals.parquet, build/visuals/
    python3 tools/build.py            # build/catalog/: STAC JSON and docs
    python3 tools/overviews.py        # build/overviews/: overview COGs
    python3 tools/build_indexes.py    # items.parquet, footprints.pmtiles

ICEYE's root catalog has three children: `iceye-sar`, a collection that
links every item, and two catalogs that group the same items again, by
imaging mode (ten collections) and by interferometric stack (one). This
build keeps the two grouping catalogs and their eleven collections, which
together hold every item once, and drops the `iceye-sar` view, which would
publish each item twice.

Inside a collection, items are grouped into year and then acquisition-date
subcatalogs (UTC), so no catalog lists 20 or more items (PORTO-CORE-078).

The build checks before it writes anything:

- every collection the grouping catalogs list is one this mirror knows
  (tools/site_config.py), and none that it published has gone;
- each item id appears in exactly one of the eleven collections;
- those collections hold the same items as `iceye-sar`, apart from links
  `iceye-sar` makes to files that do not exist (reported, not mirrored);
- every asset href names an object in the bucket listing.

The standard library only: CI runs it without installing anything. Reading
the checksum and COG tables needs pyarrow; without them the build still
runs and reports what it could not stamp.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import site_config as cfg  # noqa: E402
import docs  # noqa: E402

SOURCES = ROOT / "sources"
SRC = SOURCES / "upstream"
LISTING = SOURCES / "listing.json"
FETCHED = SOURCES / "fetched_at.txt"
CHECKSUM_TABLE = SOURCES / "checksums.parquet"
COG_TABLE = SOURCES / "cogs.parquet"
VISUAL_TABLE = SOURCES / "visuals.parquet"
VISUALS = ROOT / "build" / "visuals"
TRACKED = ROOT / "catalog"
OUT = ROOT / "build" / "catalog"
REPORT = ROOT / "build" / "build-report.json"
CHANGES = ROOT / "build" / "sync-collections.json"
STATE = ROOT / "sync" / "state.json"
ALL_VIEW = "collections/iceye-sar.json"

ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
# Upstream keys that reach the generated docs: no spaces, quotes, backticks,
# angle brackets or newlines, so they cannot open a code fence or comment.
SAFE_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./-]{0,511}")


def load(path: Path) -> dict:
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


def json_text(obj: dict) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def write_json(path: Path, obj: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json_text(obj), encoding="utf-8")


def fail(msg: str) -> None:
    raise SystemExit(f"build failed: {msg}")


def upstream_key(href: str) -> str | None:
    """The bucket key of an absolute upstream href, or None."""
    for host in cfg.UPSTREAM_HOSTS:
        if href.startswith(host):
            return href[len(host):]
    return None


def resolve(base_key: str, href: str) -> str:
    """The bucket key a link in the document at base_key points at."""
    key = upstream_key(href)
    if key is not None:
        return key
    if "://" in href:
        fail(f"{base_key} links outside the ICEYE bucket: {href}")
    parts = base_key.split("/")[:-1]
    for seg in href.split("/"):
        if seg == "..":
            if not parts:
                fail(f"{base_key}: {href} climbs above the bucket root")
            parts.pop()
        elif seg not in ("", "."):
            parts.append(seg)
    return "/".join(parts)


def links(doc: dict, rel: str) -> list[dict]:
    return [x for x in doc.get("links", []) if x.get("rel") == rel]


# --------------------------------------------------------------------------
# Read upstream
# --------------------------------------------------------------------------

def read_tables() -> tuple[dict, dict]:
    """(key -> (etag, size, sha256), key -> (etag, is_cog)), or empty maps
    when a table is missing or pyarrow is not installed."""
    sums: dict[str, tuple[str, int, str]] = {}
    cogs: dict[str, tuple[str, bool]] = {}
    try:
        import pyarrow.parquet as pq
    except ImportError:
        print("note: pyarrow is not installed; no checksums or COG types",
              file=sys.stderr)
        return sums, cogs
    if CHECKSUM_TABLE.exists():
        for r in pq.read_table(CHECKSUM_TABLE).to_pylist():
            sums[r["key"]] = (r["etag"], r["size"], r["sha256"])
    if COG_TABLE.exists():
        for r in pq.read_table(COG_TABLE).to_pylist():
            cogs[r["key"]] = (r["etag"], r["is_cog"])
    return sums, cogs


def read_visuals() -> dict[str, dict]:
    """Rows of sources/visuals.parquet by item id (tools/visuals.py), or an
    empty map when the table is missing or pyarrow is not installed."""
    try:
        import pyarrow.parquet as pq
    except ImportError:
        return {}
    if not VISUAL_TABLE.exists():
        return {}
    return {r["id"]: r for r in pq.read_table(VISUAL_TABLE).to_pylist()}


def visual_asset(cid: str, item: dict, listing: dict[str, dict],
                 visuals: dict[str, dict]) -> dict | None:
    """The scene's `visual` asset, when tools/visuals.py rendered it from
    the GRD now listed, with the collection's current settings."""
    grd = item["assets"].get("grd-cog")
    row = visuals.get(item["id"])
    if grd is None or row is None:
        return None
    key = upstream_key(grd["href"])
    obj = listing.get(key or "")
    if obj is None or not cfg.visual_row_current(row, cid, key, obj["etag"]):
        return None
    if row["stretch"] == "scene":
        how = (f"this scene's own p2 to p98 ({row['db_lo']:g} to {row['db_hi']:g} dB), "
               "because more than a quarter of its pixels fall outside the "
               "collection's range")
    else:
        how = f"the collection's fixed range, {row['db_lo']:g} to {row['db_hi']:g} dB"
    return {
        "href": cfg.visual_href(item["id"]),
        "type": cfg.COG_TYPE,
        "title": "Map image (beta0 dB, Web Mercator)",
        "description": (
            "Derived by this mirror from the GRD, for display, not for "
            "measurement: calibrated beta0 (iceye:calibration_factor times "
            "the squared amplitude), warped by thin-plate spline through the "
            "GRD's ground control points to Web Mercator, averaging power, "
            f"then in dB stretched over {how}, as 8-bit RGBA (grey in the "
            "colour bands, transparency in the fourth). ICEYE's own rasters "
            "have ground control points and no geotransform, which web maps "
            "that read COGs directly cannot draw."),
        "roles": ["visual"],
        "gsd": row["gsd"],
        "proj:code": "EPSG:3857",
        "proj:shape": [row["height"], row["width"]],
        "bands": [{"name": n, "data_type": "uint8"} for n in ("red", "green", "blue", "alpha")],
        "file:size": row["size"],
        "file:checksum": "1220" + row["sha256"],
    }


def item_ids(coll: dict, ckey: str) -> set[str]:
    """The ids of a collection's fetched items."""
    out = set()
    for link in links(coll, "item"):
        path = SRC / resolve(ckey, link["href"])
        if path.exists():
            out.add(load(path).get("id"))
    return out


def missing_item(counts: dict, cid: str, ikey: str) -> None:
    """Classify an item link with no fetched file. A summary file
    (stac-items/summary/, which tools/fetch_upstream.py does not fetch)
    linked as an item is not an item; any other listed key should have been
    fetched, so the build fails; a key the bucket lacks is dangling."""
    if not SAFE_KEY.fullmatch(ikey):
        fail(f"{cid} links an item key with unexpected characters: {ikey!r}")
    if not _LISTED:
        _LISTED.update({r["key"]: r for r in json.loads(LISTING.read_text())})
    if ikey not in _LISTED:
        counts["dangling item links"].append(f"{cid}: {ikey}")
    elif ikey.startswith("stac-items/summary/"):
        counts.setdefault("summary files linked as items", []).append(f"{cid}: {ikey}")
    else:
        fail(f"{ikey} is in the bucket but was not fetched; run tools/fetch_upstream.py")


_LISTED: dict[str, dict] = {}


def read_upstream() -> tuple[dict[str, list[tuple[str, dict]]], dict]:
    """Map each mirrored collection id to its (item key, item) pairs, in
    upstream link order, and return the counts the docs print."""
    root = load(SRC / "catalog.json")
    counts: dict = {"dangling item links": []}
    seen_groups = set()
    found: dict[str, str] = {}  # collection id -> its key
    deferred: set[str] = set()  # item ids of collections not mirrored yet
    for link in links(root, "child"):
        key = resolve("catalog.json", link["href"])
        if key == ALL_VIEW:
            continue
        doc = load(SRC / key)
        if doc.get("type") != "Catalog" or doc.get("id") not in cfg.GROUPS:
            fail(f"upstream root has an unknown child {key} ({doc.get('id')})")
        seen_groups.add(doc["id"])
        for child in links(doc, "child"):
            ckey = resolve(key, child["href"])
            coll = load(SRC / ckey)
            cid = coll.get("id")
            if cid not in cfg.COLLECTIONS:
                # A new collection needs a review and a site_config entry
                # before it is mirrored (automated-catalog-updates skill).
                # Its items are excused from the all-items check below.
                if not isinstance(cid, str) or not ID_RE.fullmatch(cid):
                    fail(f"{ckey}: collection id {cid!r} is not a plain identifier")
                counts.setdefault("unmirrored collections", []).append(cid)
                deferred.update(item_ids(coll, ckey))
                continue
            if cfg.COLLECTIONS[cid]["group"] != doc["id"]:
                fail(f"{cid} moved from {cfg.COLLECTIONS[cid]['group']} to {doc['id']}")
            found[cid] = ckey
    if seen_groups != set(cfg.GROUPS):
        fail(f"upstream grouping catalogs are {sorted(seen_groups)}")
    gone = sorted(set(cfg.COLLECTIONS) - set(found))
    if gone:
        fail(f"upstream no longer lists {', '.join(gone)}; a maintainer "
             "decides what that means (README.md, 'How this mirror stays current')")

    by_coll: dict[str, list[tuple[str, dict]]] = {}
    owner: dict[str, str] = {}
    for cid, ckey in sorted(found.items()):
        coll = load(SRC / ckey)
        pairs = []
        for link in links(coll, "item"):
            ikey = resolve(ckey, link["href"])
            path = SRC / ikey
            if not path.exists():
                missing_item(counts, cid, ikey)
                continue
            item = load(path)
            iid = item.get("id")
            if item.get("type") != "Feature" or not isinstance(iid, str):
                fail(f"{ikey} is not a STAC item")
            if not ID_RE.fullmatch(iid):
                fail(f"{ikey}: item id {iid!r} is not a plain identifier")
            if iid in owner:
                fail(f"item {iid} is in both {owner[iid]} and {cid}")
            owner[iid] = cid
            pairs.append((ikey, item))
        by_coll[cid] = pairs

    # The all-items view must hold the same items, so nothing is dropped.
    all_view = load(SRC / ALL_VIEW)
    all_ids = set()
    for link in links(all_view, "item"):
        ikey = resolve(ALL_VIEW, link["href"])
        if not (SRC / ikey).exists():
            missing_item(counts, "iceye-sar", ikey)
            continue
        all_ids.add(load(SRC / ikey)["id"])
    only_all = sorted(all_ids - set(owner) - deferred)
    if only_all:
        fail(f"{len(only_all)} items are only in iceye-sar, e.g. {only_all[0]}")
    counts["items only in a grouping collection"] = len(set(owner) - all_ids)
    counts["upstream items"] = len(owner)
    return by_coll, counts


# --------------------------------------------------------------------------
# Items
# --------------------------------------------------------------------------

def item_time(item: dict) -> str:
    """The time that files an item under a date: its datetime, or for a
    pair product, which has none, the start of its interval."""
    p = item["properties"]
    t = p.get("datetime") or p.get("start_datetime")
    if not isinstance(t, str) or not re.match(r"\d{4}-\d{2}-\d{2}T", t):
        fail(f"{item['id']} has no usable datetime or start_datetime")
    return t


def item_date(item: dict) -> str:
    """UTC date of item_time. Every upstream time ends in Z; a time with an
    offset is converted, so an item is never filed under a local date."""
    t = item_time(item)
    when = datetime.fromisoformat(t.replace("Z", "+00:00"))
    if when.tzinfo is None:
        fail(f"{item['id']}: {t} has no time zone")
    return when.astimezone(timezone.utc).strftime("%Y-%m-%d")


class Stamper:
    """Adds file:size, file:checksum and the media type to asset copies, and
    counts what it could not stamp."""

    def __init__(self, listing: dict[str, dict], sums: dict, cogs: dict):
        self.listing, self.sums, self.cogs = listing, sums, cogs
        self.missing_objects: list[str] = []
        self.no_checksum = 0
        self.not_cog: list[str] = []
        self.unchecked_tif = 0

    def stamp(self, iid: str, key: str, asset: dict) -> dict:
        a = dict(asset)
        # Only a digest this mirror computed for the listed bytes counts.
        a.pop("file:checksum", None)
        a.pop("file:size", None)
        obj_key = upstream_key(a.get("href", ""))
        if obj_key is None:
            fail(f"{iid}: asset {key} is outside the ICEYE bucket: {a.get('href')}")
        obj = self.listing.get(obj_key)
        if obj is None:
            self.missing_objects.append(f"{iid} {key} {a['href']}")
            return a
        a["file:size"] = obj["size"]
        sha = self.sums.get(obj_key)
        if sha and sha[0] == obj["etag"] and sha[1] == obj["size"]:
            a["file:checksum"] = "1220" + sha[2]
        else:
            self.no_checksum += 1
        if cfg.is_geotiff(obj_key):
            cog = self.cogs.get(obj_key)
            if cog is None or cog[0] != obj["etag"]:
                self.unchecked_tif += 1
                a["type"] = cfg.GEOTIFF_TYPE
            elif cog[1]:
                a["type"] = cfg.COG_TYPE
            else:
                self.not_cog.append(obj_key)
                a["type"] = cfg.GEOTIFF_TYPE
        return a


def describe_asset(cid: str, key: str, asset: dict) -> dict:
    """Title, description and roles for one upstream asset."""
    a = dict(asset)
    if key in cfg.PRODUCT_ASSETS:
        ptype, title, desc = cfg.PRODUCT_ASSETS[key]
        a["title"], a["description"] = title, desc
        a["sar:product_type"] = ptype
        # A COG is cloud-native: plain data. A GeoTIFF that failed or skipped
        # the check keeps the upstream-original role, which exempts it from
        # the COG rules (PORTO-FMT-045), and says so.
        a["roles"] = ["data"] if a.get("type") == cfg.COG_TYPE else ["data", "source"]
    elif key in cfg.SIDECAR_ASSETS:
        a["title"], a["description"] = cfg.SIDECAR_ASSETS[key]
        if key == "qlk-cog":
            a["roles"] = ["overview"]
        elif key == "graphic":
            a["roles"] = ["thumbnail"]
        elif key in ("cphd", "sicd", "sidd"):
            a["roles"] = ["data", "source"]
    else:
        prefix = key.split("-")[0]
        if prefix not in cfg.PAIR_ASSETS:
            fail(f"{cid}: no description for asset key {key!r}; add it to "
                 "tools/site_config.py")
        a["description"] = cfg.PAIR_ASSETS[prefix]
        a.setdefault("title", key)
        if "data" in a.get("roles", []) and a.get("type") != cfg.COG_TYPE:
            a["roles"] = ["data", "source"]
    # A title says COG only for a file that passed the check, and names a
    # plain GeoTIFF as one.
    if a.get("type") == cfg.GEOTIFF_TYPE and a.get("title"):
        if ", COG" in a["title"]:
            a["title"] = a["title"].replace(", COG", ", GeoTIFF")
        elif "GeoTIFF" not in a["title"]:
            a["title"] += " (GeoTIFF)"
    return a


TIME_FIELDS = ("datetime", "start_datetime", "end_datetime", "created", "updated")
# Upstream links kept as they are: the CSI and VID previews (rel thumbnail),
# and the links between the Tenerife scenes and their pair products.
KEPT_RELS = ("thumbnail", "derived", "derived_from")


def utc(t: str, iid: str) -> str:
    """An RFC 3339 time in UTC, with microseconds and a Z. Upstream mixes 0
    to 3 fractional digits, and "12:00:00.5Z" sorts before "12:00:00Z" as
    text; with one fixed form, string order is time order and every date the
    build derives is a UTC date."""
    try:
        when = datetime.fromisoformat(t.replace("Z", "+00:00"))
    except ValueError:
        fail(f"{iid}: {t!r} is not an RFC 3339 time")
    if when.tzinfo is None:
        fail(f"{iid}: {t} has no time zone")
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def transform_item(cid: str, ikey: str, item: dict, stamper: Stamper,
                   visual: dict | None = None) -> dict:
    p = dict(item["properties"])
    for f in TIME_FIELDS:
        if isinstance(p.get(f), str):
            p[f] = utc(p[f], item["id"])
    exts = []
    for e in item.get("stac_extensions", []):
        if e.startswith(cfg.ICEYE_SCHEMA_PREFIX):
            continue
        if e == cfg.RASTER_EXT_OLD:
            continue
        exts.append(cfg.SAR_EXT if e == cfg.SAR_EXT_OLD else e)
    assets = {}
    for key, asset in item["assets"].items():
        assets[key] = describe_asset(cid, key, stamper.stamp(item["id"], key, asset))
    # Upstream puts raster v1 `raster:bands` in the properties, for the GRD
    # (every GRD sampled is one UInt16 band), and spells uint16 "ui16" in a
    # quarter of the items. Raster v2 with STAC 1.1 puts the band on the
    # asset, under the common `bands` field.
    bands = p.pop("raster:bands", None)
    if bands and "grd-cog" in assets:
        fixed = []
        for b in bands:
            dt = {"ui16": "uint16"}.get(b.get("data_type"), b.get("data_type"))
            nb = {"data_type": dt} if dt else {}
            if "bits_per_sample" in b:
                nb["raster:bits_per_sample"] = b["bits_per_sample"]
            fixed.append(nb)
        assets["grd-cog"]["bands"] = fixed
        exts.append(cfg.RASTER_EXT)
    if visual is not None:
        assets["visual"] = visual
        if cfg.PROJ_EXT not in exts:
            exts.append(cfg.PROJ_EXT)
    if any(k.startswith("sar:") for a in assets.values() for k in a) and cfg.SAR_EXT not in exts:
        exts.append(cfg.SAR_EXT)
    if cfg.FILE_EXT not in exts:
        exts.append(cfg.FILE_EXT)
    out_links = [
        {"rel": "root", "href": "../../../../../catalog.json",
         "type": "application/json", "title": cfg.CATALOG_TITLE},
        {"rel": "parent", "href": "../catalog.json", "type": "application/json"},
        {"rel": "collection", "href": "../../../collection.json",
         "type": "application/json"},
        {"rel": "derived_from", "href": cfg.UPSTREAM_BASE + ikey,
         "type": "application/geo+json", "title": "Upstream STAC item (ICEYE)"},
        {"rel": "license", "href": cfg.LICENSE_URL, "type": "text/html",
         "title": cfg.LICENSE_TITLE},
    ]
    hrefs = {a["href"] for a in assets.values()} | {x["href"] for x in out_links}
    for link in item.get("links", []):
        href = link.get("href", "")
        if link.get("rel") in KEPT_RELS and "://" in href and href not in hrefs:
            out_links.append(dict(link))
            hrefs.add(href)
    return {
        "type": "Feature",
        "stac_version": cfg.STAC_VERSION,
        "stac_extensions": exts,
        "id": item["id"],
        "geometry": item["geometry"],
        "bbox": item["bbox"],
        "properties": p,
        "links": out_links,
        "assets": assets,
        "collection": cid,
    }


def items_digest(items: list[dict]) -> str:
    """sha256 over the items as published, in id order. Equal digests mean
    the published item files are byte for byte the same."""
    h = hashlib.sha256()
    for it in sorted(items, key=lambda i: i["id"]):
        h.update(json_text(it).encode())
    return h.hexdigest()


def overview_digest(cid: str, items: list[dict], listing: dict[str, dict]) -> str:
    """sha256 over what tools/overviews.py draws: the pixel size and method,
    and each scene's id, times and visual (href and checksum, which change
    with the GRD and with the collection's rendering settings). A reworded
    description changes the items but not the overview, so it does not
    force a rebuild of the mosaic; a replaced GRD, a new range or a new
    pixel size does. `listing` is unused, kept for the call's shape."""
    h = hashlib.sha256(json.dumps([cfg.OVERVIEW_M[cid], cfg.OVERVIEW_METHOD]).encode())
    for it in sorted(items, key=lambda i: i["id"]):
        v = it["assets"].get("visual")
        if v is None:
            continue
        p = it["properties"]
        h.update(json.dumps([it["id"], p.get("datetime"), p.get("start_datetime"),
                             p.get("end_datetime"), v["href"],
                             v.get("file:checksum")]).encode())
    return h.hexdigest()


# --------------------------------------------------------------------------
# Catalogs and collections
# --------------------------------------------------------------------------

def nav_links(rel_path: str) -> list[dict]:
    """The four navigation links for the object published at rel_path."""
    return [
        {"rel": "alternate", "href": cfg.browser_url(rel_path),
         "type": "text/html", "title": "Open in the Portolan data browser"},
        {"rel": "vcs", "href": cfg.REPO_URL, "type": "text/html",
         "title": "Source repository"},
        {"rel": "issues", "href": cfg.REPO_URL + "/issues",
         "type": "text/html", "title": "Report a problem"},
        {"rel": "about", "href": cfg.SOURCE_COOP_PAGE, "type": "text/html",
         "title": "Hosting page on Source Cooperative"},
    ]


def doc_links(kind: str) -> list[dict]:
    return [
        {"rel": "describedby", "href": "./README.md", "type": "text/markdown",
         "title": f"{kind} README"},
        {"rel": "agents", "href": "./AGENTS.md", "type": "text/markdown",
         "title": f"{kind} agent guide"},
    ]


def merge_links(existing: list[dict], generated: list[dict]) -> list[dict]:
    """Replace the links the generator owns, keep every other link."""
    owned = {(g["rel"], g.get("type")) for g in generated}
    return [x for x in existing if (x["rel"], x.get("type")) not in owned] + generated


def extent(items: list[dict]) -> dict:
    bb = [it["bbox"] for it in items]
    times = sorted(t for it in items for t in (
        it["properties"].get("start_datetime") or it["properties"]["datetime"],
        it["properties"].get("end_datetime") or it["properties"]["datetime"]))
    return {
        "spatial": {"bbox": [[min(b[0] for b in bb), min(b[1] for b in bb),
                              max(b[2] for b in bb), max(b[3] for b in bb)]]},
        "temporal": {"interval": [[times[0], times[-1]]]},
    }


def summaries(items: list[dict]) -> dict:
    def values(key):
        out = set()
        for it in items:
            v = it["properties"].get(key)
            if isinstance(v, list):
                out.update(v)
            elif v is not None:
                out.add(v)
        return sorted(out)

    def rng(key):
        vals = [it["properties"][key] for it in items
                if isinstance(it["properties"].get(key), (int, float))]
        return {"minimum": min(vals), "maximum": max(vals)} if vals else None

    s = {}
    for k in ("constellation", "platform", "sar:instrument_mode",
              "sar:frequency_band", "sar:center_frequency", "sar:polarizations",
              "sar:observation_direction", "sat:orbit_state"):
        v = values(k)
        if v:
            s[k] = v
    for k in ("view:incidence_angle", "view:off_nadir"):
        r = rng(k)
        if r:
            s[k] = r
    return s


def item_assets(items: list[dict]) -> dict:
    """One template per asset key that every scene item of this kind
    shares. Pair products have per-pair keys, so they get none."""
    out = {}
    for it in items:
        for key, a in it["assets"].items():
            if key in cfg.PRODUCT_ASSETS or key in cfg.SIDECAR_ASSETS:
                t = {k: a[k] for k in ("title", "description", "type", "roles",
                                       "sar:product_type") if k in a}
                prev = out.get(key)
                if prev is None:
                    out[key] = t
                elif prev.get("type") != t.get("type") or prev.get("title") != t.get("title"):
                    # Mixed COG and plain GeoTIFF: say neither in the
                    # template, whatever the item order, and keep only the
                    # roles every one of them has (overview for quicklooks).
                    prev.pop("type", None)
                    if "title" in prev:
                        prev["title"] = prev["title"].replace(", COG", "").replace(", GeoTIFF", "")
                if prev is not None:
                    prev["roles"] = [r for r in prev.get("roles", []) if r in t.get("roles", [])]
    if any("visual" in it["assets"] for it in items):
        # The one asset a browser can draw. Each item's own description
        # names that scene's dB range; the template says what is common.
        out["visual"] = {
            "title": "Map image (beta0 dB, Web Mercator)",
            "description": (
                "Derived by this mirror from the GRD, for display, not for measurement: "
                "calibrated beta0 in dB, warped through the GRD's ground control points "
                "to Web Mercator, stretched to 8-bit grey with transparency in the fourth "
                f"band, at most {cfg.VISUAL_MAX_SIDE:,} pixels a side. The item's own "
                "description gives the scene's dB range."),
            "type": cfg.COG_TYPE, "roles": ["visual"]}
    return dict(sorted(out.items()))


def by_date(items: list[dict]) -> dict[str, dict[str, list[dict]]]:
    out: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for it in items:
        d = item_date(it)
        out[d[:4]][d].append(it)
    return {y: dict(sorted(v.items())) for y, v in sorted(out.items())}


def date_catalog(cid: str, date: str, members: list[dict]) -> dict:
    name = cfg.COLLECTIONS[cid]["name"]
    rel = f"{cfg.collection_path(cid)}/{date[:4]}/{date}/catalog.json"
    lk = [
        {"rel": "root", "href": "../../../../catalog.json",
         "type": "application/json", "title": cfg.CATALOG_TITLE},
        {"rel": "parent", "href": "../catalog.json", "type": "application/json"},
        {"rel": "self", "href": f"{cfg.PUBLIC_BASE}/{rel}", "type": "application/json"},
        *doc_links("Date"),
        *nav_links(rel),
    ]
    for it in sorted(members, key=lambda i: (item_time(i), i["id"])):
        lk.append({"rel": "item", "href": f"./{it['id']}/{it['id']}.json",
                   "type": "application/geo+json", "title": docs.item_label(it)})
    return {
        "type": "Catalog", "stac_version": cfg.STAC_VERSION,
        "stac_extensions": [cfg.PORTOLAN_SCHEMA],
        "id": f"{cid}-{date}",
        "title": f"{name} items acquired on {date} (UTC)",
        "description": docs.date_description(cid, date, members),
        "links": lk,
    }


def year_catalog(cid: str, year: str, dates: dict[str, list[dict]]) -> dict:
    name = cfg.COLLECTIONS[cid]["name"]
    rel = f"{cfg.collection_path(cid)}/{year}/catalog.json"
    lk = [
        {"rel": "root", "href": "../../../catalog.json",
         "type": "application/json", "title": cfg.CATALOG_TITLE},
        {"rel": "parent", "href": "../collection.json", "type": "application/json"},
        {"rel": "self", "href": f"{cfg.PUBLIC_BASE}/{rel}", "type": "application/json"},
        *doc_links("Year"),
        *nav_links(rel),
    ]
    for date, members in dates.items():
        lk.append({"rel": "child", "href": f"./{date}/catalog.json",
                   "type": "application/json",
                   "title": f"{date}: {docs.plural(len(members), 'item')}"})
    n = sum(len(v) for v in dates.values())
    return {
        "type": "Catalog", "stac_version": cfg.STAC_VERSION,
        "stac_extensions": [cfg.PORTOLAN_SCHEMA],
        "id": f"{cid}-{year}",
        "title": f"{name} items acquired in {year} (UTC)",
        "description": (f"{docs.plural(n, 'item')} of the {name} collection "
                        f"acquired in {year}, in {docs.plural(len(dates), 'date subcatalog')}. "
                        "See the [agent guide](AGENTS.md)."),
        "links": lk,
    }


def build_collection(cid: str, items: list[dict], years: list[str],
                     updated: str, source_updated: str | None,
                     styles: list[dict]) -> dict:
    meta = cfg.COLLECTIONS[cid]
    rel = f"{cfg.collection_path(cid)}/collection.json"
    upstream = f"{cfg.UPSTREAM_BASE}collections/{cid}.json"
    lk = [
        {"rel": "root", "href": "../../catalog.json", "type": "application/json",
         "title": cfg.CATALOG_TITLE},
        {"rel": "parent", "href": "../catalog.json", "type": "application/json",
         "title": cfg.GROUPS[meta["group"]]["title"]},
        {"rel": "self", "href": f"{cfg.PUBLIC_BASE}/{rel}", "type": "application/json"},
        {"rel": "license", "href": cfg.LICENSE_URL, "type": "text/html",
         "title": cfg.LICENSE_TITLE},
        {"rel": "via", "href": cfg.AWS_REGISTRY_PAGE, "type": "text/html",
         "title": "ICEYE Open Data on the Registry of Open Data on AWS"},
        {"rel": "canonical", "href": upstream, "type": "application/json",
         "title": f"Upstream STAC collection {cid} (ICEYE)"},
        *doc_links("Collection"),
        {"rel": "pmtiles", "href": "./footprints.pmtiles",
         "type": "application/vnd.pmtiles",
         "title": "Scene footprints and centres (PMTiles)",
         "pmtiles:layers": ["scenes", "scene_centres"]},
        *nav_links(rel),
    ]
    for y in years:
        n = sum(1 for it in items if item_date(it)[:4] == y)
        lk.append({"rel": "child", "href": f"./{y}/catalog.json",
                   "type": "application/json",
                   "title": f"{y}: {docs.plural(n, 'item')}"})
    assets = {
        "items": {
            "href": "./items.parquet", "type": "application/vnd.apache.parquet",
            "title": "Item index (stac-geoparquet, one row per item)",
            "description": "Every item of this collection as one GeoParquet "
                           "row, derived from the item JSON. Query it with "
                           "DuckDB; the agent guide has recipes.",
            "roles": ["collection-mirror"],
        },
    }
    thumb = TRACKED / cfg.collection_path(cid) / "thumbnail.png"
    if thumb.exists():
        # PNG IHDR: width and height are the big-endian words at 16 and 20.
        head = thumb.read_bytes()[16:24]
        w, h = int.from_bytes(head[:4], "big"), int.from_bytes(head[4:], "big")
        shape = ("" if abs(w / h - 1.5) < 0.02 else
                 " The frame is taller than the 3:2 card, so the scenes "
                 "nearest the poles are not cut off.")
        if cid in cfg.CONTACT_SHEETS:
            title = f"Six scenes, {meta['name']}"
            desc = ("A contact sheet, not a map: the centre squares of six "
                    "of the collection's scenes, as their visuals draw them "
                    "(beta0 dB), chosen by tools/contact_sheet.py for "
                    "contrast at distinct places. The scenes are about 5 km "
                    "across and scattered over the world, so a map of the "
                    "whole collection would show dots.")
        else:
            title = f"Scene footprints, {meta['name']}"
            desc = ("The default style over a basemap, framed on the "
                    "collection extent." + shape)
        assets["thumbnail"] = {
            "href": "./thumbnail.png", "type": "image/png",
            "title": title, "description": desc, "roles": ["thumbnail"],
        }
    for i, st in enumerate(styles):
        assets[f"style-{st['id']}"] = {
            "href": f"./styles/{st['id']}.json",
            "type": "application/vnd.mapbox.style+json",
            "title": st["title"], "description": st["description"],
            "roles": ["style", "default"] if i == 0 else ["style"],
        }
    return {
        "type": "Collection",
        "stac_version": cfg.STAC_VERSION,
        "stac_extensions": [cfg.PORTOLAN_SCHEMA, cfg.WEB_MAP_EXT, cfg.SAR_EXT, cfg.SAT_EXT,
                            cfg.VIEW_EXT, cfg.FILE_EXT],
        "id": cid,
        "title": docs.collection_title(cid),
        "description": docs.collection_description(cid, items),
        "keywords": cfg.KEYWORDS,
        "license": cfg.LICENSE,
        "providers": cfg.PROVIDERS,
        "extent": extent(items),
        "summaries": summaries(items),
        "item_assets": item_assets(items),
        "assets": assets,
        "links": lk,
        "updated": updated,
        "iceye:source_updated": source_updated,
    }


def group_catalog(gid: str, cids: list[str], items: dict[str, list[dict]],
                  updated: str) -> dict:
    g = cfg.GROUPS[gid]
    rel = f"{gid}/catalog.json"
    lk = [
        {"rel": "root", "href": "../catalog.json", "type": "application/json",
         "title": cfg.CATALOG_TITLE},
        {"rel": "parent", "href": "../catalog.json", "type": "application/json",
         "title": cfg.CATALOG_TITLE},
        {"rel": "self", "href": f"{cfg.PUBLIC_BASE}/{rel}", "type": "application/json"},
        {"rel": "canonical", "href": cfg.UPSTREAM_BASE + g["upstream"],
         "type": "application/json", "title": f"Upstream STAC catalog {gid} (ICEYE)"},
        *doc_links("Catalog"),
        *nav_links(rel),
    ]
    for cid in cids:
        lk.append({"rel": "child", "href": f"./{cid}/collection.json",
                   "type": "application/json", "title": docs.collection_title(cid)})
    return {
        "type": "Catalog", "stac_version": cfg.STAC_VERSION,
        "stac_extensions": [cfg.PORTOLAN_SCHEMA],
        "id": gid, "title": g["title"],
        "description": docs.group_description(gid, cids, items),
        "links": lk,
        "updated": updated,
    }


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def source_updated(pairs: list[tuple[str, dict]], listing: dict[str, dict]) -> str | None:
    """The newest LastModified of the collection's upstream item files."""
    times = [listing[k]["last_modified"] for k, _ in pairs if k in listing]
    return max(times) if times else None


def copy_visual(item: dict) -> None:
    """Put a scene's visual rendered on this machine in the published tree.
    One rendered before and not here (a fresh runner) is already published:
    its asset comes from the table, and publishing never deletes."""
    if "visual" not in item["assets"]:
        return
    src = VISUALS / f"{item['id']}.tif"
    if src.exists():
        dst = OUT / "visuals" / src.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)


def main() -> int:
    if not (SRC / "catalog.json").exists() or not LISTING.exists():
        fail(f"{SRC} or {LISTING} is missing; run tools/fetch_upstream.py")
    fetched = FETCHED.read_text().strip() if FETCHED.exists() else \
        datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    state = load(STATE) if STATE.exists() else {"collections": {}}
    listing = {r["key"]: r for r in json.loads(LISTING.read_text())}
    sums, cogs = read_tables()
    stamper = Stamper(listing, sums, cogs)
    visuals = read_visuals()

    upstream, counts = read_upstream()
    built: dict[str, list[dict]] = {}
    for cid, pairs in upstream.items():
        if not pairs:
            fail(f"{cid} has no items")
        built[cid] = [transform_item(cid, k, it, stamper,
                                     visual_asset(cid, it, listing, visuals))
                      for k, it in pairs]
    if stamper.missing_objects:
        fail(f"{len(stamper.missing_objects)} asset hrefs name no object in "
             f"the bucket listing, e.g. {stamper.missing_objects[0]}")
    total = sum(len(v) for v in built.values())
    if total != counts["upstream items"]:
        fail(f"built {total} items from {counts['upstream items']} upstream items")

    changes = {}
    for cid, items in built.items():
        prev = state["collections"].get(cid, {})
        digest = items_digest(items)
        src = source_updated(upstream[cid], listing)
        same = prev.get("items_digest") == digest
        changes[cid] = {"items_digest": digest, "changed": not same,
                        "overview_digest": overview_digest(cid, items, listing),
                        "updated": prev["updated"] if same else fetched,
                        "source_updated": src, "items": len(items)}

    CHANGES.unlink(missing_ok=True)
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(TRACKED, OUT, ignore=shutil.ignore_patterns(".gitkeep"))
    # The tables are published beside the catalog, so a fresh checkout or a
    # CI runner starts from them (tools/fetch_upstream.py).
    for table in (CHECKSUM_TABLE, COG_TABLE, VISUAL_TABLE):
        if table.exists():
            shutil.copy2(table, OUT / table.name)

    for cid, items in built.items():
        cdir = OUT / cfg.collection_path(cid)
        grouped = by_date(items)
        for year, dates in grouped.items():
            ycat = year_catalog(cid, year, dates)
            write_json(cdir / year / "catalog.json", ycat)
            (cdir / year / "README.md").write_text(
                docs.year_readme(cid, year, ycat, dates), encoding="utf-8")
            (cdir / year / "AGENTS.md").write_text(
                docs.year_agents(cid, year, dates), encoding="utf-8")
            for date, members in dates.items():
                dcat = date_catalog(cid, date, members)
                ddir = cdir / year / date
                write_json(ddir / "catalog.json", dcat)
                (ddir / "README.md").write_text(
                    docs.date_readme(cid, date, dcat, members), encoding="utf-8")
                (ddir / "AGENTS.md").write_text(
                    docs.date_agents(cid, date, members), encoding="utf-8")
                for it in members:
                    write_json(ddir / it["id"] / f"{it['id']}.json", it)
                    copy_visual(it)
        ch = changes[cid]
        values = cfg.style_values([cfg.tile_properties(it) for it in items])
        styles = cfg.write_styles(cdir / "styles", cid, values)
        if not styles:
            fail(f"{cid}: no field varies enough for a style")
        coll = build_collection(cid, items, list(grouped), ch["updated"],
                                ch["source_updated"], styles)
        write_json(cdir / "collection.json", coll)
        (cdir / "README.md").write_text(
            docs.collection_readme(cid, coll, items), encoding="utf-8")
        (cdir / "AGENTS.md").write_text(
            docs.collection_agents(cid, coll, items), encoding="utf-8")

    root_updated = max(c["updated"] for c in changes.values())
    for gid in cfg.GROUPS:
        cids = [c for c in cfg.COLLECTIONS if cfg.COLLECTIONS[c]["group"] == gid]
        gcat = group_catalog(gid, cids, built,
                             max(changes[c]["updated"] for c in cids))
        write_json(OUT / gid / "catalog.json", gcat)
        (OUT / gid / "README.md").write_text(
            docs.group_readme(gid, gcat, cids, built), encoding="utf-8")
        (OUT / gid / "AGENTS.md").write_text(
            docs.group_agents(gid, cids, built), encoding="utf-8")

    root = load(TRACKED / "catalog.json")
    gen = [{"rel": "child", "href": f"./{gid}/catalog.json",
            "type": "application/json", "title": g["title"]}
           for gid, g in cfg.GROUPS.items()]
    root["links"] = [x for x in root["links"] if x["rel"] != "child"]
    root["links"] = merge_links(root["links"], nav_links("catalog.json")) + gen
    root["updated"] = root_updated
    write_json(OUT / "catalog.json", root)
    for name in ("README.md", "AGENTS.md"):
        text = (OUT / name).read_text(encoding="utf-8")
        (OUT / name).write_text(docs.fill_root(name, text, built, counts),
                                encoding="utf-8")

    counts.update({
        "items": total,
        "assets without checksum": stamper.no_checksum,
        "GeoTIFFs not yet COG-checked": stamper.unchecked_tif,
        "GeoTIFFs that fail the COG check": len(stamper.not_cog),
        "scenes with a GRD and no visual": sum(
            1 for its in built.values() for it in its
            if "grd-cog" in it["assets"] and "visual" not in it["assets"]),
        "date subcatalogs": sum(len(d) for its in built.values()
                                for d in by_date(its).values()),
    })
    report = {"counts": counts, "not_cog": stamper.not_cog,
              "items_per_collection": {c: len(v) for c, v in built.items()}}
    write_json(REPORT, report)
    write_json(CHANGES, changes)
    print(json.dumps({k: (len(v) if isinstance(v, list) else v)
                      for k, v in counts.items()}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
