"""Logging configuration for Claude Swap."""

import logging
import os
import stat
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path, PurePath

from claude_swap.diagnostics import public_error_message


_LOG_NAME = "claude-swap.log"


def _is_reparse_point(info: os.stat_result) -> bool:
    return bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


@contextmanager
def _private_directory(path: Path):
    # Check the directory itself even on Windows, where O_NOFOLLOW and
    # POSIX directory modes are unavailable.
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or _is_reparse_point(info):
        raise OSError(f"Refusing non-directory log path: {path}")
    if os.name == "nt":
        yield None
        return
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fchmod(fd, 0o700)
        yield fd
    finally:
        os.close(fd)


def _open_private_log(path: Path, flags: int, directory_fd: int | None) -> int:
    name = path if directory_fd is None else path.name
    try:
        existing = os.lstat(name, dir_fd=directory_fd)
    except FileNotFoundError:
        pass
    else:
        if not stat.S_ISREG(existing.st_mode) or _is_reparse_point(existing):
            raise OSError(f"Refusing non-regular log file: {path}")

    fd = os.open(
        name, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0),
        0o600, dir_fd=directory_fd,
    )
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(f"Refusing non-regular log file: {path}")
        if directory_fd is not None:
            os.fchmod(fd, 0o600)
    except BaseException:
        os.close(fd)
        raise
    return fd


def _tighten_existing_logs(log_dir: Path) -> None:
    try:
        with _private_directory(log_dir) as directory_fd:
            for name in os.listdir(log_dir if directory_fd is None else directory_fd):
                stem, _, suffix = name.rpartition(".")
                if name == _LOG_NAME or (stem == _LOG_NAME and suffix.isdecimal()):
                    try:
                        fd = _open_private_log(log_dir / name, os.O_RDONLY, directory_fd)
                    except FileNotFoundError:
                        continue  # another cswap process rotated it
                    os.close(fd)
    except FileNotFoundError:
        pass  # first emit creates the directory


class _LazyDirRotatingFileHandler(RotatingFileHandler):
    """RotatingFileHandler that creates its parent dir on first emit.

    Keeps the backup root from being materialized just because the switcher
    was instantiated. Necessary so a no-op run (e.g. ``cswap --status`` with
    no managed accounts) doesn't lay down ``cache/`` or log files inside the
    XDG path, which would later trip the legacy → XDG migration collision
    check if a legacy directory appeared between runs.
    """

    def _open(self):  # type: ignore[override]
        path = Path(self.baseFilename)
        try:
            path.parent.mkdir(mode=0o700, parents=True)
        except FileExistsError:
            pass
        with _private_directory(path.parent) as directory_fd:
            return self._builtin_open(
                path,
                self.mode,
                encoding=self.encoding,
                errors=self.errors,
                opener=lambda path, flags: _open_private_log(
                    Path(path), flags, directory_fd
                ),
            )

    def doRollover(self):
        _tighten_existing_logs(Path(self.baseFilename).parent)
        super().doRollover()


class _DiagnosticFilter(logging.Filter):
    """Strip tracebacks and render exception arguments before any handler formats them."""

    @staticmethod
    def _argument(value):
        if isinstance(value, BaseException):
            return public_error_message(value)
        if isinstance(value, (str, int, float, PurePath)) or value is None:
            return value
        return type(value).__name__

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self._argument(record.msg)
        if isinstance(record.args, dict):
            record.args = {key: self._argument(value) for key, value in record.args.items()}
        else:
            record.args = tuple(self._argument(value) for value in (record.args or ()))
        if record.exc_info or record.exc_text:
            cause = record.exc_info[1] if record.exc_info else None
            try:
                message = record.getMessage()
            except (TypeError, ValueError):
                message = "Diagnostic formatting failed"
            record.msg = f"{message} ({public_error_message(cause)})"
            record.args = ()
        record.exc_info = None
        record.exc_text = None
        record.stack_info = None
        return True


def setup_logging(log_dir: Path, debug: bool = False) -> logging.Logger:
    """Setup logging with file and optional console output.

    The log directory is *not* created eagerly; it materializes on the first
    log record actually written, via ``_LazyDirRotatingFileHandler``.

    Args:
        log_dir: Directory to store log files.
        debug: Enable debug logging to console.

    Returns:
        Configured logger instance.
    """
    _tighten_existing_logs(log_dir)
    logger = logging.getLogger("claude-swap")
    logger.setLevel(logging.DEBUG if debug else logging.INFO)

    # Clear any existing handlers
    logger.handlers.clear()

    # File handler - opens lazily so the dir is only created when something
    # is actually logged.
    log_file = log_dir / _LOG_NAME
    file_handler = _LazyDirRotatingFileHandler(
        log_file,
        maxBytes=1024 * 1024,  # 1MB
        backupCount=3,
        delay=True,
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(
        logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
    )
    file_handler.addFilter(_DiagnosticFilter())
    logger.addHandler(file_handler)

    # Console handler for debug mode
    if debug:
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.DEBUG)
        console_handler.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
        console_handler.addFilter(_DiagnosticFilter())
        logger.addHandler(console_handler)

    return logger
