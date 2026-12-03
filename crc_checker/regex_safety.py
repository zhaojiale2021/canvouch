"""Timeout-protected regex evaluation for operator-supplied patterns.

Python's ``re`` engine has no execution timeout. A pathological pattern such
as ``^(a|aa)+$`` combined with a long DBC signal name can burn CPU inside a
verification worker. The third-party ``regex`` package supports a per-call
timeout, so user patterns go through it when available; the stdlib engine is
the fallback for environments without the wheel.
"""

from __future__ import annotations

import re

try:  # pragma: no cover - exercised through the dependency install
    import regex as _regex
except ImportError:  # pragma: no cover
    _regex = None

# One second is far above a normal signal-name match and still short enough
# to keep a runaway pattern from stalling a request.
MATCH_TIMEOUT_SECONDS = 1.0


class RegexTimeout(ValueError):
    """A user-supplied pattern exceeded the per-match time budget."""


class SafePattern:
    """Thin proxy around a compiled pattern with a per-call timeout."""

    def __init__(self, pattern):
        self._pattern = pattern

    def _call(self, name: str, *args, **kwargs):
        method = getattr(self._pattern, name)
        if _regex is not None:
            kwargs.setdefault("timeout", MATCH_TIMEOUT_SECONDS)
        try:
            return method(*args, **kwargs)
        except TimeoutError as exc:
            raise RegexTimeout(
                "signal-name regex exceeded "
                f"{MATCH_TIMEOUT_SECONDS:.0f}s; simplify the pattern") from exc

    def match(self, string, *args, **kwargs):
        """``regex.match`` with a timeout."""
        return self._call("match", string, *args, **kwargs)

    def search(self, string, *args, **kwargs):
        """``regex.search`` with a timeout."""
        return self._call("search", string, *args, **kwargs)

    def fullmatch(self, string, *args, **kwargs):
        """``regex.fullmatch`` with a timeout."""
        return self._call("fullmatch", string, *args, **kwargs)

    def sub(self, repl, string, *args, **kwargs):
        """``regex.sub`` with a timeout."""
        return self._call("sub", repl, string, *args, **kwargs)

    def __getattr__(self, name):
        return getattr(self._pattern, name)


def compile_pattern(pattern: str) -> SafePattern:
    """Compile a user pattern, normalizing library-specific errors."""
    if _regex is None:
        return SafePattern(re.compile(pattern))
    try:
        return SafePattern(_regex.compile(pattern))
    except _regex.error as exc:
        # Callers catch re.error for user-facing config errors.
        raise re.error(str(exc)) from exc
