"""SRT Check: offline subtitle timing and structure diagnostics."""

from .core import Issue, Report, check_file, check_text

__all__ = ["Issue", "Report", "check_file", "check_text"]
__version__ = "0.1.0"
