"""Read rasters onto one analysis grid and write the building layer."""
from __future__ import annotations

import json
from dataclasses import dataclass

import numpy as np
import rasterio
from rasterio import features
from rasterio.enums import Resampling
from rasterio.warp import reproject, transform_geom


@dataclass
class Grid:
    transform: rasterio.Affine
    crs: rasterio.crs.CRS
    shape: tuple[int, int]

    @property
    def cell_area_m2(self) -> float:
        return abs(self.transform.a * self.transform.e)


def read_grid(path: str) -> tuple[np.ndarray, Grid]:
    """Read band 1 as float64 with nodata as NaN; the raster's own grid becomes the analysis grid."""
    with rasterio.open(path) as r:
        if r.crs is None or not r.crs.is_projected:
            raise ValueError(f"{path}: needs a projected coordinate system in metres")
        a = r.read(1, masked=True).astype("float64").filled(np.nan)
        return a, Grid(r.transform, r.crs, (r.height, r.width))


def read_onto(path: str, grid: Grid, resampling=Resampling.average) -> np.ndarray:
    """Resample band 1 of ``path`` onto ``grid``; nodata becomes NaN."""
    out = np.full(grid.shape, np.nan, dtype="float64")
    with rasterio.open(path) as r:
        reproject(
            source=rasterio.band(r, 1),
            destination=out,
            src_nodata=r.nodata,
            dst_transform=grid.transform,
            dst_crs=grid.crs,
            dst_nodata=np.nan,
            resampling=resampling,
        )
    return out


def rasterize_footprints(path: str, grid: Grid) -> np.ndarray:
    """Burn GeoJSON polygons (any CRS named in the file, WGS84 by default) into a boolean grid."""
    with open(path) as f:
        fc = json.load(f)
    src_crs = (fc.get("crs") or {}).get("properties", {}).get("name", "EPSG:4326")
    shapes = [transform_geom(src_crs, grid.crs, feat["geometry"]) for feat in fc.get("features", [])
              if feat.get("geometry")]
    if not shapes:
        return np.zeros(grid.shape, dtype=bool)
    return features.rasterize(((g, 1) for g in shapes), out_shape=grid.shape, transform=grid.transform,
                              fill=0, dtype="uint8").astype(bool)


def building_features(res, grid: Grid) -> list[dict]:
    """One WGS84 polygon feature per kept building, with its status and measurements."""
    rows = {int(i): k for k, i in enumerate(res.ids)}
    mask = np.isin(res.labels, res.ids)
    feats = []
    for geom, value in features.shapes(res.labels, mask=mask, transform=grid.transform):
        k = rows[int(value)]
        feats.append({
            "type": "Feature",
            "geometry": transform_geom(grid.crs, "EPSG:4326", geom),
            "properties": {
                "id": int(value),
                "status": str(res.status[k]),
                "footprint_m2": round(float(res.area_m2[k]), 1),
                "pre_mean_height_m": round(float(res.pre_mean_height_m[k]), 2),
                "post_mean_height_m": round(float(res.post_mean_height_m[k]), 2),
                "pre_fire_volume_m3": round(float(res.pre_volume_m3[k]), 1),
                "above_grade_m3": round(float(res.above_grade_m3[k]), 1),
                "below_grade_void_m3": round(float(res.below_grade_m3[k]), 1),
                "roof_kept_share": round(float(res.roof_kept_share[k]), 2),
            },
        })
    feats.sort(key=lambda f: f["properties"]["id"])
    return feats
