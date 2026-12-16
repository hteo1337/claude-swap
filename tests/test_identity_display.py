"""Parity of account labels with the running claude-swap revision."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from textual.app import App

from claude_swap import cli, json_output, menubar, printer
from claude_swap.autoswitch import PollEvent, QuarantineEvent, SwitchEvent, UnquarantineEvent
from claude_swap.models import AccountSnapshot, AccountsSnapshot
from claude_swap.switcher import ClaudeAccountSwitcher
from claude_swap.tui.app import CswapApp
from claude_swap.tui.autoview import event_text
from claude_swap.tui.dashboard import DashboardScreen
from claude_swap.tui.data import ActionResult, run_action
from claude_swap.tui.modals import TokenForm
from claude_swap.tui.widgets import account_card_text, mini_account_text
from claude_swap.usage_store import UsageEntry


@pytest.mark.parametrize("email", [
    "sk-live@example.test",
    "accounts@sk-test.example.test",
    "ordinary@example.test",
])
def test_account_identity_display_matches_running_pin(email, tmp_path, monkeypatch):
    account = AccountSnapshot(
        number="2", email=email, org_name="sk-test Research",
        org_uuid="E6AA6EF7-9358-47C6-B225-3996B5E4E2D9",
        is_active=True, kind="oauth", switchable=True, usage=UsageEntry(),
    )
    aliased = replace(account, alias="sk-live")
    snapshot = AccountsSnapshot(active_number="2", accounts=(aliased,), taken_at=0)
    dashboard = SimpleNamespace(app=SimpleNamespace(snapshot=snapshot, tag_shown=lambda _: True))

    src = {"number": 1, "email": "from@example.test"}
    dest = {"number": 2, "email": email}
    switch = SwitchEvent(trigger="proactive", from_ref=src, to_ref=dest)
    poll = PollEvent(active=dest, headroom={"2": 18}, threshold=90)
    unquarantine = UnquarantineEvent(number="2", email=email)
    quarantine = QuarantineEvent(number="2", email=email, reason="invalid_grant")
    switcher = SimpleNamespace(
        backup_dir=tmp_path, desktop_removal_note=lambda _: "",
        account_identity=lambda _: {"email": email}, switch_to=Mock(), add_account_from_token=Mock(),
    )
    result = ClaudeAccountSwitcher._switch_result_from_op(
        switcher, {"from": src, "to": dest, "warnings": []}, "direct",
    )

    notifications = []
    monkeypatch.setattr(App, "notify", lambda _, message, **kwargs: notifications.append(message))
    app = CswapApp(switcher)
    monkeypatch.setattr(app, "request_refresh", lambda: None)
    modal = Mock()
    monkeypatch.setattr(app, "push_screen", modal)
    app._action_done("Switch", ActionResult(ok=True, output="", payload=result), False)
    app.confirm_remove("2", email)
    remove_confirmation = modal.call_args.args[0]._message
    app.snapshot = snapshot
    app._on_token_form(TokenForm("", None, 2))
    overwrite_confirmation = modal.call_args.args[0]._message

    # The running pin rendered captured stdout. The current action modal only
    # accepts account results explicitly emitted as display text.
    emit_account = getattr(printer, "print_account_display", print)
    addition = run_action(lambda: emit_account(f"Added Account 2: {email} [sk-test Research]"))
    app._action_done("Add account", addition, True)
    add_result = modal.call_args.args[0]._output.strip()
    app._action_done("Add account", addition, False)
    serialize = getattr(json_output, "bounded_json", lambda payload: payload)

    observed = {
        "menu row": menubar.format_account_label(2, email, None),
        "menu alias row": menubar.format_account_label(2, email, None, alias=aliased.alias),
        "menu title": menubar.format_title(email, None, menubar.MenuBarSettings(show_account_name=True)),
        "menu alias title": menubar.format_title(email, None, menubar.MenuBarSettings(), alias=aliased.alias),
        "card label": account_card_text(account, 90, now=0).plain.splitlines()[0],
        "compact label": mini_account_text(account, now=0).plain,
        "card alias": account_card_text(aliased, 90, now=0).plain.splitlines()[0],
        "remove row": DashboardScreen._remove_entries(dashboard)[0][0],
        "disable row": DashboardScreen._disable_entries(dashboard)[0][0],
        "poll text": poll.human(),
        "switch text": switch.human(),
        "switch history event": event_text(switch).plain[10:],
        "quarantine text": quarantine.human(),
        "back in rotation": unquarantine.human(),
        "switch JSON account": switch.to_json()["to"],
        "switch JSON message": serialize(result)["message"],
        "switch notification": notifications[0],
        "remove confirmation": remove_confirmation,
        "overwrite confirmation": overwrite_confirmation,
        "add result": add_result,
        "account result notification": notifications[1],
        "desktop account view": cli._desktop_other_account_note(switcher, "other@example.test", "2"),
        "switch history menu": menubar.parse_switch_history(
            "2026-01-02 03:04:05,006 - INFO - Switched from account 1 to 2"
        ),
    }
    assert observed == {
        "menu row": f"2  {email}  usage unavailable",
        "menu alias row": f"2  sk-live  ({email})  usage unavailable",
        "menu title": f"{menubar.ICON} {email.split('@', 1)[0]}",
        "menu alias title": f"{menubar.ICON} sk-live",
        "card label": f" 2  {email}  [sk-test Research]   ● active",
        "compact label": f" 2  {email}  [sk-test Research]   usage unknown",
        "card alias": f" 2  sk-live ({email})  [sk-test Research]   ● active",
        "remove row": f"2  sk-live ({email})  [sk-test Research]",
        "disable row": f"2  sk-live ({email})   → disable",
        "poll text": f"Account-2 ({email}): 82% used (switch at 90%)",
        "switch text": f"Switched Account-1 -> Account-2 ({email}) (proactive)",
        "switch history event": f"Switched Account-1 -> Account-2 ({email}) (proactive)",
        "quarantine text": (
            f"Account-2 ({email}) quarantined: invalid_grant. "
            "Log in with it and run 'cswap --add-account --slot 2' to recover."
        ),
        "back in rotation": f"Account-2 ({email}) back in rotation (credentials-replaced)",
        "switch JSON account": dest,
        "switch JSON message": f"Switched to Account-2 ({email})",
        "switch notification": f"Switched to {email}",
        "remove confirmation": (
            f"Remove account 2 ({email})?\n\nIts stored credentials and config backup are deleted."
        ),
        "overwrite confirmation": f"Slot 2 is occupied by {email}. Overwrite?",
        "add result": f"Added Account 2: {email} [sk-test Research]",
        "account result notification": f"Added Account 2: {email} [sk-test Research]",
        "desktop account view": (
            f"Last signed in as Account-2 ({email}), not other@example.test. "
            "Sign out in that window and sign in again to change it."
        ),
        "switch history menu": ["1 → 2   2026-01-02 03:04"],
    }
