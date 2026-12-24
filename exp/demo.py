"""Seeded synthetic demos. Everything here is made up: brand, pages, numbers."""
import datetime as dt
import math
import random

from . import store
from .assign import assign

BRAND = "Brightwell Cycles"
PAGES = ["https://example.com/guides/" + s for s in (
    "choosing-a-commuter-bike", "bike-size-chart", "winter-cycling-clothes", "how-to-fix-a-flat",
    "e-bike-battery-care", "best-bike-locks", "child-bike-seats", "chain-maintenance",
    "cargo-bike-basics", "bike-fit-basics", "tyre-pressure-guide", "pannier-buying-guide")]
START = dt.date(2026, 10, 1)
PRE_DAYS = 28
POST_DAYS = 28


def _poisson_ish(rng, lam):
    return max(0, int(round(rng.gauss(lam, math.sqrt(lam)))))


def generate(effect, seed, n_per_day=8, page_trend_sd=0.0006, per_arm=6):
    """Return (treatment, control, rows). `effect` is the true added mention rate in treatment
    pages after the start date; citation_rate gets half of it; crawler hits get none."""
    rng = random.Random(seed)
    t, c = assign(PAGES[:2 * per_arm], seed=seed)
    base = {p: rng.uniform(0.15, 0.35) for p in t + c}
    trend = {p: rng.gauss(0, page_trend_sd) for p in t + c}
    crawl = {p: rng.uniform(12, 25) for p in t + c}
    rows = []
    for i in range(-PRE_DAYS, POST_DAYS):
        day = START + dt.timedelta(days=i)
        shock = rng.gauss(0, 0.02)  # shared by all pages, so it cancels in the comparison
        for p in t + c:
            lift = effect if (p in t and i >= 0) else 0.0
            pm = min(0.95, max(0.02, base[p] + trend[p] * i + shock + lift))
            pc = min(0.95, max(0.01, base[p] * 0.5 + trend[p] * i + shock / 2 + lift / 2))
            men = sum(1 for _ in range(n_per_day) if rng.random() < pm)
            cit = sum(1 for _ in range(n_per_day) if rng.random() < pc)
            rows.append((day, p, "mention_rate", men / n_per_day, float(n_per_day)))
            rows.append((day, p, "citation_rate", cit / n_per_day, float(n_per_day)))
            rows.append((day, p, "ai_crawler_hits", float(_poisson_ish(rng, crawl[p])), None))
    return t, c, rows


SPECS = {
    "effect": dict(slug="demo-faq-llms-txt", effect=0.12, seed=1, n_per_day=8, per_arm=6, trend_sd=0.0006,
                   hypothesis="Adding an FAQ section and an llms.txt file to guide pages makes AI assistants "
                              "mention Brightwell Cycles more often when asked about those topics."),
    "null": dict(slug="demo-null-faq-llms-txt", effect=0.0, seed=1, n_per_day=8, per_arm=6, trend_sd=0.0006,
                 hypothesis="Adding an FAQ section and an llms.txt file to guide pages makes AI assistants "
                            "mention Brightwell Cycles more often when asked about those topics."),
}


def build(root, which):
    """Create one demo experiment under root, lock it, import data. Returns the slug."""
    spec = SPECS[which]
    t, c, rows = generate(spec["effect"], spec["seed"], n_per_day=spec["n_per_day"], per_arm=spec["per_arm"],
                           page_trend_sd=spec["trend_sd"])
    lock_day = START - dt.timedelta(days=PRE_DAYS + 1)
    exp = store.make_experiment(
        spec["slug"], spec["hypothesis"], "mention_rate",
        "Add a 5-question FAQ section to each treatment page and publish an llms.txt listing them. "
        "Control pages stay unchanged.",
        START.isoformat(), mde=0.10, threshold=0.08, guardrails=["ai_crawler_hits"],
        treatment=t, control=c, min_run_days=28, synthetic=True, created=lock_day)
    store.save_experiment(root, exp)
    store.lock_experiment(root, spec["slug"], on=lock_day)
    store.save_observations(root, spec["slug"], rows)
    return spec["slug"]
