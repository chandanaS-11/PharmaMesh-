"""Store authentication, auto-initialization, password/email management, rate limiting, and store isolation."""
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta
import hashlib
import hmac
import logging
import os
import re
import secrets
import time

from fastapi import Depends, HTTPException, Request, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer, OAuth2PasswordBearer
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..config import (
    EMAIL_VERIFY_TOKEN_TTL_MINUTES,
    RESET_TOKEN_TTL_MINUTES,
    SESSION_TTL_HOURS,
    data_dir,
    frontend_url,
    is_production,
    smtp_config,
)
from ..database import get_db
from ..models import (
    AuthSession,
    EmailVerificationToken,
    PasswordResetToken,
    Store,
    StoreAccount,
)
from .mailer import MailConfigurationError, MailDeliveryError, send_email

logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "pharmamesh_session"
CSRF_HEADER_NAME = "x-requested-with"
CSRF_HEADER_VALUE = "PharmaMesh"

bearer_scheme = HTTPBearer(
    scheme_name="BearerAuth",
    bearerFormat="Bearer Token",
    description="Paste the access token returned by `POST /auth/login` (without the `Bearer ` prefix).",
    auto_error=False,
)
oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/auth/login",
    scheme_name="StoreOAuth2",
    description="Sign in directly with your store `username` and `password` using `POST /auth/login`.",
    auto_error=False,
)
_SCRYPT_N = 16384
_SCRYPT_R = 8
_SCRYPT_P = 1
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_RATE_BUCKETS: dict[tuple[str, str], deque[float]] = defaultdict(deque)


@dataclass(frozen=True)
class AuthContext:
    store: Store
    account: StoreAccount
    username: str
    session: AuthSession


# ---------------------------------------------------------------- rate limiting
def reset_rate_limits() -> None:
    _RATE_BUCKETS.clear()


def check_rate_limit(bucket: str, key: str, limit: int = 10, window_seconds: int = 300) -> None:
    now = time.monotonic()
    q = _RATE_BUCKETS[(bucket, key)]
    while q and now - q[0] >= window_seconds:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(status_code=429, detail="Too many attempts. Please wait a few minutes and try again.")
    q.append(now)


# ---------------------------------------------------------------- password & token primitives
def validate_password_strength(password: str) -> None:
    problems = []
    if len(password) < 8:
        problems.append("at least 8 characters")
    if not any(c.isupper() for c in password):
        problems.append("an uppercase letter")
    if not any(c.islower() for c in password):
        problems.append("a lowercase letter")
    if not any(c.isdigit() for c in password):
        problems.append("a number")
    if not any(not c.isalnum() for c in password):
        problems.append("a special character")
    if problems:
        raise ValueError(f"Password must include {', '.join(problems)}.")


def validate_email_address(email: str) -> str:
    clean = (email or "").strip().lower()
    if not clean or len(clean) > 160 or not _EMAIL_RE.match(clean):
        raise ValueError("Please enter a valid email address.")
    return clean


def generate_temp_password() -> str:
    # Guaranteed to satisfy all complexity rules with high cryptographic entropy.
    core = secrets.token_urlsafe(12)
    return f"Pm!9{core}aA"


def hash_password(password: str) -> str:
    validate_password_strength(password)
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=32)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algo, n_s, r_s, p_s, salt_hex, expected_hex = stored_hash.split("$", 5)
        if algo != "scrypt":
            return False
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(salt_hex),
            n=int(n_s),
            r=int(r_s),
            p=int(p_s),
            dklen=len(bytes.fromhex(expected_hex)),
        )
        return hmac.compare_digest(derived, bytes.fromhex(expected_hex))
    except (ValueError, TypeError):
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _cleanup_bootstrap_file_if_done(db: Session) -> None:
    pending = db.scalar(select(StoreAccount.id).where(StoreAccount.must_change_password.is_(True)))
    if pending is None:
        cred_file = data_dir() / "first_login_credentials.txt"
        if cred_file.exists():
            try:
                cred_file.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------- account creation & auto-init
def upsert_store_account(
    db: Session,
    store_id: int,
    username: str,
    password: str,
    email: str | None = None,
    *,
    email_verified: bool = False,
    is_active: bool = True,
    must_change_password: bool = False,
) -> StoreAccount:
    uname = username.strip()
    if not uname:
        raise ValueError("Username cannot be empty.")
    store = db.get(Store, store_id)
    if store is None:
        raise ValueError(f"Store {store_id} not found.")
    conflict_u = db.scalar(select(StoreAccount).where(StoreAccount.username == uname, StoreAccount.store_id != store_id))
    if conflict_u is not None:
        raise ValueError(f"Username '{uname}' is already used by store {conflict_u.store_id}.")

    clean_email = validate_email_address(email or f"store{store_id}@pharmamesh.local")
    conflict_e = db.scalar(select(StoreAccount).where(StoreAccount.email == clean_email, StoreAccount.store_id != store_id))
    if conflict_e is not None:
        raise ValueError(f"Email '{clean_email}' is already registered to store {conflict_e.store_id}.")

    now = datetime.now()
    pw_hash = hash_password(password)
    acc = db.scalar(select(StoreAccount).where(StoreAccount.store_id == store_id))
    if acc is None:
        acc = StoreAccount(
            store_id=store_id,
            username=uname,
            email=clean_email,
            email_verified=email_verified,
            is_active=is_active,
            pending_email=None,
            must_change_password=must_change_password,
            password_hash=pw_hash,
            created_at=now,
            updated_at=now,
        )
        db.add(acc)
    else:
        acc.username = uname
        acc.email = clean_email
        acc.email_verified = email_verified
        acc.is_active = is_active
        acc.pending_email = None
        acc.must_change_password = must_change_password
        acc.password_hash = pw_hash
        acc.updated_at = now
    db.commit()
    db.refresh(acc)
    _cleanup_bootstrap_file_if_done(db)
    return acc


def init_store_accounts(db: Session, *, write_bootstrap_file: bool = True) -> dict:
    """Idempotently initialize accounts for every pharmacy store that lacks one.

    - Reads optional PHARMAMESH_STORE_<id>_USERNAME / _EMAIL / _PASSWORD from environment.
    - Falls back to PHARMAMESH_DEFAULT_STORE_PASSWORD or a cryptographically random temporary password.
    - Never overwrites existing store accounts or passwords.
    - Never prints passwords to logs/stdout or returns them in API responses.
    """
    created = 0
    generated_entries: list[str] = []
    default_pw = os.getenv("PHARMAMESH_DEFAULT_STORE_PASSWORD", "").strip()
    stores = db.scalars(select(Store).order_by(Store.id)).all()

    for s in stores:
        existing = db.scalar(select(StoreAccount).where(StoreAccount.store_id == s.id))
        if existing is not None:
            continue
        uname = os.getenv(f"PHARMAMESH_STORE_{s.id}_USERNAME", f"store{s.id}").strip()
        email = os.getenv(f"PHARMAMESH_STORE_{s.id}_EMAIL", f"store{s.id}@pharmamesh.local").strip()
        env_pw = os.getenv(f"PHARMAMESH_STORE_{s.id}_PASSWORD", "").strip()

        if env_pw:
            pw = env_pw
            must_change = False
        elif default_pw:
            pw = default_pw
            must_change = True
        else:
            pw = generate_temp_password()
            must_change = True
            generated_entries.append(f"Store {s.id} ({s.name}) | username={uname} | temp_password={pw}")

        upsert_store_account(
            db,
            s.id,
            uname,
            pw,
            email=email,
            email_verified=False,
            must_change_password=must_change,
        )
        created += 1

    if generated_entries and write_bootstrap_file and not is_production():
        out_dir = data_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        cred_path = out_dir / "first_login_credentials.txt"
        header = (
            "# PharmaMesh+ First-Time Temporary Credentials (local dev bootstrap)\n"
            "# Change each store's password on first login; this file is removed automatically afterward.\n\n"
        )
        existing_text = cred_path.read_text(encoding="utf-8") if cred_path.exists() else header
        cred_path.write_text(existing_text + "\n".join(generated_entries) + "\n", encoding="utf-8")
        try:
            os.chmod(cred_path, 0o600)
        except OSError:
            pass

    return {"created": created, "generated_temp_count": len(generated_entries)}


# Backwards-compatible alias
init_accounts_from_env = init_store_accounts


# ---------------------------------------------------------------- session lifecycle
def _issue_session(db: Session, store_id: int, username: str) -> tuple[str, AuthSession]:
    now = datetime.now()
    db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
    raw_token = secrets.token_urlsafe(32)
    sess = AuthSession(
        token_hash=hash_token(raw_token),
        store_id=store_id,
        username=username,
        created_at=now,
        expires_at=now + timedelta(hours=SESSION_TTL_HOURS),
    )
    db.add(sess)
    db.commit()
    db.refresh(sess)
    return raw_token, sess


def login(
    db: Session,
    username: str,
    password: str,
    store_id: int | None = None,
    client_key: str = "local",
) -> tuple[str, AuthSession, Store, StoreAccount]:
    check_rate_limit("login", client_key, limit=15, window_seconds=300)
    uname = username.strip()
    acc = db.scalar(select(StoreAccount).where(StoreAccount.username == uname))
    if acc is None or (store_id is not None and acc.store_id != store_id) or not verify_password(password, acc.password_hash):
        raise HTTPException(status_code=401, detail="Invalid store, username, or password.")
    if not acc.is_active:
        raise HTTPException(
            status_code=403,
            detail="Account is pending email verification. Please verify your registered email before signing in.",
        )
    store = db.get(Store, acc.store_id)
    if store is None:
        raise HTTPException(status_code=401, detail="Store account is no longer valid.")
    raw_token, sess = _issue_session(db, store.id, acc.username)
    return raw_token, sess, store, acc


def logout(db: Session, raw_token: str) -> None:
    db.execute(delete(AuthSession).where(AuthSession.token_hash == hash_token(raw_token)))
    db.commit()


def logout_all_store_sessions(db: Session, store_id: int, *, keep_session_id: int | None = None) -> int:
    q = delete(AuthSession).where(AuthSession.store_id == store_id)
    if keep_session_id is not None:
        q = q.where(AuthSession.id != keep_session_id)
    res = db.execute(q)
    db.commit()
    return int(res.rowcount or 0)


def extract_bearer_token(
    request: Request,
    bearer_creds: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    oauth_token: str | None = Security(oauth2_scheme),
) -> str | None:
    raw = (bearer_creds.credentials if bearer_creds and bearer_creds.credentials else None) or oauth_token
    if raw:
        token = raw.strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        return token or None
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token:
        return cookie_token.strip() or None
    return None


def require_session(
    request: Request,
    bearer_creds: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    oauth_token: str | None = Security(oauth2_scheme),
    db: Session = Depends(get_db),
) -> AuthContext:
    """Validate bearer token or HttpOnly session cookie and load store + account."""
    header_token = (bearer_creds.credentials if bearer_creds and bearer_creds.credentials else None) or oauth_token
    used_cookie = False
    raw_token = None
    if header_token:
        raw_token = header_token.strip()
        if raw_token.lower().startswith("bearer "):
            raw_token = raw_token[7:].strip()
    elif request.cookies.get(SESSION_COOKIE_NAME):
        raw_token = request.cookies.get(SESSION_COOKIE_NAME, "").strip()
        used_cookie = True

    if not raw_token:
        raise HTTPException(status_code=401, detail="Authentication required. Please log in.")
    if used_cookie and request.method.upper() in ("POST", "PUT", "PATCH", "DELETE"):
        if request.headers.get(CSRF_HEADER_NAME) != CSRF_HEADER_VALUE:
            raise HTTPException(status_code=403, detail="Missing or invalid CSRF request header.")

    sess = db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(raw_token)))
    now = datetime.now()
    if sess is None or sess.expires_at <= now:
        if sess is not None:
            db.delete(sess)
            db.commit()
        raise HTTPException(status_code=401, detail="Session expired or invalid. Please log in again.")
    store = db.get(Store, sess.store_id)
    acc = db.scalar(select(StoreAccount).where(StoreAccount.store_id == sess.store_id))
    if store is None or acc is None or not acc.is_active:
        raise HTTPException(status_code=401, detail="Associated store account is inactive or not found.")
    return AuthContext(store=store, account=acc, username=acc.username, session=sess)


def require_auth(ctx: AuthContext = Depends(require_session)) -> AuthContext:
    """Protect store operational routes; blocks accounts that still need first-login password change."""
    if ctx.account.must_change_password:
        raise HTTPException(
            status_code=403,
            detail="Password change required on first login before accessing store operations.",
        )
    return ctx


def ensure_store_access(auth: AuthContext, requested_store_id: int | None) -> int:
    if requested_store_id is not None and requested_store_id != auth.store.id:
        raise HTTPException(
            status_code=403,
            detail=f"Access denied: your session is scoped to {auth.store.name} (store {auth.store.id}).",
        )
    return auth.store.id


# ---------------------------------------------------------------- password change & recovery
def change_password(db: Session, ctx: AuthContext, current_password: str, new_password: str) -> tuple[str, AuthSession]:
    if not verify_password(current_password, ctx.account.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    if current_password == new_password:
        raise HTTPException(status_code=422, detail="New password must be different from your current password.")
    try:
        pw_hash = hash_password(new_password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    now = datetime.now()
    ctx.account.password_hash = pw_hash
    ctx.account.must_change_password = False
    ctx.account.updated_at = now
    # Invalidate ALL existing sessions for this store, then issue a fresh session token.
    db.execute(delete(AuthSession).where(AuthSession.store_id == ctx.store.id))
    db.commit()
    _cleanup_bootstrap_file_if_done(db)
    return _issue_session(db, ctx.store.id, ctx.account.username)


def request_password_reset(
    db: Session,
    identifier: str,
    store_id: int | None = None,
    client_key: str = "local",
) -> None:
    """Create a hashed single-use reset token and email it if a matching verified account exists.

    Only accounts with a verified unique registered email receive recovery tokens.
    Never reveals whether the username/email exists or whether it is verified.
    """
    ident = (identifier or "").strip()
    check_rate_limit("forgot_password", f"{client_key}:{ident.lower()}", limit=6, window_seconds=300)
    check_rate_limit("forgot_password_ip", client_key, limit=25, window_seconds=300)
    if not ident:
        return

    acc = db.scalar(
        select(StoreAccount).where(
            (StoreAccount.username == ident) | (StoreAccount.email == ident.lower())
        )
    )
    if acc is None or (store_id is not None and acc.store_id != store_id):
        return
    if not acc.is_active or not acc.email_verified:
        return

    now = datetime.now()
    # Invalidate prior unused reset tokens for this account so only the latest is valid.
    db.execute(
        delete(PasswordResetToken).where(
            PasswordResetToken.store_account_id == acc.id,
            PasswordResetToken.used_at.is_(None),
        )
    )
    raw_token = secrets.token_urlsafe(32)
    rec = PasswordResetToken(
        store_account_id=acc.id,
        token_hash=hash_token(raw_token),
        expires_at=now + timedelta(minutes=RESET_TOKEN_TTL_MINUTES),
        used_at=None,
        created_at=now,
    )
    db.add(rec)
    db.commit()

    store = db.get(Store, acc.store_id)
    reset_link = f"{frontend_url()}/?reset_token={raw_token}"
    body = (
        f"Hello {acc.username} ({store.name if store else 'PharmaMesh+'}),\n\n"
        f"A password reset was requested for your PharmaMesh+ store account.\n"
        f"Use the link below within {RESET_TOKEN_TTL_MINUTES} minutes to verify your email and set a new password:\n\n"
        f"{reset_link}\n\n"
        f"Verification token (if entering manually): {raw_token}\n\n"
        f"If you did not request this, you can safely ignore this message.\n"
    )
    try:
        send_email(acc.email, "PharmaMesh+ Password Reset Verification", body)
    except MailConfigurationError:
        raise HTTPException(status_code=503, detail="Email delivery is not configured on this server.")


def request_username_recovery(
    db: Session,
    email: str,
    store_id: int | None = None,
    client_key: str = "local",
) -> None:
    """Send a username reminder if the email matches an active, verified store account.

    Never reveals whether an email exists or is verified, and never exposes usernames
    in unauthenticated API responses.
    """
    clean_email = (email or "").strip().lower()
    check_rate_limit("forgot_username", f"{client_key}:{clean_email}", limit=6, window_seconds=300)
    check_rate_limit("forgot_username_ip", client_key, limit=25, window_seconds=300)
    if is_production() and not smtp_config()["host"]:
        raise HTTPException(status_code=503, detail="Email delivery is not configured on this server.")
    if not clean_email or not _EMAIL_RE.match(clean_email):
        return

    acc = db.scalar(select(StoreAccount).where(func.lower(StoreAccount.email) == clean_email))
    if acc is None or (store_id is not None and acc.store_id != store_id):
        return
    if not acc.is_active or not acc.email_verified:
        return

    store = db.get(Store, acc.store_id)
    login_link = f"{frontend_url()}/#login"
    body = (
        f"Hello ({store.name if store else 'PharmaMesh+'}),\n\n"
        f"A username recovery reminder was requested for your PharmaMesh+ store account.\n\n"
        f"Store: {store.name if store else f'Store {acc.store_id}'}\n"
        f"Username: {acc.username}\n\n"
        f"Sign in here: {login_link}\n\n"
        f"If you did not request this reminder, you can safely ignore this message.\n"
    )
    try:
        send_email(acc.email, "PharmaMesh+ Username Recovery", body)
    except MailConfigurationError:
        raise HTTPException(status_code=503, detail="Email delivery is not configured on this server.")
    except MailDeliveryError:
        logger.exception("Username recovery email delivery failed for store_id=%s.", acc.store_id)


def verify_reset_token(db: Session, raw_token: str, client_key: str = "local") -> dict:
    """Validate a password reset token without consuming it yet (for 2-step UI verification)."""
    check_rate_limit("verify_reset_token", client_key, limit=15, window_seconds=300)
    tok_hash = hash_token((raw_token or "").strip())
    rec = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == tok_hash))
    now = datetime.now()
    if rec is None or rec.used_at is not None or rec.expires_at <= now:
        raise HTTPException(status_code=400, detail="Verification token is invalid or has expired.")
    acc = db.get(StoreAccount, rec.store_account_id)
    store = db.get(Store, acc.store_id) if acc else None
    if acc is None or store is None:
        raise HTTPException(status_code=400, detail="Verification token is invalid.")
    local_part, _, domain = acc.email.partition("@")
    masked = f"{local_part[:2]}***@{domain}" if len(local_part) > 2 else f"***@{domain}"
    return {"valid": True, "store_id": store.id, "store_name": store.name, "email_hint": masked}


def reset_password_with_token(db: Session, raw_token: str, new_password: str, client_key: str = "local") -> None:
    check_rate_limit("reset_password", client_key, limit=10, window_seconds=300)
    try:
        pw_hash = hash_password(new_password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    tok_hash = hash_token((raw_token or "").strip())
    rec = db.scalar(select(PasswordResetToken).where(PasswordResetToken.token_hash == tok_hash))
    now = datetime.now()
    if rec is None or rec.used_at is not None or rec.expires_at <= now:
        raise HTTPException(status_code=400, detail="Reset token is invalid or has expired.")

    acc = db.get(StoreAccount, rec.store_account_id)
    if acc is None:
        raise HTTPException(status_code=400, detail="Reset token is invalid.")

    rec.used_at = now
    acc.password_hash = pw_hash
    acc.must_change_password = False
    acc.updated_at = now
    # Invalidate every active session for this store on password reset.
    db.execute(delete(AuthSession).where(AuthSession.store_id == acc.store_id))
    db.commit()
    _cleanup_bootstrap_file_if_done(db)


# ---------------------------------------------------------------- email update & verification
def request_email_verification(
    db: Session,
    ctx: AuthContext,
    new_email: str,
    current_password: str,
) -> dict:
    if not verify_password(current_password, ctx.account.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    try:
        clean_email = validate_email_address(new_email)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    conflict = db.scalar(
        select(StoreAccount).where(StoreAccount.email == clean_email, StoreAccount.store_id != ctx.store.id)
    )
    if conflict is not None:
        raise HTTPException(status_code=409, detail="That email address is already registered to another store.")

    now = datetime.now()
    ctx.account.pending_email = clean_email
    ctx.account.updated_at = now
    db.execute(
        delete(EmailVerificationToken).where(
            EmailVerificationToken.store_account_id == ctx.account.id,
            EmailVerificationToken.used_at.is_(None),
        )
    )
    raw_token = secrets.token_urlsafe(32)
    db.add(EmailVerificationToken(
        store_account_id=ctx.account.id,
        new_email=clean_email,
        token_hash=hash_token(raw_token),
        expires_at=now + timedelta(minutes=EMAIL_VERIFY_TOKEN_TTL_MINUTES),
        used_at=None,
        created_at=now,
    ))
    db.commit()

    verify_link = f"{frontend_url()}/?verify_email_token={raw_token}#settings"
    body = (
        f"Hello {ctx.account.username} ({ctx.store.name}),\n\n"
        f"Verify this email address ({clean_email}) for your PharmaMesh+ store account.\n"
        f"Link (valid {EMAIL_VERIFY_TOKEN_TTL_MINUTES} minutes): {verify_link}\n\n"
        f"Verification token: {raw_token}\n"
    )
    try:
        delivery = send_email(clean_email, "Verify your PharmaMesh+ store email", body)
    except MailConfigurationError:
        raise HTTPException(status_code=503, detail="Email delivery is not configured on this server.")
    return {"pending_email": clean_email, "delivery": delivery}


def verify_email_token(db: Session, ctx: AuthContext, raw_token: str) -> StoreAccount:
    tok_hash = hash_token((raw_token or "").strip())
    rec = db.scalar(
        select(EmailVerificationToken).where(
            EmailVerificationToken.token_hash == tok_hash,
            EmailVerificationToken.store_account_id == ctx.account.id,
        )
    )
    now = datetime.now()
    if rec is None or rec.used_at is not None or rec.expires_at <= now:
        raise HTTPException(status_code=400, detail="Verification token is invalid or has expired.")

    conflict = db.scalar(
        select(StoreAccount).where(StoreAccount.email == rec.new_email, StoreAccount.store_id != ctx.store.id)
    )
    if conflict is not None:
        raise HTTPException(status_code=409, detail="Email address is already in use by another store.")

    rec.used_at = now
    ctx.account.email = rec.new_email
    ctx.account.email_verified = True
    ctx.account.is_active = True
    ctx.account.pending_email = None
    ctx.account.updated_at = now
    db.commit()
    db.refresh(ctx.account)
    return ctx.account


# ---------------------------------------------------------------- store registration & activation
def _send_registration_email(store: Store, acc: StoreAccount, clean_email: str, raw_token: str) -> str:
    verify_link = f"{frontend_url()}/?verify_registration_token={raw_token}"
    body = (
        f"Hello {acc.username} ({store.name}),\n\n"
        f"Thank you for registering your PharmaMesh+ store account.\n"
        f"Verify your email address within {EMAIL_VERIFY_TOKEN_TTL_MINUTES} minutes to activate your account:\n\n"
        f"{verify_link}\n\n"
        f"Verification token (if entering manually): {raw_token}\n"
    )
    return send_email(clean_email, f"Activate your {store.name} PharmaMesh+ account", body)


def register_store_account(
    db: Session,
    store_id: int,
    username: str,
    email: str,
    password: str,
    client_key: str = "local",
) -> dict:
    check_rate_limit("register", client_key, limit=10, window_seconds=300)
    store = db.get(Store, store_id)
    if store is None:
        raise HTTPException(status_code=404, detail="Selected pharmacy store was not found. Only predefined stores can register.")

    existing = db.scalar(select(StoreAccount).where(StoreAccount.store_id == store_id))
    if existing is not None and existing.is_active:
        raise HTTPException(
            status_code=409,
            detail=(
                f"An account is already registered for {store.name}. "
                "Please sign in, use Forgot Password, or claim a preinitialized account using its registered email."
            ),
        )

    uname = (username or "").strip()
    if not uname:
        raise HTTPException(status_code=422, detail="Username cannot be empty.")
    conflict_u = db.scalar(select(StoreAccount).where(StoreAccount.username == uname, StoreAccount.store_id != store_id))
    if conflict_u is not None:
        raise HTTPException(status_code=409, detail=f"Username '{uname}' is already taken.")

    try:
        clean_email = validate_email_address(email)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    conflict_e = db.scalar(
        select(StoreAccount).where(
            ((StoreAccount.email == clean_email) | (StoreAccount.pending_email == clean_email)),
            StoreAccount.store_id != store_id,
        )
    )
    if conflict_e is not None:
        raise HTTPException(status_code=409, detail="That email address is already registered to another store.")

    try:
        pw_hash = hash_password(password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    now = datetime.now()
    if existing is None:
        acc = StoreAccount(
            store_id=store_id,
            username=uname,
            email=clean_email,
            email_verified=False,
            is_active=False,
            pending_email=clean_email,
            must_change_password=False,
            password_hash=pw_hash,
            created_at=now,
            updated_at=now,
        )
        db.add(acc)
        db.flush()
    else:
        acc = existing
        acc.username = uname
        acc.email = clean_email
        acc.email_verified = False
        acc.is_active = False
        acc.pending_email = clean_email
        acc.must_change_password = False
        acc.password_hash = pw_hash
        acc.updated_at = now
        db.execute(
            delete(EmailVerificationToken).where(
                EmailVerificationToken.store_account_id == acc.id,
                EmailVerificationToken.used_at.is_(None),
            )
        )

    raw_token = secrets.token_urlsafe(32)
    db.add(EmailVerificationToken(
        store_account_id=acc.id,
        new_email=clean_email,
        token_hash=hash_token(raw_token),
        expires_at=now + timedelta(minutes=EMAIL_VERIFY_TOKEN_TTL_MINUTES),
        used_at=None,
        created_at=now,
    ))
    try:
        _send_registration_email(store, acc, clean_email, raw_token)
    except MailConfigurationError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Email delivery is not configured on this server.")
    db.commit()
    return {
        "status": "verification_required",
        "store_id": store.id,
        "store_name": store.name,
        "username": acc.username,
        "email": acc.email,
        "message": f"Registration created for {store.name}. Verify {acc.email} using the token sent to activate your account.",
    }


def verify_registration_token(db: Session, raw_token: str, client_key: str = "local") -> dict:
    check_rate_limit("verify_registration", client_key, limit=15, window_seconds=300)
    tok_hash = hash_token((raw_token or "").strip())
    rec = db.scalar(select(EmailVerificationToken).where(EmailVerificationToken.token_hash == tok_hash))
    now = datetime.now()
    if rec is None or rec.used_at is not None or rec.expires_at <= now:
        raise HTTPException(status_code=400, detail="Verification token is invalid or has expired.")

    acc = db.get(StoreAccount, rec.store_account_id)
    store = db.get(Store, acc.store_id) if acc else None
    if acc is None or store is None:
        raise HTTPException(status_code=400, detail="Verification token is invalid.")

    conflict_e = db.scalar(
        select(StoreAccount).where(StoreAccount.email == rec.new_email, StoreAccount.store_id != acc.store_id)
    )
    if conflict_e is not None:
        raise HTTPException(status_code=409, detail="Email address is already in use by another store.")

    rec.used_at = now
    acc.email = rec.new_email
    acc.email_verified = True
    acc.is_active = True
    acc.pending_email = None
    acc.updated_at = now
    db.commit()
    return {
        "status": "activated",
        "store_id": store.id,
        "store_name": store.name,
        "username": acc.username,
        "email": acc.email,
        "message": f"{store.name} account activated. You can now sign in.",
    }


def resend_registration_verification(
    db: Session,
    identifier: str,
    store_id: int | None = None,
    client_key: str = "local",
) -> None:
    check_rate_limit("resend_registration", client_key, limit=6, window_seconds=300)
    ident = (identifier or "").strip()
    if not ident:
        return
    acc = db.scalar(
        select(StoreAccount).where(
            (StoreAccount.username == ident) | (StoreAccount.email == ident.lower())
        )
    )
    if acc is None or acc.is_active or (store_id is not None and acc.store_id != store_id):
        return
    store = db.get(Store, acc.store_id)
    if store is None:
        return

    now = datetime.now()
    db.execute(
        delete(EmailVerificationToken).where(
            EmailVerificationToken.store_account_id == acc.id,
            EmailVerificationToken.used_at.is_(None),
        )
    )
    raw_token = secrets.token_urlsafe(32)
    target_email = acc.pending_email or acc.email
    db.add(EmailVerificationToken(
        store_account_id=acc.id,
        new_email=target_email,
        token_hash=hash_token(raw_token),
        expires_at=now + timedelta(minutes=EMAIL_VERIFY_TOKEN_TTL_MINUTES),
        used_at=None,
        created_at=now,
    ))
    try:
        _send_registration_email(store, acc, target_email, raw_token)
    except MailConfigurationError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Email delivery is not configured on this server.")
    db.commit()


# ---------------------------------------------------------------- existing store onboarding / claim
def request_store_claim(
    db: Session,
    store_id: int,
    email: str,
    client_key: str = "local",
) -> None:
    """Send an email-verification claim token for an unclaimed preinitialized store.

    Eligible only when the store account exists, is not yet fully verified/onboarded
    (email_verified is False or must_change_password is True), and the submitted email
    matches the store's registered email. Never reveals account or email status.
    """
    check_rate_limit("claim_request", f"{client_key}:{store_id}", limit=6, window_seconds=300)
    check_rate_limit("claim_request_ip", client_key, limit=25, window_seconds=300)
    try:
        clean_email = validate_email_address(email)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    store = db.get(Store, store_id)
    acc = db.scalar(select(StoreAccount).where(StoreAccount.store_id == store_id))
    if store is None or acc is None or not acc.is_active:
        return
    if acc.email_verified and not acc.must_change_password:
        return
    if not hmac.compare_digest(acc.email.lower(), clean_email):
        return

    now = datetime.now()
    db.execute(
        delete(EmailVerificationToken).where(
            EmailVerificationToken.store_account_id == acc.id,
            EmailVerificationToken.used_at.is_(None),
        )
    )
    raw_token = secrets.token_urlsafe(32)
    db.add(EmailVerificationToken(
        store_account_id=acc.id,
        new_email=acc.email,
        token_hash=hash_token(raw_token),
        expires_at=now + timedelta(minutes=EMAIL_VERIFY_TOKEN_TTL_MINUTES),
        used_at=None,
        created_at=now,
    ))
    claim_link = f"{frontend_url()}/?claim_token={raw_token}"
    body = (
        f"Hello ({store.name}),\n\n"
        f"An onboarding claim was requested for your preinitialized PharmaMesh+ store account.\n"
        f"Use the link below within {EMAIL_VERIFY_TOKEN_TTL_MINUTES} minutes to verify email ownership "
        f"and set your store username and password:\n\n"
        f"{claim_link}\n\n"
        f"Claim verification token (if entering manually): {raw_token}\n\n"
        f"If you did not request this, you can safely ignore this message.\n"
    )
    try:
        send_email(acc.email, f"Claim & Onboard {store.name} on PharmaMesh+", body)
    except MailConfigurationError:
        db.rollback()
        raise HTTPException(status_code=503, detail="Email delivery is not configured on this server.")
    db.commit()


def complete_store_claim(
    db: Session,
    raw_token: str,
    username: str,
    new_password: str,
    client_key: str = "local",
) -> dict:
    """Verify the single-use claim token and set the owner's username and password."""
    tok_hash = hash_token((raw_token or "").strip())
    check_rate_limit("claim_complete", f"{client_key}:{tok_hash[:16]}", limit=5, window_seconds=300)
    check_rate_limit("claim_complete_ip", client_key, limit=30, window_seconds=300)
    uname = (username or "").strip()
    if not uname:
        raise HTTPException(status_code=422, detail="Username cannot be empty.")
    try:
        pw_hash = hash_password(new_password)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    rec = db.scalar(select(EmailVerificationToken).where(EmailVerificationToken.token_hash == tok_hash))
    now = datetime.now()
    if rec is None or rec.used_at is not None or rec.expires_at <= now:
        raise HTTPException(status_code=400, detail="Verification token is invalid or has expired.")

    acc = db.get(StoreAccount, rec.store_account_id)
    store = db.get(Store, acc.store_id) if acc else None
    if acc is None or store is None or not acc.is_active:
        raise HTTPException(status_code=400, detail="Verification token is invalid.")
    if acc.email_verified and not acc.must_change_password:
        raise HTTPException(
            status_code=409,
            detail="This store account has already been claimed. Please sign in or use Forgot Password.",
        )
    if rec.new_email.lower() != acc.email.lower():
        raise HTTPException(status_code=400, detail="Verification token does not match the store's registered email.")

    conflict_u = db.scalar(select(StoreAccount).where(StoreAccount.username == uname, StoreAccount.store_id != acc.store_id))
    if conflict_u is not None:
        raise HTTPException(status_code=409, detail=f"Username '{uname}' is already taken.")

    rec.used_at = now
    acc.username = uname
    acc.password_hash = pw_hash
    acc.email_verified = True
    acc.is_active = True
    acc.must_change_password = False
    acc.pending_email = None
    acc.updated_at = now
    db.execute(delete(AuthSession).where(AuthSession.store_id == acc.store_id))
    db.commit()
    _cleanup_bootstrap_file_if_done(db)
    return {
        "status": "claimed",
        "store_id": store.id,
        "store_name": store.name,
        "username": acc.username,
        "email": acc.email,
        "message": f"{store.name} onboarding complete. Sign in with username '{acc.username}'.",
    }


def create_local_claim_token(db: Session, store_id: int, owner_email: str) -> dict:
    """LOCAL DEVELOPMENT ONLY: Provision a store's owner email and issue a single-use claim token.

    Strictly disabled in production. Stores only the SHA-256 token hash in the database;
    the raw token is returned only to the local CLI caller and never exposed via any API.
    """
    if is_production():
        raise RuntimeError("Local store onboarding bootstrap is disabled when PHARMAMESH_ENV=production.")

    store = db.get(Store, store_id)
    if store is None:
        raise ValueError(f"Store {store_id} was not found.")

    clean_email = validate_email_address(owner_email)
    conflict_e = db.scalar(
        select(StoreAccount).where(
            ((StoreAccount.email == clean_email) | (StoreAccount.pending_email == clean_email)),
            StoreAccount.store_id != store_id,
        )
    )
    if conflict_e is not None:
        raise ValueError(f"Email '{clean_email}' is already registered to store {conflict_e.store_id}.")

    now = datetime.now()
    acc = db.scalar(select(StoreAccount).where(StoreAccount.store_id == store_id))
    if acc is None:
        acc = StoreAccount(
            store_id=store_id,
            username=f"store{store_id}",
            email=clean_email,
            email_verified=False,
            is_active=True,
            pending_email=None,
            must_change_password=True,
            password_hash=hash_password(generate_temp_password()),
            created_at=now,
            updated_at=now,
        )
        db.add(acc)
        db.flush()
    else:
        if acc.email_verified and not acc.must_change_password:
            raise ValueError(
                f"Store {store_id} ({store.name}) is already onboarded and verified. "
                "Local claim bootstrap cannot overwrite an active verified store owner."
            )
        acc.email = clean_email
        acc.email_verified = False
        acc.is_active = True
        acc.pending_email = None
        acc.must_change_password = True
        acc.updated_at = now

    db.execute(
        delete(EmailVerificationToken).where(
            EmailVerificationToken.store_account_id == acc.id,
            EmailVerificationToken.used_at.is_(None),
        )
    )
    raw_token = secrets.token_urlsafe(32)
    expires_at = now + timedelta(minutes=EMAIL_VERIFY_TOKEN_TTL_MINUTES)
    db.add(EmailVerificationToken(
        store_account_id=acc.id,
        new_email=clean_email,
        token_hash=hash_token(raw_token),
        expires_at=expires_at,
        used_at=None,
        created_at=now,
    ))
    db.commit()
    return {
        "store_id": store.id,
        "store_name": store.name,
        "email": clean_email,
        "token": raw_token,
        "expires_at": expires_at.isoformat(timespec="seconds"),
    }
