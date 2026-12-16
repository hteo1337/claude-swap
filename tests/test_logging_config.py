"""Tests for claude_swap.logging_config."""

from __future__ import annotations

import logging
import os
import stat
from pathlib import Path

import pytest

from claude_swap.logging_config import setup_logging


def test_setup_does_not_create_dir(tmp_path: Path):
    """Calling setup_logging must not materialize the log directory.

    The log dir lives under the cswap backup root; pre-creating it laid down
    cache/log artifacts that later tripped the legacy → XDG migration
    collision check (see paths.migrate_legacy_backup_dir).
    """
    log_dir = tmp_path / "should-not-exist"
    logger = setup_logging(log_dir)
    try:
        assert not log_dir.exists()
        # File handler is registered but stays unopened until first emit.
        assert logger.handlers
    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)


def test_dir_is_created_on_first_log(tmp_path: Path):
    log_dir = tmp_path / "lazy"
    logger = setup_logging(log_dir)
    try:
        assert not log_dir.exists()
        logger.warning("trigger")
        for handler in logger.handlers:
            handler.flush()
        assert log_dir.is_dir()
        assert (log_dir / "claude-swap.log").exists()
    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)


def test_debug_adds_console_handler(tmp_path: Path):
    log_dir = tmp_path / "dbg"
    logger = setup_logging(log_dir, debug=True)
    try:
        assert logger.level == logging.DEBUG
        assert any(
            isinstance(h, logging.StreamHandler)
            and not isinstance(h, logging.FileHandler)
            for h in logger.handlers
        )
    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_new_log_and_rotated_log_are_private(tmp_path: Path):
    log_dir = tmp_path / "logs"
    log_file = log_dir / "claude-swap.log"
    logger = setup_logging(log_dir)
    handler = logger.handlers[0]
    handler.maxBytes = 1
    old_umask = os.umask(0)
    try:
        logger.info("first record")
        logger.info("trigger rollover")
        assert stat.S_IMODE(log_dir.stat().st_mode) == 0o700
        for path in (log_file, log_dir / "claude-swap.log.1"):
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
    finally:
        os.umask(old_umask)
        handler.close()
        logger.removeHandler(handler)


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_setup_tightens_existing_logs_without_emitting(tmp_path):
    log_dir = tmp_path / "logs"
    log_dir.mkdir()
    log_dir.chmod(0o755)
    files = [log_dir / name for name in ("claude-swap.log", "claude-swap.log.1", "claude-swap.log.9")]
    for path in files:
        path.write_text("existing log\n", encoding="utf-8")
        path.chmod(0o644)

    logger = setup_logging(log_dir)
    try:
        assert stat.S_IMODE(log_dir.stat().st_mode) == 0o700
        for path in files:
            assert stat.S_IMODE(path.stat().st_mode) == 0o600
            assert path.read_text(encoding="utf-8") == "existing log\n"
    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)


@pytest.mark.skipif(os.name == "nt", reason="Windows may require symlink privileges")
@pytest.mark.parametrize("name", [None, "claude-swap.log", "claude-swap.log.2"])
def test_setup_refuses_log_symlinks(tmp_path, name):
    log_dir = tmp_path / "logs"
    target = tmp_path / "target"
    if name is None:
        target.mkdir()
        target.chmod(0o755)
        log_dir.symlink_to(target, target_is_directory=True)
    else:
        log_dir.mkdir()
        target.write_text("untouched\n", encoding="utf-8")
        target.chmod(0o644)
        (log_dir / name).symlink_to(target)
    mode = stat.S_IMODE(target.stat().st_mode)

    with pytest.raises(OSError, match="Refusing"):
        setup_logging(log_dir)

    assert stat.S_IMODE(target.stat().st_mode) == mode
    if name is not None:
        assert target.read_text(encoding="utf-8") == "untouched\n"


@pytest.mark.skipif(os.name == "nt", reason="Windows may require symlink privileges")
def test_lazy_open_refuses_a_log_symlink_created_after_setup(tmp_path):
    logger = setup_logging(tmp_path)
    handler = logger.handlers[0]
    target = tmp_path / "target"
    target.write_text("untouched\n", encoding="utf-8")
    (tmp_path / "claude-swap.log").symlink_to(target)
    try:
        with pytest.raises(OSError, match="Refusing"):
            handler._open()
        assert target.read_text(encoding="utf-8") == "untouched\n"
    finally:
        handler.close()
        logger.removeHandler(handler)


def test_file_and_console_handlers_bound_exception_diagnostics(tmp_path, capsys):
    logger = setup_logging(tmp_path, debug=True)
    marker = "synthetic-logger-exception-marker"
    try:
        try:
            raise OSError(marker)
        except OSError as exc:
            logger.exception("Credential read failed: %s", exc)
        output = capsys.readouterr().err
        logged = (tmp_path / "claude-swap.log").read_text(encoding="utf-8")
        for text in (output, logged):
            assert "Credential read failed: OSError" in text
            assert marker not in text
            assert "Traceback" not in text
    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)


def test_preformatted_exception_text_is_omitted_from_both_handlers(tmp_path, capsys):
    logger = setup_logging(tmp_path, debug=True)
    marker = "synthetic-preformatted-log-marker"
    try:
        try:
            raise OSError(marker)
        except OSError as exc:
            logger.warning("Read failed: %s", str(exc), exc_info=True)
            joined = " ".join(("Joined detail:", str(exc)))
            logger.warning(joined, exc_info=True, stack_info=True)
        for text in (capsys.readouterr().err, (tmp_path / "claude-swap.log").read_text()):
            assert marker not in text
            assert "Read failed:" in text
            assert "Traceback" not in text and "Joined detail:" not in text
    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)


def test_unknown_setting_key_does_not_reach_either_handler(tmp_path, capsys):
    import json

    from claude_swap.settings import log_unrecognized_keys, settings_path

    marker = "sk-ant-oat01-synthetic-settings-log-marker"
    settings_path(tmp_path).write_text(json.dumps({marker: True}))
    logger = setup_logging(tmp_path, debug=True)
    try:
        log_unrecognized_keys(tmp_path)
        for text in (capsys.readouterr().err, (tmp_path / "claude-swap.log").read_text()):
            assert "An unknown key has no effect" in text
            assert marker not in text
    finally:
        for handler in logger.handlers[:]:
            handler.close()
            logger.removeHandler(handler)
