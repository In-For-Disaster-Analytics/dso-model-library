"""debris-volume: classify houses as burned, standing or unclear and measure debris, from elevation surveys.

Inputs share no grid requirement: the pre-fire ground raster sets the analysis grid and the others are resampled
onto it (area average). The building mask comes from either a pre-fire building raster (non-zero = building,
e.g. lidar class 6) or footprint polygons.
"""
from __future__ import annotations

import argparse
import json
import os
import sys

import numpy as np
from rasterio.enums import Resampling

from . import __version__
from .core import Params, classify, estimate_offset, shift, summarize
from .io import building_features, read_grid, read_onto, rasterize_footprints


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="debris-volume", description=__doc__.splitlines()[0])
    p.add_argument("--post-surface", required=True, help="post-fire surface model, GeoTIFF (e.g. drone survey)")
    p.add_argument("--pre-ground", required=True, help="pre-fire bare-earth model, GeoTIFF; sets the analysis grid")
    p.add_argument("--pre-surface", required=True, help="pre-fire surface model, GeoTIFF")
    b = p.add_mutually_exclusive_group(required=True)
    b.add_argument("--pre-buildings", help="pre-fire building raster, GeoTIFF (non-zero = building)")
    b.add_argument("--footprints", help="building footprints, GeoJSON")
    p.add_argument("--vertical-offset", type=float, default=None,
                   help="metres added to the post-fire surface to match the pre-fire datum; estimated from open "
                        "ground when left out")
    p.add_argument("--pre-shift-m", type=float, nargs=2, metavar=("EAST", "NORTH"), default=(0.0, 0.0),
                   help="move the pre-fire grids by this many metres east and north to line up with the post-fire "
                        "survey (rounded to whole cells)")
    for name, default in (("min-area-m2", Params.min_area_m2), ("max-area-m2", Params.max_area_m2),
                          ("burned-max-m", Params.burned_max_m), ("standing-min-m", Params.standing_min_m)):
        p.add_argument(f"--{name}", type=float, default=default)
    p.add_argument("--output-dir", default=os.environ.get("_tapisExecSystemOutputDir", "output"))
    return p


def run(args: argparse.Namespace) -> dict:
    pre_ground, grid = read_grid(args.pre_ground)
    pre_surface = read_onto(args.pre_surface, grid)
    if args.pre_buildings:
        buildings = np.nan_to_num(read_onto(args.pre_buildings, grid, Resampling.nearest)) != 0
    else:
        buildings = rasterize_footprints(args.footprints, grid)
    post_surface = read_onto(args.post_surface, grid)

    res_m = abs(grid.transform.a)
    cols = int(round(args.pre_shift_m[0] / res_m))
    rows = int(round(-args.pre_shift_m[1] / res_m))
    if rows or cols:
        pre_ground = shift(pre_ground, rows, cols)
        pre_surface = shift(pre_surface, rows, cols)
        buildings = shift(buildings, rows, cols, fill=False)
    pre_height = pre_surface - pre_ground

    if args.vertical_offset is None:
        offset, n_cells = estimate_offset(post_surface, pre_ground, pre_height, buildings)
        offset_source = f"estimated from {n_cells} open-ground cells"
    else:
        offset, offset_source = args.vertical_offset, "given"

    params = Params(min_area_m2=args.min_area_m2, max_area_m2=args.max_area_m2,
                    burned_max_m=args.burned_max_m, standing_min_m=args.standing_min_m)
    res = classify(post_surface + offset - pre_ground, pre_height, buildings, grid.cell_area_m2, params)

    os.makedirs(args.output_dir, exist_ok=True)
    with open(os.path.join(args.output_dir, "buildings.geojson"), "w") as f:
        json.dump({"type": "FeatureCollection", "features": building_features(res, grid)}, f)
    summary = {
        "model": "debris-volume",
        "version": __version__,
        **summarize(res),
        "vertical_offset_m": round(offset, 3),
        "vertical_offset_source": offset_source,
        "pre_shift_cells": {"rows": rows, "cols": cols},
        "cell_size_m": res_m,
        "parameters": params.__dict__,
    }
    with open(os.path.join(args.output_dir, "summary.json"), "w") as f:
        json.dump(summary, f, indent=2)
    return summary


def main(argv=None) -> int:
    summary = run(build_parser().parse_args(argv))
    json.dump(summary, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
