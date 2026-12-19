"""Statuses, stable IDs, statistics, ranking and saved state."""

import contextlib
import io

from crashcat.cli import main
from crashcat.store import Store
from tests.helpers import TrackerTestCase, report, trace

NAN = trace("java.lang.IllegalArgumentException: Cannot round NaN value.", "kotlin.math.MathKt.roundToInt(Math.kt:1)", "com.example.Chart.drawAverage(Chart.kt:102)")
TIMEOUT = trace("java.net.SocketTimeoutException: timeout", "com.example.SyncApi.push(SyncApi.kt:88)")


class Lifecycle(TrackerTestCase):
    def statuses(self):
        return {issue.id: issue.status for issue in self.tracker.issues()}

    def only_issue(self):
        (issue,) = self.tracker.issues()
        return issue

    def test_example_from_the_assignment(self):
        self.week(report(NAN))
        self.assertEqual(self.statuses(), {1: "new"})
        self.week(report(NAN), report(TIMEOUT))
        self.assertEqual(self.statuses(), {1: "ongoing", 2: "new"})
        self.week(report(TIMEOUT))
        self.assertEqual(self.statuses(), {1: "quiet", 2: "ongoing"})
        self.week(report(NAN))
        self.assertEqual(self.statuses(), {1: "back", 2: "quiet"})

    def test_state_survives_a_restart(self):
        self.week(report(NAN, id="r_1"))
        self.store.close()
        self.open()
        summary = self.week(report(NAN, id="r_1"), report(NAN, id="r_2"))
        self.assertEqual((summary.added, summary.duplicates), (1, 1))
        self.assertEqual(self.statuses(), {1: "ongoing"})

    def test_duplicates_do_not_count_towards_anything(self):
        self.week(report(NAN, id="r_1"), report(NAN, id="r_1"), report(TIMEOUT))
        summary = self.week(report(NAN, id="r_1"), report(TIMEOUT))
        self.assertEqual((summary.added, summary.duplicates), (1, 1))
        self.assertEqual(self.statuses(), {1: "quiet", 2: "ongoing"})

    def test_invalid_copy_does_not_use_up_the_id(self):
        cut = report(NAN, id="r_1")[:50] + "\n"
        summary = self.week(cut, report(NAN, id="r_1"), cut)
        self.assertEqual((summary.added, summary.duplicates, summary.invalid), (1, 0, 2))

    def test_processing_the_same_file_again_changes_nothing(self):
        self.week(report(NAN))
        path = self.write(report(NAN) + report(TIMEOUT))
        self.tracker.ingest(path)
        before = self.tracker.issues()
        summary = self.tracker.ingest(path)
        self.assertEqual((summary.added, summary.duplicates, summary.repeated), (0, 2, True))
        self.assertEqual(self.tracker.issues(), before)

    def test_statistics_are_cumulative(self):
        self.week(report(NAN, user="u_1", time="2026-01-07T00:00:00Z", release="1.10.0"), report(NAN, user=None))
        self.week(report(NAN, user="u_1", time="2026-01-02T00:00:00Z", release="1.9.0"), report(NAN, user="u_2"))
        issue = self.only_issue()
        self.assertEqual((issue.reports, issue.users), (4, 2))
        self.assertEqual((issue.first_seen, issue.last_seen), ("2026-01-02T00:00:00Z", "2026-01-07T00:00:00Z"))
        self.assertEqual(issue.releases, ["1.0.0", "1.9.0", "1.10.0"])

    def test_a_failure_part_way_through_stores_nothing(self):
        self.week(report(NAN))
        self.tracker._link_new_fingerprints = lambda: 1 / 0
        with self.assertRaises(ZeroDivisionError):
            self.week(report(TIMEOUT))
        self.assertEqual(self.statuses(), {1: "new"})


class Ranking(TrackerTestCase):
    def order(self):
        return [issue.title.split(" ")[0] for issue in self.tracker.issues()]

    def test_many_people_outrank_one_noisy_phone(self):
        noisy = [report(NAN, user=None if n % 9 else "u_1") for n in range(200)]
        self.week(*noisy, *(report(TIMEOUT, user=f"u_{n}") for n in range(3)))
        self.assertEqual(self.order(), ["SocketTimeoutException", "IllegalArgumentException"])

    def test_crashes_outrank_caught_errors_for_equal_people(self):
        self.week(*(report(s, user=f"u_{n}", crashed=c) for n in range(5) for s, c in ((TIMEOUT, "no"), (NAN, "yes"))))
        self.assertEqual(self.order(), ["IllegalArgumentException", "SocketTimeoutException"])

    def test_this_week_outranks_history(self):
        self.week(*(report(NAN, user=f"u_{n}") for n in range(50)))
        self.week(report(TIMEOUT))
        self.assertEqual(self.order(), ["SocketTimeoutException", "IllegalArgumentException"])


class CommandLine(TrackerTestCase):
    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(["--db", self.db_path, *args])
        return code, out.getvalue()

    def test_everything_required_is_shown(self):
        path = self.write(report(NAN, id="r_a") + report(NAN, id="r_b", user=None) + "=== report ===\n")
        _, output = self.run_cli("ingest", path)
        self.assertIn("Added to issues: 2   Duplicates: 0   Invalid: 1", output)
        self.assertIn("IllegalArgumentException in Chart.drawAverage: Cannot round NaN value.", output)
        _, output = self.run_cli("show", "ISS-1")
        for expected in ("new", "Reports:       2", "Users:         1", "2026-01-05T10:00:00Z", "1.0.0", "Chart.kt:102"):
            self.assertIn(expected, output)
        _, output = self.run_cli("reports", "1")
        self.assertTrue("r_a" in output and "r_b" in output)

    def test_reset_starts_from_scratch(self):
        path = self.write(report(NAN))
        self.run_cli("ingest", path)
        self.store.close()
        self.run_cli("reset")
        _, output = self.run_cli("ingest", path)
        self.assertIn("Added to issues: 1   Duplicates: 0", output)
        self.assertIn("1 new", output)
        self.store = Store(self.db_path)

    def test_errors_are_reported_without_a_traceback(self):
        self.assertEqual(self.run_cli("show", "5")[0], 1)
        self.assertEqual(self.run_cli("ingest", "/no/such/file")[0], 1)
