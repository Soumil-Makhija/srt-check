"""Behavior tests for strict subtitle parsing and interval diagnostics."""

import os
from pathlib import Path
import random
import tempfile
import unittest

from srt_check.core import MAX_BYTES, check_file, check_text


def timestamp(milliseconds):
    seconds, millis = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def subtitles(intervals):
    return "\n\n".join(
        f"{number}\n{timestamp(start)} --> {timestamp(end)}\nCaption {number}"
        for number, (start, end) in enumerate(intervals, 1)
    )


class TextChecks(unittest.TestCase):
    def test_multiline_unicode_captions_and_touching_boundaries(self):
        text = (
            "1\n00:00:00,000 --> 00:00:01,001\nCafé, welcome!\n第二行\n\n"
            "2\n00:00:01,001 --> 00:00:03,000\n<i>Goodbye</i>\n"
        )
        report = check_text(text)
        self.assertEqual((report.blocks, report.cues, report.issues), (2, 2, ()))

    def test_bom_newline_variants_and_whitespace_separators(self):
        for newline in ("\n", "\r\n", "\r"):
            with self.subTest(newline=newline):
                text = "\ufeff\n \t\n 1 \n 00:00:00,000\t-->\t00:00:01,000 \nText\n \t\n"
                report = check_text(text.replace("\n", newline))
                self.assertEqual(report.cues, 1)
                self.assertEqual(report.issues, ())

    def test_empty_or_blank_file_is_an_issue(self):
        for text in ("", "\ufeff", "\n \t\n", "\r\n\r\n"):
            with self.subTest(text=repr(text)):
                report = check_text(text)
                self.assertEqual((report.blocks, report.cues), (0, 0))
                self.assertEqual([(i.code, i.line, i.cue) for i in report.issues], [("empty_file", 1, None)])

    def test_numbering_gaps_and_duplicates_are_source_position_checks(self):
        text = subtitles([(0, 1000), (1000, 2000), (2000, 3000)])
        text = text.replace("\n\n2\n", "\n\n3\n").replace("\n\n3\n00:00:02", "\n\n1\n00:00:02")
        report = check_text(text)
        self.assertEqual([(i.code, i.line, i.cue) for i in report.issues], [
            ("sequence", 5, 3), ("sequence", 9, 1),
        ])
        self.assertEqual(report.cues, 3)

    def test_invalid_numbers_do_not_crash_or_hide_interval(self):
        for number in ("0", "-1", "+1", "1.0", "١", "1000000000", "9" * 5000, "not a number"):
            with self.subTest(number=number[:20]):
                report = check_text(f"{number}\n00:00:00,000 --> 00:00:01,000\nText")
                self.assertEqual(report.cues, 1)
                self.assertEqual([i.code for i in report.issues], ["sequence"])
                self.assertIsNone(report.issues[0].cue)

    def test_number_with_leading_zero_is_numeric(self):
        self.assertEqual(check_text("001\n00:00:00,000 --> 00:00:01,000\nText").issues, ())

    def test_strict_timestamp_rejections(self):
        for timing in (
            "0:00:00,000 --> 00:00:01,000",
            "100:00:00,000 --> 00:00:01,000",
            "00:60:00,000 --> 01:00:01,000",
            "00:00:60,000 --> 00:01:01,000",
            "00:00:00.000 --> 00:00:01.000",
            "00:00:00,00 --> 00:00:01,000",
            "00:00:00,0000 --> 00:00:01,000",
            "00:00:00,000-->00:00:01,000",
            "00:00:00,000 -> 00:00:01,000",
            "00:00:00,000 --> 00:00:01,000 X1:0",
            "００:00:00,000 --> 00:00:01,000",
            "-1:00:00,000 --> 00:00:01,000",
        ):
            with self.subTest(timing=timing):
                report = check_text(f"1\n{timing}\nText")
                self.assertEqual(report.cues, 0)
                self.assertEqual([(i.code, i.line) for i in report.issues], [("timestamp", 2)])

    def test_largest_supported_hour(self):
        self.assertEqual(check_text("1\n99:59:58,999 --> 99:59:59,999\nLast second").issues, ())

    def test_equal_or_reversed_end_is_invalid(self):
        for end in ("00:00:01,000", "00:00:00,999"):
            with self.subTest(end=end):
                report = check_text(f"1\n00:00:01,000 --> {end}\nText")
                self.assertEqual(report.cues, 0)
                self.assertEqual([(i.code, i.line, i.cue) for i in report.issues], [("duration", 2, 1)])

    def test_missing_timing_and_empty_text(self):
        report = check_text("1\n\n2\n00:00:01,000 --> 00:00:02,000\n \t\n")
        self.assertEqual((report.blocks, report.cues), (2, 1))
        self.assertEqual([(i.code, i.line) for i in report.issues], [("structure", 1), ("empty_text", 4)])

    def test_bad_block_recovers_at_next_blank_separator(self):
        report = check_text("\n1\nnot a timestamp\nBad\n\n2\n00:00:02,000 --> 00:00:03,000\nGood\n")
        self.assertEqual((report.blocks, report.cues), (2, 1))
        self.assertEqual([(i.code, i.line, i.cue) for i in report.issues], [("timestamp", 3, 1)])

    def test_missing_blank_separator_is_not_silently_valid_caption_text(self):
        report = check_text(subtitles([(0, 1000), (1000, 2000)]).replace("\n\n", "\n"))
        self.assertEqual(report.blocks, 1)
        self.assertIn(("structure", 5), [(i.code, i.line) for i in report.issues])

    def test_overlap_reports_source_line_and_long_enclosing_cue(self):
        report = check_text(subtitles([(0, 10000), (2000, 3000), (4000, 5000)]))
        self.assertEqual([(i.code, i.line, i.cue) for i in report.issues], [
            ("overlap", 6, 2), ("overlap", 10, 3),
        ])
        self.assertTrue(all("line 1" in i.message for i in report.issues))

    def test_identical_intervals_overlap(self):
        report = check_text(subtitles([(0, 1000), (0, 1000)]))
        self.assertEqual([i.code for i in report.issues], ["overlap"])

    def test_backwards_disjoint_cues_report_order_without_overlap(self):
        report = check_text(subtitles([(10000, 11000), (1000, 2000), (3000, 4000)]))
        self.assertEqual([(i.code, i.line) for i in report.issues], [("order", 6)])

    def test_backwards_overlapping_cues_report_both_problems(self):
        report = check_text(subtitles([(10000, 11000), (5000, 15000)]))
        self.assertEqual({i.code for i in report.issues}, {"order", "overlap"})
        self.assertEqual([i.line for i in report.issues], sorted(i.line for i in report.issues))

    def test_invalid_intervals_do_not_poison_later_order_or_overlap(self):
        report = check_text(subtitles([(5000, 4000), (0, 1000), (1000, 2000)]))
        self.assertEqual([i.code for i in report.issues], ["duration"])
        self.assertEqual(report.cues, 2)

    def test_overlap_presence_matches_independent_pairwise_oracle(self):
        rng = random.Random(217)
        for case in range(80):
            intervals = []
            for _ in range(rng.randint(2, 10)):
                start = rng.randrange(0, 40) * 1000
                intervals.append((start, start + rng.randrange(1, 5) * 1000))
            overlap = any(
                max(a[0], b[0]) < min(a[1], b[1])
                for index, a in enumerate(intervals) for b in intervals[index + 1:]
            )
            report = check_text(subtitles(intervals))
            with self.subTest(case=case, intervals=intervals):
                self.assertEqual(any(i.code == "overlap" for i in report.issues), overlap)
                self.assertEqual([i.line for i in report.issues], sorted(i.line for i in report.issues))
                self.assertEqual(check_text(subtitles(intervals)), report)


class FileChecks(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "captions.srt"

    def test_utf8_bom_file_is_unchanged(self):
        content = ("\ufeff" + subtitles([(0, 1000)]) + "\r\n").encode("utf-8")
        self.path.write_bytes(content)
        before = self.path.stat()
        report = check_file(self.path)
        after = self.path.stat()
        self.assertEqual(report.issues, ())
        self.assertEqual(self.path.read_bytes(), content)
        self.assertEqual((after.st_mtime_ns, after.st_size), (before.st_mtime_ns, before.st_size))

    def test_invalid_encoding_is_input_error(self):
        self.path.write_bytes(b"1\n00:00:00,000 --> 00:00:01,000\n\xff")
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            check_file(self.path)

    def test_missing_file_is_input_error(self):
        with self.assertRaises(OSError):
            check_file(self.path)

    def test_directory_is_input_error(self):
        with self.assertRaises((ValueError, OSError)):
            check_file(self.path.parent)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX FIFO support required")
    def test_fifo_is_rejected_without_waiting_for_writer(self):
        os.mkfifo(self.path)
        with self.assertRaisesRegex(ValueError, "regular file"):
            check_file(self.path)

    def test_exact_byte_limit_is_accepted(self):
        prefix = subtitles([(0, 1000)]).encode("utf-8")
        with self.path.open("wb") as output:
            output.write(prefix)
            output.write(b"x" * (MAX_BYTES - len(prefix)))
        self.assertEqual(self.path.stat().st_size, MAX_BYTES)
        self.assertEqual(check_file(self.path).issues, ())

    def test_one_byte_over_limit_is_rejected(self):
        with self.path.open("wb") as output:
            output.truncate(MAX_BYTES + 1)
        with self.assertRaisesRegex(ValueError, "8 MiB"):
            check_file(self.path)


if __name__ == "__main__":
    unittest.main()
