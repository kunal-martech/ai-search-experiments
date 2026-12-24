import datetime as dt
import json

from exp import importers
from exp.store import ExpError
from tests.helpers import TmpCase, make_exp, run, T, C


def d(s):
    return dt.date.fromisoformat(s)


class GA4(TmpCase):
    def test_sums_ai_sources_only(self):
        p = self.write("g.csv", "date,page,source,sessions\n2026-10-01,/t1,chatgpt.com,3\n2026-10-01,/t1,perplexity.ai,2\n"
                                "2026-10-01,/t1,google,50\n2026-10-01,/t1,gemini.google.com,1\n")
        rows, notes = importers.import_ga4(p)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0][2], rows[0][3]), ("clicks_from_ai_referrers", 6.0))
        self.assertIn("1 row", notes[0])

    def test_copilot_and_claude(self):
        p = self.write("g.csv", "date,page,source,sessions\n2026-10-01,/a,copilot.microsoft.com,2\n2026-10-01,/b,claude.ai,4\n")
        rows, _ = importers.import_ga4(p)
        self.assertEqual(sorted(r[3] for r in rows), [2.0, 4.0])

    def test_compact_dates(self):
        p = self.write("g.csv", "date,page,source,sessions\n20261001,/a,chatgpt.com,2\n")
        self.assertEqual(importers.import_ga4(p)[0][0][0], d("2026-10-01"))

    def test_case_insensitive_source(self):
        p = self.write("g.csv", "date,page,source,sessions\n2026-10-01,/a,ChatGPT.com,2\n")
        self.assertEqual(len(importers.import_ga4(p)[0]), 1)

    def test_missing_column(self):
        p = self.write("g.csv", "date,page,sessions\n2026-10-01,/a,2\n")
        with self.assertRaises(ExpError):
            importers.import_ga4(p)

    def test_bad_sessions(self):
        p = self.write("g.csv", "date,page,source,sessions\n2026-10-01,/a,chatgpt.com,lots\n")
        with self.assertRaises(ExpError):
            importers.import_ga4(p)

    def test_negative_sessions(self):
        p = self.write("g.csv", "date,page,source,sessions\n2026-10-01,/a,chatgpt.com,-2\n")
        with self.assertRaises(ExpError):
            importers.import_ga4(p)

    def test_bad_date(self):
        p = self.write("g.csv", "date,page,source,sessions\nsoon,/a,chatgpt.com,2\n")
        with self.assertRaises(ExpError):
            importers.import_ga4(p)

    def test_formula_page(self):
        p = self.write("g.csv", "date,page,source,sessions\n2026-10-01,=1+1,chatgpt.com,2\n")
        with self.assertRaises(ExpError):
            importers.import_ga4(p)

    def test_missing_file(self):
        with self.assertRaises(ExpError):
            importers.import_ga4(self.root + "/none.csv")

    def test_empty_file(self):
        with self.assertRaises(ExpError):
            importers.import_ga4(self.write("e.csv", ""))

    def test_not_utf8(self):
        p = self.root + "/b.csv"
        with open(p, "wb") as f:
            f.write(b"date,page\n\xff\xfe\n")
        with self.assertRaises(ExpError):
            importers.import_ga4(p)


class Crawler(TmpCase):
    def test_plain_csv(self):
        p = self.write("c.csv", "date,page,hits\n2026-10-01,/t1,5\n2026-10-02,/t1,7\n")
        rows, _ = importers.import_crawler(p)
        self.assertEqual([r[3] for r in rows], [5.0, 7.0])

    def test_analyzer_top_pages_with_date(self):
        p = self.write("top.csv", "bot,path,hits\nGPTBot,/t1,30\nClaudeBot,/t1,10\nGooglebot,/t1,99\n")
        rows, notes = importers.import_crawler(p, date="2026-10-03")
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0][0], rows[0][3]), (d("2026-10-03"), 40.0))
        self.assertIn("1 row", notes[0])

    def test_bots_all(self):
        p = self.write("top.csv", "bot,path,hits\nGPTBot,/t1,30\nGooglebot,/t1,99\n")
        rows, _ = importers.import_crawler(p, date="2026-10-03", bots=["all"])
        self.assertEqual(rows[0][3], 129.0)

    def test_bots_custom(self):
        p = self.write("top.csv", "bot,path,hits\nGPTBot,/t1,30\nClaudeBot,/t1,5\n")
        rows, _ = importers.import_crawler(p, date="2026-10-03", bots=["claudebot"])
        self.assertEqual(rows[0][3], 5.0)

    def test_analyzer_daily_csv_rejected_with_reason(self):
        p = self.write("daily.csv", "date,bot,vendor,purpose,hits,bytes\n2026-12-07,GPTBot,OpenAI,training,71,2200737\n")
        with self.assertRaises(ExpError) as c:
            importers.import_crawler(p)
        self.assertIn("daily.csv", str(c.exception))

    def test_top_pages_without_date(self):
        p = self.write("top.csv", "bot,path,hits\nGPTBot,/t1,30\n")
        with self.assertRaises(ExpError):
            importers.import_crawler(p)

    def test_fractional_hits(self):
        p = self.write("c.csv", "date,page,hits\n2026-10-01,/t1,1.5\n")
        with self.assertRaises(ExpError):
            importers.import_crawler(p)

    def test_missing_hits(self):
        p = self.write("c.csv", "date,page\n2026-10-01,/t1\n")
        with self.assertRaises(ExpError):
            importers.import_crawler(p)

    def test_bad_hits(self):
        p = self.write("c.csv", "date,page,hits\n2026-10-01,/t1,x\n")
        with self.assertRaises(ExpError):
            importers.import_crawler(p)

    def test_empty_bots_option(self):
        p = self.write("c.csv", "date,page,bot,hits\n2026-10-01,/t1,GPTBot,1\n")
        with self.assertRaises(ExpError):
            importers.import_crawler(p, bots=[" "])

    def test_bad_date_flag(self):
        p = self.write("top.csv", "bot,path,hits\nGPTBot,/t1,30\n")
        with self.assertRaises(ExpError):
            importers.import_crawler(p, date="31/12/2026")


RUN = {"timestamp": "2026-10-05T10:00:00Z", "mode": "real", "samples": [
    {"question": "q one", "ok": True, "analysis": {"brand_mentioned": True, "cited": False}},
    {"question": "q one", "ok": True, "analysis": {"brand_mentioned": False, "cited": False}},
    {"question": "q one", "ok": True, "analysis": {"brand_mentioned": True, "cited": True}},
    {"question": "q one", "ok": False, "analysis": None},
    {"question": "q two", "ok": True, "analysis": {"brand_mentioned": False, "cited": False}},
    {"question": "other", "ok": True, "analysis": {"brand_mentioned": True, "cited": True}},
]}


class BrandTracker(TmpCase):
    def setUp(self):
        super().setUp()
        self.map = self.write("map.csv", "question,page\nq one,/t1\nq two,/c1\n")

    def run_file(self, **over):
        o = dict(RUN)
        o.update(over)
        return self.write("run.json", json.dumps(o))

    def test_rates_per_page(self):
        rows, notes = importers.import_brand_tracker([self.run_file()], self.map)
        got = {(r[1], r[2]): (r[3], r[4]) for r in rows}
        self.assertAlmostEqual(got[("/t1", "mention_rate")][0], 2 / 3)
        self.assertEqual(got[("/t1", "mention_rate")][1], 3.0)
        self.assertAlmostEqual(got[("/t1", "citation_rate")][0], 1 / 3)
        self.assertEqual(got[("/c1", "mention_rate")][0], 0.0)
        self.assertIn("1 question", notes[0])

    def test_date_from_timestamp(self):
        rows, _ = importers.import_brand_tracker([self.run_file()], self.map)
        self.assertEqual(rows[0][0], d("2026-10-05"))

    def test_mock_refused(self):
        with self.assertRaises(ExpError) as c:
            importers.import_brand_tracker([self.run_file(mode="mock")], self.map)
        self.assertIn("mock", str(c.exception))

    def test_mock_allowed(self):
        rows, _ = importers.import_brand_tracker([self.run_file(mode="mock")], self.map, allow_mock=True)
        self.assertTrue(rows)

    def test_low_quality_refused(self):
        with self.assertRaises(ExpError):
            importers.import_brand_tracker([self.run_file(low_quality=True)], self.map)

    def test_low_quality_allowed(self):
        self.assertTrue(importers.import_brand_tracker([self.run_file(low_quality=True)], self.map, allow_low_quality=True))

    def test_incomplete_noted(self):
        _, notes = importers.import_brand_tracker([self.run_file(incomplete=True)], self.map)
        self.assertTrue(any("incomplete" in n for n in notes))

    def test_not_a_run_file(self):
        with self.assertRaises(ExpError):
            importers.import_brand_tracker([self.write("x.json", "{}")], self.map)

    def test_invalid_json(self):
        with self.assertRaises(ExpError):
            importers.import_brand_tracker([self.write("x.json", "{nope")], self.map)

    def test_no_match(self):
        m = self.write("m2.csv", "question,page\nnothing,/t1\n")
        with self.assertRaises(ExpError):
            importers.import_brand_tracker([self.run_file()], m)

    def test_map_missing_columns(self):
        with self.assertRaises(ExpError):
            importers.load_question_map(self.write("m3.csv", "q,p\na,b\n"))

    def test_map_duplicate_question(self):
        with self.assertRaises(ExpError):
            importers.load_question_map(self.write("m4.csv", "question,page\na,/x\na,/y\n"))

    def test_map_empty(self):
        with self.assertRaises(ExpError):
            importers.load_question_map(self.write("m5.csv", "question,page\n"))

    def test_map_formula_page(self):
        with self.assertRaises(ExpError):
            importers.load_question_map(self.write("m6.csv", "question,page\na,=cmd\n"))

    def test_two_runs_two_dates(self):
        a = self.run_file()
        b = self.write("run2.json", json.dumps(dict(RUN, timestamp="2026-10-12T10:00:00Z")))
        rows, _ = importers.import_brand_tracker([a, b], self.map)
        self.assertEqual(len({r[0] for r in rows}), 2)

    def test_real_sibling_sample_shape(self):
        # shape copied from ai-brand-tracker run files: samples[].analysis.brand_mentioned / cited
        sample = {"version": 1, "timestamp": "2026-12-24T22:53:54Z", "mode": "real", "samples": [
            {"question": "best gift hamper brands in Mumbai", "index": 0, "ok": True, "text": "x", "error": None,
             "analysis": {"mentions": {}, "brand_mentioned": False, "brand_position": None,
                          "brand_sentiment": None, "cited": False}}]}
        m = self.write("m7.csv", "question,page\nbest gift hamper brands in Mumbai,/t1\n")
        rows, _ = importers.import_brand_tracker([self.write("s.json", json.dumps(sample))], m)
        self.assertEqual(len(rows), 2)


class Restrict(TmpCase):
    def test_maps_spelling_and_drops_others(self):
        exp = make_exp(self.root, treatment=["https://example.com/t1/"], control=["/c1", "/c2", "/c3"])
        rows = [(d("2026-10-01"), "/t1", "ai_crawler_hits", 1.0, None), (d("2026-10-01"), "/zzz", "ai_crawler_hits", 1.0, None)]
        out, ignored = importers.restrict_to_experiment(rows, exp)
        self.assertEqual((len(out), ignored, out[0][1]), (1, 1, "https://example.com/t1/"))

    def test_zero_fill(self):
        exp = make_exp(self.root, treatment=["/t1"], control=["/c1", "/c2", "/c3"])
        rows = [(d("2026-10-01"), "/t1", "ai_crawler_hits", 4.0, None), (d("2026-10-03"), "/t1", "ai_crawler_hits", 2.0, None)]
        out = importers.zero_fill(rows, exp, "ai_crawler_hits")
        self.assertEqual(len(out), 31 * 4)  # 28 pre-days + start through last date = 31 days x 4 pages
        self.assertEqual(sum(r[3] for r in out), 6.0)

    def test_zero_fill_empty(self):
        exp = make_exp(self.root)
        self.assertEqual(importers.zero_fill([], exp, "ai_crawler_hits"), [])


class ImportCLI(TmpCase):
    def setUp(self):
        super().setUp()
        make_exp(self.root, treatment=["/t1", "/t2", "/t3"], control=["/c1", "/c2", "/c3"])

    def test_ga4_end_to_end_zero_fills(self):
        p = self.write("g.csv", "date,page,source,sessions\n2026-10-01,/t1,chatgpt.com,3\n2026-10-02,/c1,chatgpt.com,1\n2026-10-02,/other,chatgpt.com,9\n")
        code, out, err = run("import", "e1", "ga4", p, root=self.root)
        self.assertEqual(code, 0, err)
        self.assertIn("ignored 1 row(s) for pages not in the experiment", out)
        self.assertIn("180 total", out)  # 30 days (28 pre-days before start through last date) x 6 pages

    def test_no_zero_fill(self):
        p = self.write("g.csv", "date,page,source,sessions\n2026-10-01,/t1,chatgpt.com,3\n")
        code, out, _ = run("import", "e1", "ga4", p, "--no-zero-fill", root=self.root)
        self.assertIn("1 total", out)

    def test_nothing_matches(self):
        p = self.write("g.csv", "date,page,source,sessions\n2026-10-01,/zzz,chatgpt.com,3\n")
        self.assertEqual(run("import", "e1", "ga4", p, root=self.root)[0], 2)

    def test_brand_tracker_needs_map(self):
        p = self.write("r.json", json.dumps(RUN))
        self.assertEqual(run("import", "e1", "brand-tracker", p, root=self.root)[0], 2)

    def test_brand_tracker_cli(self):
        p = self.write("r.json", json.dumps(RUN))
        m = self.write("m.csv", "question,page\nq one,/t1\nq two,/c1\n")
        code, out, err = run("import", "e1", "brand-tracker", p, "--map", m, root=self.root)
        self.assertEqual(code, 0, err)

    def test_crawler_cli(self):
        p = self.write("top.csv", "bot,path,hits\nGPTBot,/t1,3\n")
        code, out, err = run("import", "e1", "crawler", p, "--date", "2026-10-02", root=self.root)
        self.assertEqual(code, 0, err)

    def test_observations_jsonl(self):
        p = self.write("o.jsonl", '{"date":"2026-10-01","page":"/t1","metric":"ai_crawler_hits","value":2}\n')
        self.assertEqual(run("import", "e1", "observations", p, root=self.root)[0], 0)

    def test_reimport_replaces(self):
        p = self.write("o.csv", "date,page,metric,value\n2026-10-01,/t1,ai_crawler_hits,2\n")
        run("import", "e1", "observations", p, root=self.root)
        code, out, _ = run("import", "e1", "observations", p, root=self.root)
        self.assertIn("1 replaced", out)

    def test_bad_file_exit_2(self):
        p = self.write("o.csv", "date,page,metric,value\n2026-10-01,/t1,ai_crawler_hits,zzz\n")
        self.assertEqual(run("import", "e1", "observations", p, root=self.root)[0], 2)


if __name__ == "__main__":
    import unittest
    unittest.main()
