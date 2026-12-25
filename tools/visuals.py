#!/usr/bin/env python3
"""Keep sources/visuals.parquet and build/visuals/: one map-ready image per scene.

    python3 tools/visuals.py                 # render what is new or changed
    python3 tools/visuals.py --workers 16
    python3 tools/visuals.py --measure CID   # print dB percentiles of samples

Every ICEYE raster (GRD, SLC, CSI, QLK) is georeferenced only by ground
control points: it has no geotransform. GDAL warps it, but a web map that
reads COGs directly (portolan-browser, through @developmentseed/geotiff)
needs an affine transform and draws none of them. So this mirror derives,
from each scene's GRD, a `visual` asset that a browser can draw:

- amplitude = DN * scale + offset (the GRD's own band scale and offset);
  beta0 = calibration_factor * amplitude^2 (`iceye:calibration_factor` in
  the GRD's ICEYE_PROPERTIES tag), a linear power;
- one internal overview level of the GRD is read (a few MB, never the whole
  scene), warped by thin-plate spline through its ground control points to
  Web Mercator, averaging linear power (a multilook, not an average of
  bytes);
- beta0 in dB, clipped to the collection's fixed range
  (site_config.VISUAL_DB), so scenes of one mode meet without a brightness
  step, mapped to grey levels 1..255;
- written as an 8-bit RGBA COG (the grey value in the red, green and blue
  bands, transparency in the fourth) at most VISUAL_MAX_SIDE pixels a side,
  with internal overviews.

A scene whose calibration sits far from its mode's would clip to white or
black in the fixed range. When more than VISUAL_MAX_CLIPPED of its valid
pixels clip, it gets its own p2-p98 range instead.

The table has one row per rendered GRD: the GRD's key and ETag, the render
version (site_config.visual_version), the item id,
the size, sha256, ground sample distance and pixel size of the image, and
the dB range it was stretched over ("collection" or "scene").
A row is reused while the key, ETag and version match, so a sync renders
only new or replaced scenes. tools/fetch_upstream.py starts from the
published copy of the table, so a fresh runner renders nothing it does not
need to. The images are written to build/visuals/<item id>.tif and
tools/build.py copies them to build/catalog/visuals/; an image published
before is not downloaded again. The scenes are read anonymously. Needs GDAL
on PATH, rasterio and numpy.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import site_config as cfg  # noqa: E402

LISTING = ROOT / "sources" / "listing.json"
TABLE = ROOT / "sources" / "visuals.parquet"
VISUALS = ROOT / "build" / "visuals"
WEB_MERCATOR_HALF = 20037508.342789244

GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "AWS_NO_SIGN_REQUEST": "YES",
    "GDAL_HTTP_MAX_RETRY": "5",
    "GDAL_HTTP_RETRY_DELAY": "2",
}


def run(cmd: list[str]) -> None:
    env = {k: v for k, v in os.environ.items() if not k.startswith("AWS_")}
    env.update(GDAL_ENV)
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed: {proc.stderr.strip()[-800:]}")


def mercator_extent(bbox: list[float]) -> tuple[float, float]:
    """Width and height in Web Mercator metres of a lon/lat bbox."""
    w, s, e, n = bbox[0], bbox[1], bbox[len(bbox) // 2], bbox[len(bbox) // 2 + 1]
    if e < w:                       # crosses the antimeridian
        e += 360

    def y(lat: float) -> float:
        lat = max(min(lat, 85.0511), -85.0511)
        return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)) * 6378137.0

    return math.radians(e - w) * 6378137.0, y(n) - y(s)


def pixel_size(bbox: list[float], max_side: int) -> float:
    """The Web Mercator pixel, in metres, that fits the bbox in max_side."""
    w, h = mercator_extent(bbox)
    return max(w, h) / max_side


def warped_side(vrt: Path) -> float:
    """The longer side, in Web Mercator metres, of a lon/lat raster."""
    import rasterio
    from rasterio.warp import transform_bounds
    with rasterio.open(vrt) as src:
        x0, y0, x1, y1 = transform_bounds(src.crs, "EPSG:3857", *src.bounds, densify_pts=21)
    return max(x1 - x0, y1 - y0)


def pick_level(spacing_m: float, factors: list[int], ground_m: float) -> int:
    """The coarsest internal overview whose pixel is no coarser than the
    target ground pixel, so each output pixel averages one or more source
    pixels. -1 is the full-resolution image (only when no overview fits)."""
    level = -1
    for i, f in enumerate(factors):
        if spacing_m * f <= ground_m:
            level = i
    return level


def to_bytes(power, valid, db_range: tuple[float, float]):
    """beta0 linear power to grey levels 1..255 over the dB range; 0 where
    not valid. 0 is never a data value, so it stays free for nodata."""
    import numpy as np
    lo, hi = db_range
    with np.errstate(divide="ignore", invalid="ignore"):
        db = 10 * np.log10(np.maximum(power, 1e-12))
    x = np.clip((db - lo) / (hi - lo), 0, 1)
    out = 1 + np.round(np.nan_to_num(x) * 254)
    return np.where(valid, out, 0).astype(np.uint8)


def choose_range(power, db_range: tuple[float, float],
                 max_clipped: float | None = None) -> tuple[tuple[float, float], str]:
    """The collection's fixed dB range, or the scene's own p2-p98 when more
    than max_clipped of its valid pixels would clip (a calibration outlier).
    Returns the range and "collection" or "scene"."""
    import numpy as np
    max_clipped = cfg.VISUAL_MAX_CLIPPED if max_clipped is None else max_clipped
    db = 10 * np.log10(np.maximum(power, 1e-12))
    lo, hi = db_range
    if np.mean((db < lo) | (db > hi)) <= max_clipped:
        return (lo, hi), "collection"
    p2, p98 = np.percentile(db, [2, 98])
    return (round(float(p2), 2), round(float(max(p98, p2 + 1.0)), 2)), "scene"


def read_power(grd_url: str, ground_m: float, out: Path) -> Path:
    """Write beta0 linear power of one GRD overview level as float32 with
    scaled ground control points (radar geometry) and NaN as nodata."""
    import numpy as np
    import rasterio
    from rasterio.control import GroundControlPoint
    src = f"/vsicurl/{grd_url}"
    with rasterio.open(src) as full:
        gcps, crs = full.gcps
        scale, offset = full.scales[0], full.offsets[0]
        props = json.loads(full.tags().get("ICEYE_PROPERTIES", "{}"))
        factors = full.overviews(1)
        width, height = full.width, full.height
    spacing = max(float(props.get("sar:pixel_spacing_range") or 1.0),
                  float(props.get("sar:pixel_spacing_azimuth") or 1.0))
    cal = props.get("iceye:calibration_factor")
    if not cal or not gcps:
        raise RuntimeError(f"{grd_url}: no calibration factor or no GCPs")
    level = pick_level(spacing, factors, ground_m)
    kwargs = {"overview_level": level} if level >= 0 else {}
    with rasterio.open(src, **kwargs) as ov:
        dn = ov.read(1).astype(np.float64)
    amp = dn * scale + offset
    power = np.where(dn > 0, cal * amp * amp, np.nan).astype(np.float32)
    fx, fy = width / dn.shape[1], height / dn.shape[0]
    scaled = [GroundControlPoint(row=g.row / fy, col=g.col / fx, x=g.x, y=g.y, z=g.z)
              for g in gcps]
    with rasterio.open(out, "w", driver="GTiff", width=dn.shape[1], height=dn.shape[0],
                       count=1, dtype="float32", nodata=float("nan"), gcps=scaled,
                       crs=crs, compress="deflate") as dst:
        dst.write(power, 1)
    return out


def render(grd_url: str, bbox: list[float], db_range: tuple[float, float],
           out: Path, max_side: int | None = None) -> dict:
    """Render one scene to an RGBA COG at out. Returns its pixel facts."""
    import numpy as np
    import rasterio
    max_side = max_side or cfg.VISUAL_MAX_SIDE
    pixel_m = pixel_size(bbox, max_side)
    lat = (bbox[1] + bbox[len(bbox) // 2 + 1]) / 2
    ground_m = pixel_m * math.cos(math.radians(lat))
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        radar = read_power(grd_url, ground_m, t / "power.tif")
        # A spline through the GCPs to lon/lat first, as a VRT, then a plain
        # reprojection: a spline straight to Web Mercator crashed GDAL 3.8 on
        # some scenes, and its polynomial fit fails near the antimeridian.
        run(["gdalwarp", "-q", "-overwrite", "-tps", "-t_srs", "EPSG:4326",
             "-srcnodata", "nan", "-dstnodata", "nan", "-of", "VRT",
             str(radar), str(t / "geo.vrt")])
        # The warped GCPs can reach past the item's bbox: size the pixel on
        # the warped extent too, so neither side exceeds max_side.
        pixel_m = max(pixel_m, warped_side(t / "geo.vrt") / max_side * 1.0001)
        ground_m = pixel_m * math.cos(math.radians(lat))
        run(["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857",
             "-tr", repr(pixel_m), repr(pixel_m), "-r", "average",
             "-srcnodata", "nan", "-dstnodata", "nan", "-wo", "INIT_DEST=NO_DATA",
             "-co", "COMPRESS=DEFLATE", str(t / "geo.vrt"), str(t / "merc.tif")])
        with rasterio.open(t / "merc.tif") as m:
            power = m.read(1)
            profile = m.profile
        valid = np.isfinite(power)
        if not valid.any():
            raise RuntimeError(f"{grd_url}: the warped scene holds no valid pixel")
        db_range, stretch = choose_range(power[valid], db_range)
        grey = to_bytes(np.where(valid, power, 1.0), valid, db_range)
        alpha = np.where(valid, 255, 0).astype(np.uint8)
        profile.update(driver="GTiff", dtype="uint8", count=4, nodata=None,
                       photometric="RGB", compress="deflate")
        profile.pop("blockxsize", None)
        profile.pop("blockysize", None)
        with rasterio.open(t / "rgba.tif", "w", **profile) as dst:
            for b in (1, 2, 3):
                dst.write(grey, b)
            dst.write(alpha, 4)
            dst.colorinterp = [rasterio.enums.ColorInterp.red, rasterio.enums.ColorInterp.green,
                               rasterio.enums.ColorInterp.blue, rasterio.enums.ColorInterp.alpha]
        tmp_out = out.with_suffix(".tif.tmp")
        run(["gdal_translate", "-q", "-of", "COG", "-co", "COMPRESS=DEFLATE",
             "-co", "PREDICTOR=2", "-co", "BLOCKSIZE=512",
             "-co", "RESAMPLING=AVERAGE", "-co", "OVERVIEWS=IGNORE_EXISTING",
             "-colorinterp", "red,green,blue,alpha",
             str(t / "rgba.tif"), str(tmp_out)])
        os.replace(tmp_out, out)
        h, w = grey.shape
        if max(h, w) > max_side:
            raise RuntimeError(f"{grd_url}: rendered {w} x {h}, above {max_side} a side")
    return {"pixel_m": pixel_m, "gsd": round(ground_m, 2), "width": w, "height": h,
            "db_lo": float(db_range[0]), "db_hi": float(db_range[1]), "stretch": stretch}


def scenes() -> list[dict]:
    """Every mirrored item with a GRD: id, collection, GRD key and ETag,
    bbox, datetime. Read from sources/ (tools/fetch_upstream.py)."""
    import build
    listing = {r["key"]: r for r in json.loads(LISTING.read_text())}
    by_coll, _ = build.read_upstream()
    out = []
    for cid, pairs in by_coll.items():
        for _ikey, item in pairs:
            grd = item["assets"].get("grd-cog")
            key = build.upstream_key(grd["href"]) if grd else None
            if key is None or key not in listing:
                continue
            out.append({"id": item["id"], "collection": cid, "key": key,
                        "href": cfg.UPSTREAM_BASE + key,
                        "etag": listing[key]["etag"], "bbox": item["bbox"],
                        "datetime": item["properties"].get("datetime")
                        or item["properties"].get("start_datetime")})
    return out


COLUMNS = (("key", "string"), ("etag", "string"), ("version", "string"),
           ("id", "string"), ("collection", "string"), ("size", "int64"),
           ("sha256", "string"), ("gsd", "float64"), ("width", "int32"),
           ("height", "int32"), ("db_lo", "float64"), ("db_hi", "float64"),
           ("stretch", "string"))


def read_table(path: Path | None = None) -> dict[str, dict]:
    """Rows by item id."""
    path = path or TABLE
    if not path.exists():
        return {}
    import pyarrow.parquet as pq
    return {r["id"]: r for r in pq.read_table(path).to_pylist()}


def write_table(rows: list[dict], path: Path | None = None) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq
    path = path or TABLE
    rows = sorted(rows, key=lambda r: r["id"])
    table = pa.table({name: pa.array([r[name] for r in rows], getattr(pa, typ)())
                      for name, typ in COLUMNS})
    tmp = path.with_suffix(".tmp")
    pq.write_table(table, tmp, compression="zstd")
    tmp.replace(path)


def is_current(row: dict | None, scene: dict) -> bool:
    return cfg.visual_row_current(row, scene["collection"], scene["key"], scene["etag"])


def measure(cid: str, n: int) -> None:
    """Print the p2/p50/p98 of beta0 dB over the valid pixels of n scenes
    of a collection, read at a coarse level: what VISUAL_DB is chosen from."""
    import numpy as np
    import rasterio
    picked = [s for s in scenes() if s["collection"] == cid]
    step = max(len(picked) // n, 1)
    allv = []
    for s in picked[::step][:n]:
        src = f"/vsicurl/{s['href']}"
        with rasterio.open(src) as full:
            scale, offset = full.scales[0], full.offsets[0]
            cal = json.loads(full.tags()["ICEYE_PROPERTIES"])["iceye:calibration_factor"]
            last = len(full.overviews(1)) - 1
        with rasterio.open(src, overview_level=last) as ov:
            dn = ov.read(1).astype(np.float64)
        amp = dn[dn > 0] * scale + offset
        db = 10 * np.log10(np.maximum(cal * amp * amp, 1e-12))
        allv.append(db)
        print(s["id"], " ".join(f"{v:.1f}" for v in np.percentile(db, [2, 50, 98])))
    print(cid, "all", " ".join(f"{v:.1f}" for v in np.percentile(np.concatenate(allv), [2, 50, 98])))


def image_present(row: dict) -> bool:
    """Whether a table row's image is on this machine or published, with the
    recorded size (a HEAD request; the bytes are not re-read)."""
    local = VISUALS / f"{row['id']}.tif"
    if local.exists():
        return local.stat().st_size == row["size"]
    req = urllib.request.Request(cfg.visual_href(row["id"]), method="HEAD")
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return int(r.headers.get("Content-Length", -1)) == row["size"]
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return False
            if attempt == 2:
                raise
        except urllib.error.URLError:
            if attempt == 2:
                raise
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("--measure", metavar="CID")
    ap.add_argument("--samples", type=int, default=8)
    ap.add_argument("--only", nargs="*", help="render only these item ids")
    args = ap.parse_args()
    if not LISTING.exists():
        sys.exit(f"{LISTING} is missing; run tools/fetch_upstream.py")
    for var in ("AWS_PROFILE", "AWS_DEFAULT_PROFILE", "AWS_ACCESS_KEY_ID",
                "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        os.environ.pop(var, None)
    os.environ.update(GDAL_ENV)
    if args.measure:
        measure(args.measure, args.samples)
        return 0
    all_scenes = scenes()
    old = read_table()
    keep = {s["id"]: old[s["id"]] for s in all_scenes if is_current(old.get(s["id"]), s)}
    # A current row is reused only when its image exists: here, or published
    # at the recorded size. A publish that wrote the table but lost an image
    # would otherwise leave a dead `visual` href for good.
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        present = dict(zip(keep, pool.map(lambda r: image_present(r), keep.values())))
    lost = [i for i, ok in present.items() if not ok]
    for i in lost:
        del keep[i]
    if lost:
        print(f"{len(lost)} rendered scenes have no image here or published; rendering again",
              flush=True)
    todo = [s for s in all_scenes if s["id"] not in keep
            and (not args.only or s["id"] in args.only)]
    print(f"{len(all_scenes)} scenes with a GRD; {len(keep)} rendered before; "
          f"{len(todo)} to render", flush=True)
    VISUALS.mkdir(parents=True, exist_ok=True)
    failed: list[str] = []

    def work(s: dict) -> dict | None:
        out = VISUALS / f"{s['id']}.tif"
        try:
            facts = render(s["href"], s["bbox"], cfg.VISUAL_DB[s["collection"]], out)
        except Exception as exc:  # noqa: BLE001 - reported, rendered next run
            failed.append(f"{s['id']}: {str(exc)[:300]}")
            return None
        data = out.read_bytes()
        return {"key": s["key"], "etag": s["etag"], "version": cfg.visual_version(s["collection"]),
                "id": s["id"], "collection": s["collection"], "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(), "gsd": facts["gsd"],
                "width": facts["width"], "height": facts["height"],
                "db_lo": facts["db_lo"], "db_hi": facts["db_hi"], "stretch": facts["stretch"]}

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        new = [r for r in pool.map(work, todo) if r is not None]
    rows = list(keep.values()) + new
    if new or set(old) != set(keep):
        write_table(rows)
    total = sum(r["size"] for r in new)
    print(f"{len(new)} rendered ({total / 1e9:.2f} GB); {len(rows)} in the table", flush=True)
    for msg in failed[:10]:
        print(f"  failed: {msg}")
    if failed:
        print(f"{len(failed)} scenes failed; rerun to render them")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
