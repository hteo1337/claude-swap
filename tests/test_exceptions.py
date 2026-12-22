import binascii
import errno
import json
import ssl
from urllib.error import HTTPError, URLError

import pytest

from claude_swap.exceptions import ClaudeSwitchError, CredentialWriteError, exception_text
from claude_swap.macos_keychain import KeychainError, KeychainTimeout


@pytest.mark.parametrize(("error", "show_message"), [
    (ClaudeSwitchError("controlled message"), True),
    (CredentialWriteError("controlled subclass message"), True),
    (KeychainError("controlled operation failure"), True),
    (KeychainTimeout("controlled timeout"), True),
    (json.JSONDecodeError("Expecting value", "fixture", 0), True),
    (binascii.Error("Incorrect padding"), True),
    (OSError(errno.EIO, "I/O error", "fixture.json"), True),
    (PermissionError(errno.EACCES, "Permission denied", "fixture.json"), True),
    (URLError("synthetic marker"), False),
    (HTTPError("https://example.test", 503, "synthetic marker", None, None), False),
    (ssl.SSLError("synthetic marker"), False),
    (UnicodeDecodeError("utf-8", b"fixture", 0, 1, "synthetic marker"), False),
    (RuntimeError("synthetic marker"), False),
])
def test_exception_text(error, show_message):
    name = type(error).__name__
    assert exception_text(error) == (str(error) if show_message else name)
    assert exception_text(error, include_type=True) == (
        f"{name}: {error}" if show_message else name
    )
