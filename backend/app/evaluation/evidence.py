"""Every claim in an evaluation must be backed by words the candidate actually said. This is the check."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

_NORM = re.compile(r"[^\w\s]", re.UNICODE)


def norm(text: str) -> list[str]:
    return _NORM.sub(" ", text.lower()).split()


def quote_support(quote: str, source: str) -> float:
    """1.0 for a verbatim match; otherwise the best fuzzy overlap over word windows (STT-tolerant)."""
    q, s = norm(quote), norm(source)
    if len(q) < 3 or not s:
        return 0.0
    qs, ss = " ".join(q), " ".join(s)
    if qs in ss:
        return 1.0
    best, n = 0.0, len(q)
    for w in {max(1, n - 2), n, n + 2}:
        for i in range(0, max(1, len(s) - w + 1)):
            r = SequenceMatcher(None, q, s[i:i + w]).ratio()
            if r > best:
                best = r
    return best


VERIFIED = 0.85
