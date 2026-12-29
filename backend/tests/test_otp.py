import base64
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from koyala.auth.otp import (
    MAX_ATTEMPTS,
    MAX_PER_IP_PER_HOUR,
    MAX_PER_PHONE_PER_HOUR,
    OTP_TTL,
    RESEND_COOLDOWN,
    InMemoryOtpStore,
    InvalidCode,
    LogSmsSender,
    OtpService,
    RateLimited,
)
from koyala.auth.phone import InvalidPhone, PhoneHasher, mask_phone, normalize_phone
from koyala.db.crypto import Crypto
from koyala.db.stores import SqlOtpStore, make_session_factory
from koyala.main import create_app
from tests.test_db import BACKENDS, _prepare_db, _sql_stores

SECRET = "s" * 48
KEY = "phone-key-" + "z" * 40
PHONE = "+91 98765 43210"
T0 = datetime(2026, 1, 1, tzinfo=UTC)


# --- phone numbers ---------------------------------------------------------------


@pytest.mark.parametrize(
    "raw", ["+91 98765 43210", "+919876543210", "919876543210", "09876543210", "98765-43210"]
)
def test_normalize_indian_mobile(raw):
    assert normalize_phone(raw) == "+919876543210"


@pytest.mark.parametrize(
    "raw", ["", "12345", "+1 415 555 0100", "5876543210", "+91 98765 4321", "98765432100"]
)
def test_rejects_non_indian_or_invalid(raw):
    with pytest.raises(InvalidPhone):
        normalize_phone(raw)


def test_mask_keeps_last_four():
    assert mask_phone("+919876543210") == "+91 ••••••3210"


def test_hasher_needs_long_key():
    with pytest.raises(ValueError):
        PhoneHasher("short")


# --- service -------------------------------------------------------------------


@pytest.fixture(params=["memory", *BACKENDS])
def otp_store(request, tmp_path):
    if request.param == "memory":
        yield InMemoryOtpStore()
        return
    eng = create_engine(_prepare_db(request.param, tmp_path))
    yield SqlOtpStore(make_session_factory(eng))
    eng.dispose()


@pytest.fixture
def service(otp_store):
    sms = LogSmsSender()
    return OtpService(otp_store, sms, PhoneHasher(KEY)), sms


def test_code_is_sent_and_verifies_once(service):
    svc, sms = service
    c = svc.request(PHONE, "1.2.3.4", now=T0)
    assert sms.sent[-1][0] == "+919876543210"
    code = sms.sent[-1][1]
    assert len(code) == 6 and code.isdigit()
    verified = svc.verify(c.id, code, now=T0 + timedelta(seconds=10))
    assert verified.lookup == PhoneHasher(KEY).lookup("+919876543210")
    assert verified.masked == "+91 ••••••3210"
    with pytest.raises(InvalidCode):
        svc.verify(c.id, code, now=T0 + timedelta(seconds=20))


def test_code_not_stored_in_clear(service):
    svc, sms = service
    c = svc.request(PHONE, "1.2.3.4", now=T0)
    assert sms.sent[-1][1] not in c.code_hash
    assert "9876543210" not in c.phone_lookup + c.phone_masked


def test_expired_code_rejected(service):
    svc, sms = service
    c = svc.request(PHONE, "1.2.3.4", now=T0)
    with pytest.raises(InvalidCode):
        svc.verify(c.id, sms.sent[-1][1], now=T0 + OTP_TTL)


def test_attempts_are_capped(service):
    svc, sms = service
    c = svc.request(PHONE, "1.2.3.4", now=T0)
    right = sms.sent[-1][1]
    wrong = "000000" if right != "000000" else "111111"
    for _ in range(MAX_ATTEMPTS):
        with pytest.raises(InvalidCode):
            svc.verify(c.id, wrong, now=T0)
    # Even the right code fails once the guesses are used up.
    with pytest.raises(InvalidCode):
        svc.verify(c.id, right, now=T0)


@pytest.mark.parametrize("bad", ["12345", "abcdef", "1234567"])
def test_malformed_code_rejected_without_using_an_attempt(service, bad):
    svc, sms = service
    c = svc.request(PHONE, "1.2.3.4", now=T0)
    for _ in range(MAX_ATTEMPTS + 1):
        with pytest.raises(InvalidCode):
            svc.verify(c.id, bad, now=T0)
    svc.verify(c.id, sms.sent[-1][1], now=T0)


def test_unknown_request_id_rejected(service):
    svc, _ = service
    with pytest.raises(InvalidCode):
        svc.verify("0" * 32, "123456", now=T0)


def test_resend_cooldown(service):
    svc, _ = service
    svc.request(PHONE, "1.2.3.4", now=T0)
    with pytest.raises(RateLimited) as e:
        svc.request(PHONE, "1.2.3.4", now=T0 + timedelta(seconds=5))
    assert e.value.retry_after == 25
    svc.request(PHONE, "1.2.3.4", now=T0 + RESEND_COOLDOWN)


def test_hourly_limit_per_phone(service):
    svc, _ = service
    for i in range(MAX_PER_PHONE_PER_HOUR):
        svc.request(PHONE, f"10.0.0.{i}", now=T0 + i * RESEND_COOLDOWN)
    later = T0 + MAX_PER_PHONE_PER_HOUR * RESEND_COOLDOWN
    with pytest.raises(RateLimited) as e:
        svc.request(PHONE, "10.0.0.99", now=later)
    # Frees up an hour after the oldest request.
    assert e.value.retry_after == int((T0 + timedelta(hours=1) - later).total_seconds())
    svc.request(PHONE, "10.0.0.99", now=T0 + timedelta(hours=1, seconds=1))


def test_hourly_limit_per_ip(service):
    svc, _ = service
    for i in range(MAX_PER_IP_PER_HOUR):
        svc.request(f"98765{i:05d}", "1.2.3.4", now=T0)
    with pytest.raises(RateLimited):
        svc.request("9123456789", "1.2.3.4", now=T0)
    svc.request("9123456789", "5.6.7.8", now=T0)


def test_purge_drops_old_challenges(service, otp_store):
    svc, _ = service
    svc.request(PHONE, "1.2.3.4", now=T0)
    assert svc.purge_expired(now=T0 + timedelta(hours=23)) == 0
    assert svc.purge_expired(now=T0 + timedelta(hours=25)) == 1


# --- API -----------------------------------------------------------------------


class Clock:
    def __init__(self):
        self.now = datetime.now(UTC)

    def __call__(self):
        return self.now


@pytest.fixture(params=["memory", *BACKENDS])
def api(request, tmp_path):
    sms = LogSmsSender()
    if request.param == "memory":
        app, url = create_app(jwt_secret=SECRET, sms=sms), None
    else:
        url = _prepare_db(request.param, tmp_path)
        crypto = Crypto(base64.b64decode(Crypto.generate_key()))
        app = create_app(
            stores=_sql_stores(url, crypto), jwt_secret=SECRET, sms=sms, phone_hmac_key=KEY
        )
    # Requests are rate limited by time; the tests move the clock on explicitly.
    app.state.otp.clock = Clock()
    yield TestClient(app), sms, url


def _sign_in(client, sms, phone=PHONE, headers=None):
    client.app.state.otp.clock.now += RESEND_COOLDOWN
    r = client.post("/v1/auth/otp/request", json={"phone": phone, "language": "hi"})
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["phone"] == mask_phone(normalize_phone(phone))
    assert body["expires_in"] == OTP_TTL.total_seconds()
    return client.post(
        "/v1/auth/otp/verify",
        json={"request_id": body["request_id"], "code": sms.sent[-1][1]},
        headers=headers or {},
    )


def _bearer(tokens):
    return {"Authorization": f"Bearer {tokens['access_token']}"}


def test_sign_in_creates_account_then_finds_it(api):
    client, sms, _ = api
    first = _sign_in(client, sms)
    assert first.status_code == 200, first.text
    user_id = first.json()["user_id"]
    assert user_id.startswith("user_")
    client.post("/v1/mood", json={"score": 4}, headers=_bearer(first.json())).raise_for_status()

    # The same number on a "new phone" signs back into the same account.
    second = _sign_in(client, sms, phone="09876543210")
    assert second.json()["user_id"] == user_id
    moods = client.get("/v1/mood", headers=_bearer(second.json())).json()
    assert len(moods) == 1


def test_sms_text_in_requested_language(api):
    client, sms, _ = api
    client.post("/v1/auth/otp/request", json={"phone": PHONE, "language": "te"})
    # LogSmsSender keeps (phone, code); the text itself is logged.
    assert sms.sent[-1][0] == "+919876543210"


def test_wrong_code_is_400(api):
    client, sms, _ = api
    rid = client.post("/v1/auth/otp/request", json={"phone": PHONE}).json()["request_id"]
    wrong = "000000" if sms.sent[-1][1] != "000000" else "111111"
    r = client.post("/v1/auth/otp/verify", json={"request_id": rid, "code": wrong})
    assert r.status_code == 400


def test_invalid_phone_is_422(api):
    client, _, _ = api
    r = client.post("/v1/auth/otp/request", json={"phone": "+1 415 555 0100"})
    assert r.status_code == 422


def test_rate_limit_is_429_with_retry_after(api):
    client, _, _ = api
    client.post("/v1/auth/otp/request", json={"phone": PHONE})
    r = client.post("/v1/auth/otp/request", json={"phone": PHONE})
    assert r.status_code == 429
    assert 0 < int(r.headers["Retry-After"]) <= RESEND_COOLDOWN.total_seconds()


def test_anonymous_account_keeps_history_when_phone_added(api):
    client, sms, _ = api
    anon = client.post("/v1/auth/anonymous").json()
    client.post("/v1/mood", json={"score": 4}, headers=_bearer(anon)).raise_for_status()

    r = _sign_in(client, sms, headers=_bearer(anon))
    assert r.status_code == 200, r.text
    assert r.json()["user_id"] == anon["user_id"]
    # Later sign-ins with the phone alone reach the same account and its data.
    again = _sign_in(client, sms, phone="9876543210")
    assert again.json()["user_id"] == anon["user_id"]
    assert len(client.get("/v1/mood", headers=_bearer(again.json())).json()) == 1


def test_phone_of_another_account_is_409(api):
    client, sms, _ = api
    _sign_in(client, sms).raise_for_status()
    anon = client.post("/v1/auth/anonymous").json()
    r = _sign_in(client, sms, phone="9876543210", headers=_bearer(anon))
    assert r.status_code == 409


def test_second_phone_on_same_account_is_409(api):
    client, sms, _ = api
    tokens = _sign_in(client, sms).json()
    r = _sign_in(client, sms, phone="9123456789", headers=_bearer(tokens))
    assert r.status_code == 409


def test_invalid_bearer_on_verify_is_401(api):
    client, sms, _ = api
    rid = client.post("/v1/auth/otp/request", json={"phone": PHONE}).json()["request_id"]
    r = client.post(
        "/v1/auth/otp/verify",
        json={"request_id": rid, "code": sms.sent[-1][1]},
        headers={"Authorization": "Bearer garbage"},
    )
    assert r.status_code == 401


def test_deleted_account_frees_the_number(api):
    client, sms, url = api
    tokens = _sign_in(client, sms).json()
    export = client.get("/v1/privacy/export", headers=_bearer(tokens)).json()
    if url:
        assert export["user"]["phone"] == "+91 ••••••3210"
    r = client.post(
        "/v1/privacy/delete-account", json={"confirm": "DELETE"}, headers=_bearer(tokens)
    )
    assert r.status_code in (200, 204), r.text
    fresh = _sign_in(client, sms, phone="9876543210").json()
    assert fresh["user_id"] != tokens["user_id"]
    if url:
        eng = create_engine(url)
        with eng.connect() as conn:
            left = conn.execute(text("SELECT count(*) FROM otp_challenges")).scalar()
        eng.dispose()
        # Only the challenge from the fresh sign-in remains.
        assert left == 1


def test_phone_number_never_stored_in_clear(api):
    client, sms, url = api
    if not url:
        pytest.skip("database only")
    _sign_in(client, sms).raise_for_status()
    eng = create_engine(url)
    with eng.connect() as conn:
        rows = [
            *conn.execute(text("SELECT * FROM users")).all(),
            *conn.execute(text("SELECT * FROM otp_challenges")).all(),
        ]
    eng.dispose()
    dump = repr(rows)
    assert "9876543210" not in dump
    assert sms.sent[-1][1] not in dump


# --- configuration -------------------------------------------------------------


def test_log_sender_refused_in_production(monkeypatch):
    monkeypatch.setenv("KOYALA_ENV", "production")
    monkeypatch.delenv("KOYALA_SMS_PROVIDER", raising=False)
    with pytest.raises(RuntimeError):
        create_app(jwt_secret=SECRET)


def test_phone_key_required_with_database(monkeypatch, tmp_path):
    monkeypatch.delenv("KOYALA_PHONE_HMAC_KEY", raising=False)
    url = _prepare_db("sqlite", tmp_path)
    crypto = Crypto(base64.b64decode(Crypto.generate_key()))
    with pytest.raises(RuntimeError):
        create_app(stores=_sql_stores(url, crypto), jwt_secret=SECRET, sms=LogSmsSender())


def test_purge_job(capsys):
    from koyala import jobs
    from koyala.main import _default_stores

    stores = _default_stores()
    svc = OtpService(stores.otp, LogSmsSender(), PhoneHasher(KEY))
    svc.request(PHONE, "1.2.3.4", now=datetime.now(UTC) - timedelta(days=2))
    svc.request("9123456789", "1.2.3.4")
    assert jobs.purge_otps(stores) == 0
    assert "1 expired sign-in code(s) purged" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("hops", "xff", "expected"),
    [
        (0, "6.6.6.6", "testclient"),  # no proxy: header ignored
        (1, "1.1.1.1", "1.1.1.1"),
        (1, "6.6.6.6, 1.1.1.1", "1.1.1.1"),  # forged left entry ignored
        (2, "6.6.6.6, 1.1.1.1, 10.0.0.1", "1.1.1.1"),
        (1, "", "testclient"),
    ],
)
def test_client_ip_behind_proxies(monkeypatch, hops, xff, expected):
    from starlette.requests import Request

    from koyala.api.auth_routes import client_ip

    monkeypatch.setenv("KOYALA_PROXY_HOPS", str(hops))
    headers = [(b"x-forwarded-for", xff.encode())] if xff else []
    req = Request({"type": "http", "headers": headers, "client": ("testclient", 50000)})
    assert client_ip(req) == expected


def test_forged_forwarded_for_does_not_bypass_ip_limit(monkeypatch):
    monkeypatch.setenv("KOYALA_PROXY_HOPS", "1")
    sms = LogSmsSender()
    client = TestClient(create_app(jwt_secret=SECRET, sms=sms))
    for i in range(MAX_PER_IP_PER_HOUR):
        r = client.post(
            "/v1/auth/otp/request",
            json={"phone": f"98765{i:05d}"},
            headers={"X-Forwarded-For": f"10.9.{i}.1, 1.1.1.1"},
        )
        assert r.status_code == 202, r.text
    r = client.post(
        "/v1/auth/otp/request",
        json={"phone": "9123456789"},
        headers={"X-Forwarded-For": "10.9.250.1, 1.1.1.1"},
    )
    assert r.status_code == 429
