import random
import unittest

from crashcat.parser import InvalidReport, Report, parse_reports
from crashcat.stacktrace import parse_trace
from tests.helpers import TrackerTestCase, report, trace

STACK = trace("java.lang.IllegalStateException: boom", "io.harbour.App.run(App.kt:1)")
GOOD = report(STACK, id="r_1")


def parse(text):
    return list(parse_reports(text.splitlines(keepends=True)))


class Validity(unittest.TestCase):
    def assertInvalid(self, text, reason):
        self.assertEqual(parse(text), [InvalidReport(reason)])

    def test_valid_report(self):
        (found,) = parse(GOOD)
        self.assertEqual((found.id, found.release, found.user, found.crashed), ("r_1", "1.0.0", "u_1", True))
        self.assertEqual(found.trace, STACK)

    def test_user_may_be_missing_or_empty(self):
        for text in (GOOD.replace("user: u_1\n", ""), GOOD.replace("u_1", "")):
            self.assertIsNone(parse(text)[0].user)

    def test_every_other_field_is_required(self):
        self.assertInvalid(GOOD.replace("r_1 ", ""), "missing report ID")
        self.assertInvalid(GOOD.replace("time:", "tme:"), "missing or bad time")
        self.assertInvalid(GOOD.replace("release: 1.0.0\n", ""), "missing release")
        self.assertInvalid(GOOD.replace("device: Pixel 8 (Android 15)", "device:"), "missing device")
        self.assertInvalid(GOOD.replace("crashed: yes", "crashed: maybe"), "missing or bad crashed")
        self.assertInvalid(GOOD.replace(STACK, "<html>502 Bad Gateway</html>"), "missing stack trace")

    def test_impossible_times(self):
        for time in ("yesterday", "2026-13-45T99:00:00Z", "2026-01-05", "2026-01-05T10:0"):
            self.assertInvalid(GOOD.replace("2026-01-05T10:00:00Z", time), "missing or bad time")

    def test_time_zones_are_converted_to_utc(self):
        self.assertEqual(parse(GOOD.replace("10:00:00Z", "10:00:00.250+05:30"))[0].time, "2026-01-05T04:30:00Z")

    def test_windows_line_endings(self):
        self.assertIsInstance(parse(GOOD.replace("\n", "\r\n"))[0], Report)

    def test_report_cut_off_by_the_next_one(self):
        found = parse(GOOD[:60] + "\n" + GOOD)
        self.assertEqual([type(r) for r in found], [InvalidReport, Report])

    def test_report_with_lost_header_does_not_join_the_previous_one(self):
        found = parse(GOOD + GOOD.split("\n", 1)[1])
        self.assertEqual(found, [parse(GOOD)[0], InvalidReport("missing report ID")])


class Traces(unittest.TestCase):
    def test_elided_frames_are_restored_from_the_enclosing_exception(self):
        outer, root = parse_trace(
            "a.Outer: x\n\tat p.A.a(A.kt:1)\n\tat p.B.b(B.kt:1)\n\tat p.C.c(C.kt:1)\nCaused by: a.Root\n\tat p.D.d(D.kt:1)\n\t... 2 more"
        )
        self.assertEqual([f.label for f in root.frames], ["D.d", "B.b", "C.c"])

    def test_suppressed_exceptions_are_ignored(self):
        (only,) = parse_trace("a.Main\n\tat p.A.a(A.kt:1)\n\tSuppressed: a.Other: no\n\t\tat p.Z.z(Z.kt:1)\n\t\t... 1 more")
        self.assertEqual([f.label for f in only.frames], ["A.a"])

    def test_compiler_generated_names(self):
        for raw, label in {
            "p.Model$onSave$1.invokeSuspend": "Model.onSave",
            "p.ListKt$TagList$1$1.invoke": "ListKt.TagList",
            "p.Type$Companion.parse": "Type.parse",
            "p.Screen.onCreate$lambda$3": "Screen.onCreate",
            "p.Screen.access$reload": "Screen.reload",
            "p.Screen$1.onClick": "Screen.onClick",
            "java.base/p.List$Node.get": "List$Node.get",
        }.items():
            self.assertEqual(parse_trace(f"a.E\n\tat {raw}(X.kt:1)")[0].frames[0].label, label)


class Damage(TrackerTestCase):
    def test_random_damage_never_crashes_and_every_report_is_accounted_for(self):
        rng = random.Random(7)
        for _ in range(60):
            data = bytearray("".join(report(STACK) for _ in range(20)).encode())
            for _ in range(rng.randrange(1, 40)):
                at = rng.randrange(len(data))
                action = rng.randrange(3)
                if action == 0:
                    data[at] = rng.randrange(256)
                elif action == 1:
                    del data[at:at + rng.randrange(200)]
                else:
                    data[at:at] = bytes(rng.randrange(256) for _ in range(rng.randrange(20)))
            summary = self.tracker.ingest(self.write(bytes(data)))
            self.tracker.issues()
            stored = self.store.files()[-1]
            self.assertEqual((stored["added"], stored["duplicates"], stored["invalid"]), (summary.added, summary.duplicates, summary.invalid))

    def test_empty_and_unrelated_files(self):
        for content in (b"", b"\n\n", b"hello", bytes(range(256)), b"=== report"):
            self.assertEqual(self.tracker.ingest(self.write(content)).added, 0)
