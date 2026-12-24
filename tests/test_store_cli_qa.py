import json
import os
import unittest

from exp import store
from tests.helpers import TmpCase, make_exp, run, T, C

NEW = ["new", "a1", "--hypothesis", "h", "--metric", "mention_rate", "--change", "c",
       "--start", "2026-10-01", "--treatment", ",".join(T), "--control", ",".join(C)]


class ErrorsAreClean(TmpCase):
    def test_unwritable_root_exits_2(self):
        blocker = self.write("afile", "x")
        code, out, err = run(*(NEW + ["--mde", "0.1"]), root=os.path.join(blocker, "x"))
        self.assertEqual(code, 2)
        self.assertIn("error:", err)
        self.assertNotIn("Traceback", err)

    def test_nonexistent_root_path(self):
        code, _, err = run(*(NEW + ["--mde", "0.1"]), root="/nonexistent/x")
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)

    def test_bad_utf8_pages_file_exits_2(self):
        p = os.path.join(self.root, "pages.txt")
        with open(p, "wb") as f:
            f.write(b"\xff\xfe\xfa/x\n")
        code, _, err = run("assign", "--pages-file", p, "--seed", "1")
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)


class Numbers(TmpCase):
    def test_non_finite_rejected(self):
        for flag in ("--mde", "--ship-threshold"):
            for bad in ("nan", "inf", "-inf"):
                args = list(NEW) + (["--mde", "0.1"] if flag != "--mde" else []) + [flag, bad]
                code, _, err = run(*args, root=self.root)
                self.assertEqual(code, 2, (flag, bad))
                self.assertFalse(os.path.exists(os.path.join(self.root, "experiments", "a1", "experiment.json")))

    def test_rate_above_one_rejected(self):
        code, _, err = run(*(NEW + ["--mde", "5"]), root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("at most 1", err)
        code, _, err = run(*(NEW + ["--mde", "0.1", "--ship-threshold", "1.5"]), root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("threshold", err)

    def test_rate_boundary_and_count_metric_ok(self):
        self.assertEqual(run(*(NEW + ["--mde", "1"]), root=self.root)[0], 0)
        args = [("--metric", "ai_crawler_hits") if x == "mention_rate" else x for x in NEW]
        args = ["ai_crawler_hits" if x == "mention_rate" else x for x in NEW]
        args[1] = "a2"
        self.assertEqual(run(*(args + ["--mde", "5", "--ship-threshold", "10"]), root=self.root)[0], 0)

    def test_nan_in_file_rejected_on_load(self):
        make_exp(self.root, "e1", metric="mention_rate", threshold=0.1, mde=0.1)
        p = os.path.join(self.root, "experiments", "e1", "experiment.json")
        d = json.load(open(p))
        d["mde"] = float("nan")
        json.dump(d, open(p, "w"))
        with self.assertRaises(store.ExpError):
            store.load_experiment(self.root, "e1")


class LockLog(TmpCase):
    def setUp(self):
        super().setUp()
        make_exp(self.root, "e1", lock=False)

    def log(self):
        return [json.loads(x) for x in open(os.path.join(self.root, "lock-log.jsonl"))]

    def lockfile(self):
        return os.path.join(self.root, "experiments", "e1", "lock.json")

    def test_lock_writes_log_and_prints_advice(self):
        code, out, _ = run("lock", "e1", root=self.root)
        self.assertEqual(code, 0)
        e = self.log()
        self.assertEqual(len(e), 1)
        self.assertEqual(e[0]["slug"], "e1")
        self.assertIn(e[0]["sha256"], out)
        self.assertIn("Save this hash outside this folder", out)
        self.assertNotIn("relock", e[0])

    def test_missing_lock_warns_in_list_and_analyze(self):
        run("lock", "e1", root=self.root)
        h = self.log()[0]
        os.remove(self.lockfile())
        for cmd in (("list",), ("analyze", "e1", "--no-write")):
            code, _, err = run(*cmd, root=self.root)
            self.assertIn("lock file missing; was locked on %s with hash %s" % (h["locked_at"], h["sha256"]), err)

    def test_edited_lock_warns(self):
        run("lock", "e1", root=self.root)
        d = json.load(open(self.lockfile()))
        d["sha256"] = "0" * 64
        json.dump(d, open(self.lockfile(), "w"))
        _, _, err = run("list", root=self.root)
        self.assertIn("lock.json was edited", err)
        _, _, err = run("analyze", "e1", "--no-write", root=self.root)
        self.assertIn("lock.json was edited", err)

    def test_clean_lock_no_warning(self):
        run("lock", "e1", root=self.root)
        _, _, err = run("list", root=self.root)
        self.assertNotIn("lock_log", err)

    def test_relock_refused_after_deleting_lock_json(self):
        run("lock", "e1", root=self.root)
        os.remove(self.lockfile())
        code, _, err = run("lock", "e1", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("--force", err)
        self.assertFalse(os.path.exists(self.lockfile()))
        self.assertEqual(len(self.log()), 1)

    def test_force_relock_logged(self):
        run("lock", "e1", root=self.root)
        os.remove(self.lockfile())
        code, _, _ = run("lock", "e1", "--force", root=self.root)
        self.assertEqual(code, 0)
        e = self.log()
        self.assertEqual(len(e), 2)
        self.assertTrue(e[1]["relock"])

    def test_lock_still_refused_when_lock_exists(self):
        run("lock", "e1", root=self.root)
        self.assertEqual(run("lock", "e1", root=self.root)[0], 2)

    def test_clock_override_visible(self):
        os.environ["EXP_TODAY"] = "2026-01-01"
        try:
            code, _, _ = run("lock", "e1", root=self.root)
        finally:
            os.environ.pop("EXP_TODAY", None)
        self.assertEqual(code, 0)
        self.assertTrue(json.load(open(self.lockfile()))["clock_override"])
        self.assertTrue(self.log()[0]["clock_override"])

    def test_no_override_flag_without_env(self):
        run("lock", "e1", root=self.root)
        self.assertNotIn("clock_override", json.load(open(self.lockfile())))


class DemoRerun(TmpCase):
    def test_rerun_refused_without_touching_files(self):
        self.assertEqual(run("demo", root=self.root)[0], 0)
        p = os.path.join(self.root, "experiments", "demo-faq-llms-txt", "experiment.json")
        before = open(p, "rb").read()
        code, _, err = run("demo", root=self.root)
        self.assertEqual(code, 2)
        self.assertIn("already exists", err)
        self.assertEqual(open(p, "rb").read(), before)

    def test_partial_rerun_refused_before_building_anything(self):
        self.assertEqual(run("demo", "--only", "effect", root=self.root)[0], 0)
        code, _, _ = run("demo", root=self.root)
        self.assertEqual(code, 2)
        self.assertFalse(os.path.exists(os.path.join(self.root, "experiments", "demo-null-faq-llms-txt")))


class RuleText(unittest.TestCase):
    def test_rule_text_matches_logic(self):
        t = store.default_rule_text(0.1, "mention_rate")
        self.assertNotIn("excluding 0", t)
        self.assertIn("lower end of the 95% interval is above 0", t)


if __name__ == "__main__":
    unittest.main()
