"""Processes weekly files and answers questions about the resulting issues."""

import hashlib
import os
from collections import Counter
from dataclasses import dataclass
from itertools import islice
from typing import Dict, List, Optional

from crashcat.fingerprint import PACKAGE, Fingerprint, blamed_frame, detect_app_prefix, find_root, fingerprint
from crashcat.linker import Linker
from crashcat.parser import Report, read_reports
from crashcat.releases import release_key
from crashcat.stacktrace import parse_trace
from crashcat.store import Store
from crashcat.vocabulary import simple_name

# A caught error annoys; a crash throws the person out of the app.
CAUGHT_WEIGHT = 0.25
PREFIX_SAMPLE = 2000  # reports read to learn the app's package name


@dataclass
class FileSummary:
    name: str
    added: int
    duplicates: int
    invalid: int
    invalid_reasons: Dict[str, int]
    new_issues: int
    repeated: bool  # byte-for-byte the same as a file already processed


@dataclass
class Issue:
    id: int
    title: str
    status: str
    reports: int
    users: int
    first_seen: str
    last_seen: str
    releases: List[str]
    people_crashed: int  # in the latest file
    people_caught: int  # in the latest file, saw only caught errors

    @property
    def impact(self) -> float:
        return self.people_crashed + CAUGHT_WEIGHT * self.people_caught


class Tracker:
    def __init__(self, store: Store):
        self.store = store

    def ingest(self, path: str) -> FileSummary:
        """Add one weekly file. Either all of it is stored or, on an error, none."""
        digest = _digest(path)
        repeated = self.store.has_digest(digest)
        added = duplicates = 0
        invalid: Counter = Counter()

        with self.store.db:
            prefix = self._app_prefix(path)
            file_id = self.store.add_file(os.path.basename(path), digest)
            fingerprint_ids = self.store.fingerprint_ids()
            for report in read_reports(path):
                if not isinstance(report, Report):
                    invalid[report.reason] += 1
                elif self.store.has_report(report.id):
                    duplicates += 1
                else:
                    facts = fingerprint(report.trace, prefix)
                    key = facts.key
                    if key not in fingerprint_ids:
                        fingerprint_ids[key] = self.store.add_fingerprint(facts)
                    self.store.add_report(report, file_id, fingerprint_ids[key])
                    added += 1
            new_issues = self._link_new_fingerprints()
            if repeated:
                # Importing the same file twice by accident is not a new week.
                self.store.remove_file(file_id)
            else:
                self.store.set_file_counts(file_id, added, duplicates, sum(invalid.values()))

        return FileSummary(
            os.path.basename(path), added, duplicates, sum(invalid.values()), dict(invalid), new_issues, repeated
        )

    def issues(self) -> List[Issue]:
        """Every issue, most important first."""
        files = self.store.files()
        if not files:
            return []
        latest = files[-1]["id"]
        releases: Dict[int, List[str]] = {}
        for issue_id, release in self.store.issue_releases():
            releases.setdefault(issue_id, []).append(release)
        impact = {row["issue_id"]: row for row in self.store.impact(latest)}

        issues = []
        for row in self.store.issue_totals():
            now = impact.get(row["issue_id"])
            issues.append(
                Issue(
                    id=row["issue_id"],
                    title=make_title(self.store.example(row["issue_id"])["trace"], self._stored_prefix()),
                    status=issue_status({int(f) for f in row["file_ids"].split(",")}, latest),
                    reports=row["reports"],
                    users=row["users"],
                    first_seen=row["first_seen"],
                    last_seen=row["last_seen"],
                    releases=sorted(releases[row["issue_id"]], key=release_key),
                    people_crashed=now["crashed"] if now else 0,
                    people_caught=now["caught"] if now else 0,
                )
            )
        return sorted(issues, key=lambda i: (-i.impact, -i.users, -i.reports, i.id))

    def issue(self, issue_id: int) -> Optional[Issue]:
        return next((issue for issue in self.issues() if issue.id == issue_id), None)

    def _stored_prefix(self) -> str:
        return self.store.setting("app_prefix") or ""

    def _app_prefix(self, path: str) -> str:
        """Learn the app's package from the first file, then keep it.

        Changing it later would change fingerprints and so break issue identity.
        """
        prefix = self._stored_prefix()
        if not prefix:
            valid = (r for r in read_reports(path) if isinstance(r, Report))
            prefix = detect_app_prefix(r.trace for r in islice(valid, PREFIX_SAMPLE))
            if prefix:
                self.store.set_setting("app_prefix", prefix)
        return prefix

    def _link_new_fingerprints(self) -> int:
        """Give every fingerprint without an issue an existing or new one."""
        linker = Linker()
        waiting = {}
        facts = {}
        for row in self.store.fingerprints():
            facts[row["id"]] = Fingerprint.from_json(row["facts"])
            if row["issue_id"] is None:
                waiting[row["id"]] = facts[row["id"]]
            else:
                linker.add(facts[row["id"]], row["issue_id"])

        volume: Counter = Counter()
        first_release: Dict[int, tuple] = {}
        for fingerprint_id, release, count in self.store.fingerprint_releases():
            linker.saw_release(facts[fingerprint_id], release)
            volume[fingerprint_id] += count
            key = release_key(release)
            first_release[fingerprint_id] = min(first_release.get(fingerprint_id, key), key)

        created = 0
        # Oldest release first, so an issue exists before its renamed form is linked.
        for fingerprint_id in sorted(waiting, key=lambda i: (first_release[i], -volume[i], i)):
            link = linker.find(waiting[fingerprint_id])
            if link:
                issue_id, reason = link.issue_id, link.reason
            else:
                issue_id, reason = self.store.add_issue(), "First seen"
                created += 1
            self.store.assign(fingerprint_id, issue_id, reason)
            linker.add(waiting[fingerprint_id], issue_id)
        return created


def issue_status(file_ids: set, latest: int) -> str:
    if latest not in file_ids:
        return "quiet"
    if file_ids == {latest}:
        return "new"
    return "ongoing" if latest - 1 in file_ids else "back"


def make_title(trace: str, app_prefix: str = "") -> str:
    """For example `NullPointerException in FeedAdapter.bindAuthor: Attempt to ...`."""
    root = find_root(parse_trace(trace), app_prefix)
    frame = blamed_frame(trace, app_prefix) or (root.frames[0] if root.frames else None)
    title = simple_name(root.type)
    if frame:
        title += f" in {frame.label}"
    message = PACKAGE.sub("", root.message.split("\n", 1)[0])
    return f"{title}: {message}" if message else title


def _digest(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for chunk in iter(lambda: file.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()
