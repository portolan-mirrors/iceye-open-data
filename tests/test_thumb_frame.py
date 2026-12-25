#!/usr/bin/env python3
"""Offline checks of tools/thumb_frame.py: a 3:2 frame is kept, a world
extent that fits gets a 3:2 world frame containing the data, and a polar
extent that cannot fit keeps frame.py's frame.

Run: python3 tests/test_thumb_frame.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import thumb_frame as tf  # noqa: E402

errors = []


def check(cond, msg):
    if not cond:
        errors.append(msg)


# Already 3:2 (as frame.py gave 2025): unchanged.
framed = (-180.0, -60.0, 180.0, tf.merc_lat(tf.merc_y(-60.0) + 2 * tf.HALF))
check(tf.choose((-150, -40, 158, 60), framed) == framed, "a 3:2 frame is kept")

# World-wide and fits (2023): a 3:2 world frame that contains the data.
data = (-179.8, -36.94, 174.9, 65.0)
out = tf.choose(data, (-180, -60, 180, 78))
check(abs(tf.aspect(out) - 1.5) < 0.01, f"3:2 frame, got aspect {tf.aspect(out):.3f}")
check(out[1] < data[1] and out[3] > data[3], f"the data is inside {out}")

# Arctic and Antarctic collects (2024): too tall, frame.py's frame is kept.
polar = (-176.6, -77.94, 179.2, 78.26)
check(tf.choose(polar, (-180, -80, 180, 80)) == (-180, -80, 180, 80), "a polar extent keeps its frame")

# The CLI passes a kept frame through byte for byte.
import subprocess  # noqa: E402
given = "-180.000000,-80.368132,180.000000,80.627300"
got = subprocess.run([sys.executable, str(Path(tf.__file__)), "-176.6,-77.94012906,179.2,78.26",
                      given], capture_output=True, text=True, check=True).stdout.strip()
check(got == given, f"a kept frame passes through unrounded, got {got}")

for e in errors:
    print(f"error  {e}")
if errors:
    raise SystemExit(1)
print("OK: thumbnail frames keep 3:2 where the data allows")
