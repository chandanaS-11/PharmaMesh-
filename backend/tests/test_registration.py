"""Tests for self-service store registration, email activation, local onboarding CLI, and SMTP/dev fallback."""
from datetime import date, datetime, timedelta
import json
import re
import sys
from unittest.mock import MagicMock

import pytest
from sqlalchemy import select

from app.config import data_dir
from app.models import Batch, EmailVerificationToken, Medicine, Stock, Store, StoreAccount
from app.services import auth as auth_svc
from scripts import manage_accounts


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


def test_successful_store_registration_verification_login_and_recovery(client, db):
    stores = _seed_four_stores(db)

    r_reg = client.post("/auth/register", json={
        "store_id": stores[1].id,
        "username": "north_mgr",
        "email": "north.mgr@pharmacy.test",
        "password": "NorthStrong#1",
    })
    assert r_reg.status_code == 201
    assert r_reg.json()["status"] == "verification_required"

    acc = db.scalar(select(StoreAccount).where(StoreAccount.store_id == stores[1].id))
    assert acc is not None
    assert acc.is_active is False
    assert acc.email_verified is False
    assert acc.password_hash.startswith("scrypt$")
    assert "NorthStrong#1" not in acc.password_hash

    # Cannot sign in before verifying email
    r_pre = client.post("/auth/login", json={
        "store_id": stores[1].id, "username": "north_mgr", "password": "NorthStrong#1",
    })
    assert r_pre.status_code == 403

    # Extract verification token from dev outbox; DB only holds SHA-256 hash
    outbox = json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8"))
    assert len(outbox) == 1 and outbox[0]["to"] == "north.mgr@pharmacy.test"
    raw_token = re.search(r"verify_registration_token=([A-Za-z0-9_\-]+)", outbox[0]["body"]).group(1)

    tok_row = db.scalar(select(EmailVerificationToken))
    assert tok_row is not None and tok_row.token_hash == auth_svc.hash_token(raw_token)
    assert tok_row.token_hash != raw_token

    # Activate store account
    r_ver = client.post("/auth/register/verify", json={"token": raw_token})
    assert r_ver.status_code == 200
    assert r_ver.json()["status"] == "activated"

    # Token cannot be reused
    assert client.post("/auth/register/verify", json={"token": raw_token}).status_code == 400

    # Sign in and access store-scoped endpoint
    r_login = client.post("/auth/login", json={
        "store_id": stores[1].id, "username": "north_mgr", "password": "NorthStrong#1",
    })
    assert r_login.status_code == 200
    tok = r_login.json()["token"]
    assert client.get("/inventory", headers={"Authorization": f"Bearer {tok}"}).status_code == 200

    # Registered verified email works with Forgot Password recovery
    assert client.post("/auth/forgot-password", json={"identifier": "north.mgr@pharmacy.test"}).status_code == 200
    outbox2 = json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8"))
    assert len(outbox2) == 2 and "reset_token=" in outbox2[-1]["body"]


def test_duplicate_registration_non_predefined_store_and_validation(client, db):
    stores = _seed_four_stores(db)
    auth_svc.upsert_store_account(
        db, stores[0].id, "central_mgr", "Central#123", email="central@pharmacy.test", email_verified=True,
    )

    # Non-predefined store rejected
    assert client.post("/auth/register", json={
        "store_id": 999, "username": "ghost", "email": "ghost@pharmacy.test", "password": "Strong#Pass1",
    }).status_code == 404

    # Already registered store rejected with helpful message
    r_dup_store = client.post("/auth/register", json={
        "store_id": stores[0].id, "username": "other_user", "email": "other@pharmacy.test", "password": "Strong#Pass1",
    })
    assert r_dup_store.status_code == 409
    assert "already registered" in r_dup_store.json()["detail"].lower()

    # Duplicate username rejected for another store
    assert client.post("/auth/register", json={
        "store_id": stores[1].id, "username": "central_mgr", "email": "north@pharmacy.test", "password": "Strong#Pass1",
    }).status_code == 409

    # Duplicate email rejected for another store
    assert client.post("/auth/register", json={
        "store_id": stores[1].id, "username": "north_mgr", "email": "central@pharmacy.test", "password": "Strong#Pass1",
    }).status_code == 409

    # Weak password rejected
    assert client.post("/auth/register", json={
        "store_id": stores[1].id, "username": "north_mgr", "email": "north@pharmacy.test", "password": "weak",
    }).status_code == 422

    # Invalid email rejected
    assert client.post("/auth/register", json={
        "store_id": stores[1].id, "username": "north_mgr", "email": "not-an-email", "password": "Strong#Pass1",
    }).status_code == 422


def test_invalid_expired_and_resent_registration_verification_tokens(client, db):
    stores = _seed_four_stores(db)
    assert client.post("/auth/register", json={
        "store_id": stores[2].id,
        "username": "south_mgr",
        "email": "south@pharmacy.test",
        "password": "SouthStrong#1",
    }).status_code == 201

    # Invalid token rejected
    assert client.post("/auth/register/verify", json={"token": "bad-token-123456"}).status_code == 400

    # Expired token rejected
    tok_row = db.scalar(select(EmailVerificationToken))
    tok_row.expires_at = datetime.now() - timedelta(minutes=2)
    db.commit()
    outbox = json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8"))
    old_tok = re.search(r"verify_registration_token=([A-Za-z0-9_\-]+)", outbox[-1]["body"]).group(1)
    assert client.post("/auth/register/verify", json={"token": old_tok}).status_code == 400

    # Resend generates fresh valid token
    assert client.post("/auth/register/resend", json={"identifier": "south@pharmacy.test"}).status_code == 200
    outbox2 = json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8"))
    new_tok = re.search(r"verify_registration_token=([A-Za-z0-9_\-]+)", outbox2[-1]["body"]).group(1)
    assert new_tok != old_tok
    assert client.post("/auth/register/verify", json={"token": new_tok}).status_code == 200


def test_registration_production_smtp_behavior(client, db, monkeypatch):
    stores = _seed_four_stores(db)

    # Production without SMTP fails with 503 and rolls back unactivated account
    monkeypatch.setenv("PHARMAMESH_ENV", "production")
    r_fail = client.post("/auth/register", json={
        "store_id": stores[3].id, "username": "west_mgr", "email": "west@pharmacy.test", "password": "WestStrong#1",
    })
    assert r_fail.status_code == 503
    assert db.scalar(select(StoreAccount).where(StoreAccount.store_id == stores[3].id)) is None

    # With SMTP configured, registration succeeds and sends via smtplib.SMTP
    monkeypatch.setenv("SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("SMTP_USER", "mailer")
    monkeypatch.setenv("SMTP_PASSWORD", "secret")
    fake_smtp = MagicMock()
    monkeypatch.setattr(
        "app.services.mailer.smtplib.SMTP",
        MagicMock(return_value=MagicMock(__enter__=MagicMock(return_value=fake_smtp), __exit__=MagicMock(return_value=False))),
    )
    r_ok = client.post("/auth/register", json={
        "store_id": stores[3].id, "username": "west_mgr", "email": "west@pharmacy.test", "password": "WestStrong#1",
    })
    assert r_ok.status_code == 201
    assert fake_smtp.send_message.called


def test_all_four_preinitialized_stores_claim_onboarding_and_takeover_prevention(client, db, monkeypatch):
    stores = _seed_four_stores(db)
    expected_emails = {
        1: "central-owner@pharmacy.test",
        2: "north-owner@pharmacy.test",
        3: "south-owner@pharmacy.test",
        4: "west-owner@pharmacy.test",
    }
    for sid, em in expected_emails.items():
        monkeypatch.setenv(f"PHARMAMESH_STORE_{sid}_EMAIL", em)

    init_res = auth_svc.init_store_accounts(db)
    assert init_res["created"] == 4
    assert (data_dir() / "first_login_credentials.txt").exists()

    # Before onboarding, forgot-password does not issue tokens, and /register rejects duplicates
    for s in stores:
        assert client.post("/auth/register", json={
            "store_id": s.id, "username": f"dup{s.id}", "email": f"dup{s.id}@x.test", "password": "Strong#Pass1",
        }).status_code == 409
        r_fp = client.post("/auth/forgot-password", json={"identifier": expected_emails[s.id]})
        assert r_fp.status_code == 200
    assert not (data_dir() / "dev_outbox.json").exists()

    # Attacker supplying wrong email gets blind 200 and no token
    r_attacker = client.post("/auth/claim/request", json={"store_id": 1, "email": "attacker@evil.test"})
    assert r_attacker.status_code == 200
    assert not (data_dir() / "dev_outbox.json").exists()

    # Legitimate owners claim and onboard all 4 stores
    tokens_by_store = {}
    for s in stores:
        r_req = client.post("/auth/claim/request", json={"store_id": s.id, "email": expected_emails[s.id]})
        assert r_req.status_code == 200
        outbox = json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8"))
        assert outbox[-1]["to"] == expected_emails[s.id]
        claim_tok = re.search(r"claim_token=([A-Za-z0-9_\-]+)", outbox[-1]["body"]).group(1)

        if s.id > 1:
            # Duplicate username from Store 1 rejected without consuming claim token
            assert client.post("/auth/claim/complete", json={
                "token": claim_tok, "username": "owner_store_1", "new_password": f"Owner#{s.id}Pass!",
            }).status_code == 409

        r_comp = client.post("/auth/claim/complete", json={
            "token": claim_tok, "username": f"owner_store_{s.id}", "new_password": f"Owner#{s.id}Pass!",
        })
        assert r_comp.status_code == 200
        assert r_comp.json()["status"] == "claimed"

        # Token cannot be reused and store cannot be re-claimed (takeover blocked)
        assert client.post("/auth/claim/complete", json={
            "token": claim_tok, "username": "hijack", "new_password": "Hijack#1234",
        }).status_code == 400

        outbox_before = len(json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8")))
        assert client.post("/auth/claim/request", json={"store_id": s.id, "email": expected_emails[s.id]}).status_code == 200
        outbox_after = len(json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8")))
        assert outbox_after == outbox_before

        # Owner signs in cleanly and has strict store isolation
        r_login = client.post("/auth/login", json={
            "store_id": s.id, "username": f"owner_store_{s.id}", "password": f"Owner#{s.id}Pass!",
        })
        assert r_login.status_code == 200
        assert r_login.json()["must_change_password"] is False
        tokens_by_store[s.id] = r_login.json()["token"]

        # Forgot-password now works for verified claimed account
        assert client.post("/auth/forgot-password", json={"identifier": expected_emails[s.id]}).status_code == 200
        assert len(json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8"))) == outbox_before + 1

    # Once all 4 stores are onboarded, temporary bootstrap credentials file is cleaned up
    assert not (data_dir() / "first_login_credentials.txt").exists()

    # Cross-store isolation verified across all 4 onboarded stores
    for s in stores:
        hdr = {"Authorization": f"Bearer {tokens_by_store[s.id]}"}
        assert client.get("/inventory", headers=hdr).status_code == 200
        other_id = 2 if s.id == 1 else 1
        assert client.get("/inventory", params={"store_id": other_id}, headers=hdr).status_code == 403


def test_preinitialized_temp_login_and_email_verification_blocks_subsequent_claim(client, db):
    stores = _seed_four_stores(db)
    auth_svc.init_store_accounts(db)
    cred_text = (data_dir() / "first_login_credentials.txt").read_text(encoding="utf-8")
    temp_pw = re.search(r"Store 1 .*?temp_password=(\S+)", cred_text).group(1)

    tok_tmp = client.post("/auth/login", json={
        "store_id": stores[0].id, "username": "store1", "password": temp_pw,
    }).json()["token"]
    tok = client.post("/auth/change-password", json={
        "current_password": temp_pw, "new_password": "Store1Final#1",
    }, headers={"Authorization": f"Bearer {tok_tmp}"}).json()["token"]
    hdr = {"Authorization": f"Bearer {tok}"}

    assert client.post("/auth/email/request-change", json={
        "new_email": "verified1@pharmacy.test", "current_password": "Store1Final#1",
    }, headers=hdr).status_code == 200
    outbox = json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8"))
    v_tok = re.search(r"Verification token:\s*([A-Za-z0-9_\-]+)", outbox[-1]["body"]).group(1)
    assert client.post("/auth/email/verify", json={"token": v_tok}, headers=hdr).status_code == 200

    # Store 1 is now verified & active; claim request cannot issue a token
    count_before = len(json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8")))
    assert client.post("/auth/claim/request", json={"store_id": stores[0].id, "email": "verified1@pharmacy.test"}).status_code == 200
    count_after = len(json.loads((data_dir() / "dev_outbox.json").read_text(encoding="utf-8")))
    assert count_after == count_before


def test_local_dev_cli_onboard_preserves_data_and_validates_tokens(client, db, monkeypatch, capsys):
    stores = _seed_four_stores(db)
    med = Medicine(name="Paracetamol 500mg Tab", category="fever", prescription_only=False)
    db.add(med)
    db.flush()
    batch = Batch(medicine_id=med.id, batch_no="PRESERVE1", expiry_date=date(2027, 6, 1), cost_price=10.0, mrp=15.0)
    db.add(batch)
    db.flush()
    db.add(Stock(store_id=stores[0].id, batch_id=batch.id, quantity=42))
    db.commit()

    auth_svc.init_store_accounts(db)

    # Unauthenticated callers cannot retrieve tokens or change store emails
    assert client.post("/auth/email/request-change", json={
        "new_email": "evil@x.test", "current_password": "Password#1",
    }).status_code == 401
    assert all(set(x.keys()) == {"id", "name"} for x in client.get("/auth/stores").json())

    # Provision owner email & generate single-use token locally via CLI (no SMTP/outbox required)
    monkeypatch.setattr(sys, "argv", ["manage_accounts", "onboard", "--store-id", str(stores[0].id), "--email", "owner1@local.test"])
    manage_accounts.main()
    out = capsys.readouterr().out
    assert not (data_dir() / "dev_outbox.json").exists()
    m = re.search(r"Single-use claim token\s*:\s*([A-Za-z0-9_\-]+)", out)
    assert m
    raw_token = m.group(1)

    # Only the SHA-256 hash is persisted in the DB
    tok_row = db.scalar(select(EmailVerificationToken))
    assert tok_row is not None
    assert tok_row.token_hash == auth_svc.hash_token(raw_token)
    assert tok_row.token_hash != raw_token

    # Invalid token rejected
    assert client.post("/auth/claim/complete", json={
        "token": "invalid-local-token-xyz", "username": "central_owner", "new_password": "CentralOwner#1",
    }).status_code == 400

    # Expired token rejected
    tok_row.expires_at = datetime.now() - timedelta(minutes=1)
    db.commit()
    assert client.post("/auth/claim/complete", json={
        "token": raw_token, "username": "central_owner", "new_password": "CentralOwner#1",
    }).status_code == 400

    # Restore expiry, reject weak password, then complete onboarding
    tok_row.expires_at = datetime.now() + timedelta(minutes=20)
    db.commit()
    assert client.post("/auth/claim/complete", json={
        "token": raw_token, "username": "central_owner", "new_password": "weak",
    }).status_code == 422

    r_ok = client.post("/auth/claim/complete", json={
        "token": raw_token, "username": "central_owner", "new_password": "CentralOwner#1",
    })
    assert r_ok.status_code == 200
    assert r_ok.json()["status"] == "claimed"

    # Token cannot be reused
    assert client.post("/auth/claim/complete", json={
        "token": raw_token, "username": "central_owner2", "new_password": "CentralOwner#2",
    }).status_code == 400

    # Cannot re-run local onboard on an already-claimed store
    with pytest.raises(ValueError, match="already onboarded"):
        auth_svc.create_local_claim_token(db, stores[0].id, "hijack@evil.test")

    # Log in, verify existing inventory preserved, and verify store isolation
    r_login = client.post("/auth/login", json={
        "store_id": stores[0].id, "username": "central_owner", "password": "CentralOwner#1",
    })
    assert r_login.status_code == 200
    hdr = {"Authorization": f"Bearer {r_login.json()['token']}"}
    inv = client.get("/inventory", headers=hdr).json()
    assert len(inv) == 1 and inv[0]["batch_no"] == "PRESERVE1" and inv[0]["quantity"] == 42
    assert client.get("/inventory", params={"store_id": stores[1].id}, headers=hdr).status_code == 403


def test_local_dev_onboard_completely_disabled_in_production(client, db, monkeypatch, capsys):
    stores = _seed_four_stores(db)
    auth_svc.init_store_accounts(db)
    monkeypatch.setenv("PHARMAMESH_ENV", "production")

    # Service refuses to generate token and leaves DB untouched
    with pytest.raises(RuntimeError, match="disabled"):
        auth_svc.create_local_claim_token(db, stores[0].id, "prod-owner@pharmacy.test")
    acc = db.scalar(select(StoreAccount).where(StoreAccount.store_id == stores[0].id))
    assert acc.email == "store1@pharmamesh.local"
    assert db.query(EmailVerificationToken).count() == 0

    # CLI refuses to run in production
    monkeypatch.setattr(sys, "argv", ["manage_accounts", "onboard", "--store-id", "1", "--email", "prod-owner@pharmacy.test"])
    with pytest.raises(SystemExit) as exc:
        manage_accounts.main()
    assert exc.value.code == 1
    assert "disabled in production" in capsys.readouterr().err.lower()

    # Production SMTP claim workflow remains intact when SMTP is configured
    acc.email = "prod-owner@pharmacy.test"
    db.commit()
    monkeypatch.setenv("SMTP_HOST", "smtp.example.test")
    fake_smtp = MagicMock()
    monkeypatch.setattr(
        "app.services.mailer.smtplib.SMTP",
        MagicMock(return_value=MagicMock(__enter__=MagicMock(return_value=fake_smtp), __exit__=MagicMock(return_value=False))),
    )
    assert client.post("/auth/claim/request", json={"store_id": 1, "email": "prod-owner@pharmacy.test"}).status_code == 200
    assert fake_smtp.send_message.called


