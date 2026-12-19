"""SQLite storage. One database file holds everything the program remembers."""

import os
import sqlite3
from typing import Dict, Iterable, List, Optional, Tuple

from crashcat.fingerprint import Fingerprint
from crashcat.parser import Report

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS files (
    id INTEGER PRIMARY KEY,          -- position in the order files were processed
    name TEXT NOT NULL,
    digest TEXT NOT NULL,
    added INTEGER NOT NULL DEFAULT 0,
    duplicates INTEGER NOT NULL DEFAULT 0,
    invalid INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS issues (id INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS fingerprints (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    facts TEXT NOT NULL,
    issue_id INTEGER REFERENCES issues(id),
    reason TEXT NOT NULL DEFAULT ''  -- why it was put in that issue
);
CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY,             -- the primary key is what rejects duplicates
    file_id INTEGER NOT NULL REFERENCES files(id),
    fingerprint_id INTEGER NOT NULL REFERENCES fingerprints(id),
    time TEXT NOT NULL,
    release TEXT NOT NULL,
    user TEXT,
    device TEXT NOT NULL,
    crashed INTEGER NOT NULL,
    trace TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reports_by_fingerprint ON reports (fingerprint_id, file_id, release);
CREATE INDEX IF NOT EXISTS reports_by_file ON reports (file_id);
"""


class Store:
    def __init__(self, path: str):
        self.path = path
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        self.db.close()

    @staticmethod
    def delete(path: str) -> None:
        for suffix in ("", "-journal", "-wal", "-shm"):
            if os.path.exists(path + suffix):
                os.remove(path + suffix)

    # Writing. Callers wrap these in `with store.db:` to make a file atomic.

    def add_file(self, name: str, digest: str) -> int:
        return self.db.execute("INSERT INTO files (name, digest) VALUES (?, ?)", (name, digest)).lastrowid

    def remove_file(self, file_id: int) -> None:
        self.db.execute("DELETE FROM files WHERE id = ?", (file_id,))

    def set_file_counts(self, file_id: int, added: int, duplicates: int, invalid: int) -> None:
        self.db.execute(
            "UPDATE files SET added = ?, duplicates = ?, invalid = ? WHERE id = ?",
            (added, duplicates, invalid, file_id),
        )

    def has_report(self, report_id: str) -> bool:
        return self.db.execute("SELECT 1 FROM reports WHERE id = ?", (report_id,)).fetchone() is not None

    def add_report(self, report: Report, file_id: int, fingerprint_id: int) -> None:
        self.db.execute(
            "INSERT INTO reports VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (report.id, file_id, fingerprint_id, report.time, report.release,
             report.user, report.device, report.crashed, report.trace),
        )

    def add_fingerprint(self, fingerprint: Fingerprint) -> int:
        return self.db.execute(
            "INSERT INTO fingerprints (key, facts) VALUES (?, ?)", (fingerprint.key, fingerprint.to_json())
        ).lastrowid

    def add_issue(self) -> int:
        return self.db.execute("INSERT INTO issues DEFAULT VALUES").lastrowid

    def assign(self, fingerprint_id: int, issue_id: int, reason: str) -> None:
        self.db.execute(
            "UPDATE fingerprints SET issue_id = ?, reason = ? WHERE id = ?", (issue_id, reason, fingerprint_id)
        )

    def set_setting(self, name: str, value: str) -> None:
        self.db.execute("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, value))

    # Reading.

    def setting(self, name: str) -> Optional[str]:
        row = self.db.execute("SELECT value FROM settings WHERE name = ?", (name,)).fetchone()
        return row["value"] if row else None

    def files(self) -> List[sqlite3.Row]:
        return self.db.execute("SELECT * FROM files ORDER BY id").fetchall()

    def has_digest(self, digest: str) -> bool:
        return self.db.execute("SELECT 1 FROM files WHERE digest = ?", (digest,)).fetchone() is not None

    def fingerprint_ids(self) -> Dict[str, int]:
        return {row["key"]: row["id"] for row in self.db.execute("SELECT key, id FROM fingerprints")}

    def fingerprints(self) -> List[sqlite3.Row]:
        return self.db.execute("SELECT * FROM fingerprints ORDER BY id").fetchall()

    def fingerprint_releases(self) -> Iterable[Tuple[int, str, int]]:
        """(fingerprint ID, release, number of reports) for everything stored."""
        return self.db.execute(
            "SELECT fingerprint_id, release, COUNT(*) FROM reports GROUP BY fingerprint_id, release"
        )

    def issue_totals(self) -> List[sqlite3.Row]:
        return self.db.execute(
            """SELECT issue_id, COUNT(*) AS reports, COUNT(DISTINCT user) AS users,
                      MIN(time) AS first_seen, MAX(time) AS last_seen,
                      GROUP_CONCAT(DISTINCT file_id) AS file_ids
               FROM reports JOIN fingerprints ON fingerprints.id = fingerprint_id
               GROUP BY issue_id"""
        ).fetchall()

    def issue_releases(self) -> Iterable[Tuple[int, str]]:
        return self.db.execute(
            """SELECT DISTINCT issue_id, release
               FROM reports JOIN fingerprints ON fingerprints.id = fingerprint_id"""
        )

    def impact(self, file_id: int) -> List[sqlite3.Row]:
        """Per issue, the people in one file who crashed or only saw a caught error.

        A report with no user ID counts as one person per device model, which is
        the fewest people it can be: a single phone can send hundreds of reports.
        """
        return self.db.execute(
            """SELECT issue_id, SUM(crashed) AS crashed, SUM(1 - crashed) AS caught
               FROM (SELECT issue_id, MAX(crashed) AS crashed
                     FROM reports JOIN fingerprints ON fingerprints.id = fingerprint_id
                     WHERE file_id = ?
                     GROUP BY issue_id, user, CASE WHEN user IS NULL THEN device END)
               GROUP BY issue_id""",
            (file_id,),
        ).fetchall()

    def example(self, issue_id: int) -> sqlite3.Row:
        """The newest report of the form that dominates the issue's latest file."""
        return self.db.execute(
            """WITH mine AS (SELECT reports.* FROM reports
                             JOIN fingerprints ON fingerprints.id = fingerprint_id
                             WHERE issue_id = :issue),
                    recent AS (SELECT * FROM mine WHERE file_id = (SELECT MAX(file_id) FROM mine))
               SELECT * FROM recent
               WHERE fingerprint_id = (SELECT fingerprint_id FROM recent GROUP BY fingerprint_id
                                       ORDER BY COUNT(*) DESC, fingerprint_id LIMIT 1)
               ORDER BY time DESC, id LIMIT 1""",
            {"issue": issue_id},
        ).fetchone()

    def reports(self, issue_id: int) -> Iterable[sqlite3.Row]:
        return self.db.execute(
            """SELECT reports.*, files.name AS file_name FROM reports
               JOIN fingerprints ON fingerprints.id = fingerprint_id
               JOIN files ON files.id = file_id
               WHERE issue_id = ? ORDER BY time, reports.id""",
            (issue_id,),
        )

    def issue_fingerprints(self, issue_id: int) -> List[sqlite3.Row]:
        return self.db.execute(
            """SELECT fingerprints.*, COUNT(*) AS reports, GROUP_CONCAT(DISTINCT release) AS releases
               FROM fingerprints JOIN reports ON fingerprints.id = fingerprint_id
               WHERE issue_id = ? GROUP BY fingerprints.id ORDER BY fingerprints.id""",
            (issue_id,),
        ).fetchall()
