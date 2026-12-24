"""Command line: python3 -m exp <command>."""
import argparse
import json
import os
import sys

from . import __version__, analysis, demo, importers, report, store
from .assign import assign
from .store import ExpError

EXIT_OK, EXIT_NO_SHIP, EXIT_BAD = 0, 1, 2


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ExpError(message)


def _split(s):
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def _pages(inline, path):
    pages = _split(inline)
    if path:
        text = importers.read_text(path)
        pages += [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    return pages


def build_parser():
    p = _Parser(prog="exp", description="Pre-registered before/after experiments on AI-search visibility.")
    p.add_argument("--version", action="version", version="%(prog)s " + __version__)
    p.add_argument("--root", default=".", help="folder that holds experiments/ (default: current folder)")
    sub = p.add_subparsers(dest="cmd", parser_class=_Parser)
    sub.required = True

    n = sub.add_parser("new", help="create a pre-registration")
    n.add_argument("slug")
    n.add_argument("--hypothesis", required=True)
    n.add_argument("--metric", required=True, choices=store.METRICS)
    n.add_argument("--change", required=True, help="what you are changing on the treatment pages")
    n.add_argument("--start", required=True, help="start date YYYY-MM-DD")
    n.add_argument("--mde", required=True, type=float, help="minimum detectable effect (rates: 0.10 = 10 points)")
    n.add_argument("--ship-threshold", type=float, default=None, help="lift needed to ship (default: the mde)")
    n.add_argument("--min-run-days", type=int, default=28)
    n.add_argument("--guardrail", default="", help="comma-separated guardrail metrics")
    n.add_argument("--treatment", default="", help="comma-separated treatment pages")
    n.add_argument("--control", default="", help="comma-separated control pages")
    n.add_argument("--treatment-file")
    n.add_argument("--control-file")

    a = sub.add_parser("assign", help="randomly split candidate pages into treatment and control")
    a.add_argument("--pages", default="", help="comma-separated candidate pages")
    a.add_argument("--pages-file", help="one page per line")
    a.add_argument("--seed", required=True, type=int)
    a.add_argument("--treatment-share", type=float, default=0.5)
    a.add_argument("--slug", help="write the split into this experiment (refused once it is locked)")

    k = sub.add_parser("lock", help="freeze the pre-registration with a SHA-256")
    k.add_argument("slug")
    k.add_argument("--force", action="store_true", help="re-lock a slug already in the lock log (recorded as relock)")

    i = sub.add_parser("import", help="add observations")
    i.add_argument("slug")
    i.add_argument("kind", choices=["observations", "brand-tracker", "crawler", "ga4"])
    i.add_argument("files", nargs="+")
    i.add_argument("--map", help="brand-tracker: CSV with columns question,page")
    i.add_argument("--allow-mock", action="store_true")
    i.add_argument("--allow-low-quality", action="store_true")
    i.add_argument("--date", help="crawler: date for a file without a date column")
    i.add_argument("--bots", help="crawler: comma-separated bot names, or 'all' (default: the AI bots)")
    i.add_argument("--no-zero-fill", action="store_true", help="crawler/ga4: do not treat missing rows as zero")

    z = sub.add_parser("analyze", help="run the analysis and write the report")
    z.add_argument("slug")
    z.add_argument("--fail-on-no-ship", action="store_true", help="exit 1 unless the verdict is ship")
    z.add_argument("--no-write", action="store_true", help="print only; do not write report files")
    z.add_argument("--format", choices=["text", "json"], default="text")

    sub.add_parser("list", help="show every experiment and its status")

    lg = sub.add_parser("log", help="write the experiment log (Markdown)")
    lg.add_argument("--out", default=None, help="default: <root>/docs/experiment-log.md")
    lg.add_argument("--link-prefix", default=None)

    d = sub.add_parser("demo", help="create SYNTHETIC demo experiments and reports")
    d.add_argument("--only", choices=["effect", "null"])
    return p


def _all_slugs(root):
    d = os.path.join(root, "experiments")
    if not os.path.isdir(d):
        return []
    return sorted(x for x in os.listdir(d) if os.path.isfile(os.path.join(d, x, "experiment.json")))


def cmd_new(a):
    exp = store.make_experiment(
        a.slug, a.hypothesis, a.metric, a.change, a.start, a.mde, a.ship_threshold,
        _split(a.guardrail), _pages(a.treatment, a.treatment_file), _pages(a.control, a.control_file),
        a.min_run_days)
    path = os.path.join(store.exp_dir(a.root, a.slug), "experiment.json")
    if os.path.exists(path):
        raise ExpError("experiment already exists: " + a.slug)
    store.save_experiment(a.root, exp)
    hosts = store.experiment_hosts(exp)
    if len(hosts) > 1:
        print("warning: pages span %d hosts (%s); matching ignores the host, so same paths on different "
              "hosts count as one page" % (len(hosts), ", ".join(hosts)), file=sys.stderr)
    print("created %s (not locked). Next: exp assign / exp lock %s" % (path, a.slug))
    return EXIT_OK


def cmd_assign(a):
    pages = _pages(a.pages, a.pages_file)
    t, c = assign(pages, a.seed, a.treatment_share)
    if a.slug:
        exp = store.load_experiment(a.root, a.slug)
        if store.load_lock(a.root, a.slug):
            raise ExpError("experiment is locked; the page split cannot change")
        exp["treatment_pages"], exp["control_pages"] = t, c
        store.validate(exp)
        store.save_experiment(a.root, exp)
    print("seed %d" % a.seed)
    print("treatment (%d): %s" % (len(t), ", ".join(t)))
    print("control (%d): %s" % (len(c), ", ".join(c)))
    return EXIT_OK


def cmd_lock(a):
    lk = store.lock_experiment(a.root, a.slug, force=a.force)
    print("locked %s on %s\nsha256 %s" % (a.slug, lk["locked_at"], lk["sha256"]))
    if lk.get("clock_override"):
        print("warning: EXP_TODAY is set; the lock date is a clock override and is marked as such")
    print("Save this hash outside this folder (e.g. commit it or email it) so later edits can be proven.")
    return EXIT_OK


def cmd_import(a):
    exp = store.load_experiment(a.root, a.slug)
    if a.kind == "observations":
        rows, notes = [r for f in a.files for r in importers.import_observations(f)[0]], []
    elif a.kind == "ga4":
        rows, notes = [], []
        for f in a.files:
            r, n = importers.import_ga4(f)
            rows += r
            notes += n
    elif a.kind == "crawler":
        rows, notes = [], []
        bots = None if not a.bots else (["all"] if a.bots.strip().lower() == "all" else _split(a.bots))
        for f in a.files:
            r, n = importers.import_crawler(f, a.date, bots)
            rows += r
            notes += n
    else:
        if not a.map:
            raise ExpError("brand-tracker import needs --map question-to-page.csv")
        rows, notes = importers.import_brand_tracker(a.files, a.map, a.allow_mock, a.allow_low_quality)
    rows, ignored = importers.restrict_to_experiment(rows, exp)
    if ignored:
        notes.append("ignored %d row(s) for pages not in the experiment" % ignored)
    if not rows:
        raise ExpError("no rows matched the experiment's pages; nothing imported")
    if a.kind in ("ga4", "crawler") and not a.no_zero_fill:
        metric = rows[0][2]
        existing = store.load_observations(a.root, a.slug)
        skip = {(r[0], store.page_key(r[1]), r[2]) for r in existing}
        only = store.parse_date(a.date, "--date") if a.kind == "crawler" and a.date else None
        rows = importers.zero_fill(rows, exp, metric, only_date=only, skip_keys=skip)
    merged, replaced = store.merge_observations(store.load_observations(a.root, a.slug), rows)
    store.save_observations(a.root, a.slug, merged)
    print("imported %d row(s) (%d replaced existing); %d total" % (len(rows), replaced, len(merged)))
    for n in notes:
        print("note: " + n)
    return EXIT_OK


def _result_json(r):
    def conv(o):
        if hasattr(o, "isoformat"):
            return o.isoformat()
        raise TypeError(type(o))
    return json.dumps(r, indent=2, default=conv, sort_keys=True)


def _warn_lock_log(root, slug):
    try:
        for w in store.lock_integrity_warnings(root, slug, store.load_lock(root, slug)):
            print("warning [lock_log] %s: %s" % (slug, w), file=sys.stderr)
    except ExpError as e:
        print("warning [lock_log] %s: %s" % (slug, e), file=sys.stderr)


def cmd_analyze(a):
    r = analysis.analyze(a.root, a.slug)
    _warn_lock_log(a.root, a.slug)
    if not a.no_write:
        report.write_reports(a.root, r)
        with open(os.path.join(store.exp_dir(a.root, a.slug), "result.json"), "w", encoding="utf-8") as f:
            f.write(_result_json({k: r[k] for k in ("slug", "verdict", "did", "ci", "metric", "threshold", "status",
                                                    "lock_state", "run_days", "synthetic")} |
                                 {"warnings": [w["code"] for w in r["warnings"]]}) + "\n")
    if a.format == "json":
        print(_result_json({k: v for k, v in r.items() if k not in ("experiment", "config_used")}))
    else:
        if r["synthetic"]:
            print(report.SYNTH_NOTE)
        for k, v in report.summary_lines(r):
            print("%-32s %s" % (k + ":", v))
        for w in r["warnings"]:
            print("warning [%s] %s" % (w["code"], w["message"]))
        print(r["explanation"])
        if not a.no_write:
            print("wrote report.md, report.html, per_page.csv in " + store.exp_dir(a.root, a.slug))
    if a.fail_on_no_ship and r["verdict"] != "ship":
        return EXIT_NO_SHIP
    return EXIT_OK


def _collect(root):
    out = []
    for s in _all_slugs(root):
        try:
            out.append((s, analysis.analyze(root, s), None))
        except ExpError as e:
            out.append((s, None, str(e)))
    return out


def cmd_list(a):
    res = _collect(a.root)
    if not res:
        print("no experiments in %s" % os.path.join(a.root, "experiments"))
    else:
        print(report.list_table(res))
        for s_, _r, _e in res:
            _warn_lock_log(a.root, s_)
    return EXIT_OK


def cmd_log(a):
    out = a.out or os.path.join(a.root, "docs", "experiment-log.md")
    kw = {"link_prefix": a.link_prefix} if a.link_prefix else {}
    text = report.log_markdown(_collect(a.root), **kw)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    print("wrote " + out)
    return EXIT_OK


def cmd_demo(a):
    which = [a.only] if a.only else ["effect", "null"]
    for w in which:
        d = store.exp_dir(a.root, demo.SPECS[w]["slug"])
        if os.path.exists(d):
            raise ExpError("demo experiment already exists: %s. Use a fresh --root or delete that folder first." % d)
    print(report.SYNTH_NOTE)
    for w in which:
        slug = demo.build(a.root, w)
        r = analysis.analyze(a.root, slug)
        report.write_reports(a.root, r)
        print("%s: %s, lift %s, 95%% interval %s" % (
            slug, r["verdict"], analysis.fmt_amount(r["did"], r["metric"], True), report._ci(r, r["metric"])))
    return EXIT_OK


COMMANDS = {"new": cmd_new, "assign": cmd_assign, "lock": cmd_lock, "import": cmd_import,
            "analyze": cmd_analyze, "list": cmd_list, "log": cmd_log, "demo": cmd_demo}


def main(argv=None):
    try:
        args = build_parser().parse_args(argv)
        return COMMANDS[args.cmd](args)
    except ExpError as e:
        print("error: %s" % e, file=sys.stderr)
        return EXIT_BAD
    except SystemExit as e:  # --help, --version
        return e.code if isinstance(e.code, int) else EXIT_OK
    except BrokenPipeError:
        return EXIT_OK
    except (OSError, ValueError) as e:  # ValueError covers UnicodeDecodeError and json.JSONDecodeError
        print("error: %s" % e, file=sys.stderr)
        return EXIT_BAD
