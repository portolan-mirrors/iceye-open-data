#!/usr/bin/env bash
# Render each collection's thumbnail with the portolan-thumbnails skill and
# (the Spot and Dwell collections excepted: tools/contact_sheet.py draws
# theirs)
# copy it to catalog/<group>/<collection>/thumbnail.png, which git tracks.
#
#   tools/thumbnails.sh
#
# Run after tools/build.py and tools/build_indexes.py: the render reads the
# default style and footprints.pmtiles in build/catalog/. Needs a running
# chiitiler on $PORT (default 13641) and the skill at $SKILL. A collection
# with no tracked thumbnail yet gets an empty placeholder and a rebuild
# first, so its collection.json declares the asset the render writes to.
# Every image must still be looked at (the skill's Gate 2) before it is
# committed. Re-run tools/build.py and tools/build_indexes.py after, so the
# checksums match the new bytes.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SKILL="${SKILL:-$HOME/.claude/plugins/cache/portolan-skills/portolan/0.6.0/skills/portolan-thumbnails}"
PY="${PY:-$ROOT/.venv/bin/python}"
export PORT="${PORT:-13641}"
export WORK="${WORK:-$ROOT/build/thumbs}"

paths=$("$PY" -c "
import sys; sys.path.insert(0, '$ROOT/tools')
import site_config as cfg
print(' '.join(cfg.collection_path(c) for c in cfg.COLLECTIONS
               if c not in cfg.CONTACT_SHEETS))")

placeholder=false
for rel in $paths; do
  if [ ! -s "$ROOT/catalog/$rel/thumbnail.png" ]; then
    mkdir -p "$ROOT/catalog/$rel"
    : > "$ROOT/catalog/$rel/thumbnail.png"
    placeholder=true
  fi
done
if [ "$placeholder" = true ]; then
  "$PY" "$ROOT/tools/build.py"
  "$PY" "$ROOT/tools/build_indexes.py"
fi

# Strategy A: frame each collection's whole extent. Most collections are
# scattered over the world, so frame.py clamps their frames to the world
# width and tools/thumb_frame.py restores the 3:2 card shape.
for rel in $paths; do
  dir="$ROOT/build/catalog/$rel"
  bbox=$(python3 "$SKILL/scripts/read_collection.py" "$dir" \
    | python3 -c "import json,sys; print(json.load(sys.stdin)['bbox'])")
  frame=$(python3 "$SKILL/scripts/frame.py" --bbox "$bbox" --size 1024 \
    | python3 -c "import json,sys; print(json.load(sys.stdin)['bbox'])")
  frame=$(python3 "$ROOT/tools/thumb_frame.py" "$bbox" "$frame")
  echo "$rel frame $frame"
  bash "$SKILL/scripts/render_one.sh" "$dir" "$frame" png 1024
  cp "$dir/thumbnail.png" "$ROOT/catalog/$rel/thumbnail.png"
done
