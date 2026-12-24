import json
import os
import re
import unittest

from exp import analysis, report, safe, store
from tests.helpers import START, TmpCase, const_rows, make_exp, run, T, C


class Escaping(unittest.TestCase):
    def test_md_escapes_markup(self):
        s = safe.md("*bold* _it_ [l](http://x) <b> | `c`")
        for ch in "*_[]<>|`":
            self.assertNotIn(" " + ch, " " + s.replace("\\" + ch, ""))

    def test_md_leading_chars(self):
        for lead in "#+-!":
            self.assertTrue(safe.md(lead + " x").startswith("\\"))

    def test_md_collapses_newlines(self):
        self.assertNotIn("\n", safe.md("a\n\n# b"))

    def test_md_strips_control(self):
        self.assertNotIn("\x00", safe.md("a\x00b"))

    def test_html_escapes(self):
        s = safe.h('<script>alert("x")</script> & \'q\'')
        self.assertNotIn("<", s)
        self.assertNotIn('"', s)
        self.assertIn("&amp;", s)

    def test_html_attribute_breakout(self):
        self.assertNotIn('"', safe.h('" onclick="x'))

    def test_csv_cell_formulas(self):
        for bad in ("=1+1", "+1", "-1", "@SUM(A1)", "\tcmd", "\rcmd"):
            self.assertTrue(safe.csv_cell(bad).startswith("'"), bad)

    def test_csv_cell_plain_and_numbers(self):
        self.assertEqual(safe.csv_cell("/page"), "/page")
        self.assertEqual(safe.csv_cell(-3), -3)
        self.assertEqual(safe.csv_cell(2.5), 2.5)

    def test_csv_cell_strips_control(self):
        self.assertEqual(safe.csv_cell("a\x00b"), "ab")


class Reports(TmpCase):
    def setUp(self):
        super().setUp()
        self.evil = '<script>alert(1)</script>"><img src=x>'
        make_exp(self.root, treatment=["/t1", "/t2", "/t3", "/t4"], control=["/c1", "/c2", "/c3", "/c4"])
        e = store.load_experiment(self.root, "e1")
        store.save_observations(self.root, "e1", const_rows("ai_crawler_hits", ["/t1", "/t2", "/t3", "/t4"], 10, 14)
                                + const_rows("ai_crawler_hits", ["/c1", "/c2", "/c3", "/c4"], 10, 11))

    def result(self):
        return analysis.analyze(self.root, "e1")

    def test_markdown_sections(self):
        md = report.to_markdown(self.result())
        for h in ("# Experiment report", "## Verdict: SHIP", "## Pre-registration", "## Warnings",
                  "## Per page", "## Guardrails", "## Limits"):
            self.assertIn(h, md)

    def test_html_has_csp_and_no_script(self):
        html = report.to_html(self.result())
        self.assertIn("Content-Security-Policy", html)
        self.assertIn("default-src 'none'", html)
        self.assertNotIn("<script", html.lower())
        self.assertNotIn("http://", html.replace("http://www.w3.org/2000/svg", ""))
        self.assertNotIn("https://", html)

    def test_html_csp_style_hash_matches(self):
        import base64, hashlib
        html = report.to_html(self.result())
        style = re.search(r"<style>(.*?)</style>", html, re.S).group(1)
        digest = base64.b64encode(hashlib.sha256(style.encode()).digest()).decode()
        self.assertIn("sha256-" + digest, html)

    def test_html_has_svg_chart_with_text_alternative(self):
        html = report.to_html(self.result())
        self.assertIn("<svg", html)
        self.assertIn('role="img"', html)
        self.assertIn("<title", html)
        self.assertIn("stroke-dasharray", html)

    def test_html_escapes_hostile_fields(self):
        e = store.load_experiment(self.root, "e1")
        e["hypothesis"] = self.evil
        e["change_description"] = '" onclick="x'
        store.save_experiment(self.root, e)
        os.remove(os.path.join(self.root, "experiments", "e1", "lock.json"))
        html = report.to_html(self.result())
        self.assertNotIn("<script>alert", html)
        self.assertNotIn("<img src=x>", html)
        self.assertNotIn('" onclick="x', html)
        self.assertIn("&lt;script&gt;", html)

    def test_markdown_escapes_hostile_fields(self):
        e = store.load_experiment(self.root, "e1")
        e["hypothesis"] = "[click](javascript:alert(1)) <script>x</script>"
        store.save_experiment(self.root, e)
        os.remove(os.path.join(self.root, "experiments", "e1", "lock.json"))
        md = report.to_markdown(self.result())
        self.assertNotIn("<script>", md)
        self.assertNotIn("[click](", md)

    def test_per_page_csv_neutralises_formulas(self):
        r = self.result()
        r["primary"]["pages"][0]["page"] = "=HYPERLINK(\"http://x\")"
        out = report.per_page_csv(r)
        self.assertIn("'=HYPERLINK", out)
        self.assertNotIn("\n=HYPERLINK", out)

    def test_per_page_csv_header(self):
        self.assertTrue(report.per_page_csv(self.result()).startswith("page,arm,before,after,change"))

    def test_synthetic_banner_in_both_formats(self):
        e = store.load_experiment(self.root, "e1")
        e["synthetic"] = True
        store.save_experiment(self.root, e)
        r = self.result()
        self.assertIn("SYNTHETIC", report.to_markdown(r))
        self.assertIn("SYNTHETIC", report.to_html(r))

    def test_no_synthetic_banner_for_real(self):
        self.assertNotIn("SYNTHETIC", report.to_html(self.result()))

    def test_changed_after_lock_visible_in_report(self):
        e = store.load_experiment(self.root, "e1")
        e["mde"] = 50.0
        store.save_experiment(self.root, e)
        r = self.result()
        self.assertIn("changed after lock", report.to_markdown(r))
        self.assertIn("changed after lock", report.to_html(r))

    def test_write_reports_files(self):
        d = report.write_reports(self.root, self.result())
        self.assertEqual(sorted(os.listdir(d))[-3:], ["per_page.csv", "report.html", "report.md"])

    def test_chart_with_flat_series(self):
        self.assertIn("<svg", report.to_html(self.result()))

    def test_list_table(self):
        t = report.list_table([("e1", self.result(), None), ("bad", None, "oops")])
        self.assertIn("complete", t)
        self.assertIn("error", t)

    def test_log_markdown(self):
        r = self.result()
        text = report.log_markdown([("e1", r, None), ("bad", None, "x")])
        self.assertIn("## e1", text)
        self.assertIn("**ship**", text)
        self.assertNotIn("## bad", text)

    def test_log_empty(self):
        self.assertIn("No experiments yet", report.log_markdown([]))

    def test_log_marks_synthetic_and_escapes(self):
        r = self.result()
        r["synthetic"] = True
        r["config_used"] = dict(r["config_used"], hypothesis="<b>hi</b>")
        text = report.log_markdown([("e1", r, None)])
        self.assertIn("(SYNTHETIC)", text)
        self.assertNotIn("<b>", text)


class CLI(TmpCase):
    def new(self, slug="e1", extra=()):
        return run("new", slug, "--hypothesis", "FAQ helps", "--metric", "ai_crawler_hits", "--change", "add FAQ",
                   "--start", "2026-10-01", "--mde", "2", "--min-run-days", "7",
                   "--treatment", "/t1,/t2,/t3,/t4", "--control", "/c1,/c2,/c3,/c4", *extra, root=self.root)

    def data(self, post_t=14):
        rows = const_rows("ai_crawler_hits", ["/t1", "/t2", "/t3", "/t4"], 10, post_t) + const_rows("ai_crawler_hits", ["/c1", "/c2", "/c3", "/c4"], 10, 11)
        store.save_observations(self.root, "e1", rows)

    def test_new_creates_file(self):
        code, out, err = self.new()
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.exists(os.path.join(self.root, "experiments", "e1", "experiment.json")))

    def test_new_twice_exit_2(self):
        self.new()
        self.assertEqual(self.new()[0], 2)

    def test_new_bad_metric_exit_2(self):
        code, _, err = run("new", "x", "--hypothesis", "h", "--metric", "clicks", "--change", "c", "--start", "2026-10-01", "--mde", "1", root=self.root)
        self.assertEqual(code, 2)

    def test_new_bad_slug_exit_2(self):
        self.assertEqual(self.new("../evil")[0], 2)

    def test_new_bad_date_exit_2(self):
        code, *_ = run("new", "x", "--hypothesis", "h", "--metric", "mention_rate", "--change", "c", "--start", "tomorrow", "--mde", "1", root=self.root)
        self.assertEqual(code, 2)

    def test_new_missing_required_exit_2(self):
        self.assertEqual(run("new", "x", root=self.root)[0], 2)

    def test_unknown_command_exit_2(self):
        self.assertEqual(run("frobnicate", root=self.root)[0], 2)

    def test_no_command_exit_2(self):
        self.assertEqual(run(root=self.root)[0], 2)

    def test_new_pages_from_file(self):
        p = self.write("pages.txt", "# comment\n/t1\n/t2\n/t3\n")
        code, *_ = run("new", "e2", "--hypothesis", "h", "--metric", "mention_rate", "--change", "c", "--start", "2026-10-01",
                       "--mde", "0.1", "--treatment-file", p, "--control", "/c1,/c2,/c3", root=self.root)
        self.assertEqual(code, 0)
        self.assertEqual(store.load_experiment(self.root, "e2")["treatment_pages"], ["/t1", "/t2", "/t3"])

    def test_lock_then_relock(self):
        self.new()
        self.assertEqual(run("lock", "e1", root=self.root)[0], 0)
        self.assertEqual(run("lock", "e1", root=self.root)[0], 2)

    def test_lock_incomplete_exit_2(self):
        run("new", "e3", "--hypothesis", "h", "--metric", "mention_rate", "--change", "c", "--start", "2026-10-01", "--mde", "0.1", root=self.root)
        self.assertEqual(run("lock", "e3", root=self.root)[0], 2)

    def test_lock_prints_hash(self):
        self.new()
        _, out, _ = run("lock", "e1", root=self.root)
        self.assertRegex(out, r"sha256 [0-9a-f]{64}")

    def test_analyze_ship_exit_0(self):
        self.new()
        run("lock", "e1", root=self.root)
        self.data()
        code, out, _ = run("analyze", "e1", root=self.root)
        self.assertEqual(code, 0)
        self.assertIn("SHIP", out)
        self.assertTrue(os.path.exists(os.path.join(self.root, "experiments", "e1", "report.html")))

    def test_fail_on_no_ship_with_ship_is_0(self):
        self.new()
        run("lock", "e1", root=self.root)
        self.data()
        self.assertEqual(run("analyze", "e1", "--fail-on-no-ship", root=self.root)[0], 0)

    def test_fail_on_no_ship_dont_ship_is_1(self):
        self.new()
        run("lock", "e1", root=self.root)
        self.data(post_t=10)
        self.assertEqual(run("analyze", "e1", "--fail-on-no-ship", root=self.root)[0], 1)

    def test_dont_ship_without_flag_is_0(self):
        self.new()
        run("lock", "e1", root=self.root)
        self.data(post_t=10)
        self.assertEqual(run("analyze", "e1", root=self.root)[0], 0)

    def test_inconclusive_with_flag_is_1(self):
        self.new()
        run("lock", "e1", root=self.root)
        self.assertEqual(run("analyze", "e1", "--fail-on-no-ship", root=self.root)[0], 1)

    def test_analyze_missing_experiment_exit_2(self):
        self.assertEqual(run("analyze", "nope", root=self.root)[0], 2)

    def test_bad_input_beats_flag(self):
        self.assertEqual(run("analyze", "nope", "--fail-on-no-ship", root=self.root)[0], 2)

    def test_analyze_json(self):
        self.new()
        run("lock", "e1", root=self.root)
        self.data()
        code, out, _ = run("analyze", "e1", "--format", "json", "--no-write", root=self.root)
        o = json.loads(out)
        self.assertEqual(o["verdict"], "ship")
        self.assertFalse(os.path.exists(os.path.join(self.root, "experiments", "e1", "report.md")))

    def test_analyze_prints_warnings(self):
        self.new()
        _, out, _ = run("analyze", "e1", root=self.root)
        self.assertIn("warning [not_locked]", out)

    def test_changed_after_lock_through_cli(self):
        self.new()
        run("lock", "e1", root=self.root)
        self.data()
        p = os.path.join(self.root, "experiments", "e1", "experiment.json")
        with open(p) as f:
            e = json.load(f)
        e["hypothesis"] = "rewritten after seeing data"
        with open(p, "w") as f:
            json.dump(e, f)
        _, out, _ = run("analyze", "e1", root=self.root)
        self.assertIn("changed_after_lock", out)
        self.assertIn("hypothesis", out)

    def test_list_empty(self):
        code, out, _ = run("list", root=self.root)
        self.assertEqual(code, 0)
        self.assertIn("no experiments", out)

    def test_list_shows_status(self):
        self.new()
        run("lock", "e1", root=self.root)
        _, out, _ = run("list", root=self.root)
        self.assertIn("e1", out)
        self.assertIn("locked", out)

    def test_list_survives_broken_experiment(self):
        self.new()
        with open(os.path.join(self.root, "experiments", "e1", "experiment.json"), "w") as f:
            f.write("{")
        code, out, _ = run("list", root=self.root)
        self.assertEqual(code, 0)
        self.assertIn("error", out)

    def test_log_written(self):
        self.new()
        code, out, _ = run("log", root=self.root)
        self.assertEqual(code, 0)
        with open(os.path.join(self.root, "docs", "experiment-log.md")) as f:
            self.assertIn("## e1", f.read())

    def test_assign_prints_and_is_deterministic(self):
        a = run("assign", "--pages", "/a,/b,/c,/d,/e,/f", "--seed", "3", root=self.root)
        b = run("assign", "--pages", "/f,/e,/d,/c,/b,/a", "--seed", "3", root=self.root)
        self.assertEqual(a, b)
        self.assertEqual(a[0], 0)

    def test_assign_into_experiment(self):
        run("new", "e4", "--hypothesis", "h", "--metric", "mention_rate", "--change", "c", "--start", "2026-10-01", "--mde", "0.1", root=self.root)
        code, *_ = run("assign", "--pages", "/a,/b,/c,/d", "--seed", "1", "--slug", "e4", root=self.root)
        self.assertEqual(code, 0)
        e = store.load_experiment(self.root, "e4")
        self.assertEqual(len(e["treatment_pages"]) + len(e["control_pages"]), 4)

    def test_assign_refused_when_locked(self):
        self.new()
        run("lock", "e1", root=self.root)
        code, _, err = run("assign", "--pages", "/a,/b,/c,/d", "--seed", "1", "--slug", "e1", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("locked", err)

    def test_assign_needs_seed(self):
        self.assertEqual(run("assign", "--pages", "/a,/b", root=self.root)[0], 2)

    def test_assign_one_page_exit_2(self):
        self.assertEqual(run("assign", "--pages", "/a", "--seed", "1", root=self.root)[0], 2)

    def test_version_and_help_exit_0(self):
        self.assertEqual(run("--version")[0], 0)
        self.assertEqual(run("--help")[0], 0)


class Demo(TmpCase):
    def test_demo_verdicts(self):
        code, out, _ = run("demo", root=self.root)
        self.assertEqual(code, 0)
        self.assertIn("SYNTHETIC", out)
        r1 = analysis.analyze(self.root, "demo-faq-llms-txt")
        r2 = analysis.analyze(self.root, "demo-null-faq-llms-txt")
        self.assertEqual(r1["verdict"], "ship")
        self.assertEqual(r2["verdict"], "don't ship")  # seed 1, not picked
        self.assertEqual(r1["warnings"], [])
        self.assertEqual(r2["warnings"], [])

    def test_demo_is_deterministic(self):
        run("demo", root=self.root)
        a = analysis.analyze(self.root, "demo-faq-llms-txt")["did"]
        import shutil
        shutil.rmtree(os.path.join(self.root, "experiments"))
        run("demo", root=self.root)
        self.assertEqual(a, analysis.analyze(self.root, "demo-faq-llms-txt")["did"])

    def test_demo_only(self):
        run("demo", "--only", "null", root=self.root)
        self.assertEqual(sorted(os.listdir(os.path.join(self.root, "experiments"))), ["demo-null-faq-llms-txt"])

    def test_demo_reports_labelled_synthetic(self):
        run("demo", root=self.root)
        for s in ("demo-faq-llms-txt", "demo-null-faq-llms-txt"):
            for f in ("report.md", "report.html"):
                with open(os.path.join(self.root, "experiments", s, f)) as fh:
                    self.assertIn("SYNTHETIC", fh.read())

    def test_demo_uses_example_com_only(self):
        run("demo", root=self.root)
        with open(os.path.join(self.root, "experiments", "demo-faq-llms-txt", "observations.csv")) as f:
            for line in list(f)[1:50]:
                self.assertTrue(line.split(",")[1].startswith("https://example.com/"))

    def test_demo_list_marks_synthetic(self):
        run("demo", root=self.root)
        self.assertIn("[SYNTHETIC]", run("list", root=self.root)[1])

    def test_demo_pages_split_by_assign(self):
        from exp.assign import assign
        from exp import demo
        t, c = assign(demo.PAGES[:12], seed=demo.SPECS["effect"]["seed"])
        e = store.load_experiment(self.root, "x") if False else None
        run("demo", "--only", "effect", root=self.root)
        e = store.load_experiment(self.root, "demo-faq-llms-txt")
        self.assertEqual(e["treatment_pages"], t)


if __name__ == "__main__":
    unittest.main()
