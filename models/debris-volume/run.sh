#!/bin/bash
# Tapis entry point. Inputs arrive under data/ in the job directory (see app.json); outputs go to the
# Tapis output folder. Arguments: vertical offset ("estimate" or metres), shift east m, shift north m.
set -euo pipefail

OUT="${_tapisExecSystemOutputDir:-output}"
OFFSET="${1:-estimate}"
SHIFT_E="${2:-0}"
SHIFT_N="${3:-0}"

args=(--post-surface data/post_surface.tif --pre-ground data/pre_ground.tif --pre-surface data/pre_surface.tif
      --pre-shift-m "$SHIFT_E" "$SHIFT_N" --output-dir "$OUT")
# Footprints are preferred: lidar building classes also catch trees (Marshall Fire check, 2026-12-11).
if [[ -f data/footprints.geojson ]]; then
  args+=(--footprints data/footprints.geojson)
elif [[ -f data/pre_buildings.tif ]]; then
  args+=(--pre-buildings data/pre_buildings.tif)
else
  echo "need data/pre_buildings.tif or data/footprints.geojson" >&2
  exit 2
fi
if [[ "$OFFSET" != "estimate" ]]; then
  args+=(--vertical-offset "$OFFSET")
fi

exec python -m debris_volume.cli "${args[@]}"
