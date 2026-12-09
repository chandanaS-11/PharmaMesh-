"""Tests for auto-initialization, first-login password change, password reset, email verification, and rate limiting."""
from datetime import datetime, timedelta
import json
import re
from unittest.mock import MagicMock

from sqlalchemy import select

from app.config import data_dir
from app.models import EmailVerificationToken, PasswordResetToken, Store, StoreAccount
from app.services import auth as auth_svc


def _seed_four_stores(db):
    stores = [
        Store(name="PharmaMesh Store 1 - Central", latitude=28.63, longitude=77.22),
        Store(name="PharmaMesh Store 2 - North", latitude=28.70, longitude=77.15),
        Store(name="PharmaMesh Store 3 - South", latitude=28.53, longitude=77.21),
        Store(name="PharmaMesh Store 4 - West", latitude=28.61, longitude=77.04),
    ]
    db.add_all(stores)
    db.commit()
    return stores


def test_first_time_auto_initialization_and_idempotency(client, db):
    stores = _seed_four_stores(db)
    res1 = auth_svc.init_store_accounts(db)
    assert res1["created"] == 4
    assert res1["generated_temp_count"] == 4

    accounts = db.scalars(select(StoreAccount).order_by(StoreAccount.store_id)).all()
    assert len(accounts) == 4
    assert all(a.must_change_password for a in accounts)
    assert all(a.password_hash.startswith("scrypt$") for a in accounts)
    assert [a.email for a in accounts] == [f"store{s.id}@pharmamesh.local" for s in stores]

    cred_file = data_dir() / "first_login_credentials.txt"
    assert cred_file.exists()
    cred_text = cred_file.read_text(encoding="utf-8")
    assert "temp_password=" in cred_text

    # Public /auth/stores never exposes usernames, emails, or passwords
    pub = client.get("/auth/stores").json()
    assert all(set(x.keys()) == {"id", "name"} for x in pub)

    # Modify Store 1 password and verify second run is idempotent & does not overwrite
    auth_svc.upsert_store_account(db, stores[0].id, "custom1", "MyCustom#Pass1", email="c1@example.com")
    res2 = auth_svc.init_store_accounts(db)
    assert res2["created"] == 0
    assert db.query(StoreAccount).count() == 4
    acc1 = db.scalar(select(StoreAccount).where(StoreAccount.store_id == stores[0].id))
    assert acc1.username == "custom1"
    assert acc1.email == "c1@example.com"
    assert auth_svc.verify_password("MyCustom#Pass1", acc1.password_hash)


def test_first_login_requires_password_change_and_invalidates_old_session(client, db):
    stores = _seed_four_stores(db)
    auth_svc.init_store_accounts(db)
    cred_text = (data_dir() / "first_login_credentials.txt").read_text(encoding="utf-8")
    m = re.search(r"Store 1 .*?username=([^\s|]+)\s*\|\s*temp_password=(\S+)", cred_text)
    assert m
    uname, temp_pw = m.group(1), m.group(2)

    r_login = client.post("/auth/login", json={"store_id": stores[0].id, "username": uname, "password": temp_pw})
    assert r_login.status_code == 200
    assert r_login.json()["must_change_password"] is True
    tok_old = r_login.json()["token"]
    hdr_old = {"Authorization": f"Bearer {tok_old}"}

    # Store endpoints are blocked until password is changed
    assert client.get("/inventory", headers=hdr_old).status_code == 403
    assert client.get("/dashboard/summary", headers=hdr_old).status_code == 403
    assert client.get("/auth/me", headers=hdr_old).status_code == 200

    # Weak password rejected
    r_weak = client.post("/auth/change-password", json={"current_password": temp_pw, "new_password": "weak"}, headers=hdr_old)
    assert r_weak.status_code == 422

    # Wrong current password rejected
    r_bad = client.post("/auth/change-password", json={"current_password": "Wrong#Pass1", "new_password": "NewStrong#123"}, headers=hdr_old)
    assert r_bad.status_code == 400

    # Valid password change rotates session and unlocks store routes
    r_ok = client.post("/auth/change-password", json={"current_password": temp_pw, "new_password": "NewStrong#123"}, headers=hdr_old)
    assert r_ok.status_code == 200
    tok_new = r_ok.json()["token"]
    assert tok_new != tok_old
    assert r_ok.json()["must_change_password"] is False

    # Old session token is invalidated
    assert client.get("/inventory", headers=hdr_old).status_code == 401
    # New session token works
    assert client.get("/inventory", headers={"Authorization": f"Bearer {tok_new}"}).status_code == 200


def test_forgot_password_reset_token_lifecycle_and_session_invalidation(client, db):
    stores = _seed_four_stores(db)
    auth_svc.upsert_store_account(
        db, stores[0].id, "store1", "InitialPass#1", email="central@pharmacy.test", email_verified=True,
    )

    # Log in to create an active session before reset
    tok_active = client.post("/auth/login", json={
        "store_id": stores[0].id, "username": "store1", "password": "InitialPass#1",
    }).json()["token"]
    assert client.get("/inventory", headers={"Authorization": f"Bearer {tok_active}"}).status_code == 200

    # Non-existent identifier returns the same blind 200 response
    r_missing = client.post("/auth/forgot-password", json={"identifier": "nobody@unknown.test"})
    r_real = client.post("/auth/forgot-password", json={"identifier": "central@pharmacy.test"})
    assert r_missing.status_code == 200 and r_real.status_code == 200
    assert r_missing.json() == r_real.json()
    assert "token" not in json.dumps(r_real.json()).lower() or "reset" in r_real.json()["message"].lower()

    # Dev outbox recorded the reset token while DB only stores SHA-256 hash
    outbox = json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8"))
    assert len(outbox) == 1
    assert outbox[0]["to"] == "central@pharmacy.test"
    m = re.search(r"reset_token=([A-Za-z0-9_\-]+)", outbox[0]["body"])
    assert m
    raw_token = m.group(1)

    tok_row = db.scalar(select(PasswordResetToken))
    assert tok_row is not None and tok_row.token_hash != raw_token
    assert tok_row.token_hash == auth_svc.hash_token(raw_token)

    # 2-step reset-token verification succeeds without consuming token
    r_ver = client.post("/auth/verify-reset-token", json={"token": raw_token})
    assert r_ver.status_code == 200
    assert r_ver.json()["store_id"] == stores[0].id
    assert r_ver.json()["email_hint"] == "ce***@pharmacy.test"

    # Invalid token rejected
    assert client.post("/auth/verify-reset-token", json={"token": "invalid-token-12345"}).status_code == 400
    assert client.post("/auth/reset-password", json={"token": "invalid-token-12345", "new_password": "BrandNew#Pass1"}).status_code == 400

    # Expired token rejected
    tok_row.expires_at = datetime.now() - timedelta(minutes=1)
    db.commit()
    assert client.post("/auth/verify-reset-token", json={"token": raw_token}).status_code == 400
    assert client.post("/auth/reset-password", json={"token": raw_token, "new_password": "BrandNew#Pass1"}).status_code == 400

    # Restore expiry and reset successfully
    tok_row.expires_at = datetime.now() + timedelta(minutes=15)
    db.commit()
    r_reset = client.post("/auth/reset-password", json={"token": raw_token, "new_password": "BrandNew#Pass1"})
    assert r_reset.status_code == 200

    # Token cannot be reused
    assert client.post("/auth/verify-reset-token", json={"token": raw_token}).status_code == 400
    assert client.post("/auth/reset-password", json={"token": raw_token, "new_password": "Another#Pass2"}).status_code == 400

    # Old active session was invalidated by password reset
    assert client.get("/inventory", headers={"Authorization": f"Bearer {tok_active}"}).status_code == 401

    # Old password fails, new password succeeds
    assert client.post("/auth/login", json={"store_id": stores[0].id, "username": "store1", "password": "InitialPass#1"}).status_code == 401
    assert client.post("/auth/login", json={"store_id": stores[0].id, "username": "store1", "password": "BrandNew#Pass1"}).status_code == 200


def test_forgot_password_production_requires_smtp_and_uses_smtp_when_configured(client, db, monkeypatch):
    stores = _seed_four_stores(db)
    auth_svc.upsert_store_account(
        db, stores[0].id, "store1", "InitialPass#1", email="central@pharmacy.test", email_verified=True,
    )

    # In production without SMTP, dev fallback is disabled -> 503
    monkeypatch.setenv("PHARMAMESH_ENV", "production")
    r_prod = client.post("/auth/forgot-password", json={"identifier": "store1"})
    assert r_prod.status_code == 503
    assert not (data_dir() / "dev_outbox.json").exists()

    # With SMTP configured, uses smtplib.SMTP
    monkeypatch.setenv("SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "mailer")
    monkeypatch.setenv("SMTP_PASSWORD", "secret")
    fake_smtp = MagicMock()
    monkeypatch.setattr("app.services.mailer.smtplib.SMTP", MagicMock(return_value=MagicMock(__enter__=MagicMock(return_value=fake_smtp), __exit__=MagicMock(return_value=False))))

    r_smtp = client.post("/auth/forgot-password", json={"identifier": "store1"})
    assert r_smtp.status_code == 200
    assert fake_smtp.starttls.called
    assert fake_smtp.login.called
    assert fake_smtp.send_message.called


def test_email_update_and_verification_with_cross_store_isolation(client, db):
    stores = _seed_four_stores(db)
    auth_svc.upsert_store_account(db, stores[0].id, "store1", "PassStore1#1", email="s1@old.test")
    auth_svc.upsert_store_account(db, stores[1].id, "store2", "PassStore2#2", email="s2@old.test")

    tok1 = client.post("/auth/login", json={"store_id": stores[0].id, "username": "store1", "password": "PassStore1#1"}).json()["token"]
    tok2 = client.post("/auth/login", json={"store_id": stores[1].id, "username": "store2", "password": "PassStore2#2"}).json()["token"]
    hdr1 = {"Authorization": f"Bearer {tok1}"}
    hdr2 = {"Authorization": f"Bearer {tok2}"}

    # Wrong current password rejected
    assert client.post("/auth/email/request-change", json={
        "new_email": "new1@pharmacy.test", "current_password": "Wrong#Pass1",
    }, headers=hdr1).status_code == 400

    # Duplicate email belonging to store 2 rejected
    assert client.post("/auth/email/request-change", json={
        "new_email": "s2@old.test", "current_password": "PassStore1#1",
    }, headers=hdr1).status_code == 409

    # Valid email change request sends verification token
    r_req = client.post("/auth/email/request-change", json={
        "new_email": "verified1@pharmacy.test", "current_password": "PassStore1#1",
    }, headers=hdr1)
    assert r_req.status_code == 200
    assert r_req.json()["pending_email"] == "verified1@pharmacy.test"

    outbox = json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8"))
    m = re.search(r"Verification token:\s*([A-Za-z0-9_\-]+)", outbox[-1]["body"])
    assert m
    v_token = m.group(1)

    # Store 2 cannot verify Store 1's token
    assert client.post("/auth/email/verify", json={"token": v_token}, headers=hdr2).status_code == 400

    # Store 1 verifies successfully
    r_ver = client.post("/auth/email/verify", json={"token": v_token}, headers=hdr1)
    assert r_ver.status_code == 200
    assert r_ver.json()["email"] == "verified1@pharmacy.test"
    assert r_ver.json()["email_verified"] is True
    assert r_ver.json()["pending_email"] is None

    # Token cannot be reused
    assert client.post("/auth/email/verify", json={"token": v_token}, headers=hdr1).status_code == 400
    assert db.scalar(select(EmailVerificationToken)).used_at is not None


def test_rate_limiting_on_forgot_password_and_login(client, db):
    stores = _seed_four_stores(db)
    auth_svc.upsert_store_account(db, stores[0].id, "store1", "PassStore1#1")

    for _ in range(6):
        assert client.post("/auth/forgot-password", json={"identifier": "store1"}).status_code == 200
    assert client.post("/auth/forgot-password", json={"identifier": "store1"}).status_code == 429

    for _ in range(15):
        assert client.post("/auth/login", json={"store_id": stores[0].id, "username": "store1", "password": "bad"}).status_code == 401
    assert client.post("/auth/login", json={"store_id": stores[0].id, "username": "store1", "password": "bad"}).status_code == 429


def test_unverified_email_blocked_and_four_stores_recover_via_unique_verified_emails(client, db):
    stores = _seed_four_stores(db)
    # Store 1 is unverified; Stores 2, 3, 4 each have their own unique verified emails
    auth_svc.upsert_store_account(db, stores[0].id, "store1", "Pass1#Strong", email="central@rx.test", email_verified=False)
    auth_svc.upsert_store_account(db, stores[1].id, "store2", "Pass2#Strong", email="north@rx.test", email_verified=True)
    auth_svc.upsert_store_account(db, stores[2].id, "store3", "Pass3#Strong", email="south@rx.test", email_verified=True)
    auth_svc.upsert_store_account(db, stores[3].id, "store4", "Pass4#Strong", email="west@rx.test", email_verified=True)

    # Unverified Store 1 gets blind 200 but no reset token is generated or emailed
    r_unverified = client.post("/auth/forgot-password", json={"identifier": "central@rx.test"})
    assert r_unverified.status_code == 200
    assert db.query(PasswordResetToken).count() == 0
    assert not (data_dir() / "dev_outbox.json").exists()

    # Active sessions on Store 2 and Store 3
    tok2 = client.post("/auth/login", json={"store_id": stores[1].id, "username": "store2", "password": "Pass2#Strong"}).json()["token"]
    tok3 = client.post("/auth/login", json={"store_id": stores[2].id, "username": "store3", "password": "Pass3#Strong"}).json()["token"]

    # Recovery by Store 2's unique verified email (without store_id filter)
    assert client.post("/auth/forgot-password", json={"identifier": "north@rx.test"}).status_code == 200
    outbox = json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8"))
    assert len(outbox) == 1 and outbox[0]["to"] == "north@rx.test"
    raw_token = re.search(r"reset_token=([A-Za-z0-9_\-]+)", outbox[0]["body"]).group(1)

    v = client.post("/auth/verify-reset-token", json={"token": raw_token})
    assert v.status_code == 200 and v.json()["store_id"] == stores[1].id

    assert client.post("/auth/reset-password", json={"token": raw_token, "new_password": "NorthNew#Pass2"}).status_code == 200

    # Store 2 session invalidated; Store 3 session untouched; Store 2 logs in with new password
    assert client.get("/inventory", headers={"Authorization": f"Bearer {tok2}"}).status_code == 401
    assert client.get("/inventory", headers={"Authorization": f"Bearer {tok3}"}).status_code == 200
    assert client.post("/auth/login", json={"store_id": stores[1].id, "username": "store2", "password": "NorthNew#Pass2"}).status_code == 200


def test_swagger_openapi_auth_and_oauth2_or_bearer_login(client, db):
    stores = _seed_four_stores(db)
    auth_svc.upsert_store_account(
        db, stores[0].id, "store1", "SwaggerPass#1", email="s1@pharmacy.test", email_verified=True,
    )

    # Swagger UI and OpenAPI schema expose BearerAuth + StoreOAuth2 with OR semantics
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "persistAuthorization" in docs.text

    schema = client.get("/openapi.json").json()
    schemes = schema["components"]["securitySchemes"]
    assert schemes["BearerAuth"]["type"] == "http"
    assert schemes["BearerAuth"]["scheme"] == "bearer"
    assert schemes["StoreOAuth2"]["type"] == "oauth2"
    assert schemes["StoreOAuth2"]["flows"]["password"]["tokenUrl"] == "/auth/login"
    assert "Authentication Architecture" in schema["info"]["description"]
    assert "Swagger UI (`/docs`, Developer Testing)" in schema["info"]["description"]

    assert schema["paths"]["/inventory"]["get"]["security"] == [{"BearerAuth": []}, {"StoreOAuth2": []}]
    assert schema["paths"]["/auth/me"]["get"]["security"] == [{"BearerAuth": []}, {"StoreOAuth2": []}]
    assert "security" not in schema["paths"]["/auth/login"]["post"]
    assert "security" not in schema["paths"]["/auth/stores"]["get"]

    # Protected route remains locked without token
    assert client.get("/inventory").status_code == 401

    # Swagger OAuth2 Authorize form sends application/x-www-form-urlencoded to /auth/login
    r_form = client.post("/auth/login", data={"username": "store1", "password": "SwaggerPass#1"})
    assert r_form.status_code == 200
    body = r_form.json()
    assert body["token_type"] == "bearer"
    assert body["access_token"] == body["token"]
    assert body["store"]["id"] == stores[0].id

    # Access protected endpoints with Bearer token (and handle accidental double 'Bearer ' prefix)
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"}).status_code == 200
    assert client.get("/inventory", headers={"Authorization": f"Bearer {body['access_token']}"}).status_code == 200
    assert client.get("/inventory", headers={"Authorization": f"Bearer Bearer {body['access_token']}"}).status_code == 200

    # Cross-store isolation remains enforced
    assert client.get("/inventory", params={"store_id": stores[1].id}, headers={"Authorization": f"Bearer {body['access_token']}"}).status_code == 403


def test_httponly_cookie_auth_csrf_rotation_and_logout(client, db, monkeypatch):
    stores = _seed_four_stores(db)
    auth_svc.upsert_store_account(
        db,
        stores[0].id,
        "store1",
        "CookiePass#1",
        email="store1.cookie@pharmamesh.local",
        email_verified=True,
    )

    # Browser login sets an HttpOnly, SameSite=Lax cookie
    r_login = client.post(
        "/auth/login",
        json={"store_id": stores[0].id, "username": "store1", "password": "CookiePass#1"},
    )
    assert r_login.status_code == 200
    set_cookie_header = r_login.headers.get("set-cookie", "")
    assert f"{auth_svc.SESSION_COOKIE_NAME}=" in set_cookie_header
    assert "HttpOnly" in set_cookie_header
    assert "SameSite=lax" in set_cookie_header.replace("SameSite=Lax", "SameSite=lax")
    assert "Secure" not in set_cookie_header

    initial_cookie = client.cookies.get(auth_svc.SESSION_COOKIE_NAME)
    assert initial_cookie

    # Protected GET endpoints authenticate automatically via the cookie without Authorization header
    assert client.get("/auth/me").status_code == 200
    assert client.get("/inventory").status_code == 200
    # Cross-store isolation remains enforced for cookie sessions
    assert client.get("/inventory", params={"store_id": stores[1].id}).status_code == 403

    # Mutating cookie requests without X-Requested-With: PharmaMesh are rejected (CSRF defense)
    r_no_csrf = client.post(
        "/auth/change-password",
        json={"current_password": "CookiePass#1", "new_password": "CookiePass#2"},
    )
    assert r_no_csrf.status_code == 403
    assert "CSRF" in r_no_csrf.json()["detail"]

    # With X-Requested-With: PharmaMesh, password change succeeds and rotates the HttpOnly cookie
    r_change = client.post(
        "/auth/change-password",
        json={"current_password": "CookiePass#1", "new_password": "CookiePass#2"},
        headers={"X-Requested-With": auth_svc.CSRF_HEADER_VALUE},
    )
    assert r_change.status_code == 200
    rotated_cookie = client.cookies.get(auth_svc.SESSION_COOKIE_NAME)
    assert rotated_cookie
    assert rotated_cookie != initial_cookie

    # Logout clears the cookie and revokes the session
    r_logout = client.post("/auth/logout", headers={"X-Requested-With": auth_svc.CSRF_HEADER_VALUE})
    assert r_logout.status_code == 200
    assert client.get("/auth/me").status_code == 401
    assert client.get("/inventory").status_code == 401

    # Production environment adds the Secure attribute to the session cookie
    monkeypatch.setenv("PHARMAMESH_ENV", "production")
    r_prod = client.post(
        "/auth/login",
        json={"store_id": stores[0].id, "username": "store1", "password": "CookiePass#2"},
    )
    assert r_prod.status_code == 200
    assert "Secure" in r_prod.headers.get("set-cookie", "")


def test_forgot_username_recovery_dev_outbox_privacy_and_rate_limit(client, db):
    stores = _seed_four_stores(db)
    auth_svc.upsert_store_account(
        db, stores[0].id, "central_mgr_01", "InitialPass#1", email="central.owner@pharmacy.test", email_verified=True,
    )
    auth_svc.upsert_store_account(
        db, stores[1].id, "north_mgr_02", "InitialPass#2", email="north.unverified@pharmacy.test", email_verified=False,
    )

    # Non-existent email, unverified email, store mismatch, and verified email all return the same generic 200 JSON
    r_missing = client.post("/auth/forgot-username", json={"email": "nobody@unknown.test"})
    r_unverified = client.post("/auth/forgot-username", json={"email": "north.unverified@pharmacy.test"})
    r_mismatch = client.post("/auth/forgot-username", json={"email": "central.owner@pharmacy.test", "store_id": stores[1].id})
    r_verified = client.post("/auth/forgot-username", json={"email": "Central.Owner@Pharmacy.Test"})

    for resp in (r_missing, r_unverified, r_mismatch, r_verified):
        assert resp.status_code == 200
        assert resp.json() == r_missing.json()
        serialized = json.dumps(resp.json()).lower()
        assert "central_mgr_01" not in serialized
        assert "north_mgr_02" not in serialized

    # Only the verified matching store account receives an entry in dev_outbox.json
    outbox = json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8"))
    assert len(outbox) == 1
    assert outbox[0]["to"] == "central.owner@pharmacy.test"
    assert outbox[0]["subject"] == "PharmaMesh+ Username Recovery"
    assert "central_mgr_01" in outbox[0]["body"]
    assert "PharmaMesh Store 1 - Central" in outbox[0]["body"]

    # Repeated requests trigger rate limiting (6 per bucket)
    for _ in range(4):
        assert client.post("/auth/forgot-username", json={"email": "nobody@unknown.test"}).status_code == 200
    assert client.post("/auth/forgot-username", json={"email": "nobody@unknown.test"}).status_code == 200
    assert client.post("/auth/forgot-username", json={"email": "nobody@unknown.test"}).status_code == 429


def test_forgot_username_production_requires_smtp_and_uses_smtp_when_configured(client, db, monkeypatch):
    stores = _seed_four_stores(db)
    auth_svc.upsert_store_account(
        db, stores[0].id, "central_mgr_01", "InitialPass#1", email="central.owner@pharmacy.test", email_verified=True,
    )

    # In production without SMTP, dev fallback is disabled and requests fail closed (no oracle even for unknown email)
    monkeypatch.setenv("PHARMAMESH_ENV", "production")
    assert client.post("/auth/forgot-username", json={"email": "nobody@unknown.test"}).status_code == 503
    assert client.post("/auth/forgot-username", json={"email": "central.owner@pharmacy.test"}).status_code == 503
    assert not (data_dir() / "dev_outbox.json").exists()

    # With SMTP configured, uses smtplib.SMTP and delivers username to verified email
    monkeypatch.setenv("SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setenv("SMTP_USER", "mailer")
    monkeypatch.setenv("SMTP_PASSWORD", "secret")
    fake_smtp = MagicMock()
    monkeypatch.setattr(
        "app.services.mailer.smtplib.SMTP",
        MagicMock(return_value=MagicMock(__enter__=MagicMock(return_value=fake_smtp), __exit__=MagicMock(return_value=False))),
    )

    r_smtp = client.post("/auth/forgot-username", json={"email": "central.owner@pharmacy.test"})
    assert r_smtp.status_code == 200
    assert "central_mgr_01" not in json.dumps(r_smtp.json())
    assert fake_smtp.starttls.called
    assert fake_smtp.login.called
    assert fake_smtp.send_message.called


def test_forgot_username_smtp_failure_and_unexpected_error_regression(client, db, monkeypatch, caplog):
    import smtplib

    stores = _seed_four_stores(db)
    auth_svc.upsert_store_account(
        db, stores[0].id, "store1", "InitialPass#1", email="chandana2411p@gmail.com", email_verified=True,
    )

    # 1) Local development with broken/blocked SMTP falls back to dev_outbox.json instead of returning 500
    monkeypatch.setenv("PHARMAMESH_ENV", "development")
    monkeypatch.setenv("SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setenv("SMTP_PORT", "587")
    monkeypatch.setattr(
        "app.services.mailer.smtplib.SMTP",
        MagicMock(side_effect=smtplib.SMTPAuthenticationError(535, b"Bad credentials")),
    )

    r_dev = client.post(
        "/auth/forgot-username",
        json={"email": "chandana2411p@gmail.com", "store_id": stores[0].id},
    )
    assert r_dev.status_code == 200
    assert "store1" not in json.dumps(r_dev.json())
    assert "SMTP email delivery failed" in caplog.text

    outbox = json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8"))
    assert len(outbox) == 1
    assert outbox[0]["to"] == "chandana2411p@gmail.com"
    assert "Username: store1" in outbox[0]["body"]

    # 2) Production with failing SMTP never writes dev_outbox.json and never returns 500 or leaks account state
    (data_dir() / "dev_outbox.json").unlink()
    caplog.clear()
    monkeypatch.setenv("PHARMAMESH_ENV", "production")
    r_prod = client.post(
        "/auth/forgot-username",
        json={"email": "chandana2411p@gmail.com", "store_id": stores[0].id},
    )
    assert r_prod.status_code == 200
    assert r_prod.json() == r_dev.json()
    assert not (data_dir() / "dev_outbox.json").exists()
    assert "Username recovery email delivery failed" in caplog.text

    # 3) Unexpected errors in service are logged with traceback and return generic 200 without leaking internals
    caplog.clear()
    monkeypatch.setattr("app.routers.auth.auth_svc.request_username_recovery", MagicMock(side_effect=RuntimeError("boom")))
    r_unexp = client.post("/auth/forgot-username", json={"email": "chandana2411p@gmail.com", "store_id": 1})
    assert r_unexp.status_code == 200
    assert r_unexp.json() == r_dev.json()
    assert "Unexpected error during forgot-username recovery." in caplog.text



