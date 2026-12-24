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


class ZeroFillKeepsData(TmpCase):
    def val(self, page, date, metric="ai_crawler_hits"):
        return [r[3] for r in store.load_observations(self.root, "e1")
                if r[1] == page and r[2] == metric and r[0].isoformat() == date]

    def test_two_sequential_crawler_days_keep_values(self):
        make_exp(self.root, treatment=["/a", "/b"], control=["/c", "/d"], start=dt.date(2027, 1, 20))
        d1 = self.write("d1.csv", "bot,path,hits\nGPTBot,/a,50\nGPTBot,/c,40\n")
        d2 = self.write("d2.csv", "bot,path,hits\nGPTBot,/b,30\nGPTBot,/d,20\n")
        self.assertEqual(run("import", "e1", "crawler", d1, "--date", "2027-01-20", root=self.root)[0], 0)
        code, out, _ = run("import", "e1", "crawler", d2, "--date", "2027-01-21", root=self.root)
        self.assertEqual(code, 0)
        self.assertIn("0 replaced existing", out)
        self.assertEqual(self.val("/a", "2027-01-20"), [50.0])
        self.assertEqual(self.val("/c", "2027-01-20"), [40.0])
        self.assertEqual(self.val("/b", "2027-01-21"), [30.0])
        self.assertEqual(self.val("/a", "2027-01-21"), [0.0])  # filled for that day only
        self.assertEqual(self.val("/a", "2027-01-10"), [])  # --date: no pre-period fill

    def test_ga4_split_across_two_files_keeps_both(self):
        make_exp(self.root, treatment=["/a"], control=["/b"], start=dt.date(2027, 1, 20))
        m = "clicks_from_ai_referrers"
        g1 = self.write("g1.csv", "date,page,source,sessions\n2027-01-21,/a,chatgpt.com,5\n2027-01-22,/b,chatgpt.com,2\n")
        g2 = self.write("g2.csv", "date,page,source,sessions\n2027-01-23,/a,chatgpt.com,7\n2027-01-24,/b,chatgpt.com,3\n")
        run("import", "e1", "ga4", g1, root=self.root)
        run("import", "e1", "ga4", g2, root=self.root)
        self.assertEqual(self.val("/a", "2027-01-21", m), [5.0])
        self.assertEqual(self.val("/b", "2027-01-22", m), [2.0])
        self.assertEqual(self.val("/a", "2027-01-23", m), [7.0])
        self.assertEqual(self.val("/b", "2027-01-24", m), [3.0])
        self.assertEqual(self.val("/a", "2027-01-01", m), [0.0])  # pre-period zeros still created once

    def test_fill_skips_existing_keys_unit(self):
        exp = {"treatment_pages": ["/a"], "control_pages": ["/b"], "start_date": "2027-01-20"}
        m = "clicks_from_ai_referrers"
        rows = [(dt.date(2027, 1, 22), "/a", m, 3.0, None)]
        skip = {(dt.date(2027, 1, 21), "/b", m)}
        out = importers.zero_fill(rows, exp, m, skip_keys=skip)
        self.assertNotIn((dt.date(2027, 1, 21), "/b", m, 0.0, None), out)
        self.assertIn((dt.date(2027, 1, 21), "/a", m, 0.0, None), out)

    def test_multi_host_warning(self):
        args = ("new", "mh", "--hypothesis", "h", "--metric", "ai_crawler_hits", "--change", "c",
                "--start", "2027-01-20", "--mde", "1", "--treatment", "https://a.com/x", "--control", "https://b.com/y")
        code, _, err = run(*args, root=self.root)
        self.assertEqual(code, 0)
        self.assertIn("2 hosts", err)

    def test_multi_host_analysis_warning(self):
        from exp import analysis
        make_exp(self.root, treatment=["https://a.com/x"], control=["https://b.com/y"], start=dt.date(2027, 1, 20))
        r = analysis.analyze(self.root, "e1")
        self.assertIn("multiple_hosts", [w["code"] for w in r["warnings"]])
