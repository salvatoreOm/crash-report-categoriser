"""Builds report files for invented apps, so tests do not lean on the sample data."""

import itertools
import os
import tempfile
import unittest

from crashcat.store import Store
from crashcat.tracker import Tracker

_ids = itertools.count(1)

ANDROID_TAIL = ["android.os.Handler.dispatchMessage(Handler.java:106)", "android.os.Looper.loop(Looper.java:288)"]


def trace(error, *frames, tail=ANDROID_TAIL, cause=None):
    """`frames` are written innermost first, like a real stack trace."""
    lines = [error] + [f"\tat {frame}" for frame in [*frames, *tail]]
    return "\n".join(lines) + (f"\nCaused by: {cause}" if cause else "")


def report(stack, release="1.0.0", user="u_1", crashed="yes", id=None, time="2026-01-05T10:00:00Z",
           device="Pixel 8 (Android 15)"):
    lines = [f"=== report {id or f'r_{next(_ids):08x}'} ===", f"time: {time}", f"release: {release}"]
    if user:
        lines.append(f"user: {user}")
    lines += [f"device: {device}", f"crashed: {crashed}", "", stack, "", ""]
    return "\n".join(lines)


class TrackerTestCase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.db_path = os.path.join(folder.name, "state.db")
        self.open()
        self.addCleanup(lambda: self.store.close())
        self.weeks = 0

    def open(self):
        self.store = Store(self.db_path)
        self.tracker = Tracker(self.store)

    def write(self, content, name=None):
        self.weeks += 1
        path = os.path.join(self.folder, name or f"week{self.weeks}.txt")
        with open(path, "wb") as file:
            file.write(content if isinstance(content, bytes) else content.encode())
        return path

    def week(self, *reports):
        return self.tracker.ingest(self.write("".join(reports)))

    def issue_of(self, report_id):
        return self.store.db.execute(
            "SELECT issue_id FROM reports r JOIN fingerprints f ON f.id = fingerprint_id WHERE r.id = ?", (report_id,)
        ).fetchone()[0]

    def group(self, *stacks, releases=None):
        """Process one report per stack in one file and return their issue IDs."""
        releases = releases or ["1.0.0"] * len(stacks)
        first = next(_ids)
        names = [f"g{first}_{n}" for n in range(len(stacks))]
        self.week(*(report(s, id=n, release=r) for s, n, r in zip(stacks, names, releases)))
        return [self.issue_of(name) for name in names]

    def assertTogether(self, *stacks, releases=None):
        issues = self.group(*stacks, releases=releases)
        self.assertEqual(len(set(issues)), 1, issues)

    def assertApart(self, *stacks, releases=None):
        issues = self.group(*stacks, releases=releases)
        self.assertEqual(len(set(issues)), len(stacks), issues)
