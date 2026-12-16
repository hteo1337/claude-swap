"""Bounded summaries for errors that may carry credential or response data."""

from urllib.error import HTTPError

from claude_swap.exceptions import ClaudeSwitchError


def exception_summary(error: BaseException) -> str:
    """Return the exception type and, for HTTP errors, a valid status code."""
    name = type(error).__name__
    summary = name[:80] if name.isidentifier() else "Exception"
    if isinstance(error, HTTPError) and type(error.code) is int and 100 <= error.code <= 599:
        return f"{summary}: HTTP {error.code}"
    return summary


def public_error_message(error: Exception) -> str:
    """Forward an authored app error, or summarize an unexpected exception."""
    if (
        isinstance(error, ClaudeSwitchError)
        and len(error.args) == 1
        and type(error.args[0]) is str
        and error.__cause__ is None
        and (error.__context__ is None or error.__suppress_context__)
    ):
        return error.args[0]
    return exception_summary(error)
