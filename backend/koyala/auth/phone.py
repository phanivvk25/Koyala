"""Phone numbers: normalisation, masking and the keyed lookup hash.

Koyala never stores a phone number in the clear. Accounts hold only
`PhoneHasher.lookup(e164)` (HMAC-SHA256 under KOYALA_PHONE_HMAC_KEY), which is
enough to find the account at sign-in, plus a masked form for display
("+91 ••••••3210"). Data minimisation: Compliance §5.
"""

from __future__ import annotations

import hashlib
import hmac
import re

# Indian mobile numbers: 10 digits starting 6-9 (TRAI numbering plan).
_IN_MOBILE = re.compile(r"[6-9]\d{9}")


class InvalidPhone(ValueError):
    pass


def normalize_phone(raw: str) -> str:
    """Return the E.164 form of an Indian mobile number, or raise InvalidPhone.

    Accepts "+91 98765 43210", "09876543210", "98765-43210" and similar.
    """
    digits = re.sub(r"[\s\-().]", "", raw or "")
    if digits.startswith("+"):
        digits = digits[1:]
        if not digits.startswith("91"):
            raise InvalidPhone("only Indian (+91) mobile numbers are supported")
        digits = digits[2:]
    elif len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if not _IN_MOBILE.fullmatch(digits):
        raise InvalidPhone("not a valid Indian mobile number")
    return f"+91{digits}"


def mask_phone(e164: str) -> str:
    return f"{e164[:3]} {'•' * (len(e164) - 7)}{e164[-4:]}"


class PhoneHasher:
    """Keyed hashes for phone lookup, OTP codes and client IPs (one key, separate labels)."""

    def __init__(self, key: str) -> None:
        if len(key) < 32:
            raise ValueError("phone HMAC key must be at least 32 characters")
        self._key = key.encode()

    def _mac(self, label: str, value: str) -> str:
        return hmac.new(self._key, f"{label}:{value}".encode(), hashlib.sha256).hexdigest()

    def lookup(self, e164: str) -> str:
        return self._mac("phone", e164)

    def code(self, request_id: str, code: str) -> str:
        return self._mac("otp", f"{request_id}:{code}")

    def ip(self, ip: str) -> str:
        return self._mac("ip", ip)
