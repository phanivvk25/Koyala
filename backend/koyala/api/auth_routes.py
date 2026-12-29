"""Authentication endpoints and the `CurrentUser` dependency (TDD §9)."""

from __future__ import annotations

import os
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from koyala.auth.otp import InvalidCode, OtpService, RateLimited
from koyala.auth.phone import InvalidPhone
from koyala.auth.refresh import InvalidRefreshToken, PhoneConflict
from koyala.auth.service import AuthService, TokenPair
from koyala.auth.tokens import InvalidToken

router = APIRouter(prefix="/v1/auth")
_bearer = HTTPBearer(auto_error=False)


class TokenOut(BaseModel):
    user_id: str
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=16, max_length=256)


class OtpRequest(BaseModel):
    phone: str = Field(min_length=10, max_length=20, examples=["+91 98765 43210"])
    language: str = Field(default="en", pattern="^(en|hi|te)$")


class OtpRequestOut(BaseModel):
    request_id: str
    phone: str  # masked
    expires_in: int


class OtpVerify(BaseModel):
    request_id: str = Field(min_length=32, max_length=32)
    code: str = Field(min_length=4, max_length=10)


def _auth(request: Request) -> AuthService:
    return request.app.state.auth


def _otp(request: Request) -> OtpService:
    return request.app.state.otp


def client_ip(request: Request) -> str:
    """The caller's IP, for rate limiting.

    KOYALA_PROXY_HOPS is the number of trusted proxies in front of the app (1 on
    Cloud Run). Each appends the address it saw to X-Forwarded-For, so the real
    client is that many entries from the right; anything further left was sent
    by the client and can be forged.
    """
    hops = int(os.environ.get("KOYALA_PROXY_HOPS", "0"))
    forwarded = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",")]
    forwarded = [p for p in forwarded if p]
    if hops > 0 and len(forwarded) >= hops:
        return forwarded[-hops]
    return request.client.host if request.client else "unknown"


def _out(pair: TokenPair) -> TokenOut:
    return TokenOut(
        user_id=pair.user_id,
        access_token=pair.access_token,
        refresh_token=pair.refresh_token,
        expires_in=pair.expires_in,
    )


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(status_code=401, detail=detail, headers={"WWW-Authenticate": "Bearer"})


def current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    auth: Annotated[AuthService, Depends(_auth)],
) -> str:
    if creds is None or creds.scheme.lower() != "bearer":
        raise _unauthorized("missing bearer token")
    return _verified_user(creds, auth)


def _verified_user(creds: HTTPAuthorizationCredentials, auth: AuthService) -> str:
    try:
        user_id = auth.tokens.verify_access(creds.credentials)
    except InvalidToken:
        raise _unauthorized("invalid or expired token") from None
    # Tokens of a deleted account stop working immediately, not after expiry.
    if not auth.user_exists(user_id):
        raise _unauthorized("account no longer exists")
    return user_id


CurrentUser = Annotated[str, Depends(current_user)]


@router.post("/anonymous", response_model=TokenOut, status_code=201)
def sign_up_anonymous(auth: Annotated[AuthService, Depends(_auth)]) -> TokenOut:
    """Create an anonymous account (no name, phone or email) — PRD FR-ONB-04."""
    return _out(auth.sign_up_anonymous())


@router.post("/refresh", response_model=TokenOut)
def refresh(body: RefreshRequest, auth: Annotated[AuthService, Depends(_auth)]) -> TokenOut:
    try:
        return _out(auth.refresh(body.refresh_token))
    except InvalidRefreshToken:
        raise _unauthorized("invalid refresh token") from None


@router.post("/logout", status_code=204)
def logout(body: RefreshRequest, auth: Annotated[AuthService, Depends(_auth)]) -> None:
    auth.logout(body.refresh_token)


@router.post("/otp/request", response_model=OtpRequestOut, status_code=202)
def request_otp(
    body: OtpRequest, request: Request, otp: Annotated[OtpService, Depends(_otp)]
) -> OtpRequestOut:
    """Text a 6-digit sign-in code to an Indian mobile number.

    Same response whether or not the number has an account.
    """
    try:
        challenge = otp.request(body.phone, client_ip(request), body.language)
    except InvalidPhone as e:
        raise HTTPException(status_code=422, detail=str(e)) from None
    except RateLimited as e:
        raise HTTPException(
            status_code=429,
            detail="too many code requests; try again later",
            headers={"Retry-After": str(e.retry_after)},
        ) from None
    return OtpRequestOut(
        request_id=challenge.id,
        phone=challenge.phone_masked,
        expires_in=int((challenge.expires_at - challenge.created_at).total_seconds()),
    )


@router.post("/otp/verify", response_model=TokenOut)
def verify_otp(
    body: OtpVerify,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    auth: Annotated[AuthService, Depends(_auth)],
    otp: Annotated[OtpService, Depends(_otp)],
) -> TokenOut:
    """Check the code and sign in.

    Signed in anonymously? Send that bearer token too: the phone is added to
    the existing account and its history is kept.
    """
    current = _verified_user(creds, auth) if creds is not None else None
    try:
        phone = otp.verify(body.request_id, body.code)
    except InvalidCode:
        raise HTTPException(status_code=400, detail="invalid or expired code") from None
    try:
        return _out(auth.sign_in_phone(phone.lookup, phone.masked, current))
    except PhoneConflict:
        raise HTTPException(
            status_code=409,
            detail="this phone number is linked to a different account",
        ) from None
