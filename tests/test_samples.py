"""The committed samples must match what `exp demo` produces, and the null false-positive rate is pinned."""
import collections
import os
import tempfile
import unittest

from exp import analysis, demo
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

    def test_ship_refused_below_4_pages(self):
        # A real +30 point effect with 3 + 3 pages must never say "ship".
        counts = self._verdicts("effect", range(1, 9), effect=0.30, per_arm=3)
        self.assertEqual(counts["ship"], 0)
        self.assertGreater(counts["inconclusive (too few pages)"], 0)

if __name__ == "__main__":
    unittest.main()
