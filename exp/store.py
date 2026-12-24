"""Experiment files: experiment.json, lock.json, observations.csv."""
import csv
import datetime as dt
import hashlib
import io
import json
import math
import os
import re
from urllib.parse import urlparse

METRICS = ("mention_rate", "citation_rate", "ai_crawler_hits", "clicks_from_ai_referrers")
RATE_METRICS = ("mention_rate", "citation_rate")
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
LOCKED_FIELDS = (
    "hypothesis", "primary_metric", "guardrail_metrics", "treatment_pages", "control_pages",
    "change_description", "start_date", "min_run_days", "mde", "decision_rule",
)
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
OBS_HEADER = ["date", "page", "metric", "value", "n"]


class ExpError(Exception):
    """Bad input; the CLI turns this into exit code 2."""


def today():
    env = os.environ.get("EXP_TODAY")
    if env:
        return parse_date(env)
    return dt.date.today()


def parse_date(s, what="date"):
    s = str(s).strip()
    if re.fullmatch(r"\d{8}", s):
        s = "%s-%s-%s" % (s[:4], s[4:6], s[6:])
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        raise ExpError("%s must be YYYY-MM-DD, got %r" % (what, s[:40]))
    try:
        return dt.date.fromisoformat(s)
    except ValueError:
        raise ExpError("%s is not a real date: %r" % (what, s))


def is_rate(metric):
    return metric in RATE_METRICS


_HOST_RE = re.compile(r"^[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+(:\d+)?(?=/|$)")
_FILE_EXT = {"html", "htm", "php", "asp", "aspx", "pdf", "txt", "xml", "json", "csv", "md", "js", "css"}


def _schemeless_host(p):
    """Leading host-like segment of a page with no scheme and no leading slash, else None."""
    m = _HOST_RE.match(p)
    if not m or p.startswith("/"):
        return None
    if m.end() == len(p) and m.group(0).rsplit(".", 1)[-1].lower() in _FILE_EXT:
        return None  # a bare file name such as page.html
    return m.group(0).lower()


def page_host(page):
    """Host of a page spelling, or None for a bare path."""
    p = str(page).strip()
    if "://" in p:
        return (urlparse(p).netloc or "").lower() or None
    return _schemeless_host(re.split(r"[?#]", p, maxsplit=1)[0])


def page_key(page):
    """Canonical key for matching pages: URL path without host, query, fragment or trailing slash."""
    p = str(page).strip()
    if "://" in p:
        p = urlparse(p).path or "/"
    else:
        p = re.split(r"[?#]", p, maxsplit=1)[0]
        h = _schemeless_host(p)
        if h:
            p = p[len(re.match(r"^[^/]*", p).group(0)):] or "/"
        if not p.startswith("/"):
            p = "/" + p
    if len(p) > 1:
        p = p.rstrip("/") or "/"
    return p


def experiment_hosts(exp):
    return sorted({h for h in (page_host(p) for p in list(exp.get("treatment_pages", [])) +
                               list(exp.get("control_pages", []))) if h})


def check_page(page):
    p = str(page).strip()
    if not p:
        raise ExpError("empty page name")
    if len(p) > 500:
        raise ExpError("page name too long")
    if re.search(r"[\x00-\x1f\x7f]", p):
        raise ExpError("page name has control characters")
    if p.startswith(FORMULA_START):
        raise ExpError("page name %r starts with a spreadsheet formula character" % p[:40])
    return p


def check_slug(slug):
    if not isinstance(slug, str) or not SLUG_RE.match(slug):
        raise ExpError("slug must be lowercase letters, digits and hyphens (max 64), got %r" % (slug,))
    return slug


def exp_dir(root, slug):
    return os.path.join(root, "experiments", check_slug(slug))


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def locked_view(exp):
    return {k: exp.get(k) for k in LOCKED_FIELDS}


def prereg_hash(exp):
    return hashlib.sha256(_canon(locked_view(exp)).encode("ascii")).hexdigest()


def default_rule_text(threshold, metric):
    unit = "percentage points" if is_rate(metric) else "per page per day"
    amount = ("%.1f" % (threshold * 100)) if is_rate(metric) else ("%g" % threshold)
    return ("Ship if the treatment's lift beats control's by at least %s %s and the lower end of the 95%% "
            "interval is above 0 (the whole interval need not clear %s). Don't ship if the interval's upper "
            "end is below %s. Otherwise inconclusive." % (amount, unit, amount, amount))


def validate(exp, complete=False):
    """Validate experiment dict; complete=True also requires everything needed to lock."""
    if exp.get("primary_metric") not in METRICS:
        raise ExpError("primary_metric must be one of: " + ", ".join(METRICS))
    g = exp.get("guardrail_metrics", [])
    if not isinstance(g, list) or any(m not in METRICS for m in g):
        raise ExpError("guardrail_metrics must be a list of: " + ", ".join(METRICS))
    if exp["primary_metric"] in g:
        raise ExpError("a guardrail metric cannot be the primary metric")
    parse_date(exp.get("start_date"), "start_date")
    mr = exp.get("min_run_days")
    if not isinstance(mr, int) or isinstance(mr, bool) or mr < 1:
        raise ExpError("min_run_days must be a whole number of at least 1")
    for f in ("mde",):
        v = exp.get(f)
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v) or v <= 0:
            raise ExpError("%s must be a finite number above 0" % f)
        if is_rate(exp["primary_metric"]) and v > 1:
            raise ExpError("%s is a rate metric, so %s must be at most 1 (0.10 = 10 points), got %g"
                           % (exp["primary_metric"], f, v))
    rule = exp.get("decision_rule")
    thr = rule.get("ship_if_lift_at_least") if isinstance(rule, dict) else None
    if not isinstance(thr, (int, float)) or isinstance(thr, bool) or not math.isfinite(thr) or thr < 0:
        raise ExpError("decision_rule.ship_if_lift_at_least must be a finite number of at least 0")
    if is_rate(exp["primary_metric"]) and thr > 1:
        raise ExpError("%s is a rate metric, so the ship threshold must be at most 1 (0.10 = 10 points), "
                       "got %g" % (exp["primary_metric"], thr))
    t = [check_page(p) for p in exp.get("treatment_pages", [])]
    c = [check_page(p) for p in exp.get("control_pages", [])]
    tk = [page_key(p) for p in t]
    ck = [page_key(p) for p in c]
    if len(set(tk)) != len(tk) or len(set(ck)) != len(ck):
        raise ExpError("duplicate page within an arm")
    if set(tk) & set(ck):
        raise ExpError("a page is in both treatment and control: " + sorted(set(tk) & set(ck))[0])
    if complete:
        for f in ("hypothesis", "change_description"):
            if not str(exp.get(f, "")).strip():
                raise ExpError("%s is empty; fill it in before locking" % f)
        if not t or not c:
            raise ExpError("need treatment and control pages before locking (try: exp assign)")
    return exp


def make_experiment(slug, hypothesis, metric, change, start, mde, threshold=None, guardrails=(),
                    treatment=(), control=(), min_run_days=28, synthetic=False, created=None):
    check_slug(slug)
    if threshold is None:
        threshold = mde
    exp = {
        "schema": 1,
        "slug": slug,
        "created": (created or today()).isoformat(),
        "synthetic": bool(synthetic),
        "hypothesis": str(hypothesis).strip(),
        "primary_metric": metric,
        "guardrail_metrics": list(guardrails),
        "treatment_pages": [check_page(p) for p in treatment],
        "control_pages": [check_page(p) for p in control],
        "change_description": str(change).strip(),
        "start_date": parse_date(start, "start_date").isoformat(),
        "min_run_days": min_run_days,
        "mde": mde,
        "decision_rule": {
            "ship_if_lift_at_least": threshold,
            "confidence": 0.95,
            "text": default_rule_text(threshold, metric) if metric in METRICS else "",
        },
    }
    return validate(exp)


def _read_json(path, what):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise ExpError("%s not found: %s" % (what, path))
    except (OSError, ValueError) as e:
        raise ExpError("cannot read %s (%s)" % (what, e))


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, sort_keys=True, ensure_ascii=True)
        f.write("\n")
    os.replace(tmp, path)


def save_experiment(root, exp):
    _write_json(os.path.join(exp_dir(root, exp["slug"]), "experiment.json"), exp)


def load_experiment(root, slug):
    d = exp_dir(root, slug)
    exp = _read_json(os.path.join(d, "experiment.json"), "experiment")
    if not isinstance(exp, dict):
        raise ExpError("experiment.json must be an object")
    try:
        validate(exp)
    except ExpError as e:
        raise ExpError("experiment.json invalid: %s" % e)
    return exp


def load_lock(root, slug):
    p = os.path.join(exp_dir(root, slug), "lock.json")
    if not os.path.exists(p):
        return None
    lk = _read_json(p, "lock file")
    if not isinstance(lk, dict) or "sha256" not in lk or not isinstance(lk.get("snapshot"), dict):
        raise ExpError("lock.json is malformed")
    return lk


LOCK_LOG = "lock-log.jsonl"


def lock_log_path(root):
    return os.path.join(root, LOCK_LOG)


def read_lock_log(root):
    """Return the log entries (list of dicts); a missing log is empty, bad lines raise ExpError."""
    p = lock_log_path(root)
    if not os.path.exists(p):
        return []
    out = []
    with open(p, encoding="utf-8") as f:
        for i, line in enumerate(f, start=1):
            if not line.strip():
                continue
            try:
                o = json.loads(line)
            except ValueError:
                raise ExpError("%s line %d is not valid JSON" % (LOCK_LOG, i))
            if isinstance(o, dict):
                out.append(o)
    return out


def _append_lock_log(root, entry):
    os.makedirs(root, exist_ok=True)
    with open(lock_log_path(root), "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, sort_keys=True, ensure_ascii=True) + "\n")
        f.flush()
        os.fsync(f.fileno())


def lock_integrity_warnings(root, slug, lk):
    """Compare lock.json with the append-only log; return a list of warning strings."""
    entries = [e for e in read_lock_log(root) if e.get("slug") == slug]
    if not entries:
        return []
    first = entries[0]
    if lk is None:
        return ["lock file missing; was locked on %s with hash %s" % (first.get("locked_at"), first.get("sha256"))]
    if lk.get("sha256") not in (first.get("sha256"), entries[-1].get("sha256")):
        return ["lock.json was edited (its hash differs from the first entry in %s)" % LOCK_LOG]
    return []


def lock_experiment(root, slug, on=None, force=False):
    exp = load_experiment(root, slug)
    validate(exp, complete=True)
    logged = [e for e in read_lock_log(root) if e.get("slug") == slug]
    if load_lock(root, slug) and not force:
        raise ExpError("already locked; a locked pre-registration cannot be re-locked")
    if logged and not force and not exp.get("synthetic"):
        raise ExpError("%s was already locked on %s (hash %s, see %s); lock.json may have been deleted. "
                       "Re-locking needs --force and is recorded as a relock."
                       % (slug, logged[0].get("locked_at"), logged[0].get("sha256"), LOCK_LOG))
    override = on is None and bool(os.environ.get("EXP_TODAY"))
    lk = {"sha256": prereg_hash(exp), "locked_at": (on or today()).isoformat(), "snapshot": locked_view(exp)}
    entry = {"slug": slug, "sha256": lk["sha256"], "locked_at": lk["locked_at"]}
    if override:
        lk["clock_override"] = entry["clock_override"] = True
    if logged:
        entry["relock"] = True
    _append_lock_log(root, entry)
    _write_json(os.path.join(exp_dir(root, slug), "lock.json"), lk)
    return lk


def lock_status(exp, lk):
    """Return (state, changed_fields). state: 'not locked' | 'locked' | 'changed after lock'."""
    if lk is None:
        return "not locked", []
    if prereg_hash(exp) == lk["sha256"]:
        # the stored snapshot must also match the hash, else the lock file itself was edited
        if _canon(lk["snapshot"]) == _canon(locked_view(exp)):
            return "locked", []
    snap = lk["snapshot"]
    cur = locked_view(exp)
    changed = [k for k in LOCKED_FIELDS if _canon(snap.get(k)) != _canon(cur.get(k))]
    if not changed:
        changed = ["lock.json"]
    return "changed after lock", changed


# ---- observations -------------------------------------------------------------------

def _num(x, what):
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise ExpError("%s is not a number: %r" % (what, str(x)[:40]))
    if v != v or v in (float("inf"), float("-inf")):
        raise ExpError("%s is not finite" % what)
    return v


def make_obs(date, page, metric, value, n=None):
    """Validate one observation and return (date, page, metric, value, n)."""
    d = parse_date(date, "date")
    p = check_page(page)
    if metric not in METRICS:
        raise ExpError("unknown metric %r (use one of: %s)" % (str(metric)[:40], ", ".join(METRICS)))
    v = _num(value, "value")
    nn = None
    if n is not None and str(n).strip() != "":
        nn = _num(n, "n")
        if nn <= 0:
            raise ExpError("n must be above 0")
    if is_rate(metric):
        if not 0 <= v <= 1:
            raise ExpError("%s must be between 0 and 1 (got %s)" % (metric, v))
        if nn is None:
            nn = 1.0
    else:
        if v < 0:
            raise ExpError("%s cannot be negative" % metric)
        nn = None
    return (d, p, metric, v, nn)


def parse_observations(text, fmt):
    """Parse CSV or JSONL text into validated observation tuples."""
    rows = []
    if fmt == "csv":
        text = text.lstrip("﻿")
        rd = csv.DictReader(io.StringIO(text))
        if not rd.fieldnames:
            raise ExpError("empty CSV")
        names = [x.strip().lower() for x in rd.fieldnames]
        missing = [c for c in ("date", "page", "metric", "value") if c not in names]
        if missing:
            raise ExpError("CSV is missing column(s): " + ", ".join(missing))
        for i, r in enumerate(rd, start=2):
            r = {(k or "").strip().lower(): v for k, v in r.items()}
            try:
                rows.append(make_obs(r.get("date"), r.get("page") or "", r.get("metric"),
                                     r.get("value"), r.get("n")))
            except ExpError as e:
                raise ExpError("line %d: %s" % (i, e))
    elif fmt == "jsonl":
        for i, line in enumerate(text.lstrip("﻿").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                o = json.loads(line)
            except ValueError:
                raise ExpError("line %d: not valid JSON" % i)
            if not isinstance(o, dict):
                raise ExpError("line %d: expected a JSON object" % i)
            miss = [c for c in ("date", "page", "metric", "value") if c not in o]
            if miss:
                raise ExpError("line %d: missing field(s): %s" % (i, ", ".join(miss)))
            try:
                rows.append(make_obs(o["date"], str(o["page"]), o["metric"], o["value"], o.get("n")))
            except ExpError as e:
                raise ExpError("line %d: %s" % (i, e))
    else:
        raise ExpError("unknown format " + fmt)
    return rows


def obs_path(root, slug):
    return os.path.join(exp_dir(root, slug), "observations.csv")


def load_observations(root, slug):
    p = obs_path(root, slug)
    if not os.path.exists(p):
        return []
    with open(p, encoding="utf-8", newline="") as f:
        return parse_observations(f.read(), "csv")


def save_observations(root, slug, rows):
    p = obs_path(root, slug)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    rows = sorted(rows, key=lambda r: (r[2], r[1], r[0]))
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(OBS_HEADER)
        for d, page, m, v, n in rows:
            w.writerow([d.isoformat(), page, m, repr(v) if v != int(v) else int(v),
                        "" if n is None else (repr(n) if n != int(n) else int(n))])


def merge_observations(existing, new):
    """Replace on (date, page, metric). Returns (merged, replaced_count)."""
    d = {(r[0], page_key(r[1]), r[2]): r for r in existing}
    replaced = 0
    for r in new:
        k = (r[0], page_key(r[1]), r[2])
        if k in d:
            replaced += 1
        d[k] = r
    return list(d.values()), replaced
