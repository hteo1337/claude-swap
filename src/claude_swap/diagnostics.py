"""Render bounded diagnostics without forwarding arbitrary exception text."""

import ast
import linecache
import re
from functools import lru_cache, wraps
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
_UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.ASCII)
_SLOT = re.compile(r"[1-9][0-9]{0,8}", re.ASCII)
_EMAIL_ID = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+", re.ASCII)


def diagnostic_id(value: object, *, email: bool = False) -> _DiagnosticText:
    """Render a canonical UUID, slot number or masked email address."""
    if type(value) is int and 0 < value <= 999_999_999 and not email:
        return _DiagnosticText(str(value))
    if type(value) is str and len(value) <= 128:
        if email and _EMAIL_ID.fullmatch(value):
            local, domain = value.split("@")
            return _DiagnosticText(f"{local[0]}***@{domain[0]}***")
        if not email and (_UUID.fullmatch(value) or _SLOT.fullmatch(value)):
            return _DiagnosticText(value)
    return _DiagnosticText("<invalid id>")


def diagnostic_choice(value: object, *choices: LiteralString) -> _DiagnosticText | None:
    """Return an authored spelling from a closed set."""
    for choice in choices:
        if type(value) is str and value == choice:
            return _DiagnosticText(choice)
    return None


def diagnostic_ids(values: Iterable[object]) -> _DiagnosticText | None:
    parts = []
    for value in values:
        item = diagnostic_id(value)
        if len(parts) == 64:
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


# Names shared by logging and the package's warning printer.
TEMPLATE_SINKS = frozenset({
    "alert", "critical", "debug", "error", "exception", "info", "log",
    "notification", "notify", "print_error", "print_warning", "warn", "warning",
    "ConfirmModal", "OutputModal",
})


def diagnostic_argument(value: object) -> object:
    """Keep authored fields, numbers and checked paths in diagnostic templates."""
    if isinstance(value, BaseException):
        return public_error_message(value)
    if type(value) in (bool, int, float, _DiagnosticText) or value is None:
        return value
    if isinstance(value, PurePath):
        return authored_message("{}", value)
    return _DiagnosticText("<redacted>")


@lru_cache(maxsize=256)
def _literal_templates(filename: str) -> dict[tuple[int, str], frozenset[str]]:
    """Read the literal templates attached to call sites in the source file."""
    try:
        tree = ast.parse("".join(linecache.getlines(filename)))
    except (OSError, UnicodeError, SyntaxError):
        return {}
    templates: dict[tuple[int, str], set[str]] = {}
    for call in ast.walk(tree):
        if not isinstance(call, ast.Call):
            continue
        name = call.func.attr if isinstance(call.func, ast.Attribute) else (
            call.func.id if isinstance(call.func, ast.Name) else ""
        )
        if name not in TEMPLATE_SINKS:
            continue
        index = {"log": 1, "notification": 2}.get(name, 0)
        keyword = {"alert": "message", "notify": "message"}.get(name)
        template = next((kw.value for kw in call.keywords if kw.arg == keyword), None) if keyword else None
        if template is None and len(call.args) > index:
            template = call.args[index]
        if isinstance(template, ast.Constant) and type(template.value) is str:
            templates.setdefault((call.lineno, name), set()).add(template.value)
    return {key: frozenset(values) for key, values in templates.items()}


def literal_diagnostic_template(filename: str, line: int, names: tuple[str, ...], value: object) -> str | None:
    """Confirm a template against its source call site, failing closed without source."""
    if type(value) is not str:
        return None
    templates = _literal_templates(filename)
    if any(value in templates.get((line, name), ()) for name in names):
        return value
    return None


def render_emission(
    value: object, filename: str, line: int, names: tuple[str, ...],
    fields: tuple[object, ...] = (),
) -> _DiagnosticText:
    """Render a trusted diagnostic or a literal declared at the output call."""
    if type(value) is _DiagnosticText and not fields:
        return value
    if isinstance(value, BaseException) and not fields:
        return public_error_message(value)
    template = literal_diagnostic_template(filename, line, names, value)
    if template is None:
        return _DiagnosticText("Diagnostic message omitted")
    if not fields:
        return _DiagnosticText(template)
    try:
        return _DiagnosticText(template.format(*(diagnostic_argument(field) for field in fields))[:2048])
    except (TypeError, ValueError, IndexError, KeyError):
        return _DiagnosticText("Diagnostic formatting failed")


def join_diagnostics(values: Iterable[object], *, separator: LiteralString) -> _DiagnosticText:
    """Combine renderer-owned lines without promoting plain strings."""
    return _DiagnosticText(separator.join(rendered_diagnostic(value) for value in values)[:2048])


def rendered_diagnostic(value: object, fallback: LiteralString = "<redacted>") -> _DiagnosticText:
    """Pass through a renderer-owned value and discard other text."""
    return value if type(value) is _DiagnosticText else _DiagnosticText(fallback)


_STASH_ID = re.compile(r"[0-9]{8}T[0-9]{6}-[0-9a-f]{12}(?:-[0-9a-f]{6})?", re.ASCII)


def diagnostic_stash_id(value: object) -> _DiagnosticText:
    """Show an identifier in the stash filename format, including older entries."""
    if type(value) is str and _STASH_ID.fullmatch(value):
        return _DiagnosticText(value)
    return _DiagnosticText("<invalid id>")


# These are credential and authorization forms, not display labels.
_SECRET_FORM = re.compile(
    r"(?i)(?:sk-(?:ant|proj|svcacct|live|test|[A-Za-z0-9_-]{12})|"
    r"(?:oauth|access|refresh)[_-]?token\s*[:=]|"
    r"(?:bearer|basic)\s+[A-Za-z0-9._+/=-]{12,}|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.)"
)


def diagnostic_data(value: object, pattern: re.Pattern | None = None, *, limit: int = 128) -> _DiagnosticText:
    """Validate a declared display-data field before it enters a public payload."""
    if (
        type(value) in (str, _DiagnosticText)
        and len(value) <= limit
        and (not value or value.isprintable())
        and not _SECRET_FORM.search(value)
        and (pattern is None or pattern.fullmatch(value))
    ):
        return _DiagnosticText(value)
    return _DiagnosticText("<redacted>")


def diagnostic_email(value: object) -> _DiagnosticText:
    """Validate the full email identity required by structured account consumers."""
    return diagnostic_data(value, _EMAIL_ID) if value != "" else authored_message("")


def diagnostic_uuid(value: object) -> _DiagnosticText:
    """Validate a structured organization identity, allowing the personal-account sentinel."""
    return diagnostic_data(value, _UUID) if value != "" else authored_message("")


_USAGE_ERROR_NAMES = frozenset({
    "bad-response", "consume-busy", "invalid_client", "invalid_grant",
    "live-login", "login-unverified", "network", "no-access-token",
    "no_refresh_token", "oauth_not_allowed_for_organization", "refresh-failed",
    "setup-token", "stash-unreadable", "store-unmirrored", "timeout", "empty reply",
    "tls-cert", "transient",
})


def diagnostic_status(value: object) -> _DiagnosticText:
    """Render a persisted usage failure as a known kind or validated HTTP code."""
    if isinstance(value, str) and (
        value in _USAGE_ERROR_NAMES or re.fullmatch(r"http-[1-5][0-9]{2}", value)
    ):
        return _DiagnosticText(value)
    return _DiagnosticText("unknown error")


def diagnostic_labels(values: Iterable[str], allowed: Iterable[str]) -> _DiagnosticText:
    """Combine a bounded group of already registered labels."""
    choices = tuple(allowed)
    labels = (diagnostic_choice(value, *choices) or "<redacted>" for value in values)
    return _DiagnosticText(", ".join(labels))


def diagnostic_json_type(value: object) -> _DiagnosticText:
    """Describe the type of JSON data without displaying the value."""
    label = type(value).__name__
    kind = diagnostic_choice(label, "NoneType", "bool", "dict", "float", "int", "list", "str")
    return kind or _DiagnosticText("unknown type")


def diagnostic_paths(paths: Iterable[PurePath]) -> _DiagnosticText:
    """Combine checked filesystem paths for a diagnostic."""
    return _DiagnosticText(", ".join(authored_message("{}", path) for path in paths))


def diagnostic_fingerprint(value: str | None) -> _DiagnosticText:
    """Render the short digest used to correlate credential generations."""
    if value and re.fullmatch(r"sha256:[0-9a-f]{12,64}", value):
        return _DiagnosticText(value[:19])
    return _DiagnosticText("unavailable")


def diagnostic_build(value: object) -> _DiagnosticText:
    """Render a release version and an optional hexadecimal revision."""
    if type(value) is str and re.fullmatch(
        r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,4}(?:(?:a|b|rc)[0-9]{1,6})?"
        r"(?: \([0-9a-f]{7,40}\))?", value,
    ):
        return _DiagnosticText(value)
    return _DiagnosticText("unknown build")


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
