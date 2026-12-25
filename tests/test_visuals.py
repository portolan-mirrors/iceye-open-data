#!/usr/bin/env python3
"""Offline checks of tools/visuals.py: the dB to grey mapping keeps 0 for
nodata, the clip fallback picks the scene's own range only for an outlier,
the overview level and the pixel size, and that a rendering setting change
gives a new version.

Run: python3 tests/test_visuals.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import numpy as np  # noqa: E402

import site_config as cfg  # noqa: E402
import visuals as vis  # noqa: E402

errors: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


# dB -10 is the bottom of the range, 0 the top, -5 the middle.
power = np.array([0.1, 1.0, 10 ** -0.5, 1e-6, 100.0, 1.0])
valid = np.array([True, True, True, True, True, False])
g = vis.to_bytes(power, valid, (-10.0, 0.0))
check(g.dtype == np.uint8, "grey is 8-bit")
check(g[0] == 1 and g[1] == 255 and g[2] == 128, f"range ends and middle: {g}")
check(g[3] == 1 and g[4] == 255, f"values outside the range clip to 1 and 255: {g}")
check(g[5] == 0 and (g[valid] >= 1).all(), f"0 only where not valid: {g}")

inside = 10 ** (np.linspace(-9, -1, 1000) / 10)
rng, how = vis.choose_range(inside, (-10.0, 0.0), 0.25)
check(how == "collection" and rng == (-10.0, 0.0), f"an ordinary scene keeps the range: {rng} {how}")
bright = 10 ** (np.linspace(10, 30, 1000) / 10)
rng, how = vis.choose_range(bright, (-10.0, 0.0), 0.25)
check(how == "scene" and 10 <= rng[0] < rng[1] <= 30, f"an outlier gets its own p2-p98: {rng} {how}")

check(vis.pick_level(0.5, [4, 8, 16], 3.4) == 0, "spot at 3.4 m reads the factor-4 level")
check(vis.pick_level(0.5, [4, 8, 16], 9.0) == 2, "coarser targets read coarser levels")
check(vis.pick_level(3.0, [4, 8], 2.0) == -1, "no overview fits: full resolution")

w, h = vis.mercator_extent([0.0, 0.0, 1.0, 1.0])
check(abs(w - 111319.49) < 1 and abs(h - 111325.14) < 2, f"1 degree at the equator: {w} {h}")
w2, _ = vis.mercator_extent([179.5, 0.0, -179.5, 1.0])
check(abs(w2 - 111319.49) < 1, f"antimeridian bbox: {w2}")
check(abs(vis.pixel_size([0.0, 0.0, 1.0, 1.0], 2048) - 111325.14 / 2048) < 0.01, "pixel size")

cid = "iceye-sar-spot"
v1 = cfg.visual_version(cid)
saved = cfg.VISUAL_DB[cid]
cfg.VISUAL_DB[cid] = (saved[0] - 1, saved[1])
check(cfg.visual_version(cid) != v1, "a new dB range is a new version")
cfg.VISUAL_DB[cid] = saved
check(set(cfg.VISUAL_DB) == set(cfg.COLLECTIONS), "every collection has a dB range")
check(set(cfg.OVERVIEW_M) == set(cfg.COLLECTIONS), "every collection has an overview pixel")
check(set(cfg.CONTACT_SHEETS) <= set(cfg.COLLECTIONS), "contact sheets name collections")

# The reuse rule, shared by tools/visuals.py and tools/build.py.
import build  # noqa: E402

key = "spot/ICEYE_X_GRD.tif"
row = {"key": key, "etag": "e1", "version": cfg.visual_version(cid), "collection": cid,
       "id": "S1", "size": 1234, "sha256": "ab" * 32, "gsd": 1.5, "width": 2048,
       "height": 1500, "db_lo": -12.0, "db_hi": 2.5, "stretch": "collection"}
scene = {"key": key, "etag": "e1", "collection": cid}
check(vis.is_current(row, scene), "a matching row is current")
for field, value in (("key", "other.tif"), ("etag", "e2"), ("version", "old"),
                     ("collection", "iceye-sar-dwell")):
    check(not vis.is_current(dict(row, **{field: value}), scene), f"a changed {field} is stale")
check(not vis.is_current(None, scene), "no row is stale")

href = f"https://ICEYE-BUCKET/{key}"
build.upstream_key = lambda h: key if h == href else None
item = {"id": "S1", "assets": {"grd-cog": {"href": href}}}
listing = {key: {"etag": "e1"}}
asset = build.visual_asset(cid, item, listing, {"S1": row})
check(asset is not None and asset["href"] == cfg.visual_href("S1")
      and asset["file:size"] == 1234 and asset["file:checksum"] == "1220" + "ab" * 32
      and asset["proj:shape"] == [1500, 2048] and asset["roles"] == ["visual"],
      f"the asset from a current row: {asset}")
check("collection's fixed range, -12 to 2.5 dB" in asset["description"], "collection stretch")
scene_row = dict(row, stretch="scene", db_lo=3.0, db_hi=20.0)
check("own p2 to p98 (3 to 20 dB)" in build.visual_asset(cid, item, listing, {"S1": scene_row})
      ["description"], "scene stretch")
check(build.visual_asset(cid, item, {key: {"etag": "e2"}}, {"S1": row}) is None,
      "a replaced GRD drops the visual")
check(build.visual_asset("iceye-sar-dwell", item, listing, {"S1": row}) is None,
      "another collection's row is not attached")

if errors:
    print("FAIL")
    for e in errors:
        print(" -", e)
    raise SystemExit(1)
print("ok")
