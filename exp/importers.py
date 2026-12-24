"""Importers: turn sibling-tool outputs and plain files into observations."""
import csv
import datetime as dt
import glob
import io
import json
import os
import re

from .store import (ExpError, check_page, make_obs, page_key, parse_date, parse_observations)

AI_BOTS = (
    "GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "Claude-User",
    "PerplexityBot", "Perplexity-User", "Google-Extended", "Meta-ExternalAgent",
    "Meta-ExternalFetcher", "CCBot", "Bytespider",
)
AI_REFERRER_WORDS = ("chatgpt", "openai", "perplexity", "gemini", "copilot", "claude")
AI_REFERRER_DOMAINS = ("chatgpt.com", "openai.com", "perplexity.ai", "gemini.google.com",
                       "copilot.microsoft.com", "claude.ai")
PRE_DAYS = 28  # pre-period the analysis and demo use
COUNT_METRICS = ("ai_crawler_hits", "clicks_from_ai_referrers")
VERIFIED_VALUES = ("verified", "true", "yes", "1", "y")


def is_ai_source(src):
    """Match an AI referrer by domain (exact or subdomain) or by whole token, never by substring."""
    s = re.sub(r"^[a-z]+://", "", src.strip().lower()).split("/")[0]
    if "." in s and " " not in s:
        return any(s == d or s.endswith("." + d) for d in AI_REFERRER_DOMAINS)
    return any(t in AI_REFERRER_WORDS for t in re.split(r"[^a-z0-9]+", s))


def _number(v):
    return float(str(v).strip().replace(",", ""))
MAX_FILE_BYTES = 50 * 1024 * 1024


def read_text(path):
    try:
        if os.path.getsize(path) > MAX_FILE_BYTES:
            raise ExpError("file too large (over 50 MB): " + path)
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        raise ExpError("file not found: " + path)
    except OSError as e:
        raise ExpError("cannot read %s (%s)" % (path, e))
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ExpError("file is not UTF-8 text: " + path)


def _dictreader(text, required, what):
    rd = csv.DictReader(io.StringIO(text))
    if not rd.fieldnames:
        raise ExpError("%s: empty file" % what)
    names = [(x or "").strip().lower() for x in rd.fieldnames]
    return rd, names


def import_observations(path):
    """Generic observations file (CSV or JSONL)."""
    text = read_text(path)
    fmt = "jsonl" if path.lower().endswith((".jsonl", ".ndjson")) else "csv"
    return parse_observations(text, fmt), []


def import_ga4(path):
    """GA4 export: date,page,source,sessions. Sessions from AI referrers are summed per day and page."""
    text = read_text(path)
    lines = text.splitlines(True)
    skip = 0
    while skip < len(lines) and (lines[skip].lstrip().startswith("#") or not lines[skip].strip()):
        skip += 1
    text = "".join(lines[skip:])
    rd, names = _dictreader(text, None, "GA4 CSV")
    need = ["date", "page", "source", "sessions"]
    miss = [c for c in need if c not in names]
    if miss:
        raise ExpError("GA4 CSV needs columns date,page,source,sessions; missing: " + ", ".join(miss))
    sums, skipped = {}, 0
    for i, r in enumerate(rd, start=2 + skip):
        if None in r:
            raise ExpError("line %d: row has more fields than the header (%d)" % (i, len(names)))
        r = {(k or "").strip().lower(): v for k, v in r.items()}
        src = (r.get("source") or "").strip().lower()
        try:
            sessions = _number(r.get("sessions"))
            if sessions < 0 or sessions != sessions:
                raise ValueError
        except (TypeError, ValueError):
            raise ExpError("line %d: sessions is not a non-negative number: %r" % (i, str(r.get("sessions"))[:40]))
        d = parse_date(r.get("date"), "line %d date" % i)
        page = page_key(check_page(r.get("page") or ""))
        if not is_ai_source(src):
            skipped += 1
            continue
        k = (d, page)
        sums[k] = sums.get(k, 0.0) + sessions
    rows = [make_obs(d, p, "clicks_from_ai_referrers", v) for (d, p), v in sums.items()]
    return rows, ["ignored %d row(s) from non-AI sources" % skipped]


def import_crawler(path, date=None, bots=None):
    """Crawler hits per page per day.

    Accepts either a CSV with columns date,page|path,hits[,bot], or the analyzer's top_pages.csv
    (bot,path,hits, no date) together with --date. The analyzer's daily.csv has no page column
    and cannot be used.
    """
    text = read_text(path)
    rd, names = _dictreader(text, None, "crawler CSV")
    pcol = "page" if "page" in names else ("path" if "path" in names else None)
    if "hits" not in names:
        raise ExpError("crawler CSV needs a hits column (columns found: %s)" % ", ".join(names))
    if pcol is None:
        raise ExpError("crawler CSV has no page or path column. The analyzer's daily.csv is per bot "
                       "and per day only, so it cannot say which page was hit. Use its top_pages.csv "
                       "with --date, or export hits per page per day yourself.")
    if "date" not in names and not date:
        raise ExpError("crawler CSV has no date column; pass --date YYYY-MM-DD (for top_pages.csv "
                       "from one day of logs)")
    fixed = parse_date(date, "--date") if date else None
    vcol = next((c for c in ("verified", "verification", "verdict") if c in names), None)
    if bots is None:
        allow = {b.lower() for b in AI_BOTS}
    elif bots == ["all"]:
        allow = None
    else:
        allow = {b.strip().lower() for b in bots if b.strip()}
        if not allow:
            raise ExpError("--bots is empty")
    sums, skipped, unver = {}, 0, 0
    for i, r in enumerate(rd, start=2):
        if None in r:
            raise ExpError("line %d: row has more fields than the header (%d)" % (i, len(names)))
        r = {(k or "").strip().lower(): v for k, v in r.items()}
        bot = (r.get("bot") or "").strip()
        if allow is not None and "bot" in names and bot.lower() not in allow:
            skipped += 1
            continue
        if vcol and (r.get(vcol) or "").strip().lower() not in VERIFIED_VALUES:
            unver += 1
            continue
        try:
            hits = _number(r.get("hits"))
            if hits < 0 or hits != hits or hits != int(hits):
                raise ValueError
        except (TypeError, ValueError):
            raise ExpError("line %d: hits is not a whole number of at least 0: %r" % (i, str(r.get("hits"))[:40]))
        d = fixed if fixed else parse_date(r.get("date"), "line %d date" % i)
        page = page_key(check_page(r.get(pcol) or ""))
        sums[(d, page)] = sums.get((d, page), 0.0) + hits
    rows = [make_obs(d, p, "ai_crawler_hits", v) for (d, p), v in sums.items()]
    notes = ["ignored %d row(s) from bots outside the AI list" % skipped] if skipped else []
    if vcol:
        if unver:
            notes.append("excluded %d unverified or spoofed row(s) (column %s)" % (unver, vcol))
    else:
        notes.append("WARNING: no verification column (the analyzer's top_pages.csv has none), so hits "
                     "include unverified and possibly spoofed crawler visits")
    return rows, notes


def load_question_map(path):
    text = read_text(path)
    rd, names = _dictreader(text, None, "question map")
    if "question" not in names or "page" not in names:
        raise ExpError("question map needs columns question,page")
    m = {}
    for i, r in enumerate(rd, start=2):
        r = {(k or "").strip().lower(): v for k, v in r.items()}
        q = " ".join((r.get("question") or "").split())
        if not q:
            raise ExpError("line %d: empty question" % i)
        if q in m:
            raise ExpError("line %d: question listed twice: %r" % (i, q[:60]))
        m[q] = check_page(r.get("page") or "")
    if not m:
        raise ExpError("question map is empty")
    return m


def import_brand_tracker(paths, qmap_path, allow_mock=False, allow_low_quality=False):
    """ai-brand-tracker run JSON files. One question maps to one page; each run gives a
    per-page mention_rate and citation_rate with n = usable answers."""
    qmap = load_question_map(qmap_path)
    files = []
    for p in paths:
        files.extend(sorted(glob.glob(p)) or [p])
    if not files:
        raise ExpError("no run files given")
    agg = {}
    notes = []
    unmapped = set()
    for f in files:
        try:
            run = json.loads(read_text(f))
        except ValueError:
            raise ExpError("not valid JSON: " + f)
        if not isinstance(run, dict) or not isinstance(run.get("samples"), list) \
                or not isinstance(run.get("timestamp"), str):
            raise ExpError("not an ai-brand-tracker run file (needs timestamp and samples): " + f)
        if run.get("mode") == "mock" and not allow_mock:
            raise ExpError("%s is a mock run (fake model). Mock numbers say nothing about real "
                           "assistants; pass --allow-mock only to test the importer." % f)
        if run.get("low_quality") and not allow_low_quality:
            raise ExpError("%s is marked low quality; pass --allow-low-quality to use it anyway." % f)
        if run.get("incomplete"):
            notes.append("%s is an incomplete run" % os.path.basename(f))
        d = parse_date(run["timestamp"][:10], "timestamp")
        for s in run["samples"]:
            if not isinstance(s, dict) or not s.get("ok"):
                continue
            q = " ".join(str(s.get("question", "")).split())
            if q not in qmap:
                unmapped.add(q)
                continue
            a = s.get("analysis") or {}
            cell = agg.setdefault((d, page_key(qmap[q])), [0, 0, 0])
            cell[0] += 1
            cell[1] += 1 if a.get("brand_mentioned") else 0
            cell[2] += 1 if a.get("cited") else 0
    rows = []
    for (d, page), (n, men, cit) in agg.items():
        rows.append(make_obs(d, page, "mention_rate", men / n, n))
        rows.append(make_obs(d, page, "citation_rate", cit / n, n))
    if unmapped:
        notes.append("%d question(s) in the runs are not in the question map and were ignored" % len(unmapped))
    if not rows:
        raise ExpError("no usable answers matched the question map")
    return rows, notes


def restrict_to_experiment(rows, exp):
    """Map rows to the experiment's page spellings; drop pages that are not in the experiment."""
    canon = {}
    for p in list(exp.get("treatment_pages", [])) + list(exp.get("control_pages", [])):
        canon[page_key(p)] = p
    acc, order, ignored = {}, [], 0
    for d, p, m, v, n in rows:
        k = page_key(p)
        if k not in canon:
            ignored += 1
            continue
        key = (d, k, m)
        if key not in acc:
            order.append(key)
            acc[key] = (d, canon[k], m, v, n)
        elif m in COUNT_METRICS:
            o = acc[key]
            acc[key] = (d, o[1], m, o[3] + v, o[4])
        elif n and acc[key][4]:
            o = acc[key]
            tot = o[4] + n
            acc[key] = (d, o[1], m, (o[3] * o[4] + v * n) / tot, tot)
        else:
            acc[key] = (d, canon[k], m, v, n)
    return [acc[k] for k in order], ignored


def zero_fill(rows, exp, metric, only_date=None, skip_keys=()):
    """Absent rows in exports mean zero activity: fill zeros for every experiment page on every day
    from PRE_DAYS before the start date (or the file's first date, if earlier) to the last date seen.
    only_date: fill just that day (used with --date). skip_keys: (date, page_key, metric) triples that
    already exist in the store; a filled zero is never produced for them, so it cannot replace data."""
    mine = [r for r in rows if r[2] == metric]
    if not mine:
        return rows
    lo = min(r[0] for r in mine)
    hi = max(r[0] for r in mine)
    if only_date is not None:
        lo = hi = only_date
    elif exp.get("start_date"):
        lo = min(lo, parse_date(exp["start_date"], "start_date") - dt.timedelta(days=PRE_DAYS))
    have = {(r[0], page_key(r[1])) for r in mine}
    skip = set(skip_keys)
    out = list(rows)
    pages = list(exp.get("treatment_pages", [])) + list(exp.get("control_pages", []))
    d = lo
    while d <= hi:
        for p in pages:
            k = page_key(p)
            if (d, k) not in have and (d, k, metric) not in skip:
                out.append((d, p, metric, 0.0, None))
        d += dt.timedelta(days=1)
    return out
