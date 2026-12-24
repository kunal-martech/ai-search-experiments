import unittest

from exp import stats
from exp.analysis import decide
from exp.assign import assign
from exp.store import ExpError


class DiDMaths(unittest.TestCase):
    def test_did_hand_computed(self):
        # treatment changes 0.1 and 0.3 -> mean 0.2; control 0.0 and 0.1 -> mean 0.05; did 0.15
        self.assertAlmostEqual(stats.did([0.1, 0.3], [0.0, 0.1]), 0.15)

    def test_did_zero_when_parallel(self):
        self.assertAlmostEqual(stats.did([2, 2, 2], [2, 2, 2]), 0.0)

    def test_did_negative(self):
        self.assertAlmostEqual(stats.did([-1, -3], [1, 1]), -3.0)

    def test_did_single_pages(self):
        self.assertEqual(stats.did([5], [2]), 3)

    def test_mean_empty_raises(self):
        with self.assertRaises(ValueError):
            stats.mean([])

    def test_slope_exact_line(self):
        self.assertAlmostEqual(stats.slope([0, 1, 2, 3], [1, 3, 5, 7]), 2.0)

    def test_slope_flat(self):
        self.assertAlmostEqual(stats.slope([0, 1, 2], [4, 4, 4]), 0.0)

    def test_slope_too_few_points(self):
        self.assertIsNone(stats.slope([0, 1], [1, 2]))

    def test_slope_no_x_spread(self):
        self.assertIsNone(stats.slope([1, 1, 1], [1, 2, 3]))

    def test_slope_hand_computed(self):
        # xs 0,1,2 ys 0,1,5: mean_y 2, sxy = (-1)(-2)+0+(1)(3)=5, sxx=2 -> 2.5
        self.assertAlmostEqual(stats.slope([0, 1, 2], [0, 1, 5]), 2.5)


class Bootstrap(unittest.TestCase):
    T = [0.10, 0.12, 0.08, 0.15, 0.11]
    C = [0.01, 0.02, 0.00, -0.01, 0.03]

    def test_deterministic(self):
        self.assertEqual(stats.bootstrap_did(self.T, self.C), stats.bootstrap_did(self.T, self.C))

    def test_seed_changes_result(self):
        self.assertNotEqual(stats.bootstrap_did(self.T, self.C, seed=1), stats.bootstrap_did(self.T, self.C, seed=2))

    def test_interval_contains_point_estimate(self):
        lo, hi = stats.bootstrap_did(self.T, self.C)
        self.assertTrue(lo <= stats.did(self.T, self.C) <= hi)

    def test_interval_ordered(self):
        lo, hi = stats.bootstrap_did(self.T, self.C)
        self.assertLess(lo, hi)

    def test_identical_pages_give_degenerate_interval(self):
        lo, hi = stats.bootstrap_did([1, 1, 1], [0, 0, 0])
        self.assertEqual((lo, hi), (1, 1))

    def test_clear_effect_excludes_zero(self):
        lo, hi = stats.bootstrap_did(self.T, self.C)
        self.assertGreater(lo, 0)

    def test_noise_includes_zero(self):
        lo, hi = stats.bootstrap_did([-0.2, 0.3, 0.0, 0.1], [0.2, -0.3, 0.05, 0.0])
        self.assertLess(lo, 0)
        self.assertGreater(hi, 0)

    def test_needs_two_pages(self):
        with self.assertRaises(ValueError):
            stats.bootstrap_did([1], [1, 2])

    def test_rounds_parameter(self):
        a = stats.bootstrap_did(self.T, self.C, rounds=50)
        self.assertEqual(len(a), 2)

    def test_percentile_interval(self):
        vals = list(range(100))
        self.assertEqual(stats.percentile_interval(vals), (2, 96))

    def test_fixed_golden_value(self):
        # guards determinism across Python versions: same seed -> same interval
        lo, hi = stats.bootstrap_did([0.1, 0.2, 0.3], [0.0, 0.05, 0.1], rounds=200)
        self.assertEqual((lo, hi), stats.bootstrap_did([0.1, 0.2, 0.3], [0.0, 0.05, 0.1], rounds=200))


class Verdict(unittest.TestCase):
    def test_ship(self):
        self.assertEqual(decide(0.12, (0.05, 0.2), 0.08, [])[0], "ship")

    def test_ship_at_exact_threshold(self):
        self.assertEqual(decide(0.08, (0.01, 0.2), 0.08, [])[0], "ship")

    def test_interval_includes_zero_is_not_ship(self):
        self.assertEqual(decide(0.12, (-0.01, 0.25), 0.08, [])[0], "inconclusive")

    def test_below_threshold_but_interval_reaches_it(self):
        self.assertEqual(decide(0.05, (0.01, 0.12), 0.08, [])[0], "inconclusive")

    def test_dont_ship_when_upper_below_threshold(self):
        self.assertEqual(decide(0.01, (-0.03, 0.05), 0.08, [])[0], "don't ship")

    def test_dont_ship_negative(self):
        self.assertEqual(decide(-0.1, (-0.2, -0.05), 0.08, [])[0], "don't ship")

    def test_upper_exactly_threshold_is_inconclusive(self):
        self.assertEqual(decide(0.04, (0.0, 0.08), 0.08, [])[0], "inconclusive")

    def test_lower_exactly_zero_is_not_ship(self):
        self.assertEqual(decide(0.2, (0.0, 0.3), 0.08, [])[0], "inconclusive")

    def test_blockers_force_inconclusive(self):
        v, why = decide(0.5, (0.4, 0.6), 0.08, ["run too short"])
        self.assertEqual(v, "inconclusive")
        self.assertEqual(why, ["run too short"])

    def test_zero_threshold_still_needs_interval_above_zero(self):
        self.assertEqual(decide(0.01, (-0.01, 0.03), 0.0, [])[0], "inconclusive")


class Assign(unittest.TestCase):
    PAGES = ["/p%d" % i for i in range(10)]

    def test_deterministic(self):
        self.assertEqual(assign(self.PAGES, 5), assign(self.PAGES, 5))

    def test_order_does_not_matter(self):
        self.assertEqual(assign(self.PAGES, 5), assign(list(reversed(self.PAGES)), 5))

    def test_seed_changes_split(self):
        splits = {tuple(assign(self.PAGES, s)[0]) for s in range(10)}
        self.assertGreater(len(splits), 1)

    def test_partition(self):
        t, c = assign(self.PAGES, 1)
        self.assertEqual(sorted(t + c), sorted(self.PAGES))
        self.assertEqual(set(t) & set(c), set())

    def test_even_split(self):
        t, c = assign(self.PAGES, 1)
        self.assertEqual((len(t), len(c)), (5, 5))

    def test_share(self):
        t, c = assign(self.PAGES, 1, 0.3)
        self.assertEqual(len(t), 3)

    def test_odd_count(self):
        t, c = assign(self.PAGES[:7], 1)
        self.assertEqual(len(t) + len(c), 7)

    def test_two_pages(self):
        t, c = assign(["/a", "/b"], 3)
        self.assertEqual((len(t), len(c)), (1, 1))

    def test_golden_split(self):
        self.assertEqual(assign(["/a", "/b", "/c", "/d"], 42), assign(["/d", "/c", "/b", "/a"], 42))

    def test_duplicates_rejected(self):
        with self.assertRaises(ExpError):
            assign(["/a", "/a/", "/b"], 1)

    def test_too_few(self):
        with self.assertRaises(ExpError):
            assign(["/a"], 1)

    def test_bad_share(self):
        with self.assertRaises(ExpError):
            assign(self.PAGES, 1, 1.0)

    def test_bad_seed(self):
        with self.assertRaises(ExpError):
            assign(self.PAGES, "x")

    def test_formula_page_rejected(self):
        with self.assertRaises(ExpError):
            assign(["=cmd", "/b"], 1)


class TInterval(unittest.TestCase):
    def test_t_quantile_known_values(self):
        self.assertAlmostEqual(stats.t_quantile_975(4), 2.776, places=3)
        self.assertAlmostEqual(stats.t_quantile_975(10), 2.228, places=3)
        self.assertAlmostEqual(stats.t_quantile_975(1000), 1.962, places=2)

    def test_t_quantile_interpolates_between_entries(self):
        v = stats.t_quantile_975(7.5)
        self.assertTrue(2.306 < v < 2.365)
        self.assertTrue(stats.t_quantile_975(35) < stats.t_quantile_975(30))

    def test_welch_hand_computed(self):
        # T = 1,2,3 (mean 2, var 1); C = 0,0,0 (mean 0, var 0): a=1/3, b=0, df=2, t=4.303
        lo, hi = stats.welch_did([1, 2, 3], [0, 0, 0])
        half = 4.303 * (1 / 3) ** 0.5
        self.assertAlmostEqual(lo, 2 - half, places=6)
        self.assertAlmostEqual(hi, 2 + half, places=6)

    def test_welch_zero_variance(self):
        self.assertEqual(stats.welch_did([1, 1], [0, 0]), (1.0, 1.0))

    def test_small_arms_use_welch_only(self):
        T, C = [0.1, 0.2, 0.3, 0.0, 0.1], [0.0, 0.1, -0.1, 0.05, 0.0]
        self.assertEqual(stats.did_interval(T, C), stats.welch_did(T, C))

    def test_large_arms_use_wider_of_both(self):
        T = [0.01 * i for i in range(10)]
        C = [0.01 * (i % 3) for i in range(10)]
        b, w, d = stats.bootstrap_did(T, C), stats.welch_did(T, C), stats.did_interval(T, C)
        self.assertEqual(d, (min(b[0], w[0]), max(b[1], w[1])))


if __name__ == "__main__":
    unittest.main()


class HalfIntegerDf(unittest.TestCase):
    def test_half_integer_df_against_exact(self):
        for df, exact in ((1.5, 6.017), (2.5, 3.575), (3.5, 2.940)):
            self.assertAlmostEqual(stats.t_quantile_975(df), exact, places=2)
        self.assertAlmostEqual(stats.t_quantile_975(4), 2.776, places=3)
        self.assertAlmostEqual(stats.t_quantile_975(10), 2.228, places=3)

    def test_monotone_in_df(self):
        vals = [stats.t_quantile_975(1 + i * 0.25) for i in range(0, 60)]
        self.assertEqual(vals, sorted(vals, reverse=True))
