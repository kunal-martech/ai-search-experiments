"""The committed samples must match what `exp demo` produces, and the null false-positive rate is pinned."""
import collections
import os
import tempfile
import unittest

from exp import analysis, demo, stats
from tests.helpers import run

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Samples(unittest.TestCase):
    def test_committed_samples_match_generator(self):
        with tempfile.TemporaryDirectory() as tmp:
            run("demo", root=tmp)
            for slug in ("demo-faq-llms-txt", "demo-null-faq-llms-txt"):
                for f in ("report.md", "report.html", "per_page.csv", "observations.csv", "lock.json"):
                    with open(os.path.join(tmp, "experiments", slug, f), encoding="utf-8", newline="") as a, \
                         open(os.path.join(HERE, "samples", "experiments", slug, f), encoding="utf-8", newline="") as b:
                        self.assertEqual(a.read(), b.read(), slug + "/" + f)

    def test_committed_log_mentions_both_demos(self):
        with open(os.path.join(HERE, "docs", "experiment-log.md"), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("demo-faq-llms-txt", text)
        self.assertIn("demo-null-faq-llms-txt", text)
        self.assertIn("SYNTHETIC", text)

    def _verdicts(self, which, seeds, **over):
        saved = dict(demo.SPECS[which])
        counts = collections.Counter()
        try:
            demo.SPECS[which].update(over)
            for seed in seeds:
                demo.SPECS[which]["seed"] = seed
                with tempfile.TemporaryDirectory() as tmp:
                    slug = demo.build(tmp, which)
                    counts[analysis.analyze(tmp, slug)["verdict"]] += 1
        finally:
            demo.SPECS[which].clear()
            demo.SPECS[which].update(saved)
        return counts

    def test_null_false_positive_rate_at_6_pages(self):
        # True effect 0, 6 + 6 pages, seeds 1..200 (not picked). README quotes these counts.
        counts = self._verdicts("null", range(1, 201))
        self.assertEqual(sum(counts.values()), 200)
        self.assertLessEqual(counts["ship"] / 200, 0.07)
        self.assertEqual(dict(counts), {"don't ship": 159, "inconclusive": 40, "ship": 1})

    def test_false_ship_rate_threshold_zero_6_pages(self):
        # No threshold margin: the false "ship" rate is the interval's one-sided miss rate (~2.5% by design).
        saved = demo.PAGES
        demo.PAGES = ["https://example.com/p%d" % i for i in range(40)]
        try:
            ships = n = 0
            for seed in range(1, 301):
                t, c, rows = demo.generate(0.0, seed, n_per_day=8, per_arm=6, page_trend_sd=0.0006)
                r = analysis.analyze_metric(rows, "mention_rate", t, c, demo.START, stats.BOOTSTRAP_SEED)
                lo, hi = r["ci"]
                ships += analysis.decide(r["did"], (lo, hi), 0.0, [])[0] == "ship"
                n += 1
        finally:
            demo.PAGES = saved
        self.assertEqual(n, 300)
        self.assertLessEqual(ships / n, 0.05)
        self.assertEqual(ships, 8)  # 2.7% measured

    def test_ship_refused_below_4_pages(self):
        # A real +30 point effect with 3 + 3 pages must never say "ship".
        counts = self._verdicts("effect", range(1, 9), effect=0.30, per_arm=3)
        self.assertEqual(counts["ship"], 0)
        self.assertGreater(counts["inconclusive (too few pages)"], 0)

if __name__ == "__main__":
    unittest.main()
