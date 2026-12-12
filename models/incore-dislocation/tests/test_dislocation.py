"""Synthetic end-to-end run: four houses in two Census blocks, made-up households and parameters.

Every number here is synthetic. The value loss parameters are placeholders, not the published IN-CORE table.
"""
import json
import os
import tempfile
import unittest

import pandas as pd

from incore_dislocation.cli import build_parser, run
from incore_dislocation.prepare import DAMAGE, address_points, assign_blocks, building_damage, load_buildings

LON, LAT = -105.16, 39.97
D = 0.0005  # about 50 m
BLOCK_A, BLOCK_B = 80130608001000, 80130608002000  # 14-digit ints; leading state 0 dropped, as IN-CORE stores them


def square(x, y, s=0.0001):
    return {"type": "Polygon", "coordinates": [[[x, y], [x + s, y], [x + s, y + s], [x, y + s], [x, y]]]}


def write_inputs(d):
    houses = [(1, "burned", 0), (2, "burned", 1), (3, "standing", 2), (4, "unclear", 3)]
    feats = [{"type": "Feature", "geometry": square(LON + i * D, LAT),
              "properties": {"id": hid, "status": status}} for hid, status, i in houses]
    with open(os.path.join(d, "buildings.geojson"), "w") as f:
        json.dump({"type": "FeatureCollection", "features": feats}, f)
    blocks = [{"type": "Feature", "properties": {"GEOID20": str(BLOCK_A).zfill(15)},
               "geometry": {"type": "Polygon", "coordinates": [[[LON - D, LAT - D], [LON + 1.5 * D, LAT - D],
                                                                [LON + 1.5 * D, LAT + D], [LON - D, LAT + D],
                                                                [LON - D, LAT - D]]]}},
              {"type": "Feature", "properties": {"GEOID20": str(BLOCK_B).zfill(15)},
               "geometry": {"type": "Polygon", "coordinates": [[[LON + 1.5 * D, LAT - D], [LON + 4 * D, LAT - D],
                                                                [LON + 4 * D, LAT + D], [LON + 1.5 * D, LAT + D],
                                                                [LON + 1.5 * D, LAT - D]]]}}]
    with open(os.path.join(d, "blocks.geojson"), "w") as f:
        json.dump({"type": "FeatureCollection", "features": blocks}, f)
    units = pd.DataFrame({
        "huid": ["H1", "H2", "H3", "H4", "H5"],
        "blockid": [BLOCK_A, BLOCK_A, BLOCK_B, BLOCK_B, 80130999999000],  # last one is outside the survey
        "ownershp": [1, 2, 1, 1, 1],
        "vacancy": [0, 0, 0, 0, 0],
        "numprec": [3, 2, 4, 1, 2],
        "race": [1, 1, 1, 1, 1],
        "hispan": [0, 0, 0, 0, 0],
        "randincome": [80000, 60000, 90000, 50000, 70000],
    })
    units.to_csv(os.path.join(d, "units.csv"), index=False)
    pd.DataFrame({"bgid": [BLOCK_A // 1000, BLOCK_B // 1000], "pblackbg": [1.0, 2.0],
                  "phispbg": [5.0, 6.0]}).to_csv(os.path.join(d, "bg.csv"), index=False)
    pd.DataFrame({"damagestate": ["DS_0", "DS_1", "DS_2", "DS_3"], "alpha": [1.0, 1.0, 1.0, 1.0],
                  "beta": [1.0, 1.0, 1.0, 1.0], "lb": [0.0, 0.05, 0.2, 0.9],
                  "ub": [0.05, 0.2, 0.9, 1.0]}).to_csv(os.path.join(d, "value_loss.csv"), index=False)


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        write_inputs(self.d)

    def tearDown(self):
        self.tmp.cleanup()

    def test_buildings_blocks_and_damage(self):
        b, unclear = load_buildings(os.path.join(self.d, "buildings.geojson"))
        self.assertEqual(unclear, 1)
        self.assertEqual(sorted(b["status"]), ["burned", "burned", "standing"])
        again, _ = load_buildings(os.path.join(self.d, "buildings.geojson"))
        self.assertEqual(list(b["guid"]), list(again["guid"]))  # stable across runs
        b = assign_blocks(b, os.path.join(self.d, "blocks.geojson"))
        self.assertEqual([int(x) for x in b["blockid"]], [BLOCK_A, BLOCK_A, BLOCK_B])
        ap = address_points(b)
        self.assertEqual(set(ap.columns), {"addrptid", "strctid", "blockid", "huestimate", "residential"})
        dmg = building_damage(b).set_index("guid")
        for guid, status in zip(b["guid"], b["status"]):
            self.assertEqual(dmg.loc[guid].to_dict(), DAMAGE[status])


class ValueLossTableTests(unittest.TestCase):
    def test_bundled_table_reproduces_bai_2009_table_9(self):
        from scipy import stats
        from incore_dislocation.cli import DEFAULT_VALUE_LOSS
        t = pd.read_csv(DEFAULT_VALUE_LOSS).set_index("damagestate")
        table9 = {"DS_0": (0, 1, 0.50, 0.2), "DS_1": (1, 30, 15.5, 5.8), "DS_2": (30, 80, 55.0, 10.0),
                  "DS_3": (80, 100, 90.0, 4.0)}  # range, mean, standard deviation, percent
        for ds, (lo, hi, mean, sd) in table9.items():
            r = t.loc[ds]
            self.assertAlmostEqual(r["lb"] * 100, lo)
            self.assertAlmostEqual(r["ub"] * 100, hi)
            d = stats.beta(r["alpha"], r["beta"], loc=r["lb"], scale=r["ub"] - r["lb"])
            self.assertAlmostEqual(d.mean() * 100, mean, places=3)
            self.assertAlmostEqual(d.std() * 100, sd, places=3)


class RunTests(unittest.TestCase):
    def test_end_to_end(self):
        with tempfile.TemporaryDirectory() as d:
            write_inputs(d)
            j = lambda n: os.path.join(d, n)
            summary = run(build_parser().parse_args([
                "--buildings", j("buildings.geojson"), "--blocks", j("blocks.geojson"), "--housing-units",
                j("units.csv"), "--block-groups", j("bg.csv"), "--value-loss", j("value_loss.csv"),
                "--iterations", "3", "--output-dir", j("out")]))
            self.assertEqual(summary["buildings"], {"burned": 2, "standing": 1, "unclear_left_out": 1,
                                                    "outside_blocks_left_out": 0})
            self.assertEqual(summary["housing_units_in_blocks"], 4)
            # Block A: 2 units, 2 burned houses. Block B: 2 units, 1 standing house, so one unit is left without
            # a building. Both block A units land in burned houses on every draw.
            for s in summary["per_seed"]:
                self.assertEqual(s["households_in_burned"], 2)
                self.assertLessEqual(s["burned_households_dislocated"], s["households_in_burned"])
                # standing houses (DS_0 = 1) never dislocate in IN-CORE
                self.assertEqual(s["households_dislocated"], s["burned_households_dislocated"])
            table = pd.read_csv(j("out/dislocation_by_block_group.csv"))
            self.assertEqual(set(table["bgid"]), {BLOCK_A // 1000, BLOCK_B // 1000})
            self.assertTrue(os.path.exists(j("out/summary.json")))
            self.assertEqual([n for n in os.listdir(j("out")) if n.startswith("tmp")], [])


if __name__ == "__main__":
    unittest.main()
