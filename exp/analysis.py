"""Difference-in-differences analysis and the pre-registered verdict."""
import datetime as dt

from . import stats
from .store import (ExpError, experiment_hosts, is_rate, load_experiment, load_lock, load_observations, lock_status,
                    page_key, parse_date, today)

MIN_PAGES = 3
MIN_PAGES_SHIP = 4
TOO_FEW = "inconclusive (too few pages)"
COVERAGE_MIN = 0.8
SRM_SHIFT = 0.10
ARM_RATIO_MAX = 2.0
MIN_PRE_DAYS = 3


def _unit(metric):
    return "percentage points" if is_rate(metric) else "per page per day"


def fmt_amount(x, metric, signed=False):
    if is_rate(metric):
        s = ("%+.1f" if signed else "%.1f") % (x * 100)
        return s + " percentage points"
    s = ("%+.2f" if signed else "%.2f") % x
    return s + " per page per day"


def fmt_val(x, metric):
    return ("%.1f%%" % (x * 100)) if is_rate(metric) else ("%.2f" % x)


def _by_page(rows, metric):
    """{page_key: {date: (value, n)}} for one metric."""
    out = {}
    for d, page, m, v, n in rows:
        if m == metric:
            out.setdefault(page_key(page), {})[d] = (v, n)
    return out


def _period_value(days, metric):
    """Aggregate {date: (v, n)} to one number. Rates are n-weighted, counts are daily means."""
    if not days:
        return None
    if is_rate(metric):
        tot = sum(n for v, n in days.values())
        return sum(v * n for v, n in days.values()) / tot
    return sum(v for v, n in days.values()) / len(days)


def _split(days, start):
    before = {d: x for d, x in days.items() if d < start}
    after = {d: x for d, x in days.items() if d >= start}
    return before, after


def _weight(days, metric):
    return sum(n for v, n in days.values()) if is_rate(metric) else len(days)


def analyze_metric(rows, metric, exp_t, exp_c, start, seed):
    """DiD for one metric. Returns dict with per-page detail and diagnostics."""
    data = _by_page(rows, metric)
    all_dates = [d for p in data.values() for d in p]
    first = min(all_dates) if all_dates else None
    last = max(all_dates) if all_dates else None
    before_len = (start - first).days if first and first < start else 0
    after_len = (last - start).days + 1 if last and last >= start else 0
    pages = []
    for arm, plist in (("treatment", exp_t), ("control", exp_c)):
        for p in plist:
            k = page_key(p)
            days = data.get(k, {})
            b, a = _split(days, start)
            bv, av = _period_value(b, metric), _period_value(a, metric)
            ok = bv is not None and av is not None
            pages.append({
                "page": p, "arm": arm, "before": bv, "after": av,
                "change": (av - bv) if ok else None, "included": ok,
                "before_days": len(b), "after_days": len(a),
                "before_cov": (len(b) / before_len) if before_len else 0.0,
                "after_cov": (len(a) / after_len) if after_len else 0.0,
                "_before_days": b, "_after_days": a, "_days": days,
            })
    res = {"metric": metric, "pages": pages, "first_date": first, "last_date": last,
           "before_len": before_len, "after_len": after_len, "did": None, "ci": None}
    tc = [x["change"] for x in pages if x["arm"] == "treatment" and x["included"]]
    cc = [x["change"] for x in pages if x["arm"] == "control" and x["included"]]
    res["n_treat"], res["n_control"] = len(tc), len(cc)
    if tc and cc:
        res["did"] = stats.did(tc, cc)
        res["treat_change"], res["control_change"] = stats.mean(tc), stats.mean(cc)
        res["treat_before"] = stats.mean([x["before"] for x in pages if x["arm"] == "treatment" and x["included"]])
        res["treat_after"] = stats.mean([x["after"] for x in pages if x["arm"] == "treatment" and x["included"]])
        res["control_before"] = stats.mean([x["before"] for x in pages if x["arm"] == "control" and x["included"]])
        res["control_after"] = stats.mean([x["after"] for x in pages if x["arm"] == "control" and x["included"]])
    if len(tc) >= 2 and len(cc) >= 2:
        res["ci"] = stats.did_interval(tc, cc, seed=seed)
    return res


def _slope_check(res, start):
    """Parallel-trends sanity check: compare pre-period slopes of treatment and control pages."""
    st, sc = [], []
    for x in res["pages"]:
        if not x["included"]:
            continue
        days = sorted(x["_before_days"].items())
        if len(days) < MIN_PRE_DAYS:
            continue
        xs = [(d - days[0][0]).days for d, _ in days]
        s = stats.slope(xs, [v for _, (v, n) in days])
        if s is not None:
            (st if x["arm"] == "treatment" else sc).append(s)
    if len(st) < 2 or len(sc) < 2:
        return {"checked": False}
    diff = stats.mean(st) - stats.mean(sc)
    lo, hi = stats.did_interval(st, sc, seed=stats.BOOTSTRAP_SEED + 1)
    return {"checked": True, "slope_diff_per_day": diff, "ci": (lo, hi), "flag": lo > 0 or hi < 0}


def _arm_series(res):
    dates = sorted({d for x in res["pages"] if x["included"] for d in x["_days"]})
    out = {"dates": dates, "treatment": [], "control": []}
    for d in dates:
        for arm in ("treatment", "control"):
            vals = [x["_days"][d][0] for x in res["pages"]
                    if x["arm"] == arm and x["included"] and d in x["_days"]]
            out[arm].append(stats.mean(vals) if vals else None)
    return out


def decide(did, ci, threshold, blockers):
    """The pre-registered rule. Returns (verdict, why)."""
    if blockers:
        return "inconclusive", blockers
    lo, hi = ci
    if did >= threshold and lo > 0:
        return "ship", None
    if hi < threshold:
        return "don't ship", None
    return "inconclusive", None


def analyze(root, slug):
    exp = load_experiment(root, slug)
    lk = load_lock(root, slug)
    state, changed = lock_status(exp, lk)
    cfg = dict(exp)
    if lk is not None:  # the verdict always uses the rule as it was locked
        cfg.update(lk["snapshot"])
    metric = cfg["primary_metric"]
    start = parse_date(cfg["start_date"])
    rows = load_observations(root, slug)
    warnings = []

    def warn(code, msg):
        warnings.append({"code": code, "message": msg})

    hosts = experiment_hosts(cfg)
    if len(hosts) > 1:
        warn("multiple_hosts", "Pages span %d hosts (%s). Rows are matched by path only, so the same path "
                               "on two hosts counts as one page." % (len(hosts), ", ".join(hosts)))
    if state == "not locked":
        warn("not_locked", "Pre-registration is not locked. Run `exp lock` before data arrives; "
                           "until then the verdict is provisional.")
    elif state == "changed after lock":
        warn("changed_after_lock", "Changed after lock: %s. The verdict below uses the locked values."
             % ", ".join(changed))
    if lk is not None and parse_date(lk["locked_at"]) > start:
        warn("locked_late", "Locked on %s, after the start date %s." % (lk["locked_at"], cfg["start_date"]))

    res = analyze_metric(rows, metric, cfg["treatment_pages"], cfg["control_pages"], start,
                         stats.BOOTSTRAP_SEED)
    nt, nc = len(cfg["treatment_pages"]), len(cfg["control_pages"])
    blockers = []
    if min(nt, nc) < MIN_PAGES:
        warn("too_few_pages", "Too few pages: %d treatment, %d control (need at least %d per arm)."
             % (nt, nc, MIN_PAGES))
        blockers.append("fewer than %d pages in an arm" % MIN_PAGES)
    elif min(res["n_treat"], res["n_control"]) < MIN_PAGES:
        warn("too_few_pages", "Only %d treatment and %d control pages have data both before and after."
             % (res["n_treat"], res["n_control"]))
        blockers.append("fewer than %d pages per arm have usable data" % MIN_PAGES)
    if max(nt, nc) > ARM_RATIO_MAX * max(1, min(nt, nc)) and min(nt, nc) > 0:
        warn("arm_imbalance", "Arms are very unequal in size: %d vs %d pages." % (nt, nc))

    run_days = res["after_len"]
    if run_days == 0:
        warn("no_after_data", "No data on or after the start date %s." % cfg["start_date"])
        blockers.append("no data after the start date")
    elif run_days < cfg["min_run_days"]:
        warn("run_too_short", "Run is %d days; the pre-registered minimum is %d."
             % (run_days, cfg["min_run_days"]))
        blockers.append("run shorter than the pre-registered %d days" % cfg["min_run_days"])
    if res["before_len"] == 0:
        warn("no_before_data", "No data before the start date.")
        blockers.append("no data before the start date")

    # missing data and sample ratio
    low = [x for x in res["pages"] if x["included"] and
           (x["before_cov"] < COVERAGE_MIN or x["after_cov"] < COVERAGE_MIN)]
    excluded = [x for x in res["pages"] if not x["included"]]
    if excluded:
        warn("missing_data", "%d page(s) have no data before or after and are left out: %s."
             % (len(excluded), ", ".join(x["page"] for x in excluded[:5]) + ("..." if len(excluded) > 5 else "")))
    if low:
        warn("missing_data", "%d page(s) have data on under %d%% of days: %s."
             % (len(low), COVERAGE_MIN * 100, ", ".join(x["page"] for x in low[:5]) + ("..." if len(low) > 5 else "")))
    shares = {}
    for label, key in (("before", "_before_days"), ("after", "_after_days")):
        wt = sum(_weight(x[key], metric) for x in res["pages"] if x["arm"] == "treatment" and x["included"])
        wc = sum(_weight(x[key], metric) for x in res["pages"] if x["arm"] == "control" and x["included"])
        shares[label] = wt / (wt + wc) if wt + wc else None
    if shares["before"] is not None and shares["after"] is not None \
            and abs(shares["after"] - shares["before"]) > SRM_SHIFT:
        warn("sample_ratio", "Sample ratio shifted: treatment pages hold %.0f%% of observations before "
                             "and %.0f%% after." % (shares["before"] * 100, shares["after"] * 100))

    trend = _slope_check(res, start)
    if trend["checked"] and trend["flag"]:
        warn("pre_trend_imbalance", "Pre-period trends differ: treatment pages were moving %s control "
             "pages before the change (slope difference %+.4f per day, interval %.4f to %.4f). "
             "The parallel-trends assumption looks doubtful."
             % ("faster than" if trend["slope_diff_per_day"] > 0 else "slower than",
                trend["slope_diff_per_day"], trend["ci"][0], trend["ci"][1]))
    elif not trend["checked"]:
        warn("trend_not_checked", "Pre-period trends could not be checked (need at least %d days "
                                  "before the start for 2+ pages per arm)." % MIN_PRE_DAYS)

    # guardrails
    guards = []
    for g in cfg["guardrail_metrics"]:
        gr = analyze_metric(rows, g, cfg["treatment_pages"], cfg["control_pages"], start,
                            stats.BOOTSTRAP_SEED + 2)
        entry = {"metric": g, "did": gr["did"], "ci": gr["ci"], "n_treat": gr["n_treat"],
                 "n_control": gr["n_control"], "worse": bool(gr["ci"] and gr["ci"][1] < 0)}
        if gr["did"] is None:
            warn("guardrail_no_data", "Guardrail %s has no usable data." % g)
        elif entry["worse"]:
            warn("guardrail_worse", "Guardrail %s got worse: treatment minus control %s (interval %s to %s)."
                 % (g, fmt_amount(gr["did"], g, True), fmt_amount(gr["ci"][0], g, True),
                    fmt_amount(gr["ci"][1], g, True)))
        guards.append(entry)

    threshold = cfg["decision_rule"]["ship_if_lift_at_least"]
    if res["did"] is None or res["ci"] is None:
        if not blockers:
            blockers.append("not enough usable data to estimate the lift")
        verdict, why = "inconclusive", blockers
        did_v, ci = res["did"], res["ci"]
    else:
        did_v, ci = res["did"], res["ci"]
        verdict, why = decide(did_v, ci, threshold, blockers)
        if verdict == "ship" and min(res["n_treat"], res["n_control"]) < MIN_PAGES_SHIP:
            verdict = TOO_FEW
            why = None
            warn("ship_refused", "Ship refused: %d treatment and %d control pages; a ship verdict needs at "
                 "least %d per arm." % (res["n_treat"], res["n_control"], MIN_PAGES_SHIP))
    explanation = _explain(verdict, why, did_v, ci, threshold, metric)

    for x in res["pages"]:
        for k in ("_before_days", "_after_days", "_days"):
            x.pop(k, None)
    series = _arm_series(analyze_metric(rows, metric, cfg["treatment_pages"], cfg["control_pages"],
                                        start, stats.BOOTSTRAP_SEED))
    return {
        "slug": slug, "synthetic": bool(exp.get("synthetic")), "experiment": exp, "config_used": cfg,
        "lock_state": state, "changed_fields": changed,
        "lock_hash": lk["sha256"] if lk else None, "locked_at": lk["locked_at"] if lk else None,
        "metric": metric, "threshold": threshold, "start": start, "run_days": run_days,
        "did": did_v, "ci": ci, "primary": res, "guardrails": guards, "trend": trend,
        "series": series, "warnings": warnings, "verdict": verdict, "explanation": explanation,
        "status": status_of(state, run_days, cfg["min_run_days"], lk is not None),
        "bootstrap": {"seed": stats.BOOTSTRAP_SEED, "rounds": stats.BOOTSTRAP_ROUNDS, "level": stats.LEVEL},
    }


def status_of(state, run_days, min_run, locked):
    if state == "changed after lock":
        return "changed after lock"
    if not locked:
        return "draft"
    if run_days == 0:
        return "locked"
    return "running" if run_days < min_run else "complete"


def _explain(verdict, why, did_v, ci, threshold, metric):
    thr = fmt_amount(threshold, metric)
    if did_v is not None and ci is not None:
        est = ("Treatment lift minus control lift is %s (95%% interval %s to %s)."
               % (fmt_amount(did_v, metric, True), fmt_amount(ci[0], metric, True),
                  fmt_amount(ci[1], metric, True)))
    else:
        est = "No lift could be estimated."
    if why:
        return "Inconclusive, because " + "; ".join(why) + ". " + est + " The rule was not applied to a result you can trust."
    if verdict == TOO_FEW:
        return ("Ship refused. " + est + " The numbers would meet the ship rule, but a ship "
                "verdict is refused with fewer than %d pages in an arm; the interval is too unreliable. "
                "Add pages." % MIN_PAGES_SHIP)
    if verdict == "ship":
        return ("Ship. " + est + " The pre-registered rule asked for a lift of at least %s with the "
                "interval's lower end above 0, and both hold (the whole interval need not clear the target)." % thr)
    if verdict == "don't ship":
        return ("Don't ship. " + est + " Even the top of the interval is below the %s the rule "
                "required, so the change is unlikely to reach the target." % thr)
    return ("Inconclusive. " + est + " The rule needed a lift of at least %s with the interval's lower end above 0, "
            "and the data neither meets that nor rules it out. More pages or more days may help." % thr)
