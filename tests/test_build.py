#!/usr/bin/env python3
"""Offline checks of tools/build.py's item rewrite.

Covers: an asset gets its checksum only while the listed ETag and size
match the hash table; a GeoTIFF is typed as a COG only after it passed the
check, and keeps the `source` role otherwise; every upstream asset key gets
a description; the ICEYE product-spec schemas are dropped, SAR v1.0.0 is
replaced by v1.3.0, and raster v1 `raster:bands` become v2 `bands` on the
GRD asset; relative links resolve inside the bucket.

Run: python3 tests/test_build.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build  # noqa: E402
import site_config as cfg  # noqa: E402

errors: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


BASE = cfg.UPSTREAM_BASE
grd = "data/spot/X/X_GRD.tif"
slc = "data/spot/X/X_SLC.tif"
listing = {grd: {"etag": '"a-2"', "size": 10}, slc: {"etag": '"b"', "size": 20}}
sums = {grd: ('"a-2"', 10, "ab" * 32), slc: ('"old"', 20, "cd" * 32)}
cogs = {grd: ('"a-2"', True), slc: ('"b"', False)}
st = build.Stamper(listing, sums, cogs)

a = build.describe_asset("iceye-sar-spot", "grd-cog",
                         st.stamp("X", "grd-cog", {"href": BASE + grd}))
check(a.get("file:checksum") == "1220" + "ab" * 32, "a matching row gives the checksum")
check(a["file:size"] == 10, "the size comes from the listing")
check(a["type"] == cfg.COG_TYPE and a["roles"] == ["data"], f"a checked COG is data: {a}")
check(a.get("sar:product_type") and a.get("description"), "GRD described and typed")

b = build.describe_asset("iceye-sar-spot", "slc-cog",
                         st.stamp("X", "slc-cog", {"href": BASE + slc}))
check("file:checksum" not in b, "a stale row (other ETag) gives no checksum")
check(b["type"] == cfg.GEOTIFF_TYPE and "source" in b["roles"],
      f"a failed COG keeps the source role: {b}")
check(st.no_checksum == 1 and st.not_cog == [slc], "the stamper counts what it missed")

q = build.describe_asset("iceye-sar-spot", "qlk-cog", {"href": BASE + "k", "type": cfg.GEOTIFF_TYPE})
check("COG" not in q["title"] and q["roles"] == ["overview"],
      f"an unchecked quicklook is titled GeoTIFF and stays an overview: {q}")

pair = build.describe_asset("iceye-sar-stack-tenerife", "cca",
                            {"href": BASE + "k", "type": cfg.GEOTIFF_TYPE,
                             "title": "Colorized Change of Amplitude (CCA)", "roles": ["data"]})
check(pair["title"].endswith("(GeoTIFF)"), f"a plain GeoTIFF says so: {pair['title']}")

cog_q = {"assets": {"qlk-cog": build.describe_asset("c", "qlk-cog", {"href": BASE + "a", "type": cfg.COG_TYPE})}}
tif_q = {"assets": {"qlk-cog": build.describe_asset("c", "qlk-cog", {"href": BASE + "b", "type": cfg.GEOTIFF_TYPE})}}
for order in ([cog_q, tif_q], [tif_q, cog_q]):
    t = build.item_assets(order)["qlk-cog"]
    check("type" not in t and "COG" not in t["title"] and "GeoTIFF" not in t["title"]
          and t["roles"] == ["overview"], f"a mixed template names no format, keeps overview: {t}")

missing = st.stamp("X", "qlk-cog", {"href": BASE + "data/none.tif"})
check("file:size" not in missing and st.missing_objects, "an absent object is reported")

for key in [*cfg.PRODUCT_ASSETS, *cfg.SIDECAR_ASSETS]:
    d = build.describe_asset("c", key, {"href": BASE + "k"})
    check(bool(d.get("description")) and bool(d.get("title")), f"{key} has no description")
try:
    build.describe_asset("c", "brand-new-asset", {"href": BASE + "k"})
    errors.append("an unknown asset key passes silently")
except SystemExit:
    pass

item = {"id": "X", "geometry": {"type": "Point", "coordinates": [0, 0]},
        "bbox": [0, 0, 0, 0], "properties": {"datetime": "2024-01-01T00:00:00Z",
                                             "raster:bands": [{"data_type": "ui16",
                                                               "bits_per_sample": 16}]},
        "stac_extensions": [cfg.SAR_EXT_OLD, cfg.RASTER_EXT_OLD,
                            cfg.ICEYE_SCHEMA_PREFIX + "v0.5.0/schema.json"],
        "assets": {"grd-cog": {"href": BASE + grd}}}
out = build.transform_item("iceye-sar-spot", "stac-items/spot/X.json", item,
                           build.Stamper(listing, sums, cogs))
exts = out["stac_extensions"]
check(cfg.SAR_EXT in exts and cfg.SAR_EXT_OLD not in exts, f"SAR upgraded: {exts}")
check(not any(e.startswith(cfg.ICEYE_SCHEMA_PREFIX) for e in exts), "ICEYE schemas dropped")
check(cfg.FILE_EXT in exts, "the file extension is declared")
check(out["stac_version"] == cfg.STAC_VERSION, "STAC version set")
check(cfg.RASTER_EXT in exts and cfg.RASTER_EXT_OLD not in exts, f"raster upgraded: {exts}")
check("raster:bands" not in out["properties"], "raster v1 bands leave the properties")
check(out["assets"]["grd-cog"].get("bands") == [{"data_type": "uint16",
                                                 "raster:bits_per_sample": 16}],
      f"the GRD asset gets v2 bands: {out['assets']['grd-cog'].get('bands')}")

# An upstream checksum is never trusted: only the mirror's table counts.
st2 = build.Stamper(listing, sums, cogs)
c = st2.stamp("X", "slc-cog", {"href": BASE + slc, "file:checksum": "1220" + "ef" * 32})
check("file:checksum" not in c, "an inherited checksum without a matching row is dropped")

# Times become UTC, and an offset that crosses a year lands in the UTC year.
check(build.utc("2026-01-01T00:30:00+02:00", "X") == "2025-12-31T22:30:00.000000Z",
      f"offset converted: {build.utc('2026-01-01T00:30:00+02:00', 'X')}")
check(build.utc("2026-01-01T00:30:00.5Z", "X") > build.utc("2026-01-01T00:30:00Z", "X"),
      "one fixed form: string order is time order")
item2 = dict(item, properties={"datetime": "2026-01-01T00:30:00+02:00"},
             links=[{"rel": "thumbnail", "href": BASE + "data/x_CSI.png", "type": "image/png"},
                    {"rel": "thumbnail", "href": BASE + "data/x_VID.gif", "type": "image/gif"},
                    {"rel": "self", "href": BASE + "stac-items/x.json"},
                    {"rel": "derived_from", "href": BASE + "stac-items/y.json"}])
out2 = build.transform_item("iceye-sar-spot", "stac-items/x.json", item2,
                            build.Stamper(listing, sums, cogs))
check(out2["properties"]["datetime"] == "2025-12-31T22:30:00.000000Z", "item time in UTC")
kept = [x["href"] for x in out2["links"] if x["rel"] in ("thumbnail", "derived_from")]
check(BASE + "data/x_CSI.png" in kept and BASE + "data/x_VID.gif" in kept,
      f"preview links kept: {kept}")
check(BASE + "stac-items/y.json" in kept, "a pair's source-scene link is kept")
check(not any(x["rel"] == "self" for x in out2["links"]), "upstream structural links replaced")

check(build.resolve("collections/iceye-sar.json", "../stac-items/a.json") == "stac-items/a.json",
      "relative links resolve")
check(build.resolve("a/b.json", BASE + "data/x.tif") == "data/x.tif", "absolute links resolve")
try:
    build.resolve("a.json", "../../x.json")
    errors.append("a link above the bucket root passes")
except SystemExit:
    pass

for e in errors:
    print(f"error  {e}")
if errors:
    raise SystemExit(1)
print("OK: items are rewritten, stamped and described as documented")
