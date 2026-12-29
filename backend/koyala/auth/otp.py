"""One-time codes sent by SMS for phone sign-in (PRD FR-ONB-04, TDD §9).

A sign-in is a *challenge*: a random 6-digit code is sent to the phone and only
its keyed hash is stored. A challenge expires after OTP_TTL, allows
MAX_ATTEMPTS guesses and works once. Requests are rate limited per phone and
per client IP; limits are counted from stored challenges, so they hold across
API instances when the store is the database.
"""

from __future__ import annotations

import hmac
import logging
import secrets
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Protocol

from koyala.auth.phone import PhoneHasher, mask_phone, normalize_phone

log = logging.getLogger(__name__)

OTP_DIGITS = 6
OTP_TTL = timedelta(minutes=5)
MAX_ATTEMPTS = 5
RESEND_COOLDOWN = timedelta(seconds=30)
MAX_PER_PHONE_PER_HOUR = 5
MAX_PER_IP_PER_HOUR = 20
# Challenges are kept this long for rate limiting, then purged.
RETENTION = timedelta(hours=24)

SMS_TEXT = {
    "en": "{code} is your Koyala sign-in code. It expires in 5 minutes. Never share it.",
    "hi": "{code} आपका Koyala साइन-इन कोड है। यह 5 मिनट में समाप्त हो जाएगा। इसे किसी से साझा न करें।",
    "te": "{code} మీ Koyala సైన్-ఇన్ కోడ్. ఇది 5 నిమిషాల్లో ముగుస్తుంది. దీన్ని ఎవరితోనూ పంచుకోకండి.",
}


class OtpError(Exception):
    pass


class InvalidCode(OtpError):
    """Wrong, expired, used or exhausted code. One error for all, so callers can't probe."""


class RateLimited(OtpError):
    def __init__(self, retry_after: int) -> None:
        super().__init__(f"too many requests; retry after {retry_after}s")
        self.retry_after = retry_after


@dataclass(frozen=True)
class Challenge:
    id: str
    phone_lookup: str
    phone_masked: str
    code_hash: str
    ip_hash: str
    created_at: datetime
    expires_at: datetime
    attempts: int = 0
    consumed_at: datetime | None = None


@dataclass(frozen=True)
class VerifiedPhone:
    lookup: str
    masked: str


class OtpStore(Protocol):
    def add(self, challenge: Challenge) -> None: ...

    def recent_for_phone(self, phone_lookup: str, since: datetime) -> list[datetime]:
        """created_at of the phone's challenges since `since`, newest first."""
        ...

    def count_for_ip(self, ip_hash: str, since: datetime) -> int: ...

    def attempt(self, challenge_id: str, code_hash: str, now: datetime) -> Challenge | None:
        """Atomically count one guess; return the challenge if it matched and was usable.

        A match consumes the challenge. Unknown, expired, consumed or exhausted
        challenges return None (and are not modified).
        """
        ...

    def purge(self, before: datetime) -> int: ...

    def delete_phone(self, phone_lookup: str) -> None: ...


class SmsSender(Protocol):
    def send(self, phone_e164: str, text: str, code: str) -> None:
        """Deliver the sign-in code. `code` is passed separately for template-based APIs."""
        ...


class LogSmsSender:
    """Development stand-in: logs the code instead of sending it. Refused in production."""

    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send(self, phone_e164: str, text: str, code: str) -> None:
        self.sent.append((phone_e164, code))
        log.warning("DEV ONLY - SMS to %s: %s", mask_phone(phone_e164), text)


class InMemoryOtpStore:
    def __init__(self) -> None:
        self._items: dict[str, Challenge] = {}
        self._lock = threading.Lock()

    def add(self, challenge: Challenge) -> None:
        with self._lock:
            self._items[challenge.id] = challenge

    def recent_for_phone(self, phone_lookup: str, since: datetime) -> list[datetime]:
        with self._lock:
            times = [
                c.created_at
                for c in self._items.values()
                if c.phone_lookup == phone_lookup and c.created_at >= since
            ]
        return sorted(times, reverse=True)

    def count_for_ip(self, ip_hash: str, since: datetime) -> int:
        with self._lock:
            return sum(
                1 for c in self._items.values() if c.ip_hash == ip_hash and c.created_at >= since
            )

    def attempt(self, challenge_id: str, code_hash: str, now: datetime) -> Challenge | None:
        with self._lock:
            c = self._items.get(challenge_id)
            if c is None or not _usable(c, now):
                return None
            c = replace(c, attempts=c.attempts + 1)
            if hmac.compare_digest(c.code_hash, code_hash):
                c = replace(c, consumed_at=now)
                self._items[challenge_id] = c
                return c
            self._items[challenge_id] = c
            return None

    def purge(self, before: datetime) -> int:
        with self._lock:
            old = [k for k, c in self._items.items() if c.created_at < before]
            for k in old:
                del self._items[k]
        return len(old)

    def delete_phone(self, phone_lookup: str) -> None:
        with self._lock:
            self._items = {k: c for k, c in self._items.items() if c.phone_lookup != phone_lookup}


def _usable(c: Challenge, now: datetime) -> bool:
    return c.consumed_at is None and now < c.expires_at and c.attempts < MAX_ATTEMPTS


class OtpService:
    def __init__(
        self,
        store: OtpStore,
        sender: SmsSender,
        hasher: PhoneHasher,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.clock = clock
        self._store = store
        self._sender = sender
        self._hasher = hasher

    def request(
        self, raw_phone: str, client_ip: str, lang: str = "en", now: datetime | None = None
    ) -> Challenge:
        """Send a code; raises InvalidPhone or RateLimited.

        Behaves the same whether or not the number has an account, so the
        endpoint can't be used to find out who uses Koyala.
        """
        now = now or self.clock()
        phone = normalize_phone(raw_phone)
        lookup, ip_hash = self._hasher.lookup(phone), self._hasher.ip(client_ip)
        hour_ago = now - timedelta(hours=1)

        recent = self._store.recent_for_phone(lookup, hour_ago)
        if recent and now - recent[0] < RESEND_COOLDOWN:
            raise RateLimited(_seconds(recent[0] + RESEND_COOLDOWN - now))
        if len(recent) >= MAX_PER_PHONE_PER_HOUR:
            raise RateLimited(_seconds(recent[-1] + timedelta(hours=1) - now))
        if self._store.count_for_ip(ip_hash, hour_ago) >= MAX_PER_IP_PER_HOUR:
            raise RateLimited(int(timedelta(hours=1).total_seconds()))

        challenge_id = uuid.uuid4().hex
        code = f"{secrets.randbelow(10**OTP_DIGITS):0{OTP_DIGITS}d}"
        challenge = Challenge(
            id=challenge_id,
            phone_lookup=lookup,
            phone_masked=mask_phone(phone),
            code_hash=self._hasher.code(challenge_id, code),
            ip_hash=ip_hash,
            created_at=now,
            expires_at=now + OTP_TTL,
        )
        self._store.add(challenge)
        self._sender.send(phone, SMS_TEXT.get(lang, SMS_TEXT["en"]).format(code=code), code)
        return challenge

    def verify(self, challenge_id: str, code: str, now: datetime | None = None) -> VerifiedPhone:
        now = now or self.clock()
        code = code.strip()
        if not (len(code) == OTP_DIGITS and code.isdigit()):
            raise InvalidCode("invalid or expired code")
        c = self._store.attempt(challenge_id, self._hasher.code(challenge_id, code), now)
        if c is None:
            raise InvalidCode("invalid or expired code")
        return VerifiedPhone(lookup=c.phone_lookup, masked=c.phone_masked)

    def purge_expired(self, now: datetime | None = None) -> int:
        return self._store.purge((now or self.clock()) - RETENTION)


def _seconds(delta: timedelta) -> int:
    return max(1, int(delta.total_seconds() + 0.999))
