"""Parity of account labels with the running claude-swap revision."""

import os
import sys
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
def test_account_identity_display_matches_running_pin(email, tmp_path, monkeypatch, request):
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
    _observe(request, observed)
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


def _observe(request, data):
    """Write fixture-only public output for the two-revision runner."""
    import json
    import os
    from pathlib import Path

    target = os.environ.get("CSWAP_PARITY_OUTPUT")
    if target:
        path = Path(target) / f"{request.node.name}.json"
        path.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True), encoding="utf-8")


@pytest.fixture
def fixture_cli(monkeypatch, capsys):
    import sys

    def run(*args, switcher=None):
        with monkeypatch.context() as patch:
            patch.setattr(sys, "argv", ["cswap", *args])
            patch.setattr("os.geteuid", lambda: 1000, raising=False)
            if switcher is not None:
                patch.setattr(cli, "ClaudeAccountSwitcher", lambda **kwargs: switcher)
            try:
                cli.main()
            except SystemExit as exc:
                status = exc.code
            else:
                status = 0
        captured = capsys.readouterr()
        return status, captured.out, captured.err

    return run


@pytest.mark.no_oauth_profile_fake
@pytest.mark.parametrize("email", [
    "ordinary@example.test",
    "o'connor@example.test",
    "billing=tag@example.test",
    "sk-live@example.test",
    "accounts@sk-test.example.test",
    '"billing alerts"@example.test',
    "élodie@example.test",
    "a" * 60 + "@" + "b" * 60 + "." + "c" * 22 + ".test",
])
def test_capture_list_status_parity(
    request, temp_home, mock_claude_config, monkeypatch, fixture_cli, email,
):
    import io
    import json
    from claude_swap import oauth
    from tests.test_add_account_identity import CREDS, _switcher

    org = "A98CCF14-1000-4123-8CC2-48D88B1322BA"
    uuid = "8d6ad0c5-5238-4768-8fee-ed54422a591a"
    label = "O’Reilly – Example GmbH"
    switcher = _switcher(temp_home, mock_claude_config, email, org)
    switcher._get_claude_config_path().write_text(json.dumps({
        "oauthAccount": {"emailAddress": email, "organizationUuid": org,
                         "organizationName": label, "accountUuid": uuid},
    }), encoding="utf-8")
    profile = {"account": {"uuid": uuid, "email": email}, "organization": {"uuid": org}}
    transport = getattr(oauth, "credential_http", oauth)
    opener = "open_no_redirect" if transport is oauth else "urlopen"
    monkeypatch.setattr(transport, opener, lambda *args, **kw: io.BytesIO(json.dumps(profile).encode()))
    monkeypatch.setattr(switcher, "_read_capture_credentials", lambda: CREDS)
    monkeypatch.setattr(switcher, "_collect_usage_entries", lambda accounts, **kw: {
        str(account[0]): UsageEntry() for account in accounts
    })
    monkeypatch.setattr(switcher, "_plans_for_pass", lambda *_args: {})

    added = fixture_cli("add", "--slot", "7", "--alias", "work", switcher=switcher)
    assert added[0] == 0 and email in added[1]
    assert switcher._get_sequence_data()["accounts"]["7"]["email"] == email
    assert switcher._read_account_credentials("7", email)
    assert json.loads(switcher._read_account_config("7", email))["oauthAccount"]["emailAddress"] == email

    listed = fixture_cli("list", "--json", switcher=switcher)
    status = fixture_cli("status", "--json", switcher=switcher)
    assert listed[0] == status[0] == 0
    row, = json.loads(listed[1])["accounts"]
    assert row["email"] == json.loads(status[1])["active"]["email"] == email
    assert row["organizationUuid"] == org
    assert row["organizationName"] == label
    assert row["alias"] == "work"
    _observe(request, {
        "add": added,
        "list": json.loads(listed[1]),
        "status": json.loads(status[1]),
    })


@pytest.mark.parametrize("email", ["ordinary@example.test", "sk-live@example.test", "accounts@sk-test.example.test"])
def test_forced_active_switch_parity(request, temp_home, sample_sequence_data, fixture_cli, email):
    import json
    from tests.test_json_output import _two_account_stores, _install_patches

    switcher, creds, configs, live = _two_account_stores(temp_home, sample_sequence_data)
    data = switcher._get_sequence_data()
    data["accounts"]["1"]["email"] = email
    switcher._write_json(switcher.sequence_file, data)
    cfg = {"oauthAccount": {"emailAddress": email, "accountUuid": "test-uuid-1234"}}
    switcher._get_claude_config_path().write_text(json.dumps(cfg), encoding="utf-8")
    creds[("1", email)] = creds.pop(("1", "test@example.com"))
    configs[("1", email)] = json.dumps(cfg)

    patches = _install_patches(switcher, creds, configs, live)
    try:
        code, stdout, stderr = fixture_cli("--switch-to", "1", "--force", "--json", switcher=switcher)
    finally:
        for patch in patches:
            patch.stop()
    assert code == 0
    payload = json.loads(stdout)
    assert payload["reason"] == "activated"
    assert payload["message"] == f"Activated Account-1 ({email}) from stored backup"
    assert payload["to"]["email"] == email
    _observe(request, {"payload": payload, "stderr": stderr})


def _dashboard(tmp_path, monkeypatch, switcher):
    app = CswapApp(switcher)
    modal = Mock()
    monkeypatch.setattr(app, "request_refresh", lambda: None)
    monkeypatch.setattr(app, "push_screen", modal)
    return app, modal


@pytest.mark.parametrize("email", ["ordinary@example.test", "sk-live@example.test", "accounts@sk-test.example.test"])
def test_dashboard_add_with_unverified_owner_parity(
    request, temp_home, mock_claude_config, tmp_path, monkeypatch, email,
):
    from claude_swap import oauth
    from tests.test_add_account_identity import CREDS, _switcher

    switcher = _switcher(temp_home, mock_claude_config, email)
    monkeypatch.setattr(switcher, "_read_capture_credentials", lambda: CREDS)
    monkeypatch.setattr(oauth, "fetch_oauth_profile", lambda _: None)
    app, modal = _dashboard(tmp_path, monkeypatch, switcher)
    monkeypatch.setattr(app, "_start_action", lambda label, run, show_output=False:
                        app._action_done(label, run_action(run), show_output))
    app._on_add_confirm(True)
    output = modal.call_args.args[0]._output.strip()
    assert "Registering anyway" in output and email in output
    assert switcher._get_sequence_data()["accounts"]["1"]["email"] == email
    _observe(request, output)


@pytest.mark.parametrize(("outcome", "expected"), [
    ("cancelled", "Sign-in cancelled."),
    ("unmanaged", "Save it with: cswap add"),
    ("kept", "Its login was kept"),
    ("added", "To use this account: cswap switch 2"),
    ("updated", "Claude Code now uses the new login."),
])
def test_dashboard_signin_outcomes_parity(
    request, temp_home, mock_claude_config, tmp_path, monkeypatch, outcome, expected,
):
    from contextlib import nullcontext
    from claude_swap import signin
    from tests.test_add_account_identity import CREDS, _switcher

    active = "accounts@sk-test.example.test"
    email = "sk-live@example.test" if outcome == "added" else active
    switcher = _switcher(temp_home, mock_claude_config, active)
    result = SimpleNamespace(email=email, organization_name="", organization_uuid="",
                             account_uuid="fixture-account", credentials=CREDS)
    monkeypatch.setattr(signin, "require_code_input", lambda: None)
    monkeypatch.setattr(signin, "run", lambda *args, **kw: None if outcome == "cancelled" else result)
    monkeypatch.setattr(switcher, "_reject_foreign_credential_capture", lambda creds, *identity: creds)
    monkeypatch.setattr(switcher, "_store_sign_in", lambda *args: (outcome, "2", outcome == "updated"))
    monkeypatch.setattr(switcher, "_activate_stored_login", lambda *args, **kw: None)
    app, modal = _dashboard(tmp_path, monkeypatch, switcher)
    monkeypatch.setattr(app, "suspend", nullcontext)
    app._on_signin_confirm(True)
    output = modal.call_args.args[0]._output.strip()
    assert expected in output
    assert outcome == "cancelled" or email in output
    _observe(request, output)


def test_settings_display_and_history_parity(request, tmp_path, fixture_cli):
    import json

    switcher = SimpleNamespace(backup_dir=tmp_path)
    base_model = "Fable, Claude Opus 4.7"
    config_set = fixture_cli("config", "set", "autoswitch.model", base_model, switcher=switcher)
    assert config_set[0] == 0
    first = fixture_cli("config", "list", "--json", switcher=switcher)
    payload = json.loads(first[1])
    assert payload["path"] == str(tmp_path / "settings.json")
    payload["path"] = "<fixture>/settings.json"
    model, = [row for row in payload["settings"] if row["key"] == "autoswitch.model"]
    assert model["value"] == base_model
    (tmp_path / "settings.local.json").write_text(
        json.dumps({"autoswitch": {"model": "Sonnet"}}), encoding="utf-8",
    )
    unset = fixture_cli("config", "unset", "autoswitch.model", switcher=switcher)
    assert unset[0] == 0 and base_model in unset[1]
    get = fixture_cli("config", "get", "autoswitch.model", "--json", switcher=switcher)
    normal = fixture_cli("config", "set", "autoswitch.model", "Opus", switcher=switcher)
    assert normal[0] == 0 and "Opus" in normal[1]
    history = menubar.parse_switch_history(
        "2026-01-02 03:04:05,006 - INFO - Switched from account 1 to 1000000000\n"
        "sk-test-fixture! - INFO - Switched from account 2 to 3\n"
        "2026-02-31 03:04:05,006 - INFO - Switched from account 4 to 5"
    )
    assert any("1 → 1000000000" in row for row in history)
    _observe(request, {
        "set": config_set, "list": payload, "get": get, "unset": unset,
        "normal": normal, "history": history,
    })


@pytest.fixture
def model_config(tmp_path, fixture_cli):
    switcher = SimpleNamespace(backup_dir=tmp_path)
    return lambda *args: fixture_cli("config", *args, switcher=switcher)


@pytest.mark.parametrize("value", [
    pytest.param("sk-ant-oat01-synthetic-model-setting-marker", id="credential-shaped"),
    pytest.param("Not/An/Accepted/Model", id="invalid-grammar"),
    pytest.param("K, K", id="invalid-list-member"),
])
def test_model_set_rejects_invalid_value_parity(request, tmp_path, model_config, value):
    import json

    assert model_config("set", "autoswitch.model", "Sonnet")[0] == 0
    settings = tmp_path / "settings.json"
    before = settings.read_bytes()

    code, stdout, stderr = model_config("set", "autoswitch.model", value)
    current = json.loads(settings.read_text())["autoswitch"]["model"]
    if os.environ.get("CSWAP_PARITY_BASELINE"):
        assert code == 0 and value in stdout and current == value
    else:
        assert code == 1 and not stdout
        assert value not in stderr and "expects a model name" in stderr
        assert settings.read_bytes() == before and current == "Sonnet"
    _observe(request, {"status": code, "stdout": stdout, "stderr": stderr, "stored": current})


@pytest.mark.parametrize("value", [
    pytest.param("sk-ant-oat01-synthetic-model-setting-marker", id="credential-shaped"),
    pytest.param("Other/invalid/model", id="invalid-grammar"),
    pytest.param("Opus", id="single-model"),
    pytest.param("Fable, Claude Opus 4.7", id="model-list"),
])
@pytest.mark.parametrize("overlay", [False, True], ids=["base", "overlay"])
def test_stored_model_display_parity(request, tmp_path, model_config, value, overlay):
    import json

    base = tmp_path / "settings.json"
    assert model_config("set", "autoswitch.model", "Sonnet")[0] == 0
    path = base.with_name("settings.local.json") if overlay else base
    path.write_text(json.dumps({"autoswitch": {"model": value}}), encoding="utf-8")
    initial = path.read_bytes()

    get_text = model_config("get", "autoswitch.model")
    get_json = model_config("get", "autoswitch.model", "--json")
    list_text = model_config("list")
    list_json = model_config("list", "--json")
    assert all(code == 0 and not stderr for code, _, stderr in (get_text, get_json, list_text, list_json))
    listing, = [line.split(maxsplit=1)[1].strip() for line in list_text[1].splitlines()
                if line.startswith("autoswitch.model ")]
    row, = [row for row in json.loads(list_json[1])["settings"] if row["key"] == "autoswitch.model"]
    observed = {"get_text": get_text[1].strip(), "get_json": json.loads(get_json[1]),
                "list_text": listing, "list_json": row}
    expected = value if (
        os.environ.get("CSWAP_PARITY_BASELINE") or value in {"Opus", "Fable, Claude Opus 4.7"}
    ) else "<redacted>"
    assert observed["get_text"] == observed["list_text"] == expected
    assert row == {"key": "autoswitch.model", "value": expected, "isSet": True}
    assert observed["get_json"] == {"schemaVersion": 1, **row}
    if expected == "<redacted>":
        assert value not in list_text[1] + list_json[1]
    assert path.read_bytes() == initial
    _observe(request, observed)


@pytest.mark.parametrize("value", [
    pytest.param("sk-ant-oat01-synthetic-unset-model-marker", id="credential-shaped"),
    pytest.param("Opus", id="normal-model"),
])
def test_unset_reveals_base_model_parity(request, tmp_path, model_config, value):
    import json

    base = tmp_path / "settings.json"
    base.write_text(json.dumps({"autoswitch": {"model": value}}), encoding="utf-8")
    initial = base.read_bytes()
    overlay = base.with_name("settings.local.json")
    overlay.write_text(json.dumps({"autoswitch": {"model": "Sonnet"}}), encoding="utf-8")

    code, stdout, stderr = model_config("unset", "autoswitch.model")
    expected = value if os.environ.get("CSWAP_PARITY_BASELINE") or value == "Opus" else "<redacted>"
    assert code == 0 and not stderr
    assert stdout.strip() == f"autoswitch.model unset (now {expected}, from settings.json)"
    assert "autoswitch" not in json.loads(overlay.read_text())
    assert base.read_bytes() == initial
    _observe(request, {"stdout": stdout})


@pytest.mark.parametrize("command", ["upgrade", "update", "--upgrade"])
def test_fleet_update_policy(request, temp_home, tmp_path, monkeypatch, fixture_cli, command):
    from claude_swap import paths, update_check
    from claude_swap.settings import set_setting

    monkeypatch.setattr(paths, "get_backup_root", lambda: tmp_path)
    monkeypatch.setattr(paths, "get_legacy_backup_root", lambda: tmp_path)
    set_setting(tmp_path, "updates.check", "true")
    monkeypatch.setattr(update_check, "_install_origin", lambda: (True, None))
    get_method = Mock(return_value="uv")
    monkeypatch.setattr(update_check, "_detect_install_method", get_method)
    network = Mock(side_effect=AssertionError("unexpected network"))
    monkeypatch.setattr(update_check.urllib.request, "urlopen", network)
    subprocess_run = Mock(return_value=SimpleNamespace(returncode=9))
    monkeypatch.setattr(update_check.subprocess, "run", subprocess_run)

    result = fixture_cli(command)
    network.assert_not_called()
    if os.environ.get("CSWAP_PARITY_BASELINE"):
        assert result[0] == 9
        subprocess_run.assert_called_once_with(["uv", "tool", "upgrade", "claude-swap"], check=False)
    else:
        assert result[0] == 1 and "managed by QuotaSwap" in result[2]
        get_method.assert_not_called()
        subprocess_run.assert_not_called()
    _observe(request, {"result": result, "installer_calls": subprocess_run.call_count})


def test_unclaimed_and_unknown_settings_parity(request, tmp_path, fixture_cli):
    import json

    entry = "20261216T143736-e3b0c44298fc-826528"
    switcher = SimpleNamespace(
        backup_dir=tmp_path,
        list_unclaimed_credentials=lambda: {entry: {"configSlot": "fixture-slot", "reason": "fixture-reason"}},
    )
    listed = fixture_cli("unclaimed", switcher=switcher)
    missing = fixture_cli("unclaimed", "--purge", "fixture-absent", switcher=switcher)
    assert listed[0] == 0 and entry in listed[1]
    assert missing[0] == 1
    (tmp_path / "settings.json").write_text('{"fixture-unknown-key": true}', encoding="utf-8")
    config = fixture_cli("config", "list", "--json", switcher=switcher)
    assert config[0] == 0
    payload = json.loads(config[1])
    assert len(payload["unrecognized"]) == 1
    _observe(request, {"unclaimed": listed, "missing": missing, "unrecognized": payload["unrecognized"]})


def test_desktop_reused_window_warning_parity(request, temp_home, mock_claude_config, monkeypatch, fixture_cli):
    from claude_swap import desktop
    from tests.test_add_account_identity import _switcher

    email = "accounts@sk-test.example.test"
    switcher = _switcher(temp_home, mock_claude_config, email)
    monkeypatch.setattr(switcher, "resolve_account", lambda _: ("2", email, ""))
    monkeypatch.setattr(switcher, "desktop_last_account", lambda _: "1")
    monkeypatch.setattr(switcher, "account_identity", lambda _: {"email": "sk-live@example.test"})
    monkeypatch.setattr(desktop, "open_window", lambda _: desktop.OpenResult(pid=7, started=True))
    monkeypatch.setattr(sys, "platform", "darwin")
    result = fixture_cli("desktop", "2", switcher=switcher)
    assert result[0] == 0
    assert "Last signed in as Account-1 (sk-live@example.test)" in result[1]
    _observe(request, result)


@pytest.mark.parametrize("email", ["ordinary@example.test", "sk-live@example.test", "accounts@sk-test.example.test"])
def test_menu_notification_and_history_dispatch_parity(request, tmp_path, monkeypatch, email):
    from claude_swap import app_bundle, launch_agent

    notifications = []
    confirmations = []
    menus = {}
    observed_history = []
    src = {"number": 1, "email": "from@example.test"}
    dest = {"number": 2, "email": email}

    class MenuItem:
        def __init__(self, title, callback=None):
            self.title = title
            self.callback = callback
            self.children = []

        def add(self, item):
            self.children.append(item)

    class FakeApp:
        def __init_subclass__(cls):
            cls.rebuild_menu = lambda self: None
            cls.refresh_async = lambda self: None

        def __init__(self, *args, **kwargs):
            pass

        def run(self):
            self._engine_events.extend([
                SwitchEvent(trigger="proactive", from_ref=src, to_ref=dest, dry_run=True),
                SwitchEvent(trigger="proactive", from_ref=src, to_ref=dest),
                QuarantineEvent(number="2", email=email, reason="invalid_grant"),
            ])
            self._drain_engine_events()
            self.snapshot["accounts"] = [(2, email, True, None, None, "work", False, None, None, False)]
            rumps = sys.modules["rumps"]
            menu = self._history_menu(rumps)
            observed_history.extend(item.title for item in menu.children if item is not None)
            remove = self._remove_menu(rumps).children[0]
            disable = self._disable_menu(rumps).children[0]
            menus.update(remove=remove.title, disable=disable.title)
            remove.callback(None)

    rumps = SimpleNamespace(
        App=FakeApp, Timer=Mock(), MenuItem=MenuItem,
        notification=lambda *parts: notifications.append(parts),
        alert=lambda **fields: confirmations.append(fields) or 0,
    )
    kit = SimpleNamespace(NSApplication=Mock(), NSApplicationActivationPolicyAccessory=1)
    monkeypatch.setitem(sys.modules, "rumps", rumps)
    monkeypatch.setitem(sys.modules, "AppKit", kit)
    monkeypatch.setattr(app_bundle, "maybe_reexec", lambda _: None)
    monkeypatch.setattr(app_bundle, "in_bundle", lambda: True)
    monkeypatch.setattr(launch_agent, "write_worker_stamp", lambda _: None)
    monkeypatch.setattr(menubar, "framework_build_warning", lambda: "")
    (tmp_path / "claude-swap.log").write_text(
        "2026-01-02 03:04:05,006 - INFO - Switched from account 1 to 2\n",
        encoding="utf-8",
    )
    switcher = SimpleNamespace(
        backup_dir=tmp_path, _get_claude_config_path=lambda: tmp_path / "config",
        desktop_removal_note=lambda _: "", _logger=Mock(),
    )
    assert menubar.run(switcher) == 0
    assert len(notifications) == 2 and all(email in parts[2] for parts in notifications)
    assert observed_history[0] == "1 → 2   2026-01-02 03:04"
    assert all(email in title for title in menus.values())
    assert confirmations[0]["message"] == "Remove account 2?"
    _observe(request, {"notifications": notifications, "history": observed_history,
                       "menus": menus, "confirmations": confirmations})


def test_update_provenance_and_duplicate_settings_parity(request, tmp_path, monkeypatch, registry_dist):
    from claude_swap import paths, update_check
    from claude_swap.settings import load_update_settings

    monkeypatch.setattr(paths, "get_backup_root", lambda: tmp_path)
    monkeypatch.setattr(paths, "get_legacy_backup_root", lambda: tmp_path)
    (tmp_path / "settings.json").write_text(
        '{"updates": {"check": false, "check": true}}', encoding="utf-8",
    )

    assert update_check._install_origin()[0]
    (registry_dist / "METADATA").write_text(
        "Metadata-Version: 2.4\nName: unrelated\nVersion: 999.0\n", encoding="utf-8",
    )
    observed = {
        "duplicate_opt_in": load_update_settings(tmp_path).check,
        "verified_registry": update_check._install_origin()[0],
    }
    if not os.environ.get("CSWAP_PARITY_BASELINE"):
        assert observed == {"duplicate_opt_in": False, "verified_registry": False}
    _observe(request, observed)


def test_passive_update_policy_parity(request, temp_home, tmp_path, monkeypatch, fixture_cli):
    from claude_swap import paths, update_check
    from claude_swap.settings import set_setting

    monkeypatch.setattr(paths, "get_backup_root", lambda: tmp_path)
    monkeypatch.setattr(paths, "get_legacy_backup_root", lambda: tmp_path)
    set_setting(tmp_path, "updates.check", "true")
    check = Mock(return_value="Fixture update hint.")
    monkeypatch.setattr(update_check, "check_for_update", check)
    result = fixture_cli("list", switcher=Mock(backup_dir=tmp_path))
    assert result[0] == 0
    if os.environ.get("CSWAP_PARITY_BASELINE"):
        check.assert_called_once()
    else:
        check.assert_not_called()
    _observe(request, {"result": result, "lookup_calls": check.call_count})


@pytest.mark.parametrize("command", ["switch", "auto"])
@pytest.mark.parametrize("source", ["base", "overlay", "option"])
@pytest.mark.parametrize("valid", [False, True], ids=["invalid", "normal"])
def test_model_input_at_command_boundary_parity(
    request, temp_home, mock_claude_config, monkeypatch, fixture_cli, command, source, valid,
):
    import json
    import re
    from claude_swap import autoswitch
    from claude_swap.settings import load_settings
    from tests.test_autoswitch import EngineHarness, _entry_for

    harness = EngineHarness(temp_home)
    harness.seed(1, "ordinary@example.test")
    harness.make_live("ordinary@example.test", 1)
    switcher = harness.switcher
    marker = "sk-ant-oat01-synthetic-switch-model-marker"
    model = "Fable, Claude Opus 4.7" if valid else marker
    args = ["switch", "--strategy", "best"] if command == "switch" else ["auto", "--once", "--dry-run"]
    base = switcher.backup_dir / "settings.json"
    if source == "option":
        args += ["--model", model]
    else:
        path = base
        if source == "overlay":
            base.write_text(json.dumps({"autoswitch": {"model": "Sonnet"}}), encoding="utf-8")
            path = base.with_name("settings.local.json")
        path.write_text(json.dumps({"autoswitch": {"model": model}}), encoding="utf-8")

    before = {path.name: path.read_bytes() for path in switcher.backup_dir.glob("settings*.json")}
    usage = {"five_hour": {"pct": 21.0}, "seven_day": {"pct": 24.0}}
    monkeypatch.setattr(switcher, "usage_entries_by_account",
                        lambda **kw: {"1": _entry_for(usage, harness.clock.now)})
    engine = autoswitch.AutoSwitchEngine
    monkeypatch.setattr(autoswitch, "AutoSwitchEngine", lambda *a, **kw: engine(*a, clock=harness.clock, **kw))

    def read_outputs():
        text_result = fixture_cli(*args, switcher=switcher)
        json_result = fixture_cli(*args, "--json", switcher=switcher)
        if command == "auto":
            payload = [json.loads(line) for line in json_result[1].splitlines()]
            for event in payload:
                event.pop("ts", None)
            code, stdout, stderr = text_result
            text_result = (code, re.sub(r"^\d{2}:\d{2}:\d{2}  ", "<clock>  ", stdout, flags=re.M), stderr)
        else:
            payload = json.loads(json_result[1]) if json_result[1] else None
        return text_result, json_result, payload

    text_result, json_result, payload = read_outputs()

    baseline = bool(os.environ.get("CSWAP_PARITY_BASELINE"))
    assert text_result[0] == json_result[0]
    shown = json.dumps(payload)
    if not valid and not baseline:
        assert all(marker not in part for part in (*text_result[1:], *json_result[1:]))
        if source == "option":
            assert text_result[0] == 2 and "--model" in text_result[2]
            assert not text_result[1] and not json_result[1]
        else:
            assert load_settings(switcher.backup_dir).model is None
            if command == "switch":
                assert payload["reason"] == "only-one-account" and "models" not in payload
            else:
                assert not any(event["event"] == "config-warning" for event in payload)
    else:
        assert model in text_result[1]
        assert ("Fable" if valid else marker) in shown
        if command == "switch":
            assert payload["models"] == (["Fable", "Claude Opus 4.7"] if valid else [marker])
            assert payload["reason"] == "only-one-account"
        else:
            assert any(event["event"] == "config-warning" for event in payload)
    assert {path.name: path.read_bytes() for path in switcher.backup_dir.glob("settings*.json")} == before
    if not valid and not baseline and source != "option":
        for name in before:
            (switcher.backup_dir / name).unlink()
        no_model_text, no_model_json, no_model_payload = read_outputs()
        assert (text_result, json_result[0], json_result[2], payload) == (
            no_model_text, no_model_json[0], no_model_json[2], no_model_payload,
        )
    _observe(request, {"text": text_result, "json_status": json_result[0],
                       "json_stderr": json_result[2], "json_payload": payload})
