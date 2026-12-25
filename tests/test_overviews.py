#!/usr/bin/env python3
"""Offline checks of tools/overviews.py's statistics: the summary of a
known sample, and their placement in each band of an RGBA VRT (the alpha
band gets its own).

Run: python3 tests/test_overviews.py
"""
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import overviews as ov  # noqa: E402

errors: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


vals = [10.0, 20.0, 30.0, 40.0]
st = ov.summarize(len(vals), sum(vals), sum(v * v for v in vals), 10, 40, 25.0)
check(st["STATISTICS_MEAN"] == "25.0", f"mean: {st}")
check(abs(float(st["STATISTICS_STDDEV"]) - 11.180339887) < 1e-6, f"population stddev: {st}")
check(st["STATISTICS_MINIMUM"] == "10" and st["STATISTICS_VALID_PERCENT"] == "25", f"{st}")

with tempfile.TemporaryDirectory() as tmp:
    vrt = Path(tmp) / "x.vrt"
    vrt.write_text("<VRTDataset>" + "".join(
        f'<VRTRasterBand dataType="Byte" band="{i}"></VRTRasterBand>' for i in range(1, 5))
        + "</VRTDataset>")
    ov.embed_statistics(vrt, {"STATISTICS_MEAN": "1"}, {"STATISTICS_MEAN": "2"})
    text = vrt.read_text()
    check(text.count('<MDI key="STATISTICS_MEAN">1</MDI>') == 3
          and text.count('<MDI key="STATISTICS_MEAN">2</MDI>') == 1,
          "grey stats on the three colour bands, alpha stats on the fourth")

# statistics() over a raster that the block size does not divide, with a
# fully transparent block and masked pixels whose grey value is not 0.
import numpy as np  # noqa: E402
import rasterio  # noqa: E402
import warnings  # noqa: E402

warnings.filterwarnings("ignore", category=rasterio.errors.NotGeoreferencedWarning)

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp) / "m.tif"
    grey = np.arange(7 * 5, dtype=np.uint8).reshape(7, 5) + 1
    alpha = np.zeros((7, 5), np.uint8)
    alpha[0:2, 0:2] = 255
    alpha[5:7, 3:5] = 255
    alpha[3, 4] = 255
    # The mosaic is RGBA: equal grey colour bands, alpha in band 4.
    with rasterio.open(path, "w", driver="GTiff", width=5, height=7, count=4,
                       dtype="uint8") as dst:
        for b in (1, 2, 3):
            dst.write(grey, b)
        dst.write(alpha, 4)
    g, a = ov.statistics(path, step=3)
    valid = grey[alpha > 0].astype(float)
    check(abs(float(g["STATISTICS_MEAN"]) - valid.mean()) < 1e-9, f"masked mean: {g}")
    check(abs(float(g["STATISTICS_STDDEV"]) - valid.std()) < 1e-9, f"masked stddev: {g}")
    check(float(g["STATISTICS_MINIMUM"]) == valid.min()
          and float(g["STATISTICS_MAXIMUM"]) == valid.max(), f"masked range: {g}")
    check(abs(float(g["STATISTICS_VALID_PERCENT"]) - 100 * valid.size / 35) < 1e-3,
          f"valid percent over the whole raster: {g}")
    af = alpha.astype(float)
    check(abs(float(a["STATISTICS_MEAN"]) - af.mean()) < 1e-9
          and abs(float(a["STATISTICS_STDDEV"]) - af.std()) < 1e-9, f"alpha over all pixels: {a}")

for e in errors:
    print(f"error  {e}")
if errors:
    raise SystemExit(1)
print("OK: overview statistics are computed and embedded as documented")
