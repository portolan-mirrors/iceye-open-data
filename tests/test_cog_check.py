#!/usr/bin/env python3
"""Offline checks of tools/cog_check.py: a verdict is recorded only for the
listed version of a file. A file whose ETag differs before or after the
validator read it is reported unreadable, not recorded under the old ETag.
Both .tif and .tiff are GeoTIFFs.

Run: python3 tests/test_cog_check.py
"""
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

fake = types.ModuleType("rio_cogeo.cogeo")
fake.cog_validate = lambda url, quiet=True: (True, [], [])
sys.modules.setdefault("rio_cogeo", types.ModuleType("rio_cogeo"))
sys.modules["rio_cogeo.cogeo"] = fake

import cog_check as cc  # noqa: E402
import site_config as cfg  # noqa: E402

errors: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


check(cc.validate("data/a.tif", "e1", head=lambda k: "e1") == (True, None),
      "an unchanged file gets its verdict")
for name, seq in (("before", ["e2", "e1"]), ("during", ["e1", "e2"])):
    answers = iter(seq)
    try:
        cc.validate("data/a.tif", "e1", head=lambda k: next(answers))
        errors.append(f"a file replaced {name} the read got a verdict")
    except cc.Unreadable:
        pass
check(cfg.is_geotiff("data/X.TIFF") and cfg.is_geotiff("data/x.tif")
      and not cfg.is_geotiff("data/x.json"), "both GeoTIFF suffixes count")

for e in errors:
    print(f"error  {e}")
if errors:
    raise SystemExit(1)
print("OK: COG verdicts are bound to the listed ETag")
