"""Keep raw exception and repr formatting away from package diagnostics."""

import ast
from pathlib import Path

import pytest

from claude_swap.diagnostics import (
    TEMPLATE_SINKS, authored_message, diagnostic_id, public_error_message,
)
from claude_swap.exceptions import SwitchError


_SOURCE = Path(__file__).resolve().parents[1] / "src" / "claude_swap"
_OUTPUT_NAMES = {
    "critical", "debug", "echo", "error", "exception", "info", "log",
    "notify", "notification", "alert", "print", "warn", "warning",
}
_SAFE_RENDERERS = {
    "exception_summary", "public_error_message", "error_envelope", "rendered_diagnostic",
}
_DISPLAY_SINKS = {
    "alert", "ConfirmModal", "error", "notification", "notify", "OutputModal",
    "print_error", "print_warning", "warning",
}
_RENDERED_ARGUMENTS = _SAFE_RENDERERS | {"authored_message"}
_APP_ERRORS = {
    "AccountNotFoundError", "ClaudeCodeLockTimeout", "ClaudeSwitchError",
    "ConfigError", "CredentialError", "CredentialReadError", "CredentialWriteError",
    "DesktopError", "LockError", "MigrationError", "MigrationIncomplete",
    "SessionError", "SignInError", "SwitchError", "TransferError",
    "ValidationError", "WorkerDiagnosticError",
}
# An entry must name the exact file, function and construct, with a reason.
_FORMAT_ALLOWLIST: dict[tuple[str, str, str], str] = {}


def _name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _unsafe_parts(node, caught):
    if isinstance(node, ast.Call) and _name(node.func) in _SAFE_RENDERERS:
        return
    if isinstance(node, ast.Call) and _name(node.func) == "repr":
        yield "repr()"
    if isinstance(node, ast.FormattedValue) and node.conversion == ord("r"):
        yield "!r"
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and "%r" in node.value:
        yield "%r"
    if isinstance(node, ast.Name) and node.id in caught:
        yield f"raw exception {node.id}"
    for child in ast.iter_child_nodes(node):
        yield from _unsafe_parts(child, caught)


def _diagnostic_issues(tree, name):
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and node.exc is not None:
            expressions = [node.exc]
        elif isinstance(node, ast.Call):
            called = _name(node.func)
            receiver = _name(node.func.value) if isinstance(node.func, ast.Attribute) else ""
            if called in TEMPLATE_SINKS and receiver != "parser":
                index = {"log": 1, "notification": 2}.get(called, 0)
                named = "message" if called in {"alert", "notify"} else None
                arg = next((kw.value for kw in node.keywords if kw.arg == named), None) if named else None
                if arg is None and len(node.args) > index:
                    arg = node.args[index]
                literal = isinstance(arg, ast.Constant) and type(arg.value) is str
                rendered = (
                    called in _DISPLAY_SINKS and receiver not in {"logger", "_logger"}
                    and isinstance(arg, ast.Call) and _name(arg.func) in _RENDERED_ARGUMENTS
                )
                identity_display = (
                    isinstance(arg, ast.Call) and _name(arg.func) == "AccountDisplayText"
                    and (
                        (name == "tui/app.py" and (
                            called == "ConfirmModal"
                            or (called == "notify" and isinstance(node.func, ast.Attribute)
                                and isinstance(node.func.value, ast.Call)
                                and _name(node.func.value.func) == "super")
                        ))
                        or (name == "menubar.py" and called == "notification" and receiver == "rumps")
                    )
                )
                if not (literal or rendered or identity_display):
                    yield node.lineno, "diagnostic template is not a source literal"
            if called == "authored_message":
                if not node.args or not (
                    isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
                ):
                    yield node.lineno, "authored template is not a source literal"
            if called in _APP_ERRORS and node.args and not (
                isinstance(node.args[0], ast.Call) and _name(node.args[0].func) == "authored_message"
            ):
                yield node.lineno, "app error with unmarked message"
            if called in _OUTPUT_NAMES or called.endswith(("Error", "Timeout", "Incomplete")):
                expressions = [*node.args, *(k.value for k in node.keywords)]
            else:
                continue
        else:
            continue

        caught = set()
        function = "<module>"
        owner = node
        while owner in parents:
            owner = parents[owner]
            if isinstance(owner, ast.ExceptHandler) and owner.name:
                caught.add(owner.name)
            if isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
                function = owner.name
                break
        for expression in expressions:
            for issue in set(_unsafe_parts(expression, caught)):
                if (name, function, issue) not in _FORMAT_ALLOWLIST:
                    yield node.lineno, issue


def test_package_diagnostic_sinks_do_not_render_raw_exceptions_or_repr():
    failures = []
    for path in sorted(_SOURCE.rglob("*.py")):
        name = path.relative_to(_SOURCE).as_posix()
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=name)
        failures.extend(
            f"{name}:{line}: {issue}"
            for line, issue in _diagnostic_issues(tree, name)
        )
    assert not failures, "\n".join(sorted(set(failures)))


@pytest.mark.parametrize("expression", ['f"{exc}"', '"%s" % exc', '"{}".format(exc)', 'f"{value!r}"', "repr(value)"])
def test_ast_check_detects_raw_formats(expression):
    code = "try:\n    pass\nexcept Exception as exc:\n    print(" + expression + ")"
    assert list(_diagnostic_issues(ast.parse(code), "example.py"))


def test_renderer_requires_an_authored_template_and_valid_fields():
    assert public_error_message(SwitchError("synthetic raw exception text")) == "SwitchError"
    assert public_error_message(SwitchError(authored_message("Switch failed"))) == "Switch failed"
    assert public_error_message(SwitchError(authored_message(
        "Account {} is unavailable", diagnostic_id("2"),
    ))) == "Account 2 is unavailable"
    assert public_error_message(SwitchError(authored_message(
        "Account {} is unavailable", {"refreshToken": "fake-secret"},
    ))) == "SwitchError"

    class UnlistedSwitchError(SwitchError):
        pass

    assert public_error_message(UnlistedSwitchError(
        authored_message("This message stays private"),
    )) == "UnlistedSwitchError"


@pytest.mark.parametrize("call", [
    "logger.warning(' '.join(parts))",
    "warning(variable)",
    "logger.error(detail)",
    "logger.log(level, text)",
])
def test_ast_check_requires_literal_log_and_warning_templates(call):
    issues = _diagnostic_issues(ast.parse(call), "example.py")
    assert any("template is not a source literal" in reason for _, reason in issues)


@pytest.mark.parametrize(("value", "email", "expected"), [
    ("2", False, "2"),
    ("8d6ad0c5-5238-4768-8fee-ed54422a591a", False, "8d6ad0c5-5238-4768-8fee-ed54422a591a"),
    ("sk-ant-oat01-synthetic-id", False, "<invalid id>"),
    ("synthetic-user@example.com", True, "s***@e***"),
])
def test_diagnostic_ids_only_show_known_shapes(value, email, expected):
    assert diagnostic_id(value, email=email) == expected


def test_ast_check_keeps_account_display_out_of_diagnostic_sinks():
    for call in (
        "warning(AccountDisplayText(value))",
        "logger.info(AccountDisplayText(value))",
        "self.notify(AccountDisplayText(value))",
    ):
        assert list(_diagnostic_issues(ast.parse(call), "tui/app.py"))


@pytest.mark.parametrize("call", [
    "error(text)",
    "self.notify(f'{value}')",
    "notification('app', 'Title', text)",
    "alert(title='Title', message=''.join(parts))",
    "ConfirmModal(text)",
])
def test_ast_check_requires_provenance_at_printer_and_gui_sinks(call):
    issues = _diagnostic_issues(ast.parse(call), "example.py")
    assert any("template is not a source literal" in reason for _, reason in issues)
