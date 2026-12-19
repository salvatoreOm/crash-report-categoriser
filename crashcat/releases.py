"""Ordering of release names."""

import re
from typing import Tuple


def release_key(release: str) -> Tuple:
    """Sort numerically, so 4.10.0 follows 4.9.0, and 4.1.0-beta precedes 4.1.0."""
    number, _, suffix = release.lstrip("vV").partition("-")
    parts = [int(p) if p.isdigit() else 0 for p in re.split(r"[.+_ ]", number)]
    while parts and parts[-1] == 0:
        parts.pop()
    return tuple(parts), suffix == "", suffix
