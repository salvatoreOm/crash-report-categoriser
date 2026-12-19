#!/usr/bin/env python3
"""Reproduces the measurements quoted in DESIGN.md.

    python3 scripts/experiments.py LABELLED_FILE WEEK1 WEEK2 ...

1. Scores simpler grouping methods on the labelled file.
2. Switches off parts of this program and counts issues over all weeks.
3. Checks how much the ranking depends on the weight of caught errors.
4. Times processing.
"""

import os
import sys
import tempfile
import time
from collections import Counter
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from crashcat import fingerprint as fp, linker, tracker as tracker_module  # noqa: E402
from crashcat.parser import Report, read_reports  # noqa: E402
from crashcat.stacktrace import parse_trace  # noqa: E402
from crashcat.store import Store  # noqa: E402
from crashcat.tracker import Tracker  # noqa: E402
from scripts.evaluate import score  # noqa: E402


def simple_methods(prefix):
    def top_app_frame(trace):
        for exception in parse_trace(trace):
            for frame in exception.frames:
                if frame.cls.startswith(prefix):
                    return frame
        return None

    return {
        "whole trace text": lambda t: t,
        "outer type + top frame": lambda t: (parse_trace(t)[0].type, parse_trace(t)[0].frames[0]),
        "outer type + message words": lambda t: (parse_trace(t)[0].type, fp.message_words(parse_trace(t)[0].message)),
        "outer type + first app frame": lambda t: (parse_trace(t)[0].type, top_app_frame(t)),
        "root type + first app frame": lambda t: (parse_trace(t)[-1].type, top_app_frame(t)),
    }


def pair_scores(groups, labels):
    pairs = lambda values: sum(n * (n - 1) // 2 for n in Counter(values).values())  # noqa: E731
    both = pairs(zip(groups, labels))
    return both / max(1, pairs(groups)), both / pairs(labels)


def count_issues(weeks):
    with tempfile.TemporaryDirectory() as folder:
        store = Store(os.path.join(folder, "experiment.db"))
        tracker = Tracker(store)
        for week in weeks:
            tracker.ingest(week)
        issues = tracker.issues()
        store.close()
    return issues


def without_rules(*names):
    return mock.patch.object(linker, "RULES", [r for r in linker.RULES if r[0].__name__ not in names])


def main(labelled, *weeks):
    reports = [r for r in read_reports(labelled) if isinstance(r, Report)]
    labels = [r.fields["issue_id"] for r in reports]
    prefix = fp.detect_app_prefix(r.trace for r in reports)

    print(f"1. Labelled file ({len(reports)} reports, {len(set(labels))} issues)")
    for name, method in simple_methods(prefix).items():
        groups = [method(r.trace) for r in reports]
        precision, recall = pair_scores(groups, labels)
        print(f"   {name:32} precision {precision:.3f}  recall {recall:.3f}  groups {len(set(groups))}")
    switches = {
        "this program": mock.patch.object(linker, "RULES", linker.RULES),
        "  without skipping helpers": mock.patch.object(fp, "_is_helper", lambda frame: False),
        "  without the resource rule": without_rules("_same_resource_path"),
    }
    for name, switch in switches.items():
        with switch:
            result = score(labelled)
        print(f"   {name:32} precision {result['precision']:.3f}  recall {result['recall']:.3f}  groups {result['predicted issues']}")

    print(f"\n2. Issues after {len(weeks)} weeks")
    handoff = [rule.__name__ for rule, needs_handoff in linker.RULES if needs_handoff]
    print(f"   this program                     {len(count_issues(weeks))}")
    with without_rules(*handoff):
        print(f"   without the handoff rules        {len(count_issues(weeks))}")
    with mock.patch.object(linker.Linker, "_is_handoff", lambda self, a, b: True):
        print(f"   handoff rules at any time        {len(count_issues(weeks))}")

    print("\n3. Top 10 for other weights of a caught error, compared with the default")
    issues = count_issues(weeks)
    top = {i.id for i in issues[:10]}
    for weight in (0.1, 0.25, 0.5, 1.0):
        with mock.patch.object(tracker_module, "CAUGHT_WEIGHT", weight):
            other = {i.id for i in sorted(issues, key=lambda i: -i.impact)[:10]}
        print(f"   weight {weight:<5} {len(top & other)} of 10 in common")

    start = time.perf_counter()
    count_issues(weeks)
    total = sum(1 for week in weeks for _ in read_reports(week))
    print(f"\n4. {total} reports in {time.perf_counter() - start:.1f} s")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    main(*sys.argv[1:])
