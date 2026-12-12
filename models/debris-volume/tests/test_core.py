import unittest

import numpy as np

from debris_volume.core import Params, classify, estimate_offset, label, max_filter, min_filter, shift, summarize

CELL = 0.5
AREA = CELL * CELL


def synthetic_scene():
    """200 x 200 cells at 0.5 m: three 12 m houses (burned, standing, unclear) and a 4 m shed."""
    n = 200
    pre_height = np.zeros((n, n))
    buildings = np.zeros((n, n), dtype=bool)
    post_rel = np.zeros((n, n))
    houses = {"burned": (40, 40, 0.5), "standing": (40, 120, 6.5), "unclear": (120, 40, 2.0)}
    for r, c, post in houses.values():
        buildings[r:r + 24, c:c + 24] = True
        pre_height[r:r + 24, c:c + 24] = 7.0
        post_rel[r:r + 24, c:c + 24] = post
    buildings[130:138, 130:138] = True  # 16 m2 shed, below the house size
    pre_height[130:138, 130:138] = 3.0
    return post_rel, pre_height, buildings


class FilterTests(unittest.TestCase):
    def test_max_and_min_filter(self):
        m = np.zeros((7, 7), dtype=bool)
        m[3, 3] = True
        self.assertEqual(max_filter(m, 3).sum(), 9)
        self.assertEqual(min_filter(max_filter(m, 3), 3).sum(), 1)

    def test_min_filter_treats_outside_as_true(self):
        self.assertTrue(min_filter(np.ones((4, 4), dtype=bool), 3).all())

    def test_label_is_four_connected(self):
        m = np.zeros((5, 5), dtype=bool)
        m[0:2, 0:2] = True
        m[2, 2] = True  # touches the first block only at a corner
        m[4, 0:5] = True
        lab = label(m)
        self.assertEqual(lab.max(), 3)
        self.assertEqual(len(np.unique(lab[m])), 3)
        self.assertTrue((lab[~m] == 0).all())

    def test_shift_fills_vacated_cells(self):
        a = np.arange(9.0).reshape(3, 3)
        s = shift(a, 1, -1)
        self.assertTrue(np.isnan(s[0]).all() and np.isnan(s[:, 2]).all())
        self.assertEqual(s[1, 0], a[0, 1])
        self.assertTrue(np.array_equal(shift(a, 0, 0), a))


class ClassifyTests(unittest.TestCase):
    def test_statuses_and_volumes(self):
        post_rel, pre_height, buildings = synthetic_scene()
        res = classify(post_rel, pre_height, buildings, AREA)
        self.assertEqual(sorted(res.status.tolist()), ["burned", "standing", "unclear"])
        s = summarize(res)
        self.assertEqual((s["houses"], s["burned"], s["standing"], s["unclear"]), (3, 1, 1, 1))
        self.assertAlmostEqual(s["burned_footprint_m2"], 144.0)
        self.assertAlmostEqual(s["burned_pre_fire_volume_m3"], 144.0 * 7.0)
        self.assertAlmostEqual(s["burned_above_grade_m3"], 144.0 * 0.5)
        self.assertAlmostEqual(s["usace_rule_debris_m3"], round(144.0 * 7.0 * 0.33, 1))

    def test_basement_void_is_measured_below_grade(self):
        post_rel, pre_height, buildings = synthetic_scene()
        post_rel[40:64, 40:64] = -2.0  # open basement where the burned house stood
        res = classify(post_rel, pre_height, buildings, AREA)
        burned = res.status == "burned"
        self.assertAlmostEqual(float(res.below_grade_m3[burned].sum()), 144.0 * 2.0)
        self.assertAlmostEqual(float(res.above_grade_m3[burned].sum()), 0.0)

    def test_house_near_survey_edge_is_dropped(self):
        post_rel, pre_height, buildings = synthetic_scene()
        post_rel[:, :45] = np.nan  # survey stops inside the burned house
        res = classify(post_rel, pre_height, buildings, AREA)
        self.assertNotIn("burned", res.status.tolist())

    def test_thresholds_are_parameters(self):
        post_rel, pre_height, buildings = synthetic_scene()
        res = classify(post_rel, pre_height, buildings, AREA, Params(standing_min_m=1.9, standing_min_roof_share=0.0))
        self.assertEqual(sorted(res.status.tolist()), ["burned", "standing", "standing"])

    def test_burned_house_with_walls_standing_is_unclear(self):
        post_rel, pre_height, buildings = synthetic_scene()
        post_rel[40:64, 120:144] = 0.0  # roof gone ...
        post_rel[40:64, 120:122] = post_rel[40:64, 142:144] = 7.0  # ... walls still up on two sides
        post_rel[40:42, 120:144] = post_rel[62:64, 120:144] = 7.0
        post_rel[45:55, 125:135] = 7.0  # and a chimney: mean height above the 3 m cutoff
        res = classify(post_rel, pre_height, buildings, AREA)
        mean = res.post_mean_height_m[res.status != "burned"]
        self.assertTrue((mean >= 3.0).any())  # the old rule would have called it standing
        self.assertEqual(sorted(res.status.tolist()), ["burned", "unclear", "unclear"])

    def test_no_buildings(self):
        post_rel, pre_height, _ = synthetic_scene()
        res = classify(post_rel, pre_height, np.zeros_like(post_rel, dtype=bool), AREA)
        self.assertEqual(summarize(res)["houses"], 0)


class OffsetTests(unittest.TestCase):
    def test_offset_from_open_ground(self):
        post_rel, pre_height, buildings = synthetic_scene()
        rng = np.random.default_rng(0)
        pre_ground = 1600 + rng.normal(0, 0.05, post_rel.shape)
        post_surface = pre_ground + post_rel - 17.6
        offset, n = estimate_offset(post_surface, pre_ground, pre_height, buildings)
        self.assertAlmostEqual(offset, 17.6, places=3)
        self.assertGreater(n, 10000)

    def test_offset_needs_open_ground(self):
        z = np.zeros((10, 10))
        with self.assertRaises(ValueError):
            estimate_offset(z, z, z + 5, np.zeros((10, 10), dtype=bool))


if __name__ == "__main__":
    unittest.main()
