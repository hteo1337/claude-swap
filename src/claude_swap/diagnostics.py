"""Render bounded diagnostics without forwarding arbitrary exception text."""

import re
from functools import wraps
from collections.abc import Iterable
from pathlib import PurePath
from typing import LiteralString
from urllib.error import HTTPError

from claude_swap import exceptions


class _DiagnosticText(str):
    """Text assembled from an authored template or bounded diagnostic fields."""


_PUBLIC_ERROR_TYPES = frozenset({
    exceptions.ClaudeSwitchError,
    exceptions.CredentialError,
    exceptions.CredentialReadError,
    exceptions.CredentialWriteError,
    exceptions.ConfigError,
    exceptions.SwitchError,
    exceptions.SessionError,
    exceptions.SignInError,
    exceptions.LockError,
    exceptions.ClaudeCodeLockTimeout,
    exceptions.AccountNotFoundError,
    exceptions.ValidationError,
    exceptions.TransferError,
    exceptions.MigrationError,
    exceptions.MigrationIncomplete,
    exceptions.DesktopError,
    exceptions.WorkerDiagnosticError,
})
_PUBLIC_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", re.ASCII)
_EMAIL_ID = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+", re.ASCII)


def diagnostic_id(value: object, *, email: bool = False) -> _DiagnosticText | None:
    """Validate a field already identified by its caller as a public ID."""
    pattern = _EMAIL_ID if email else _PUBLIC_ID
    if isinstance(value, str) and len(value) <= 128 and pattern.fullmatch(value):
        return _DiagnosticText(value)
    return None


def diagnostic_choice(value: object, *choices: LiteralString) -> _DiagnosticText | None:
    """Return an authored spelling from a closed set."""
    for choice in choices:
        if type(value) is str and value == choice:
            return _DiagnosticText(choice)
    return None


def diagnostic_ids(values: Iterable[object]) -> _DiagnosticText | None:
    parts = []
    for value in values:
        item = diagnostic_id(str(value) if type(value) is int else value)
        if item is None or len(parts) == 64:
            return None
        parts.append(item)
    return _DiagnosticText(", ".join(parts))


def authored_message(template: LiteralString, *fields: object) -> str:
    """Bind bounded fields to a source literal. Unapproved fields suppress display."""
    if not fields:
        return _DiagnosticText(template)
    safe = []
    approved = True
    for field in fields:
        if type(field) in (int, float, _DiagnosticText):
            safe.append(field)
        elif isinstance(field, PurePath):
            path = str(field)
            valid = len(path) <= 1024 and path.isprintable()
            safe.append(path if valid else "(unavailable)")
            approved &= valid
        else:
            safe.append("(unavailable)")
            approved = False
    try:
        message = template.format(*safe)
    except (ValueError, TypeError):
        return "Invalid diagnostic fields"
    return _DiagnosticText(message[:2048]) if approved else message


def exception_summary(error: BaseException | None) -> _DiagnosticText:
    """Return the exception type and, for HTTP errors, a valid status code."""
    name = type(error).__name__ if error is not None else "Exception"
    summary = name[:80] if name.isidentifier() else "Exception"
    code = getattr(error, "code", None) if isinstance(error, HTTPError) else None
    if type(code) is int and 100 <= code <= 599:
        return _DiagnosticText(f"{summary}: HTTP {code}")
    return _DiagnosticText(summary)


def public_error_message(error: BaseException | str | None) -> str:
    """Expose explicitly authored diagnostics or a bounded exception summary."""
    if type(error) is _DiagnosticText:
        return error
    if isinstance(error, str):
        return "Exception"
    if (
        type(error) in _PUBLIC_ERROR_TYPES
        and len(error.args) == 1
        and type(error.args[0]) is _DiagnosticText
        and error.__cause__ is None
        and (error.__context__ is None or error.__suppress_context__)
    ):
        return error.args[0]
    return exception_summary(error)


_USAGE_ERROR_NAMES = frozenset({
    "bad-response", "consume-busy", "invalid_client", "invalid_grant",
    "live-login", "login-unverified", "network", "no-access-token",
    "no_refresh_token", "oauth_not_allowed_for_organization", "refresh-failed",
    "setup-token", "stash-unreadable", "store-unmirrored", "timeout",
    "tls-cert", "transient",
})


def diagnostic_status(value: object) -> str:
    """Render a persisted usage failure as a known kind or validated HTTP code."""
    if isinstance(value, str) and (
        value in _USAGE_ERROR_NAMES or re.fullmatch(r"http-[1-5][0-9]{2}", value)
    ):
        return value
    return "unknown error"


def diagnostic_worker(fn):
    """Keep raw exceptions out of the framework's worker log and traceback."""
    @wraps(fn)
    def run(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception as exc:
            raise exceptions.WorkerDiagnosticError(
                authored_message("{}", public_error_message(exc))
            ) from None

    return run
