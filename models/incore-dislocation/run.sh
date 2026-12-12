#!/bin/bash
# Tapis entry point. Inputs arrive under data/ in the job directory (see app.json); outputs go to the
# Tapis output folder. Arguments: seed, iterations.
set -euo pipefail

OUT="${_tapisExecSystemOutputDir:-output}"
SEED="${1:-1111}"
ITERATIONS="${2:-10}"

# pyincore and matplotlib write caches under HOME; keep them inside the job, never the user's home.
export HOME="$PWD/.home"
mkdir -p "$HOME"

# Value loss parameters: the job input if given, else the built-in Bai et al. (2009) table.
VL=()
if [[ -f data/value_loss.csv ]]; then VL=(--value-loss data/value_loss.csv); fi

exec python -m incore_dislocation.cli \
  --buildings data/buildings.geojson --blocks data/blocks.geojson \
  --housing-units data/housing_units.csv --block-groups data/block_groups.csv "${VL[@]}" \
  --seed "$SEED" --iterations "$ITERATIONS" --output-dir "$OUT"
