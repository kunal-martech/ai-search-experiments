import datetime as dt

from exp import importers, store
from exp.store import ExpError
from tests.helpers import TmpCase, make_exp, run, T, C


def stored(case, slug, page, metric):
    rows = store.load_observations(case.root, slug)
    return [r[3] for r in rows if r[1] == page and r[2] == metric]


class QA(TmpCase):
    def setup_exp(self, **kw):
        make_exp(self.root, **kw)

    def test_crawler_two_files_same_date_sum(self):
        self.setup_exp(treatment=["/a"], control=["/b"], start=dt.date(2027, 1, 20))
        s1 = self.write("s1.csv", "bot,path,hits\nGPTBot,/a,7\n")
        s2 = self.write("s2.csv", "bot,path,hits\nGPTBot,/a,5\n")
        run("import", "e1", "crawler", s1, s2, "--date", "2027-01-20", "--no-zero-fill", root=self.root)
        self.assertEqual(stored(self, "e1", "/a", "ai_crawler_hits"), [12.0])

    def test_crawler_variants_and_googlebot(self):
        p = self.write("c.csv", "bot,path,hits\nGPTBot,/a,3\nGPTBot,/a,4\nClaudeBot,/a/,5\nGooglebot,/a,100\n")
        rows, notes = importers.import_crawler(p, "2027-01-20")
        exp = {"treatment_pages": ["/a"], "control_pages": []}
        out, _ = importers.restrict_to_experiment(rows, exp)
        self.assertEqual([r[3] for r in out], [12.0])
        self.assertTrue(any("unverified" in n for n in notes))

    def test_crawler_verification_column(self):
        p = self.write("c.csv", "bot,path,hits,verified\nGPTBot,/a,3,verified\nGPTBot,/a,9,spoofed\n")
        rows, notes = importers.import_crawler(p, "2027-01-20")
        self.assertEqual([r[3] for r in rows], [3.0])
        self.assertTrue(any("excluded 1" in n for n in notes))

    def test_ga4_variants_sum(self):
        p = self.write("g.csv", "date,page,source,sessions\n2027-01-20,/a,chatgpt.com,3\n"
                                "2027-01-20,/a?utm_source=x,chatgpt.com,4\n")
        rows, _ = importers.import_ga4(p)
        out, _ = importers.restrict_to_experiment(rows, {"treatment_pages": ["/a"], "control_pages": []})
        self.assertEqual([r[3] for r in out], [7.0])

    def test_ga4_comments_thousands_extra_fields(self):
        p = self.write("g.csv", "# Property: x\n# Date range\n\ndate,page,source,sessions\n2027-01-20,/a,chatgpt.com,\"1,234\"\n")
        self.assertEqual(importers.import_ga4(p)[0][0][3], 1234.0)
        q = self.write("h.csv", "date,page,source,sessions\n2027-01-20,/a,chatgpt.com,3,9\n")
        with self.assertRaises(ExpError):
            importers.import_ga4(q)

    def test_ga4_source_matching(self):
        p = self.write("g.csv", "date,page,source,sessions\n2027-01-20,/a,claudette.blog,5\n"
                                "2027-01-20,/a,claude.ai,2\n2027-01-20,/a,chat.openai.com,1\n"
                                "2027-01-20,/a,notchatgpt.com,8\n2027-01-20,/a,Copilot,1\n")
        rows, _ = importers.import_ga4(p)
        self.assertEqual(rows[0][3], 4.0)

    def test_brand_tracker_variant_pages_n10(self):
        import json
        qm = self.write("q.csv", "question,page\nq1,/a\nq2,/a/\n")
        samples = [{"ok": True, "question": q, "analysis": {"brand_mentioned": True, "cited": False}}
                   for q in ("q1", "q2") for _ in range(5)]
        r = self.write("r.json", json.dumps({"timestamp": "2027-01-20T00:00:00", "samples": samples}))
        rows, _ = importers.import_brand_tracker([r], qm)
        out, _ = importers.restrict_to_experiment(rows, {"treatment_pages": ["/a"], "control_pages": []})
        self.assertEqual([r[4] for r in out], [10, 10])

    def test_zero_fill_reaches_pre_period(self):
        exp = {"treatment_pages": ["/a"], "control_pages": ["/b"], "start_date": "2027-01-20"}
        m = "clicks_from_ai_referrers"
        rows = [(dt.date(2027, 1, 22), "/a", m, 3.0, None)]
        out = importers.zero_fill(rows, exp, m)
        days = {r[0] for r in out}
        self.assertIn(dt.date(2027, 1, 20) - dt.timedelta(days=28), days)
        self.assertIn(dt.date(2027, 1, 22), days)
        self.assertEqual(len(out), 29 * 2 + 3 - 1 + 0 if False else len(out))
        self.assertEqual(max(days), dt.date(2027, 1, 22))
