"""Read-only checks for a deliberately strict subset of SubRip (SRT)."""

from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat

MAX_BYTES = 8 * 1024 * 1024
_INDEX = re.compile(r"[0-9]{1,9}")
_TIMING = re.compile(
    r"([0-9]{2}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})"
    r"[ \t]+-->[ \t]+"
    r"([0-9]{2}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})"
)


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    line: int
    cue: int | None


@dataclass(frozen=True)
class Report:
    blocks: int
    cues: int
    issues: tuple[Issue, ...]


def _milliseconds(parts: tuple[str, ...]) -> int:
    hours, minutes, seconds, millis = map(int, parts)
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis


def check_text(text: str) -> Report:
    """Check numbered, blank-line-separated cues; positions use source line numbers.

    ``blocks`` counts all nonempty blocks. ``cues`` counts blocks with a valid
    positive-duration interval, even if numbering or caption text has issues.
    Numbering must match the block's one-based position. No text is modified.
    """
    lines = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[tuple[int, list[str]]] = []
    current: list[str] = []
    first_line = 1
    for line, value in enumerate(lines, 1):
        if value.strip():
            if not current:
                first_line = line
            current.append(value)
        elif current:
            blocks.append((first_line, current))
            current = []
    if current:
        blocks.append((first_line, current))
    if not blocks:
        return Report(0, 0, (Issue("empty_file", "No subtitle cues found", 1, None),))

    issues: list[Issue] = []
    cues = 0
    previous_start: int | None = None
    intervals: list[tuple[int, int, int, int | None]] = []
    for position, (line, block) in enumerate(blocks, 1):
        number = block[0].strip()
        cue = int(number) if _INDEX.fullmatch(number) and int(number) > 0 else None
        if cue is None:
            issues.append(Issue("sequence", "Expected a positive cue number (1–999999999)", line, None))
        elif cue != position:
            issues.append(Issue("sequence", f"Expected cue number {position}, found {cue}", line, cue))

        if len(block) < 2:
            issues.append(Issue("structure", "Missing timing line and caption text", line, cue))
            continue
        match = _TIMING.fullmatch(block[1].strip())
        if not match:
            issues.append(Issue("timestamp", "Expected HH:MM:SS,mmm --> HH:MM:SS,mmm (hours 00–99)", line + 1, cue))
        if len(block) < 3:
            issues.append(Issue("empty_text", "Caption text is empty", line + 1, cue))
        # A second timing line inside the same block commonly means a missing
        # blank separator. Continue checking the first interval after reporting.
        for offset, value in enumerate(block[2:], 2):
            if _TIMING.fullmatch(value.strip()):
                issues.append(Issue("structure", "Unexpected timing line in caption; missing blank separator?", line + offset, cue))
        if not match:
            continue
        start = _milliseconds(match.groups()[:4])
        end = _milliseconds(match.groups()[4:])
        if end <= start:
            issues.append(Issue("duration", "End time must be after start time", line + 1, cue))
            continue
        cues += 1
        if previous_start is not None and start < previous_start:
            issues.append(Issue("order", "Start time precedes the previous valid cue's start", line + 1, cue))
        previous_start = start
        intervals.append((start, end, line, cue))

    # Check in time order so backwards but disjoint cues do not look like
    # overlaps. Keep the furthest end to find nested, non-adjacent overlaps.
    furthest_end: int | None = None
    furthest_line: int | None = None
    for start, end, line, cue in sorted(intervals, key=lambda interval: (interval[0], interval[2])):
        if furthest_end is not None and start < furthest_end:
            issues.append(Issue("overlap", f"Overlaps the cue at line {furthest_line}", line + 1, cue))
        if furthest_end is None or end > furthest_end:
            furthest_end, furthest_line = end, line
    return Report(len(blocks), cues, tuple(sorted(issues, key=lambda issue: issue.line)))


def check_file(path: Path) -> Report:
    """Read at most 8 MiB from a regular UTF-8 file, accepting an optional BOM."""
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    descriptor = os.open(path, flags)
    with os.fdopen(descriptor, "rb") as source:
        info = os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("Input must be a regular file")
        if info.st_size > MAX_BYTES:
            raise ValueError("Input exceeds the 8 MiB limit")
        data = source.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Input exceeds the 8 MiB limit")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError("Input must be UTF-8 (an initial BOM is allowed)") from error
    return check_text(text)
