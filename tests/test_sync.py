#!/usr/bin/env python3
"""Offline checks of tools/sync.py's change detection and state update.

Covers: the listing digest ignores order and sees a new key, a new ETag and
a new LastModified; an unchanged build leaves the state as it was; a
changed collection or table means publish; a moved listing with nothing to
publish still records the new digest, so the next probe stops early.

Run: python3 tests/test_sync.py
"""
import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import sync  # noqa: E402

errors: list[str] = []


def check(cond: bool, msg: str) -> None:
    if not cond:
        errors.append(msg)


rows = [{"key": "a", "etag": '"1"', "size": 1, "last_modified": "t1"},
        {"key": "b", "etag": '"2"', "size": 2, "last_modified": "t1"}]
d = sync.listing_digest(rows)
check(d == sync.listing_digest(list(reversed(rows))), "order does not matter")
for field, value in (("etag", '"9"'), ("last_modified", "t2"), ("size", 3)):
    other = copy.deepcopy(rows)
    other[0][field] = value
    check(sync.listing_digest(other) != d, f"a new {field} changes the digest")
check(sync.listing_digest(rows + [{"key": "c", "etag": '"3"', "size": 3,
                                   "last_modified": "t1"}]) != d, "a new key changes it")

ch = {"spot": {"items_digest": "x", "changed": False, "updated": "u0",
               "source_updated": "s0", "items": 3}}
state = {"upstream_digest": "D", "tables": {"t": "1"},
         "collections": {"spot": {"items_digest": "x", "updated": "u0",
                                  "source_updated": "s0", "items": 3}}}
s = copy.deepcopy(state)
check(sync.apply_changes(s, ch, "D", {"t": "1"}) == (False, False) and s == state,
      "nothing changed: no publish, no new state")

s = copy.deepcopy(state)
check(sync.apply_changes(s, ch, "E", {"t": "1"}) == (False, True)
      and s["upstream_digest"] == "E", "a moved listing alone records the digest")

s = copy.deepcopy(state)
check(sync.apply_changes(s, ch, "E", {"t": "2"}) == (True, True)
      and s["tables"] == {"t": "2"}, "a new checksum table publishes")

ch2 = {"spot": dict(ch["spot"], items_digest="y", changed=True, updated="u1", items=4),
       "scan": {"items_digest": "z", "changed": True, "updated": "u1",
                "source_updated": None, "items": 1}}
s = copy.deepcopy(state)
check(sync.apply_changes(s, ch2, "E", {"t": "1"}) == (True, True), "changed items publish")
check(s["collections"]["spot"] == {"items_digest": "y", "updated": "u1",
                                   "source_updated": "s0", "items": 4}, "the state follows the build")
check("scan" in s["collections"], "a new collection is recorded")

for e in errors:
    print(f"error  {e}")
if errors:
    raise SystemExit(1)
print("OK: the sync detects changes and records state as documented")
