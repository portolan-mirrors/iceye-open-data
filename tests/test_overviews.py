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

for e in errors:
    print(f"error  {e}")
if errors:
    raise SystemExit(1)
print("OK: overview statistics are computed and embedded as documented")
