"""Syntax shared by stored identities and their public representations."""

import re

# Slots are canonical positive decimal numbers. Account creation has no
# application-level upper bound.
SLOT_PATTERN = r"[1-9][0-9]*"
_SLOT = re.compile(SLOT_PATTERN)
# Address-shaped public data uses RFC 5322 atext and the dot separator.
_EMAIL_ADDRESS = r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+"
EMAIL_ADDRESS = re.compile(_EMAIL_ADDRESS, re.ASCII)
_SELECTOR_EMAIL = re.compile(_EMAIL_ADDRESS + r"\.[A-Za-z]{2,}", re.ASCII)
_UUID = re.compile(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}")


def capture_email(value: object) -> bool:
    """A provider identity must supply a nonempty email field."""
    return isinstance(value, str) and bool(value)


def valid_email(value: object) -> bool:
    return isinstance(value, str) and _SELECTOR_EMAIL.fullmatch(value) is not None


def valid_organization_uuid(value: str) -> bool:
    return value == "" or _UUID.fullmatch(value) is not None


def slot_text(value: object) -> str | None:
    if type(value) is int:
        return str(value) if value > 0 else None
    if isinstance(value, str) and _SLOT.fullmatch(value):
        return value
    return None
