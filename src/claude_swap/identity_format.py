"""Syntax shared by stored identities and their public representations."""

import re

# Slots are canonical positive decimal numbers. Account creation has no
# application-level upper bound.
SLOT_PATTERN = r"[1-9][0-9]*"
_SLOT = re.compile(SLOT_PATTERN)
# Backup filenames contain the captured address, so reject path separators
# and other characters that the filename cannot represent across platforms.
_EMAIL = re.compile(r"[a-zA-Z0-9._%+'-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", re.ASCII)
_UUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")


def valid_email(value: object) -> bool:
    return isinstance(value, str) and _EMAIL.fullmatch(value) is not None


def valid_organization_uuid(value: str) -> bool:
    return value == "" or _UUID.fullmatch(value) is not None


def slot_text(value: object) -> str | None:
    if type(value) is int:
        return str(value) if value > 0 else None
    if isinstance(value, str) and _SLOT.fullmatch(value):
        return value
    return None
