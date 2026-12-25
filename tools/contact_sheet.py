#!/usr/bin/env python3
"""Draw the contact-sheet thumbnails of the Spot and Dwell collections.

    .venv/bin/python tools/contact_sheet.py            # every collection in CONTACT_SHEETS
    .venv/bin/python tools/contact_sheet.py iceye-sar-spot

A Spot or Dwell scene is about 5 km across, and the scenes are scattered
over the world, so a map of a whole collection shows dots. These
collections' thumbnails are instead a 3 x 2 grid of six of their scenes: the
centre square of each scene's `visual` (tools/visuals.py), at about 2.5 m
per pixel. The six are the scenes with the most contrast (the standard
deviation of grey over the square), at six different places (centres at
least 0.2 degrees apart), so the sheet shows terrain, cities and coasts
rather than open water. The choice is computed, so a rerun after a sync
gives the same sheet unless a scene with more contrast arrived.

Run after tools/visuals.py and tools/build.py. It writes
catalog/<group>/<collection>/thumbnail.png, which git tracks. Look at every
image before you commit it, then run tools/build.py and
tools/build_indexes.py again so the thumbnail checksums match. Needs
rasterio and numpy, and GDAL's PNG driver.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import site_config as cfg  # noqa: E402
from overviews import visual_source  # noqa: E402
from build_indexes import OUT, load_items  # noqa: E402

TILE = 330          # pixels per scene square
GUTTER = 8          # white between squares and around the sheet
COLS, ROWS = 3, 2   # 1022 x 684 pixels, the browser card's 3:2
MIN_APART_DEG = 0.2


def square(src: str):
    """The centre square of a visual, TILE pixels a side, as (grey, alpha),
    read from the visual's overview level nearest the tile size."""
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.windows import Window
    with rasterio.open(src) as ds:
        side = int(min(ds.width, ds.height) * 0.6)
        win = Window((ds.width - side) // 2, (ds.height - side) // 2, side, side)
        data = ds.read((1, 4), window=win, out_shape=(2, TILE, TILE),
                       resampling=Resampling.average)
    return data[0], data[1]


def pick(scenes: list[dict]) -> list[tuple[dict, object]]:
    """The COLS * ROWS scenes with the most contrast, at distinct places."""
    scored = []
    for it in scenes:
        grey, alpha = square(visual_source(it))
        valid = alpha > 0
        if valid.mean() < 0.95:
            continue
        scored.append((float(grey[valid].std()), it["id"], it, grey))
    scored.sort(key=lambda s: (-s[0], s[1]))
    chosen: list[tuple[dict, object]] = []
    for _score, _iid, it, grey in scored:
        b = it["bbox"]
        c = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        if all(abs(c[0] - o[0]) >= MIN_APART_DEG or abs(c[1] - o[1]) >= MIN_APART_DEG
               for o in (((x["bbox"][0] + x["bbox"][2]) / 2, (x["bbox"][1] + x["bbox"][3]) / 2)
                         for x, _ in chosen)):
            chosen.append((it, grey))
        if len(chosen) == COLS * ROWS:
            break
    return chosen


def sheet(cid: str) -> Path:
    import numpy as np
    import rasterio
    items = [it for _, it in load_items(OUT / cfg.collection_path(cid))]
    scenes = [it for it in items if "visual" in it["assets"]]
    chosen = pick(scenes)
    if len(chosen) < COLS * ROWS:
        raise SystemExit(f"{cid}: only {len(chosen)} scenes fill a square")
    w = COLS * TILE + (COLS + 1) * GUTTER
    h = ROWS * TILE + (ROWS + 1) * GUTTER
    img = np.full((h, w), 255, np.uint8)
    for i, (_it, grey) in enumerate(chosen):
        r, c = divmod(i, COLS)
        y, x = GUTTER + r * (TILE + GUTTER), GUTTER + c * (TILE + GUTTER)
        img[y:y + TILE, x:x + TILE] = grey
    out = ROOT / "catalog" / cfg.collection_path(cid) / "thumbnail.png"
    with rasterio.open(out, "w", driver="PNG", width=w, height=h, count=3,
                       dtype="uint8") as dst:
        for b in (1, 2, 3):
            dst.write(img, b)
    out.with_suffix(".png.aux.xml").unlink(missing_ok=True)
    print(f"{cid}: {out.relative_to(ROOT)} from "
          + ", ".join(it["id"] for it, _ in chosen))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("collections", nargs="*")
    args = ap.parse_args()
    for cid in args.collections or cfg.CONTACT_SHEETS:
        if cid not in cfg.CONTACT_SHEETS:
            raise SystemExit(f"{cid} has a map thumbnail (tools/thumbnails.sh)")
        sheet(cid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
