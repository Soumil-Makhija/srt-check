"""Check the installed wheel and entry points outside the repository."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import sysconfig
import tempfile


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def main():
    checkout = Path(__file__).resolve().parents[1]
    console = Path(sysconfig.get_path("scripts")) / ("srt-check.exe" if os.name == "nt" else "srt-check")
    require(console.is_file(), f"Installed console command missing: {console}")
    environment = dict(os.environ)
    environment.pop("PYTHONPATH", None)
    environment.pop("PYTHONHOME", None)
    with tempfile.TemporaryDirectory(prefix="srt-check-smoke-") as directory:
        root = Path(directory)

        def run(command, code):
            result = subprocess.run(command, cwd=root, env=environment,
                                    capture_output=True, text=True, encoding="utf-8", timeout=15)
            require(result.returncode == code,
                    f"Expected exit {code}, got {result.returncode}: {result.stdout} {result.stderr}")
            require(not result.stderr, f"Unexpected stderr: {result.stderr}")
            return result.stdout

        imported = json.loads(run([sys.executable, "-I", "-c",
            "import hashlib,json,pathlib,srt_check.core as c; "
            "p=pathlib.Path(c.__file__).resolve(); "
            "print(json.dumps({'path':str(p),'sha':hashlib.sha256(p.read_bytes()).hexdigest()}))"], 0))
        require(not Path(imported["path"]).is_relative_to(checkout / "src"),
                "The installed smoke is importing the source checkout")
        require(imported["sha"] == hashlib.sha256((checkout / "src/srt_check/core.py").read_bytes()).hexdigest(),
                "Installed core differs from checkout")

        clean = root / "clean captions.srt"
        clean.write_bytes(b"\xef\xbb\xbf1\r\n00:00:01,000 --> 00:00:02,000\r\nHello!\r\n")
        overlap = root / "overlap.srt"
        overlap.write_text("1\n00:00:01,000 --> 00:00:10,000\nLong.\n\n"
                           "2\n00:00:02,000 --> 00:00:03,000\nShort.\n\n"
                           "3\n00:00:04,000 --> 00:00:05,000\nStill overlapping.\n", encoding="utf-8")
        invalid = root / "invalid.srt"
        invalid.write_bytes(b"\xff")
        paths = [clean, overlap, invalid]
        before = [(path.read_bytes(), path.stat().st_mtime_ns) for path in paths]
        module = [sys.executable, "-I", "-m", "srt_check"]
        commands = [
            ([str(console), str(clean), "--json"], 0, True),
            (module + [str(clean), "--json"], 0, True),
            ([str(console), str(overlap), "--json"], 1, False),
            (module + [str(overlap), "--json", "--allow-overlap"], 0, True),
            (module + [str(invalid), "--json"], 2, False),
            ([str(console), str(root / "missing.srt"), str(clean), "--json"], 2, False),
        ]
        for command, code, ok in commands:
            result = json.loads(run(command, code))
            require(result["schema_version"] == 1 and result["ok"] == ok, "Incorrect JSON result")
        nested = json.loads(run([str(console), str(overlap), "--json"], 1))
        require(sum(issue["code"] == "overlap" for issue in nested["files"][0]["issues"]) == 2,
                "Nested overlaps were lost")
        require(before == [(path.read_bytes(), path.stat().st_mtime_ns) for path in paths],
                "An input changed during validation")
    print("Installed wheel verified: 7 CLI cases passed outside checkout; inputs unchanged.")


if __name__ == "__main__":
    main()
