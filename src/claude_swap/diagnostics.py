"""Bounded summaries for errors that may carry credential or response data."""

from urllib.error import HTTPError


def exception_summary(error: BaseException) -> str:
    """Return the exception type and, for HTTP errors, a valid status code."""
    name = type(error).__name__
    summary = name[:80] if name.isidentifier() else "Exception"
    if isinstance(error, HTTPError) and type(error.code) is int and 100 <= error.code <= 599:
        return f"{summary}: HTTP {error.code}"
    return summary
