"""Random assignment of candidate pages to treatment and control."""
import math
import random

from .store import ExpError, check_page, page_key


def assign(pages, seed, treatment_share=0.5):
    """Deterministic split. Pages are sorted first, so input order never matters."""
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise ExpError("seed must be a whole number")
    if not 0 < treatment_share < 1:
        raise ExpError("treatment share must be between 0 and 1")
    clean = [check_page(p) for p in pages]
    keys = [page_key(p) for p in clean]
    if len(set(keys)) != len(keys):
        raise ExpError("duplicate pages in the candidate list")
    if len(clean) < 2:
        raise ExpError("need at least 2 candidate pages")
    ordered = sorted(clean)
    rng = random.Random(seed)
    rng.shuffle(ordered)
    k = int(math.floor(len(ordered) * treatment_share + 0.5))
    k = min(max(k, 1), len(ordered) - 1)
    return sorted(ordered[:k]), sorted(ordered[k:])
