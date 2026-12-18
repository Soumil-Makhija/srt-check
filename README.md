# SRT Check

Catch subtitle timing and structure mistakes before you publish a video.
This offline, read-only CLI checks UTF-8 SubRip (`.srt`) files, prints source
line numbers, and returns a useful exit code for scripts. Python 3.11+, no
runtime dependencies. Tested on Linux, Windows and macOS.

```sh
python3 -m venv .venv
# macOS/Linux; on Windows use .venv\Scripts\activate
. .venv/bin/activate
python -m pip install .

srt-check examples/clean.srt
srt-check examples/issues.srt --json
srt-check first.srt second.srt
# Intentional simultaneous speakers: suppress only overlap diagnostics.
srt-check subtitles.srt --allow-overlap
```

Exit codes: **0** all selected files pass, **1** subtitle issues found,
**2** invalid command or at least one unreadable/unsupported input. All supplied
files are checked even when one fails. Quote paths containing spaces; shell glob
expansion depends on your shell. Nothing is rewritten, fixed, or uploaded.

## Checks

| Code | Meaning |
| --- | --- |
| `empty_file` | No nonempty subtitle blocks |
| `sequence` | Cue index is invalid or does not match its one-based block position |
| `structure` | Missing timing line, or a second valid timing line inside caption text |
| `timestamp` | Timing does not match the supported format |
| `duration` | End is equal to or before start |
| `empty_text` | No nonblank caption text |
| `order` | Start precedes the previous valid interval's start in file order |
| `overlap` | Two positive-duration intervals intersect |

The strict format is a positive decimal cue index (1–999999999), a timing line
`HH:MM:SS,mmm --> HH:MM:SS,mmm`, then one or more text lines. Hours have exactly
two digits (00–99), minutes/seconds range from 00 to 59, and milliseconds have
three digits. Spaces or tabs must surround the arrow. Index/timing outer
whitespace is ignored. Leading zeroes in indexes are accepted.

Blank or whitespace-only lines separate blocks. UTF-8 BOM, LF, CRLF, and CR
newlines are accepted. Caption text may contain Unicode, multiline text, and
formatting tags, which are not interpreted. An exact supported timing line in
caption text is flagged as a likely missing block separator. Files must be
regular files of at most **8 MiB**; symlinks to regular files are followed.
No stdin, directories, pipes, or other subtitle formats are supported.

Intervals that touch at an endpoint pass. Overlap detection sorts valid intervals
by start time and tracks the furthest end, so it finds nested overlaps even when
the immediately previous caption has already ended. Backwards but disjoint cues
produce `order` only. Each overlapping cue gets one diagnostic referencing an
intersecting cue's source line; the checker does not enumerate every pair.
Malformed or nonpositive intervals are excluded from timing comparisons.

## JSON and Python

`--json` emits one JSON object on stdout, including for file read errors:

```json
{"schema_version": 1, "files": [{"path": "clip.srt", "blocks": 1, "cues": 1, "issues": [], "error": null}], "ok": true}
```

Each issue has `code`, `message`, `line` (one-based), and `cue` (the parsed
number or `null`). Diagnostics follow source-line order. `blocks` counts
nonempty blocks; `cues` counts valid positive intervals, even when numbering
or caption text is invalid. An unreadable file has `null` counts, empty issues,
and an error string. `--allow-overlap` removes overlap issues in both formats.
Argparse usage errors use stderr and exit 2, even with `--json`.

```python
from pathlib import Path
from srt_check import check_file, check_text

report = check_file(Path("clip.srt"))  # OSError/ValueError on invalid input
for issue in report.issues:
    print(issue.line, issue.code, issue.message)
report = check_text("1\n00:00:01,000 --> 00:00:02,000\nHello!\n")
```

The file API enforces byte and encoding limits; the in-memory text API accepts
an already decoded string without a size cap. The core uses integer milliseconds
and an O(n log n) interval sweep. The CLI adds multiple-file reporting and exit
codes. It reads a file into memory and assumes a trusted local filesystem; a
file being edited concurrently is not a guaranteed consistent snapshot.

## Limits and validation

This is structural QA, not a video player or a complete SRT compatibility
validator. It cannot detect speech synchronization, translation errors, invisible
markup-only captions, reading speed problems, or media duration. Intentional
overlaps are common; use `--allow-overlap` when appropriate. Extended positioning
settings, dot decimal separators, unnumbered cues, and WebVTT are outside this
strict subset. No automatic repair is attempted.

```sh
python -m unittest discover -s tests -v
python scripts/smoke_install.py
python -m pip check
```

CI builds and installs a wheel, runs parser/CLI tests and installed-command smoke
cases outside the checkout on Linux and Windows with Python 3.11 and 3.14.
Examples are synthetic. Future work: optional reading-speed and duration limits.
