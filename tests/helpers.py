import contextlib
import datetime as dt
import io
import os
import shutil
import tempfile
import unittest

from exp import cli, store

START = dt.date(2026, 10, 1)
T = ["/t%d" % i for i in range(1, 5)]
C = ["/c%d" % i for i in range(1, 5)]


def run(*argv, root=None):
    """Run the CLI; return (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    args = list(argv)
    if root is not None:
        args = ["--root", root] + args
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(args)
    return code, out.getvalue(), err.getvalue()


class TmpCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="exptest-")
        self.addCleanup(shutil.rmtree, self.root, True)
        os.environ.pop("EXP_TODAY", None)

    def write(self, name, text):
        p = os.path.join(self.root, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p


def days(start, n):
    return [start + dt.timedelta(days=i) for i in range(n)]


def make_exp(root, slug="e1", metric="ai_crawler_hits", treatment=T, control=C, threshold=2.0,
             mde=2.0, min_run=7, guardrails=(), lock=True, start=START):
    exp = store.make_experiment(slug, "FAQ helps", metric, "add FAQ", start.isoformat(), mde,
                                threshold, guardrails, treatment, control, min_run)
    store.save_experiment(root, exp)
    if lock:
        store.lock_experiment(root, slug, on=start - dt.timedelta(days=10))
    return exp


def const_rows(metric, pages, pre_val, post_val, pre_days=7, post_days=7, n=None, start=START):
    rows = []
    for p in pages:
        for d in days(start - dt.timedelta(days=pre_days), pre_days):
            rows.append((d, p, metric, pre_val, n))
        for d in days(start, post_days):
            rows.append((d, p, metric, post_val, n))
    return rows
