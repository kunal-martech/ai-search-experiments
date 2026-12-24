"""Small statistics helpers (standard library only)."""
import math
import random

BOOTSTRAP_SEED = 20261225
BOOTSTRAP_ROUNDS = 2000
LEVEL = 0.95
BOOTSTRAP_MIN_PAGES = 10  # per arm; below this the Welch t-interval is used

# Two-sided 95% (0.975 quantile) Student t critical values by degrees of freedom.
_T975 = {1: 12.706, 2: 4.303, 3: 3.182, 4: 2.776, 5: 2.571, 6: 2.447, 7: 2.365, 8: 2.306, 9: 2.262,
         10: 2.228, 11: 2.201, 12: 2.179, 13: 2.160, 14: 2.145, 15: 2.131, 16: 2.120, 17: 2.110,
         18: 2.101, 19: 2.093, 20: 2.086, 21: 2.080, 22: 2.074, 23: 2.069, 24: 2.064, 25: 2.060,
         26: 2.056, 27: 2.052, 28: 2.048, 29: 2.045, 30: 2.042, 40: 2.021, 60: 2.000, 120: 1.980}
# Half-integer df below 10 (interpolating the integer table overstates them, e.g. df=1.5 gave 7.10).
_T975.update({1.5: 6.0167, 2.5: 3.5747, 3.5: 2.9401, 4.5: 2.6589, 5.5: 2.5019, 6.5: 2.4020,
              7.5: 2.3330, 8.5: 2.2826, 9.5: 2.2441})
_Z975 = 1.960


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


def t_quantile_975(df):
    """0.975 quantile of Student's t. Table lookup, linear interpolation in 1/df between entries."""
    if df < 1:
        df = 1.0
    if df in _T975:
        return _T975[df]
    keys = sorted(_T975)
    if df > keys[-1]:
        lo_k, lo_v, hi_k, hi_v = keys[-1], _T975[keys[-1]], None, _Z975
    else:
        lo_k = max(k for k in keys if k < df)
        hi_k = min(k for k in keys if k > df)
        lo_v, hi_v = _T975[lo_k], _T975[hi_k]
    inv_hi = 0.0 if hi_k is None else 1.0 / hi_k
    frac = (1.0 / lo_k - 1.0 / df) / (1.0 / lo_k - inv_hi)
    return lo_v + frac * (hi_v - lo_v)


def welch_did(treat_changes, control_changes, level=LEVEL):
    """Welch t-interval for mean(treat) - mean(control) on per-page changes."""
    if level != 0.95:
        raise ValueError("only the 95% level is supported")
    nt, nc = len(treat_changes), len(control_changes)
    if nt < 2 or nc < 2:
        raise ValueError("need at least 2 pages per arm")
    vt = sum((x - mean(treat_changes)) ** 2 for x in treat_changes) / (nt - 1)
    vc = sum((x - mean(control_changes)) ** 2 for x in control_changes) / (nc - 1)
    a, b = vt / nt, vc / nc
    d = did(treat_changes, control_changes)
    if a + b == 0:
        return d, d
    df = (a + b) ** 2 / ((a * a) / (nt - 1) + (b * b) / (nc - 1))
    half = t_quantile_975(df) * math.sqrt(a + b)
    return d - half, d + half


def did_interval(treat_changes, control_changes, seed=BOOTSTRAP_SEED, rounds=BOOTSTRAP_ROUNDS,
                 level=LEVEL):
    """95% interval for the lift. Below BOOTSTRAP_MIN_PAGES pages in an arm: Welch t-interval.
    At or above it: the wider of the seeded bootstrap and the Welch interval."""
    w = welch_did(treat_changes, control_changes, level)
    if min(len(treat_changes), len(control_changes)) < BOOTSTRAP_MIN_PAGES:
        return w
    b = bootstrap_did(treat_changes, control_changes, seed=seed, rounds=rounds, level=level)
    return min(b[0], w[0]), max(b[1], w[1])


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
