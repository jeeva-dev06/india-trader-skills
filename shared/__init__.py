"""india-trader-skills shared deterministic library."""
import sys as _sys

__version__ = "1.0.0"

# Output contains ₹; a Windows console defaults to cp1252 and would crash on it.
for _stream in (_sys.stdout, _sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):   # not a text stream (e.g. captured by a test runner)
        pass
