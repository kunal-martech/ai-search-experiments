import datetime as dt
import json
import os
import unittest

from exp import store
from exp.store import ExpError
from tests.helpers import TmpCase, make_exp, T, C


class Pages(unittest.TestCase):
    def test_page_key_url(self):
        self.assertEqual(store.page_key("https://example.com/a/b/?x=1#f"), "/a/b")

    def test_page_key_path(self):
        self.assertEqual(store.page_key("a/b"), "/a/b")

    def test_page_key_root(self):
        self.assertEqual(store.page_key("https://example.com"), "/")

    def test_page_key_query(self):
        self.assertEqual(store.page_key("/a?utm=1"), "/a")

    def test_check_page_empty(self):
        with self.assertRaises(ExpError):
            store.check_page("  ")

    def test_check_page_formula(self):
        for bad in ("=1+1", "+x", "-x", "@sum"):
            with self.assertRaises(ExpError):
                store.check_page(bad)

    def test_check_page_control_chars(self):
        with self.assertRaises(ExpError):
            store.check_page("/a\x00b")

    def test_check_page_long(self):
        with self.assertRaises(ExpError):
            store.check_page("/" + "a" * 600)

    def test_slug_rules(self):
        store.check_slug("ok-slug-1")
        for bad in ("", "Bad", "../x", "a b", "-x", "x" * 65, None):
            with self.assertRaises(ExpError):
                store.check_slug(bad)


class Dates(unittest.TestCase):
    def test_ok(self):
        self.assertEqual(store.parse_date("2026-10-01"), dt.date(2026, 10, 1))

    def test_compact(self):
        self.assertEqual(store.parse_date("20261001"), dt.date(2026, 10, 1))

    def test_bad_format(self):
        with self.assertRaises(ExpError):
            store.parse_date("1/10/2026")

    def test_impossible(self):
        with self.assertRaises(ExpError):
            store.parse_date("2026-02-30")

    def test_today_env(self):
        os.environ["EXP_TODAY"] = "2026-01-02"
        try:
            self.assertEqual(store.today(), dt.date(2026, 1, 2))
        finally:
            del os.environ["EXP_TODAY"]


class Validate(unittest.TestCase):
    def base(self, **kw):
        return store.make_experiment("x", "h", "mention_rate", "c", "2026-10-01", 0.1, **kw)

    def test_defaults(self):
        e = self.base()
        self.assertEqual(e["min_run_days"], 28)
        self.assertEqual(e["decision_rule"]["ship_if_lift_at_least"], 0.1)
        self.assertIn("95%", e["decision_rule"]["text"])

    def test_threshold_override(self):
        self.assertEqual(self.base(threshold=0.05)["decision_rule"]["ship_if_lift_at_least"], 0.05)

    def test_bad_metric(self):
        with self.assertRaises(ExpError):
            store.make_experiment("x", "h", "pageviews", "c", "2026-10-01", 0.1)

    def test_bad_guardrail(self):
        with self.assertRaises(ExpError):
            self.base(guardrails=["nope"])

    def test_guardrail_equals_primary(self):
        with self.assertRaises(ExpError):
            self.base(guardrails=["mention_rate"])

    def test_bad_mde(self):
        for v in (0, -1):
            with self.assertRaises(ExpError):
                store.make_experiment("x", "h", "mention_rate", "c", "2026-10-01", v)

    def test_bad_min_run(self):
        with self.assertRaises(ExpError):
            self.base(min_run_days=0)

    def test_negative_threshold(self):
        with self.assertRaises(ExpError):
            self.base(threshold=-0.1)

    def test_overlap_arms(self):
        with self.assertRaises(ExpError):
            self.base(treatment=["/a"], control=["https://example.com/a/"])

    def test_duplicate_in_arm(self):
        with self.assertRaises(ExpError):
            self.base(treatment=["/a", "/a/"])

    def test_complete_needs_pages(self):
        with self.assertRaises(ExpError):
            store.validate(self.base(), complete=True)

    def test_complete_needs_hypothesis(self):
        e = self.base(treatment=["/a"], control=["/b"])
        e["hypothesis"] = " "
        with self.assertRaises(ExpError):
            store.validate(e, complete=True)

    def test_count_rule_text_units(self):
        e = store.make_experiment("x", "h", "ai_crawler_hits", "c", "2026-10-01", 2)
        self.assertIn("per page per day", e["decision_rule"]["text"])


class Lock(TmpCase):
    def test_lock_writes_hash(self):
        make_exp(self.root, lock=False)
        lk = store.lock_experiment(self.root, "e1", on=dt.date(2026, 9, 1))
        self.assertEqual(len(lk["sha256"]), 64)
        self.assertEqual(store.load_lock(self.root, "e1")["locked_at"], "2026-09-01")

    def test_hash_is_stable(self):
        e = make_exp(self.root, lock=False)
        self.assertEqual(store.prereg_hash(e), store.prereg_hash(json.loads(json.dumps(e))))

    def test_hash_ignores_key_order(self):
        e = make_exp(self.root, lock=False)
        e2 = dict(reversed(list(e.items())))
        self.assertEqual(store.prereg_hash(e), store.prereg_hash(e2))

    def test_hash_ignores_unlocked_fields(self):
        e = make_exp(self.root, lock=False)
        h1 = store.prereg_hash(e)
        e["created"] = "1999-01-01"
        e["synthetic"] = True
        self.assertEqual(h1, store.prereg_hash(e))

    def test_each_locked_field_changes_hash(self):
        e = make_exp(self.root, lock=False)
        h1 = store.prereg_hash(e)
        changes = {"hypothesis": "other", "primary_metric": "mention_rate", "guardrail_metrics": ["citation_rate"],
                   "treatment_pages": ["/z"], "control_pages": ["/y"], "change_description": "x",
                   "start_date": "2026-11-01", "min_run_days": 3, "mde": 9.0,
                   "decision_rule": {"ship_if_lift_at_least": 9}}
        self.assertEqual(set(changes), set(store.LOCKED_FIELDS))
        for k, v in changes.items():
            e2 = dict(e)
            e2[k] = v
            self.assertNotEqual(h1, store.prereg_hash(e2), k)

    def test_status_locked(self):
        e = make_exp(self.root)
        st, ch = store.lock_status(e, store.load_lock(self.root, "e1"))
        self.assertEqual((st, ch), ("locked", []))

    def test_status_not_locked(self):
        e = make_exp(self.root, lock=False)
        self.assertEqual(store.lock_status(e, None), ("not locked", []))

    def test_change_detected(self):
        e = make_exp(self.root)
        e["mde"] = 99.0
        e["decision_rule"] = dict(e["decision_rule"], ship_if_lift_at_least=0.0)
        store.save_experiment(self.root, e)
        st, ch = store.lock_status(store.load_experiment(self.root, "e1"), store.load_lock(self.root, "e1"))
        self.assertEqual(st, "changed after lock")
        self.assertEqual(sorted(ch), ["decision_rule", "mde"])

    def test_unlocked_field_edit_is_not_a_change(self):
        e = make_exp(self.root)
        e["created"] = "2000-01-01"
        store.save_experiment(self.root, e)
        st, _ = store.lock_status(store.load_experiment(self.root, "e1"), store.load_lock(self.root, "e1"))
        self.assertEqual(st, "locked")

    def test_tampered_lock_file_detected(self):
        make_exp(self.root)
        p = os.path.join(self.root, "experiments", "e1", "lock.json")
        with open(p) as f:
            lk = json.load(f)
        lk["snapshot"]["mde"] = 77
        with open(p, "w") as f:
            json.dump(lk, f)
        st, ch = store.lock_status(store.load_experiment(self.root, "e1"), store.load_lock(self.root, "e1"))
        self.assertEqual(st, "changed after lock")
        self.assertIn("mde", ch)

    def test_relock_refused(self):
        make_exp(self.root)
        with self.assertRaises(ExpError):
            store.lock_experiment(self.root, "e1")

    def test_malformed_lock(self):
        make_exp(self.root)
        with open(os.path.join(self.root, "experiments", "e1", "lock.json"), "w") as f:
            f.write("{}")
        with self.assertRaises(ExpError):
            store.load_lock(self.root, "e1")

    def test_load_missing_experiment(self):
        with self.assertRaises(ExpError):
            store.load_experiment(self.root, "nope")

    def test_load_corrupt_experiment(self):
        make_exp(self.root, lock=False)
        with open(os.path.join(self.root, "experiments", "e1", "experiment.json"), "w") as f:
            f.write("{oops")
        with self.assertRaises(ExpError):
            store.load_experiment(self.root, "e1")


class Observations(unittest.TestCase):
    def test_csv_ok(self):
        r = store.parse_observations("date,page,metric,value,n\n2026-10-01,/a,mention_rate,0.5,10\n", "csv")
        self.assertEqual(r[0][3:], (0.5, 10.0))

    def test_csv_n_optional_defaults_for_rates(self):
        r = store.parse_observations("date,page,metric,value\n2026-10-01,/a,mention_rate,0.5\n", "csv")
        self.assertEqual(r[0][4], 1.0)

    def test_count_has_no_n(self):
        r = store.parse_observations("date,page,metric,value,n\n2026-10-01,/a,ai_crawler_hits,5,3\n", "csv")
        self.assertIsNone(r[0][4])

    def test_jsonl_ok(self):
        r = store.parse_observations('{"date":"2026-10-01","page":"/a","metric":"ai_crawler_hits","value":4}\n\n', "jsonl")
        self.assertEqual(len(r), 1)

    def test_bom_and_case(self):
        r = store.parse_observations("﻿Date,Page,Metric,Value\n2026-10-01,/a,ai_crawler_hits,1\n", "csv")
        self.assertEqual(len(r), 1)

    def test_missing_column(self):
        with self.assertRaises(ExpError):
            store.parse_observations("date,page,value\n", "csv")

    def test_bad_value(self):
        with self.assertRaises(ExpError):
            store.parse_observations("date,page,metric,value\n2026-10-01,/a,ai_crawler_hits,abc\n", "csv")

    def test_nan_rejected(self):
        with self.assertRaises(ExpError):
            store.parse_observations("date,page,metric,value\n2026-10-01,/a,ai_crawler_hits,nan\n", "csv")

    def test_rate_out_of_range(self):
        with self.assertRaises(ExpError):
            store.parse_observations("date,page,metric,value\n2026-10-01,/a,mention_rate,1.5\n", "csv")

    def test_negative_count(self):
        with self.assertRaises(ExpError):
            store.parse_observations("date,page,metric,value\n2026-10-01,/a,ai_crawler_hits,-1\n", "csv")

    def test_unknown_metric(self):
        with self.assertRaises(ExpError):
            store.parse_observations("date,page,metric,value\n2026-10-01,/a,visits,1\n", "csv")

    def test_zero_n(self):
        with self.assertRaises(ExpError):
            store.parse_observations("date,page,metric,value,n\n2026-10-01,/a,mention_rate,0.5,0\n", "csv")

    def test_bad_date(self):
        with self.assertRaises(ExpError):
            store.parse_observations("date,page,metric,value\nyesterday,/a,ai_crawler_hits,1\n", "csv")

    def test_jsonl_bad_line(self):
        with self.assertRaises(ExpError):
            store.parse_observations("not json\n", "jsonl")

    def test_jsonl_not_object(self):
        with self.assertRaises(ExpError):
            store.parse_observations("[1,2]\n", "jsonl")

    def test_jsonl_missing_field(self):
        with self.assertRaises(ExpError):
            store.parse_observations('{"date":"2026-10-01"}\n', "jsonl")

    def test_error_names_line(self):
        with self.assertRaises(ExpError) as c:
            store.parse_observations("date,page,metric,value\n2026-10-01,/a,ai_crawler_hits,1\nbad,/a,ai_crawler_hits,1\n", "csv")
        self.assertIn("line 3", str(c.exception))

    def test_formula_page_rejected(self):
        with self.assertRaises(ExpError):
            store.parse_observations("date,page,metric,value\n2026-10-01,=HYPERLINK(1),ai_crawler_hits,1\n", "csv")

    def test_merge_replaces_same_key(self):
        a = store.parse_observations("date,page,metric,value\n2026-10-01,/a,ai_crawler_hits,1\n", "csv")
        b = store.parse_observations("date,page,metric,value\n2026-10-01,/a/,ai_crawler_hits,9\n", "csv")
        merged, rep = store.merge_observations(a, b)
        self.assertEqual((len(merged), rep, merged[0][3]), (1, 1, 9.0))


class Roundtrip(TmpCase):
    def test_save_load(self):
        make_exp(self.root, lock=False)
        rows = store.parse_observations("date,page,metric,value,n\n2026-10-01,/t1,mention_rate,0.25,8\n2026-10-02,/t1,ai_crawler_hits,5,\n", "csv")
        store.save_observations(self.root, "e1", rows)
        back = store.load_observations(self.root, "e1")
        self.assertEqual(sorted(back), sorted(rows))

    def test_load_none(self):
        make_exp(self.root, lock=False)
        self.assertEqual(store.load_observations(self.root, "e1"), [])


if __name__ == "__main__":
    unittest.main()


class PageKeyHost(unittest.TestCase):
    def test_schemeless_host_stripped(self):
        self.assertEqual(store.page_key("example.com/guides/x"), "/guides/x")
        self.assertEqual(store.page_key("www.example.com/guides/x/?a=1"), "/guides/x")
        self.assertEqual(store.page_key("example.com"), "/")
        self.assertEqual(store.page_key("example.com:8080/a"), "/a")

    def test_paths_with_dots_untouched(self):
        self.assertEqual(store.page_key("/v1.2/x"), "/v1.2/x")
        self.assertEqual(store.page_key("page.html"), "/page.html")
        self.assertEqual(store.page_key("guides/v1.2"), "/guides/v1.2")

    def test_hosts(self):
        self.assertEqual(store.page_host("https://A.com/x"), "a.com")
        self.assertEqual(store.page_host("b.com/x"), "b.com")
        self.assertIsNone(store.page_host("/x"))
        self.assertEqual(store.experiment_hosts({"treatment_pages": ["https://a.com/1", "/2"],
                                                 "control_pages": ["https://b.com/1"]}), ["a.com", "b.com"])
