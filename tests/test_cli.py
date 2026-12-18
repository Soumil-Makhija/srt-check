"""Exercise the CLI from a directory outside the source checkout."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


CLEAN = "1\n00:00:01,000 --> 00:00:02,000\nHello.\n\n2\n00:00:02,000 --> 00:00:03,000\nWorld.\n"
OVERLAP = "1\n00:00:01,000 --> 00:00:03,000\nHello.\n\n2\n00:00:02,000 --> 00:00:04,000\nWorld.\n"


class CLITests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)

    def write(self, name, content):
        path = self.directory / name
        path.write_text(content, encoding="utf-8")
        return path

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "srt_check", *map(str, args)],
            cwd=self.directory,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
        )

    def test_clean_text_report(self):
        path = self.write("clean.srt", CLEAN)
        result = self.run_cli(path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"{path}: 2 cue(s), 0 issue(s)", result.stdout)
        self.assertIn("Checked 1 file(s)", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_json_schema_and_multiple_files(self):
        first = self.write("clean.srt", CLEAN)
        second = self.write("second.srt", CLEAN)
        result = self.run_cli("--json", first, second)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertEqual(set(report), {"schema_version", "files", "ok"})
        self.assertEqual(report["schema_version"], 1)
        self.assertTrue(report["ok"])
        self.assertEqual(
            report["files"],
            [
                {"path": str(path), "blocks": 2, "cues": 2, "issues": [], "error": None}
                for path in (first, second)
            ],
        )

    def test_problem_text_has_file_line_and_code(self):
        path = self.write("broken.srt", "1\n00:00:03,000 --> 00:00:02,000\nHello.\n")
        result = self.run_cli(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"{path}:2: duration:", result.stdout)
        self.assertEqual(result.stderr, "")

    def test_json_issue_contains_cue_and_line(self):
        path = self.write("overlap.srt", OVERLAP)
        result = self.run_cli(path, "--json")
        self.assertEqual(result.returncode, 1)
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        issue = next(item for item in report["files"][0]["issues"] if item["code"] == "overlap")
        self.assertEqual(set(issue), {"code", "message", "line", "cue"})
        self.assertEqual(issue["cue"], 2)
        self.assertEqual(issue["line"], 6)
        self.assertTrue(issue["message"])

    def test_allow_overlap(self):
        path = self.write("overlap.srt", OVERLAP)
        result = self.run_cli("--allow-overlap", "--json", path)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["ok"])
        self.assertEqual(json.loads(result.stdout)["files"][0]["issues"], [])

    def test_allow_overlap_keeps_order_problems(self):
        path = self.write(
            "out-of-order.srt",
            "1\n00:00:02,000 --> 00:00:04,000\nLater.\n\n"
            "2\n00:00:01,000 --> 00:00:03,000\nEarlier.\n",
        )
        result = self.run_cli(path, "--json", "--allow-overlap")
        self.assertEqual(result.returncode, 1)
        codes = [issue["code"] for issue in json.loads(result.stdout)["files"][0]["issues"]]
        self.assertIn("order", codes)
        self.assertNotIn("overlap", codes)

    def test_missing_file_in_text_goes_to_stderr(self):
        path = self.directory / "missing.srt"
        result = self.run_cli(path)
        self.assertEqual(result.returncode, 2)
        self.assertIn(f"{path}: error:", result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertIn("1 input error(s)", result.stdout)

    def test_json_continues_after_read_error_and_prioritizes_exit_two(self):
        clean = self.write("clean.srt", CLEAN)
        bad = self.write("bad.srt", OVERLAP)
        missing = self.directory / "missing.srt"
        result = self.run_cli("--json", missing, clean, bad)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(len(report["files"]), 3)
        failed, successful, problematic = report["files"]
        self.assertEqual(failed["path"], str(missing))
        self.assertIsNone(failed["blocks"])
        self.assertIsNone(failed["cues"])
        self.assertEqual(failed["issues"], [])
        self.assertTrue(failed["error"])
        self.assertEqual(successful["issues"], [])
        self.assertTrue(problematic["issues"])

    def test_invalid_utf8_json_is_input_error(self):
        path = self.directory / "invalid.srt"
        path.write_bytes(b"\xff\xfe\x00")
        result = self.run_cli(path, "--json")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertTrue(report["files"][0]["error"])
        self.assertFalse(report["ok"])

    def test_directory_is_input_error(self):
        result = self.run_cli("--json", self.directory)
        self.assertEqual(result.returncode, 2)
        report = json.loads(result.stdout)
        self.assertIsNotNone(report["files"][0]["error"])

    def test_input_bytes_and_mtime_remain_unchanged(self):
        path = self.directory / "unchanged.srt"
        content = b"\xef\xbb\xbf" + CLEAN.replace("\n", "\r\n").encode()
        path.write_bytes(content)
        before = path.stat().st_mtime_ns
        result = self.run_cli(path, "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(path.read_bytes(), content)
        self.assertEqual(path.stat().st_mtime_ns, before)

    def test_usage_error_and_help(self):
        missing = self.run_cli()
        self.assertEqual(missing.returncode, 2)
        self.assertIn("usage:", missing.stderr)
        unknown = self.run_cli("--unknown")
        self.assertEqual(unknown.returncode, 2)
        help_result = self.run_cli("--help")
        self.assertEqual(help_result.returncode, 0)
        self.assertIn("--allow-overlap", help_result.stdout)
        self.assertIn("Exit codes:", help_result.stdout)
        self.assertEqual(help_result.stderr, "")


if __name__ == "__main__":
    unittest.main()
