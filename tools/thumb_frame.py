#!/usr/bin/env python3
"""Pick the render frame for a collection thumbnail (tools/thumbnails.sh).

    python3 tools/thumb_frame.py DATA_BBOX FRAME_PY_BBOX

frame.py clamps a world-wide extent to the world width and then loses the
3:2 browser-card shape. When its frame is not 3:2 in Web Mercator, and the
data's latitudes fit a 3:2 world frame, this prints that world frame,
centred on the data. Otherwise it prints frame.py's frame unchanged, so a
year with both Arctic and Antarctic collects keeps its taller frame and no
collect is cut off. Bboxes are w,s,e,n in degrees.
"""
from __future__ import annotations

import math
import sys

MAX_LAT = 85.0511
HALF = 2 * math.pi * 2 / 3 / 2  # half the Mercator height of a 3:2 world frame
MARGIN = 0.05                   # Mercator units kept around the data


def merc_y(lat: float) -> float:
    lat = max(min(lat, MAX_LAT), -MAX_LAT)
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def merc_lat(y: float) -> float:
    return math.degrees(2 * math.atan(math.exp(y)) - math.pi / 2)


def aspect(bbox: tuple[float, float, float, float]) -> float:
    w, s, e, n = bbox
    return math.radians(e - w) / (merc_y(n) - merc_y(s))


def choose(data: tuple[float, ...], framed: tuple[float, ...]) -> tuple[float, ...]:
    if abs(aspect(framed) - 1.5) < 0.01:
        return framed  # already 3:2: keep it
    lo, hi = merc_y(data[1]) - MARGIN, merc_y(data[3]) + MARGIN
    if hi - lo > 2 * HALF:
        return framed  # cannot fit a 3:2 world frame without cropping
    c = max(min((lo + hi) / 2, math.pi - HALF), -math.pi + HALF)
    return (-180.0, round(merc_lat(c - HALF), 3), 180.0, round(merc_lat(c + HALF), 3))


def main() -> int:
    data = tuple(map(float, sys.argv[1].split(",")))
    framed = tuple(map(float, sys.argv[2].split(",")))
    out = choose(data, framed)
    # A kept frame passes through as given: rounding could cut the data.
    print(sys.argv[2] if out == framed else ",".join(f"{v:.3f}" for v in out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
