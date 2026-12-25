#!/usr/bin/env python3
"""Keep the mirror current with ICEYE's bucket. Run by .github/workflows/sync.yml.

    python3 tools/sync.py probe              # did the bucket change? (cheap)
    python3 tools/sync.py prepare            # rebuild; write the new state
    python3 tools/sync.py prepare --dry-run  # rebuild and say what changed
    python3 tools/sync.py prepare --publish  # rebuild and republish regardless

**probe** lists the whole bucket (about 11,400 objects, 12 anonymous LIST
requests) and hashes every key, ETag, size and LastModified. It compares
the hash with `upstream_digest` in sync/state.json. Equal means nothing
upstream changed, and the run stops there, having downloaded nothing.

**prepare** runs, in order:

1. tools/fetch_upstream.py: the STAC JSON that changed, and the listing;
2. tools/checksums.py: sha256 of the new and replaced files only, refusing
   to start a first hash of the archive on a runner (`--max-tb`);
3. tools/cog_check.py: COG validation of the new and replaced GeoTIFFs,
   and tools/visuals.py: a map image of each new or replaced GRD;
4. tools/build.py: the catalog. It hashes each collection's items and
   compares the hash with the state, so it knows which collections changed
   (build/sync-collections.json). An unchanged collection keeps its
   `updated` and rebuilds byte for byte, so nothing of it re-uploads;
5. tools/overviews.py, which rebuilds the changed collections' overviews
   and reuses the published ones, and tools/build_indexes.py.

Then it records the changed collections, the listing digest and the table
digests in sync/state.json. It never archives earlier item indexes: ICEYE's
archive only grows, every item JSON stays published, and git keeps every
state (README.md, "How this mirror stays current").

Nothing here needs credentials. The workflow signs in after prepare and the
gates, publishes, and commits the state from a separate job.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

STATE = ROOT / "sync" / "state.json"
CHANGES = ROOT / "build" / "sync-collections.json"
BUILD_REPORT = ROOT / "build" / "build-report.json"
REPORT = ROOT / "build" / "sync-report.json"
TABLES = (ROOT / "sources" / "checksums.parquet", ROOT / "sources" / "cogs.parquet",
          ROOT / "sources" / "visuals.parquet")
# A runner must never start the first hash of the archive (7.3 TB, hours).
# That bootstrap is done by hand in us-west-2 (README.md).
MAX_TB = 2


def load_state() -> dict:
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {"upstream_digest": None, "tables": {}, "collections": {}}


def write_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


def output(**values) -> None:
    """Report to the workflow (GITHUB_OUTPUT) and to the console."""
    path = os.environ.get("GITHUB_OUTPUT")
    for k, v in values.items():
        print(f"{k}={v}")
        if path:
            with open(path, "a") as fh:
                fh.write(f"{k}={v}\n")


def listing_digest(rows: list[dict]) -> str:
    """sha256 over every key, ETag, size and LastModified. LastModified
    too: a replacement can keep its ETag."""
    lines = sorted(f"{r['key']}\t{r['etag']}\t{r['size']}\t{r['last_modified']}"
                   for r in rows)
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def upstream_digest() -> tuple[str, int]:
    from fetch_upstream import list_bucket, s3_client
    rows = list_bucket(s3_client())
    return listing_digest(rows), len(rows)


def probe(args) -> int:
    state = load_state()
    digest, n = upstream_digest()
    due = args.force or digest != state.get("upstream_digest")
    print(f"{n} upstream objects, digest {digest[:12]}, "
          f"recorded {str(state.get('upstream_digest'))[:12]}")
    output(due=str(due).lower())
    return 0


def run(cmd: list[str]) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def file_digest(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


def apply_changes(state: dict, changes: dict, digest: str,
                  tables: dict[str, str | None]) -> tuple[bool, bool]:
    """Fold a build's per-collection changes into the state, in place.

    Returns (publish, state_changed). A changed collection, or a changed
    checksum or COG table (both are published), means publish. A moved
    listing with nothing to publish still changes the state, so the next
    probe does not rebuild for it again."""
    publish = False
    for cid, ch in sorted(changes.items()):
        prev = state["collections"].get(cid, {})
        if ch["changed"] or prev.get("source_updated") != ch.get("source_updated"):
            state["collections"][cid] = {
                "items_digest": ch["items_digest"], "updated": ch["updated"],
                "items": ch["items"], "source_updated": ch.get("source_updated")}
            publish = True
    if tables != state.get("tables", {}):
        state["tables"] = tables
        publish = True
    state_changed = publish or state.get("upstream_digest") != digest
    state["upstream_digest"] = digest
    return publish, state_changed


def prepare(args) -> int:
    py = sys.executable
    # List before the fetch. If the bucket changes in between, the recorded
    # digest is older than the fetched files, and the next probe rebuilds.
    # The other order could miss a change.
    digest, _ = upstream_digest()
    run([py, "tools/fetch_upstream.py"])
    run([py, "tools/checksums.py", "--max-tb", str(MAX_TB)])
    run([py, "tools/cog_check.py"])
    # Draws only new or replaced scenes, and scenes of a collection whose
    # rendering settings changed (tools/visuals.py).
    run([py, "tools/visuals.py"])
    run([py, "tools/build.py"])
    changes = json.loads(CHANGES.read_text())
    built = json.loads(BUILD_REPORT.read_text())
    changed = sorted(c for c, v in changes.items() if v["changed"])
    notices = built["counts"].get("unmirrored collections", [])
    report = {"changed": changed,
              "unchanged": sorted(set(changes) - set(changed)),
              "unmirrored_collections": notices}
    print(f"changed collections: {', '.join(changed) or 'none'}")
    for cid in notices:
        print(f"notice: upstream lists a new collection {cid}; it is not "
              "mirrored until a maintainer reviews it")
    # Builds the changed collections' overviews; reuses the published ones.
    # --publish is the recovery path: rebuild every overview, so a mosaic
    # from a half-finished publish is never reused.
    run([py, "tools/overviews.py", *(["--force"] if args.publish else [])])
    run([py, "tools/build_indexes.py"])
    REPORT.write_text(json.dumps(report, indent=2) + "\n")
    output(notices=",".join(notices))
    if args.dry_run:
        output(changed="false", state_changed="false")
        return 0
    state = load_state()
    tables = {p.name: file_digest(p) for p in TABLES}
    publish, state_changed = apply_changes(state, changes, digest, tables)
    # --publish: republish even when nothing changed, to finish a publish
    # that failed part-way. tools/publish.py uploads only differing bytes.
    publish = publish or args.publish
    write_state(state)
    output(changed=str(publish).lower(), state_changed=str(state_changed).lower())
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("probe", help="compare the upstream listing with the state")
    p.add_argument("--force", action="store_true", help="report due regardless")
    p.set_defaults(func=probe)
    p = sub.add_parser("prepare", help="rebuild and write the new state")
    p.add_argument("--dry-run", action="store_true",
                   help="rebuild and report the changed collections only")
    p.add_argument("--publish", action="store_true",
                   help="report changed=true, so the workflow republishes")
    p.set_defaults(func=prepare)
    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
