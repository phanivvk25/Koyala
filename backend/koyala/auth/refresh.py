"""Refresh tokens: opaque, single-use, rotated on every refresh.

Only a SHA-256 hash of each token is stored. Tokens issued from one sign-in
share a family; presenting an already-used token is treated as theft and
revokes the whole family (TDD §9).
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

REFRESH_TTL = timedelta(days=30)


class InvalidRefreshToken(Exception):
    pass


class RefreshTokenReused(InvalidRefreshToken):
    pass


class PhoneConflict(Exception):
    """The phone number belongs to another account, or this account has another number."""


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def new_user_id(prefix: str = "anon") -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class AuthStore(Protocol):
    def create_anonymous_user(self) -> str: ...

    def issue_refresh(
        self, user_id: str, family_id: str | None = None, now: datetime | None = None
    ) -> str: ...

    def rotate(self, raw: str, now: datetime | None = None) -> tuple[str, str]:
        """Consume a refresh token; return (user_id, new raw token)."""
        ...

    def revoke(self, raw: str) -> None:
        """Revoke the token's whole family (logout). Unknown tokens are ignored."""
        ...

    def user_exists(self, user_id: str) -> bool: ...

    def phone_sign_in(self, phone_lookup: str, phone_masked: str, user_id: str | None) -> str:
        """Return the account for a verified phone.

        With `user_id` (a signed-in anonymous account), attach the phone to that
        account. Without it, return the phone's account, creating one if new.
        Raises PhoneConflict if the phone is another account's, or `user_id`
        already has a different phone.
        """
        ...


@dataclass
class _Record:
    user_id: str
    family_id: str
    expires_at: datetime
    used: bool = False
    revoked: bool = False


class InMemoryAuthStore:
    def __init__(self) -> None:
        self._tokens: dict[str, _Record] = {}
        self._users: set[str] = set()
        self._phones: dict[str, str] = {}  # phone lookup hash -> user id
        self._lock = threading.Lock()

    def create_anonymous_user(self) -> str:
        user_id = new_user_id()
        with self._lock:
            self._users.add(user_id)
        return user_id

    def issue_refresh(
        self, user_id: str, family_id: str | None = None, now: datetime | None = None
    ) -> str:
        now = now or datetime.now(UTC)
        raw = new_token()
        with self._lock:
            self._tokens[hash_token(raw)] = _Record(
                user_id=user_id,
                family_id=family_id or uuid.uuid4().hex,
                expires_at=now + REFRESH_TTL,
            )
        return raw

    def rotate(self, raw: str, now: datetime | None = None) -> tuple[str, str]:
        now = now or datetime.now(UTC)
        with self._lock:
            rec = self._tokens.get(hash_token(raw))
            if rec is None or rec.revoked:
                raise InvalidRefreshToken("unknown or revoked token")
            if rec.used:
                self._revoke_family(rec.family_id)
                raise RefreshTokenReused("refresh token reused; family revoked")
            if now >= rec.expires_at:
                raise InvalidRefreshToken("expired token")
            rec.used = True
        return rec.user_id, self.issue_refresh(rec.user_id, rec.family_id, now)

    def revoke(self, raw: str) -> None:
        with self._lock:
            rec = self._tokens.get(hash_token(raw))
            if rec is not None:
                self._revoke_family(rec.family_id)

    def _revoke_family(self, family_id: str) -> None:
        for rec in self._tokens.values():
            if rec.family_id == family_id:
                rec.revoked = True

    def user_exists(self, user_id: str) -> bool:
        with self._lock:
            return user_id in self._users

    def phone_sign_in(self, phone_lookup: str, phone_masked: str, user_id: str | None) -> str:
        with self._lock:
            owner = self._phones.get(phone_lookup)
            if user_id is None:
                if owner is None:
                    owner = new_user_id("user")
                    self._users.add(owner)
                    self._phones[phone_lookup] = owner
                return owner
            if owner == user_id:
                return user_id
            if owner is not None or user_id in self._phones.values():
                raise PhoneConflict("phone belongs to another account")
            self._phones[phone_lookup] = user_id
            return user_id

    def phone_lookup_of(self, user_id: str) -> str | None:
        with self._lock:
            return next((p for p, u in self._phones.items() if u == user_id), None)

    def delete_user(self, user_id: str) -> None:
        with self._lock:
            self._users.discard(user_id)
            self._phones = {p: u for p, u in self._phones.items() if u != user_id}
            self._tokens = {h: r for h, r in self._tokens.items() if r.user_id != user_id}
