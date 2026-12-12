"""End-to-end runs on synthetic GeoTIFFs: different grids, an estimated offset, a horizontal shift, footprints."""
import json
import os
import tempfile
import unittest

import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import transform_geom

from debris_volume.cli import build_parser, run

CRS = "EPSG:32613"
X0, Y0 = 486000.0, 4424000.0  # upper-left corner, metres
HOUSES = {"burned": (20.0, 20.0, 0.5), "standing": (20.0, 60.0, 6.5), "unclear": (60.0, 20.0, 2.0)}
SIZE = 12.0  # house side, metres


def surfaces(res, east_shift=0.0):
    """Ground, pre-fire surface, building mask and post-fire relative height on a 100 m square at ``res``."""
    n = int(100 / res)
    x = X0 + (np.arange(n) + 0.5) * res - east_shift
    y = Y0 - (np.arange(n) + 0.5) * res
    xx, yy = np.meshgrid(x, y)
    ground = 1600 + 0.01 * (xx - X0)
    bld = np.zeros((n, n), dtype=bool)
    post_rel = np.zeros((n, n))
    for r0, c0, post in HOUSES.values():
        inside = (xx >= X0 + c0) & (xx < X0 + c0 + SIZE) & (yy <= Y0 - r0) & (yy > Y0 - r0 - SIZE)
        bld |= inside
        post_rel[inside] = post
    return ground, ground + np.where(bld, 7.0, 0.0), bld, post_rel


def write(path, a, res, nodata=None):
    with rasterio.open(path, "w", driver="GTiff", height=a.shape[0], width=a.shape[1], count=1, dtype=a.dtype,
                       crs=CRS, transform=from_origin(X0, Y0, res, res), nodata=nodata) as w:
        w.write(a, 1)


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def scene(self, east_shift=0.0):
        g, s, b, _ = surfaces(0.5, east_shift)
        write(os.path.join(self.d, "pre_ground.tif"), g.astype("float32"), 0.5)
        write(os.path.join(self.d, "pre_surface.tif"), s.astype("float32"), 0.5)
        write(os.path.join(self.d, "pre_buildings.tif"), b.astype("uint8"), 0.5, nodata=0)
        g10, _, _, rel10 = surfaces(0.1)  # finer post-fire survey on its own datum
        post = (g10 + rel10 - 17.6).astype("float32")
        post[:, :20] = -9999.0  # a strip without survey data
        write(os.path.join(self.d, "post_surface.tif"), post, 0.1, nodata=-9999.0)

    def args(self, *extra):
        j = lambda n: os.path.join(self.d, n)
        return build_parser().parse_args(["--post-surface", j("post_surface.tif"), "--pre-ground", j("pre_ground.tif"),
                                          "--pre-surface", j("pre_surface.tif"), "--output-dir", j("out"), *extra])

    def check(self, summary):
        self.assertEqual((summary["burned"], summary["standing"], summary["unclear"]), (1, 1, 1))
        self.assertAlmostEqual(summary["burned_pre_fire_volume_m3"], SIZE * SIZE * 7.0, delta=1.0)
        with open(os.path.join(self.d, "out", "buildings.geojson")) as f:
            feats = json.load(f)["features"]
        self.assertEqual(sorted(f["properties"]["status"] for f in feats), ["burned", "standing", "unclear"])
        lon, lat = feats[0]["geometry"]["coordinates"][0][0]
        self.assertTrue(-106 < lon < -104 and 39 < lat < 41)  # written in WGS84
        self.assertTrue(os.path.exists(os.path.join(self.d, "out", "summary.json")))

    def test_estimated_offset_with_building_raster(self):
        self.scene()
        summary = run(self.args("--pre-buildings", os.path.join(self.d, "pre_buildings.tif")))
        self.assertAlmostEqual(summary["vertical_offset_m"], 17.6, delta=0.01)
        self.assertTrue(summary["vertical_offset_source"].startswith("estimated"))
        self.check(summary)

    def standing_height(self):
        with open(os.path.join(self.d, "out", "buildings.geojson")) as f:
            feats = json.load(f)["features"]
        return next(f["properties"]["post_mean_height_m"] for f in feats if f["properties"]["status"] == "standing")

    def test_given_offset_and_shift(self):
        self.scene(east_shift=1.0)  # pre-fire grids put every house 1 m east of where the post-fire survey has it
        bld = os.path.join(self.d, "pre_buildings.tif")
        run(self.args("--pre-buildings", bld, "--vertical-offset", "17.6"))
        self.assertLess(self.standing_height(), 6.3)  # misaligned: the footprint takes in 1 m of open ground
        summary = run(self.args("--pre-buildings", bld, "--vertical-offset", "17.6", "--pre-shift-m", "-1.0", "0"))
        self.assertEqual(summary["pre_shift_cells"], {"rows": 0, "cols": -2})
        self.assertAlmostEqual(self.standing_height(), 6.5, places=2)
        self.check(summary)

    def test_footprints_geojson(self):
        self.scene()
        feats = []
        for r0, c0, _ in HOUSES.values():
            ring = [[X0 + c0, Y0 - r0], [X0 + c0 + SIZE, Y0 - r0], [X0 + c0 + SIZE, Y0 - r0 - SIZE],
                    [X0 + c0, Y0 - r0 - SIZE], [X0 + c0, Y0 - r0]]
            geom = transform_geom(CRS, "EPSG:4326", {"type": "Polygon", "coordinates": [ring]})
            feats.append({"type": "Feature", "geometry": geom, "properties": {}})
        path = os.path.join(self.d, "footprints.geojson")
        with open(path, "w") as f:
            json.dump({"type": "FeatureCollection", "features": feats}, f)
        self.check(run(self.args("--footprints", path)))


if __name__ == "__main__":
    unittest.main()
