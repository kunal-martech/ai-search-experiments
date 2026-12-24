"""The committed samples must match what `exp demo` produces, and the null demo's behaviour across seeds is pinned."""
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

    def test_null_demo_across_seeds_30(self):
        # README quotes these counts: with a true effect of 0 and 3 pages per arm, the rule is
        # right about as often as it is wrong; 3 of 30 draws even say "ship" (false positives).
        saved = dict(demo.SPECS["null"])
        counts = collections.Counter()
        try:
            for seed in range(1, 31):
                demo.SPECS["null"]["seed"] = seed
                with tempfile.TemporaryDirectory() as tmp:
                    slug = demo.build(tmp, "null")
                    counts[analysis.analyze(tmp, slug)["verdict"]] += 1
        finally:
            demo.SPECS["null"].update(saved)
        self.assertEqual(dict(counts), {"don't ship": 14, "inconclusive": 13, "ship": 3})


if __name__ == "__main__":
    unittest.main()
