import datetime as dt
import json
import os
import unittest

from exp import analysis, store
from tests.helpers import START, TmpCase, const_rows, days, make_exp, run, T, C


def codes(r):
    return [w["code"] for w in r["warnings"]]


class Base(TmpCase):
    def setup_counts(self, t_pre=10, t_post=14, c_pre=10, c_post=11, **kw):
        make_exp(self.root, **kw)
        rows = const_rows("ai_crawler_hits", T, t_pre, t_post) + const_rows("ai_crawler_hits", C, c_pre, c_post)
        store.save_observations(self.root, "e1", rows)

    def go(self):
        return analysis.analyze(self.root, "e1")


class Maths(Base):
    def test_did_hand_computed(self):
        self.setup_counts()
        r = self.go()
        self.assertAlmostEqual(r["did"], 3.0)  # (14-10) - (11-10)
        self.assertAlmostEqual(r["primary"]["treat_change"], 4.0)
        self.assertAlmostEqual(r["primary"]["control_change"], 1.0)

    def test_identical_pages_degenerate_interval_and_ship(self):
        self.setup_counts()
        r = self.go()
        self.assertEqual(r["ci"], (3.0, 3.0))
        self.assertEqual(r["verdict"], "ship")

    def test_before_after_levels(self):
        self.setup_counts()
        p = self.go()["primary"]
        self.assertEqual((p["treat_before"], p["treat_after"], p["control_before"], p["control_after"]), (10, 14, 10, 11))

    def test_negative_effect_dont_ship(self):
        self.setup_counts(t_post=8)
        r = self.go()
        self.assertAlmostEqual(r["did"], -3.0)
        self.assertEqual(r["verdict"], "don't ship")

    def test_zero_effect_dont_ship_when_precise(self):
        self.setup_counts(t_post=11)
        self.assertEqual(self.go()["verdict"], "don't ship")

    def test_below_threshold_precise_is_dont_ship(self):
        self.setup_counts(t_post=12)  # did 1, threshold 2, interval (1,1)
        self.assertEqual(self.go()["verdict"], "don't ship")

    def test_period_value_rate_is_n_weighted(self):
        days_ = {dt.date(2026, 1, 1): (0.5, 10.0), dt.date(2026, 1, 2): (0.1, 30.0)}
        self.assertAlmostEqual(analysis._period_value(days_, "mention_rate"), 0.2)

    def test_period_value_count_is_daily_mean(self):
        days_ = {dt.date(2026, 1, 1): (4.0, None), dt.date(2026, 1, 2): (6.0, None)}
        self.assertAlmostEqual(analysis._period_value(days_, "ai_crawler_hits"), 5.0)

    def test_period_value_empty(self):
        self.assertIsNone(analysis._period_value({}, "mention_rate"))

    def test_rate_experiment_n_weighted_end_to_end(self):
        make_exp(self.root, metric="mention_rate", threshold=0.1, mde=0.1)
        rows = []
        for p in T:
            for d in days(START - dt.timedelta(days=7), 7):
                rows.append((d, p, "mention_rate", 0.2, 10.0))
            for d in days(START, 7):
                rows.append((d, p, "mention_rate", 0.5, 10.0))
        for p in C:
            for d in days(START - dt.timedelta(days=7), 7):
                rows.append((d, p, "mention_rate", 0.2, 10.0))
            for d in days(START, 7):
                rows.append((d, p, "mention_rate", 0.3, 10.0))
        store.save_observations(self.root, "e1", rows)
        r = self.go()
        self.assertAlmostEqual(r["did"], 0.2)
        self.assertEqual(r["verdict"], "ship")

    def test_deterministic_repeat(self):
        make_exp(self.root)
        rows = []
        import random
        rng = random.Random(1)
        for p in T + C:
            for d in days(START - dt.timedelta(days=7), 14):
                rows.append((d, p, "ai_crawler_hits", float(rng.randint(5, 15)), None))
        store.save_observations(self.root, "e1", rows)
        a, b = self.go(), self.go()
        self.assertEqual((a["did"], a["ci"]), (b["did"], b["ci"]))

    def test_per_page_detail(self):
        self.setup_counts()
        pages = {x["page"]: x for x in self.go()["primary"]["pages"]}
        self.assertEqual(len(pages), 8)
        self.assertEqual(pages["/t1"]["change"], 4)
        self.assertEqual(pages["/c1"]["arm"], "control")
        self.assertEqual(pages["/t1"]["before_days"], 7)

    def test_series_for_chart(self):
        self.setup_counts()
        s = self.go()["series"]
        self.assertEqual(len(s["dates"]), 14)
        self.assertEqual((s["treatment"][0], s["treatment"][-1]), (10, 14))


class Warnings(Base):
    def test_clean_run_has_no_warnings(self):
        self.setup_counts()
        self.assertEqual(self.go()["warnings"], [])

    def test_too_few_pages(self):
        make_exp(self.root, treatment=["/t1", "/t2"], control=["/c1", "/c2"])
        store.save_observations(self.root, "e1", const_rows("ai_crawler_hits", ["/t1", "/t2"], 1, 9) + const_rows("ai_crawler_hits", ["/c1", "/c2"], 1, 1))
        r = self.go()
        self.assertIn("too_few_pages", codes(r))
        self.assertEqual(r["verdict"], "inconclusive")
        self.assertIn("fewer than 3 pages", r["explanation"])

    def test_too_few_usable_pages(self):
        self.setup_counts()
        rows = [x for x in store.load_observations(self.root, "e1") if not (x[1] in ("/t1", "/t2") and x[0] >= START)]
        store.save_observations(self.root, "e1", rows)
        r = self.go()
        self.assertIn("too_few_pages", codes(r))
        self.assertEqual(r["verdict"], "inconclusive")

    def test_run_too_short(self):
        make_exp(self.root, min_run=7)
        rows = const_rows("ai_crawler_hits", T, 10, 20, post_days=3) + const_rows("ai_crawler_hits", C, 10, 10, post_days=3)
        store.save_observations(self.root, "e1", rows)
        r = self.go()
        self.assertIn("run_too_short", codes(r))
        self.assertEqual(r["verdict"], "inconclusive")
        self.assertEqual(r["status"], "running")

    def test_run_exactly_minimum_is_ok(self):
        self.setup_counts(min_run=7)
        self.assertNotIn("run_too_short", codes(self.go()))

    def test_no_after_data(self):
        make_exp(self.root)
        store.save_observations(self.root, "e1", const_rows("ai_crawler_hits", T + C, 5, 5, post_days=0))
        r = self.go()
        self.assertIn("no_after_data", codes(r))
        self.assertEqual((r["verdict"], r["status"]), ("inconclusive", "locked"))

    def test_no_data_at_all(self):
        make_exp(self.root)
        r = self.go()
        self.assertEqual(r["verdict"], "inconclusive")
        self.assertIn("no_after_data", codes(r))

    def test_no_before_data(self):
        make_exp(self.root)
        store.save_observations(self.root, "e1", const_rows("ai_crawler_hits", T + C, 5, 5, pre_days=0))
        r = self.go()
        self.assertIn("no_before_data", codes(r))
        self.assertEqual(r["verdict"], "inconclusive")

    def test_not_locked(self):
        self.setup_counts(lock=False)
        r = self.go()
        self.assertIn("not_locked", codes(r))
        self.assertEqual(r["status"], "draft")

    def test_changed_after_lock(self):
        self.setup_counts()
        e = store.load_experiment(self.root, "e1")
        e["decision_rule"]["ship_if_lift_at_least"] = 0.5
        store.save_experiment(self.root, e)
        r = self.go()
        self.assertIn("changed_after_lock", codes(r))
        self.assertEqual(r["changed_fields"], ["decision_rule"])
        self.assertEqual(r["status"], "changed after lock")

    def test_verdict_uses_locked_rule_not_edited_one(self):
        self.setup_counts(t_post=12, threshold=2.0)  # did 1 < 2 -> don't ship
        e = store.load_experiment(self.root, "e1")
        e["decision_rule"]["ship_if_lift_at_least"] = 0.5  # edit to make it ship
        store.save_experiment(self.root, e)
        r = self.go()
        self.assertEqual(r["threshold"], 2.0)
        self.assertEqual(r["verdict"], "don't ship")

    def test_locked_late(self):
        make_exp(self.root, lock=False)
        store.lock_experiment(self.root, "e1", on=START + dt.timedelta(days=2))
        store.save_observations(self.root, "e1", const_rows("ai_crawler_hits", T + C, 5, 5))
        self.assertIn("locked_late", codes(self.go()))

    def test_missing_page_excluded(self):
        self.setup_counts()
        rows = [x for x in store.load_observations(self.root, "e1") if x[1] != "/c4"]
        store.save_observations(self.root, "e1", rows)
        r = self.go()
        self.assertIn("missing_data", codes(r))
        self.assertEqual(r["primary"]["n_control"], 3)

    def test_low_coverage(self):
        self.setup_counts()
        rows = [x for x in store.load_observations(self.root, "e1") if not (x[1] == "/t1" and x[0].day % 2 == 0)]
        store.save_observations(self.root, "e1", rows)
        r = self.go()
        self.assertTrue(any(w["code"] == "missing_data" and "under 80%" in w["message"] for w in r["warnings"]))

    def test_sample_ratio_shift(self):
        make_exp(self.root, metric="mention_rate", threshold=0.1, mde=0.1)
        rows = const_rows("mention_rate", T, 0.2, 0.3, n=10.0) + const_rows("mention_rate", C, 0.2, 0.2, n=10.0)
        # treatment pages get 5x the answers after the start
        rows = [(d, p, m, v, (50.0 if (p in T and d >= START) else n)) for d, p, m, v, n in rows]
        store.save_observations(self.root, "e1", rows)
        self.assertIn("sample_ratio", codes(self.go()))

    def test_no_sample_ratio_when_balanced(self):
        self.setup_counts()
        self.assertNotIn("sample_ratio", codes(self.go()))

    def test_arm_imbalance(self):
        many = ["/c%d" % i for i in range(1, 10)]
        make_exp(self.root, control=many)
        store.save_observations(self.root, "e1", const_rows("ai_crawler_hits", T + many, 5, 5))
        self.assertIn("arm_imbalance", codes(self.go()))

    def test_pre_trend_imbalance_flagged(self):
        make_exp(self.root)
        rows = []
        for p in T:  # treatment pages already climbing before the change
            for i, d in enumerate(days(START - dt.timedelta(days=14), 14)):
                rows.append((d, p, "ai_crawler_hits", 10.0 + i, None))
            for d in days(START, 7):
                rows.append((d, p, "ai_crawler_hits", 24.0, None))
        rows += const_rows("ai_crawler_hits", C, 10, 10, pre_days=14)
        store.save_observations(self.root, "e1", rows)
        r = self.go()
        self.assertIn("pre_trend_imbalance", codes(r))
        self.assertTrue(r["trend"]["flag"])

    def test_parallel_pre_trends_not_flagged(self):
        make_exp(self.root)
        rows = []
        for p in T + C:
            for i, d in enumerate(days(START - dt.timedelta(days=14), 14)):
                rows.append((d, p, "ai_crawler_hits", 10.0 + i, None))
            for d in days(START, 7):
                rows.append((d, p, "ai_crawler_hits", 24.0, None))
        store.save_observations(self.root, "e1", rows)
        r = self.go()
        self.assertNotIn("pre_trend_imbalance", codes(r))
        self.assertTrue(r["trend"]["checked"])

    def test_trend_not_checked_with_two_pre_days(self):
        make_exp(self.root)
        store.save_observations(self.root, "e1", const_rows("ai_crawler_hits", T + C, 5, 5, pre_days=2))
        self.assertIn("trend_not_checked", codes(self.go()))

    def test_guardrail_worse(self):
        make_exp(self.root, guardrails=["clicks_from_ai_referrers"])
        rows = const_rows("ai_crawler_hits", T, 10, 14) + const_rows("ai_crawler_hits", C, 10, 11)
        rows += const_rows("clicks_from_ai_referrers", T, 10, 4) + const_rows("clicks_from_ai_referrers", C, 10, 10)
        store.save_observations(self.root, "e1", rows)
        r = self.go()
        self.assertIn("guardrail_worse", codes(r))
        self.assertTrue(r["guardrails"][0]["worse"])
        self.assertEqual(r["verdict"], "ship")  # guardrails warn; the pre-registered rule decides

    def test_guardrail_fine(self):
        make_exp(self.root, guardrails=["clicks_from_ai_referrers"])
        rows = const_rows("ai_crawler_hits", T + C, 10, 10) + const_rows("clicks_from_ai_referrers", T + C, 3, 3)
        store.save_observations(self.root, "e1", rows)
        r = self.go()
        self.assertNotIn("guardrail_worse", codes(r))
        self.assertFalse(r["guardrails"][0]["worse"])

    def test_guardrail_no_data(self):
        make_exp(self.root, guardrails=["citation_rate"])
        store.save_observations(self.root, "e1", const_rows("ai_crawler_hits", T + C, 10, 10))
        self.assertIn("guardrail_no_data", codes(self.go()))

    def test_noisy_data_is_inconclusive(self):
        make_exp(self.root, threshold=2.0)
        vt = [(8, 14), (12, 10), (10, 18), (10, 9)]
        vc = [(10, 12), (9, 9), (11, 14), (10, 7)]
        rows = []
        for p, (a, b) in zip(T, vt):
            rows += const_rows("ai_crawler_hits", [p], a, b)
        for p, (a, b) in zip(C, vc):
            rows += const_rows("ai_crawler_hits", [p], a, b)
        store.save_observations(self.root, "e1", rows)
        r = self.go()
        self.assertEqual(r["verdict"], "inconclusive")
        self.assertLess(r["ci"][0], 0)


class Explanation(Base):
    def test_ship_text(self):
        self.setup_counts()
        self.assertTrue(self.go()["explanation"].startswith("Ship."))

    def test_units_for_rates(self):
        self.assertIn("percentage points", analysis.fmt_amount(0.123, "mention_rate"))
        self.assertEqual(analysis.fmt_amount(0.123, "mention_rate", True), "+12.3 percentage points")

    def test_units_for_counts(self):
        self.assertEqual(analysis.fmt_amount(-1.5, "ai_crawler_hits", True), "-1.50 per page per day")

    def test_status_values(self):
        self.assertEqual(analysis.status_of("not locked", 0, 28, False), "draft")
        self.assertEqual(analysis.status_of("locked", 0, 28, True), "locked")
        self.assertEqual(analysis.status_of("locked", 5, 28, True), "running")
        self.assertEqual(analysis.status_of("locked", 28, 28, True), "complete")


if __name__ == "__main__":
    unittest.main()
