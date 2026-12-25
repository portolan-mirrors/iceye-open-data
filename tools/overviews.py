#!/usr/bin/env python3
"""Build each collection's overview COG from ICEYE's quicklooks.

    python3 tools/overviews.py            # collections whose items changed
    python3 tools/overviews.py --force    # all of them

Run after tools/build.py. For each collection whose items differ from those
of its last overview, every scene's quicklook (`qlk-cog`, an 8-bit preview
of the GRD, georeferenced with ground control points) is warped to Web
Mercator at the collection's pixel size (site_config.OVERVIEW_M), with 0 as
nodata. The warped scenes are mosaicked oldest first, so the newest scene is
on top, into an 8-bit RGBA COG (the grey value in all three colour bands)
covering the scenes' extent, with each band's statistics embedded. GDAL
3.8's own statistics of an alpha-masked mosaic are wrong (a 1.2 standard
deviation where the data has 44, and 100 % valid), so they are computed
here and written into the VRT the COG is copied from.

The result is build/overviews/<collection>.tif, with a sidecar JSON that
records the digest of the scenes it was built from, so tools/build_indexes.py
publishes an overview only for the items it shows. A collection whose items
did not change (build/sync-collections.json) and has no local overview, as
on a fresh CI runner, reuses the published one after checking its bytes. The quicklooks are read
anonymously over HTTPS, a few MB each. Needs GDAL on PATH.
"""
from __future__ import annotations

import argparse
import hashlib
import json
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
from build_indexes import OUT, load_items  # noqa: E402

OVERVIEWS = ROOT / "build" / "overviews"
CHANGES = ROOT / "build" / "sync-collections.json"
# A sparse COG keeps one offset per tile even where it holds no data, so cap
# the mosaic size: 80,000 pixels a side is about 25,000 tiles of 512.
MAX_SIDE = 80_000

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


def warp(qlk_url: str, out: Path, pixel_m: int) -> None:
    """Warp one quicklook to Web Mercator at pixel_m, in two steps.

    First a thin-plate spline through its ground control points to
    longitude and latitude, as a VRT (nothing is computed yet): GDAL's
    default polynomial fit fails on some scenes near the antimeridian
    ("Invalid longitude"), and a spline straight to Web Mercator crashed
    GDAL 3.8 on one. Then a plain reprojection of that VRT."""
    geo = out.with_suffix(".geo.vrt")
    run(["gdalwarp", "-q", "-overwrite", "-tps", "-t_srs", "EPSG:4326",
         "-of", "VRT", f"/vsicurl/{qlk_url}", str(geo)])
    run(["gdalwarp", "-q", "-overwrite", "-t_srs", "EPSG:3857",
         "-tr", str(pixel_m), str(pixel_m), "-tap", "-r", "average",
         "-srcnodata", "0", "-dstalpha", "-ot", "Byte",
         "-co", "COMPRESS=DEFLATE", "-co", "TILED=YES", str(geo), str(out)])
    # The quicklooks carry a per-scene band offset, and gdalbuildvrt skips
    # every file whose offset differs from the first one's. The overview
    # shows the stored 8-bit values, so drop the offset and scale.
    run(["gdal_edit.py", "-scale", "1", "-offset", "0", str(out)])


def scenes_of(cid: str) -> list[dict]:
    items = [it for _, it in load_items(OUT / cfg.collection_path(cid))]
    scenes = [it for it in items if "qlk-cog" in it["assets"]]
    return sorted(scenes, key=lambda it: (it["properties"]["datetime"], it["id"]))


def interval(items: list[dict]) -> tuple[str, str]:
    times = sorted(t for it in items for t in (
        it["properties"].get("start_datetime") or it["properties"]["datetime"],
        it["properties"].get("end_datetime") or it["properties"]["datetime"]))
    return times[0], times[-1]


def build(cid: str, digest: str, workers: int) -> None:
    scenes = scenes_of(cid)
    if not scenes:
        print(f"{cid}: no quicklooks, no overview")
        return
    pixel_m = cfg.OVERVIEW_M[cid]
    with tempfile.TemporaryDirectory() as tmp:
        parts = [Path(tmp) / f"{i:05d}.tif" for i in range(len(scenes))]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(lambda pair: warp(pair[0]["assets"]["qlk-cog"]["href"],
                                            pair[1], pixel_m),
                          zip(scenes, parts)))
        vrt = Path(tmp) / "mosaic.vrt"
        # gdalbuildvrt draws later files over earlier ones: newest on top.
        # It skips, with only a warning, a file it cannot mosaic, so check
        # that the mosaic holds every scene.
        run(["gdalbuildvrt", "-q", str(vrt), *map(str, parts)])
        info = json.loads(subprocess.run(["gdalinfo", "-json", str(vrt)],
                                         capture_output=True, text=True,
                                         check=True).stdout)
        # "files" lists the VRT and then every source it kept.
        if set(info["files"][1:]) != set(map(str, parts)):
            raise SystemExit(f"{cid}: the mosaic holds {len(info['files']) - 1} "
                             f"of {len(parts)} warped quicklooks")
        w, h = info["size"]
        if max(w, h) > MAX_SIDE:
            raise SystemExit(f"{cid}: the mosaic is {w} x {h} pixels; raise "
                             f"OVERVIEW_M[{cid!r}] in tools/site_config.py")
        rgba = Path(tmp) / "rgba.vrt"
        run(["gdal_translate", "-q", "-of", "VRT", "-b", "1", "-b", "1", "-b", "1",
             "-b", "2", "-colorinterp", "red,green,blue,alpha", str(vrt), str(rgba)])
        embed_statistics(rgba, *statistics(vrt))
        OVERVIEWS.mkdir(parents=True, exist_ok=True)
        tif = OVERVIEWS / f"{cid}.tif"
        # Written beside the target, so the rename is atomic on one device.
        tmp_tif = OVERVIEWS / f"{cid}.tif.tmp"
        run(["gdal_translate", "-q", "-of", "COG",
             "-co", "COMPRESS=DEFLATE", "-co", "PREDICTOR=2",
             "-co", "BLOCKSIZE=512", "-co", "SPARSE_OK=TRUE",
             "-co", "RESAMPLING=AVERAGE", "-co", "OVERVIEWS=IGNORE_EXISTING",
             str(rgba), str(tmp_tif)])
        os.replace(tmp_tif, tif)
    write_sidecar(cid, digest, pixel_m, scenes)
    print(f"{cid}: {len(scenes)} quicklooks, {w} x {h} px, "
          f"{tif.stat().st_size / 1e6:.1f} MB")


def summarize(n: int, total: float, squares: float, lo: float, hi: float,
              valid_percent: float) -> dict[str, str]:
    mean = float(total) / n
    std = float(max(float(squares) / n - mean * mean, 0.0) ** 0.5)
    lo, hi = float(lo), float(hi)
    return {"STATISTICS_MINIMUM": f"{lo:g}", "STATISTICS_MAXIMUM": f"{hi:g}",
            "STATISTICS_MEAN": repr(mean), "STATISTICS_STDDEV": repr(std),
            "STATISTICS_VALID_PERCENT": f"{valid_percent:.6g}"}


def statistics(vrt: Path, step: int = 4096) -> tuple[dict, dict]:
    """Exact statistics of the grey band over the pixels the alpha band
    marks valid, and of the alpha band over every pixel, read block by
    block (the mosaic is mostly empty)."""
    import numpy as np
    import rasterio
    from rasterio.windows import Window
    n = total = squares = 0.0
    lo, hi = 255.0, 0.0
    alpha_sum = alpha_sq = 0.0
    with rasterio.open(vrt) as src:
        pixels = src.width * src.height
        for row in range(0, src.height, step):
            for col in range(0, src.width, step):
                w = Window(col, row, min(step, src.width - col), min(step, src.height - row))
                a = src.read(2, window=w)
                if not a.any():
                    continue
                g = src.read(1, window=w)[a > 0].astype(np.float64)
                n += g.size
                total += g.sum()
                squares += (g * g).sum()
                lo, hi = min(lo, g.min()), max(hi, g.max())
                af = a.astype(np.float64)
                alpha_sum += af.sum()
                alpha_sq += (af * af).sum()
    if not n:
        raise SystemExit(f"{vrt}: the mosaic holds no valid pixel")
    grey = summarize(int(n), total, squares, lo, hi, 100 * n / pixels)
    alpha = summarize(pixels, alpha_sum, alpha_sq, 0.0, 255.0, 100.0)
    return grey, alpha


def embed_statistics(vrt: Path, grey: dict, alpha: dict) -> None:
    """Write STATISTICS_* metadata into each band of an RGBA VRT;
    gdal_translate copies it into the COG."""
    import re
    text = vrt.read_text()
    bands = re.findall(r"<VRTRasterBand [^>]*>", text)
    if len(bands) != 4:
        raise SystemExit(f"{vrt}: expected 4 bands, found {len(bands)}")
    for i, tag in enumerate(bands):
        stats = alpha if i == 3 else grey
        md = "<Metadata>" + "".join(f'<MDI key="{k}">{v}</MDI>' for k, v in stats.items()) + "</Metadata>"
        text = text.replace(tag, tag + md, 1)
    vrt.write_text(text)


def write_sidecar(cid: str, digest: str, pixel_m: int, scenes: list[dict]) -> None:
    start, end = interval(scenes)
    (OVERVIEWS / f"{cid}.json").write_text(json.dumps({
        "overview_digest": digest, "pixel_m": pixel_m, "scenes": len(scenes),
        "start_datetime": start, "end_datetime": end,
    }, indent=2) + "\n")


def fetch_published(cid: str, digest: str) -> bool:
    """Download the published overview of a collection whose items did not
    change, so a fresh runner does not rebuild it. Its bytes must match the
    file:checksum of the published collection. False when there is none."""
    base = f"{cfg.PUBLIC_BASE}/{cfg.collection_path(cid)}"
    try:
        with urllib.request.urlopen(f"{base}/collection.json", timeout=60) as r:
            asset = json.loads(r.read())["assets"].get("overview")
        # Built at another pixel size: tools/site_config.py changed it.
        if asset is None or asset.get("gsd") != cfg.OVERVIEW_M[cid]:
            return False
        with urllib.request.urlopen(f"{base}/overview.tif", timeout=300) as r:
            data = r.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return False
        raise
    if "1220" + hashlib.sha256(data).hexdigest() != asset.get("file:checksum"):
        raise SystemExit(f"{cid}: the published overview.tif does not match its "
                         "file:checksum; something else wrote to the bucket")
    OVERVIEWS.mkdir(parents=True, exist_ok=True)
    (OVERVIEWS / f"{cid}.tif").write_bytes(data)
    write_sidecar(cid, digest, int(asset["gsd"]), scenes_of(cid))
    print(f"{cid}: published overview reused")
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--force", action="store_true", help="rebuild every overview")
    ap.add_argument("--workers", type=int, default=16)
    ap.add_argument("collections", nargs="*", help="only these collections")
    args = ap.parse_args()
    changes = json.loads(CHANGES.read_text())
    for cid in args.collections or list(cfg.COLLECTIONS):
        if cid not in changes:
            raise SystemExit(f"unknown collection {cid}")
        meta = OVERVIEWS / f"{cid}.json"
        digest = changes[cid]["overview_digest"]
        fresh = (meta.exists() and (OVERVIEWS / f"{cid}.tif").exists()
                 and json.loads(meta.read_text()).get("overview_digest") == digest)
        if fresh and not args.force:
            print(f"{cid}: overview is current")
            continue
        # Unchanged items: the published overview shows them already.
        if not (args.force or changes[cid]["changed"]) and fetch_published(cid, digest):
            continue
        build(cid, digest, args.workers)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
