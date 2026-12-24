"""Small statistics helpers (standard library only)."""
import random

BOOTSTRAP_SEED = 20261225
BOOTSTRAP_ROUNDS = 2000
LEVEL = 0.95


def mean(xs):
    xs = list(xs)
    if not xs:
        raise ValueError("mean of empty list")
    return sum(xs) / len(xs)


def did(treat_changes, control_changes):
    """Difference in differences from per-page changes (after minus before)."""
    return mean(treat_changes) - mean(control_changes)


def percentile_interval(values, level=LEVEL):
    s = sorted(values)
    b = len(s)
    a = (1 - level) / 2
    lo = s[int(a * b)]
    hi = s[min(b - 1, int((1 - a) * b) - 1)]
    return lo, hi


def bootstrap_did(treat_changes, control_changes, seed=BOOTSTRAP_SEED, rounds=BOOTSTRAP_ROUNDS,
                  level=LEVEL):
    """Percentile bootstrap over pages: resample each arm's pages with replacement."""
    if len(treat_changes) < 2 or len(control_changes) < 2:
        raise ValueError("need at least 2 pages per arm to bootstrap")
    rng = random.Random(seed)
    t = list(treat_changes)
    c = list(control_changes)
    nt, nc = len(t), len(c)
    out = []
    for _ in range(rounds):
        mt = sum(rng.choices(t, k=nt)) / nt
        mc = sum(rng.choices(c, k=nc)) / nc
        out.append(mt - mc)
    return percentile_interval(out, level)


def slope(xs, ys):
    """Least-squares slope of ys on xs. Returns None if fewer than 3 points or no spread in xs."""
    n = len(xs)
    if n < 3:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return None
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / sxx
