#!/usr/bin/env python3
"""Scores the grouping against a labelled file (reports with an `issue_id` field).

    python3 scripts/evaluate.py LABELLED_FILE

The program itself never reads `issue_id`.
"""

import os
import sys
import tempfile
from collections import Counter, defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from crashcat.parser import Report, read_reports  # noqa: E402
from crashcat.store import Store  # noqa: E402
from crashcat.tracker import Tracker  # noqa: E402


def score(path: str) -> dict:
    """Compare predicted groups with labels, over every pair of reports."""
    labels = {r.id: r.fields["issue_id"] for r in read_reports(path) if isinstance(r, Report)}
    with tempfile.TemporaryDirectory() as folder:
        store = Store(os.path.join(folder, "evaluation.db"))
        Tracker(store).ingest(path)
        predicted = dict(
            store.db.execute("SELECT r.id, issue_id FROM reports r JOIN fingerprints f ON f.id = fingerprint_id")
        )
        store.close()

    together = Counter((predicted[r], labels[r]) for r in predicted)
    pairs = lambda counts: sum(n * (n - 1) // 2 for n in counts)  # noqa: E731
    correct = pairs(together.values())
    labels_in, issues_for = defaultdict(set), defaultdict(set)
    for issue, label in together:
        labels_in[issue].add(label)
        issues_for[label].add(issue)
    return {
        "reports": len(predicted),
        "precision": correct / pairs(Counter(predicted.values()).values()),
        "recall": correct / pairs(Counter(labels.values()).values()),
        "labelled issues": len(issues_for),
        "predicted issues": len(labels_in),
        "mixed": {issue: sorted(found) for issue, found in labels_in.items() if len(found) > 1},
        "split": {label: sorted(found) for label, found in issues_for.items() if len(found) > 1},
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    for name, value in score(sys.argv[1]).items():
        print(f"{name:17} {value:.4f}" if isinstance(value, float) else f"{name:17} {value}")
