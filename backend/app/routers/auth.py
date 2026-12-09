"""Authentication routes: store login, session info, password change/recovery, and email verification."""
import logging
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import SESSION_TTL_HOURS, is_production
from ..database import get_db
from ..models import Store
from ..services import auth as auth_svc

router = APIRouter(prefix="/auth", tags=["auth"])
logger = logging.getLogger(__name__)


class RegisterRequest(BaseModel):
    store_id: int
    username: str = Field(min_length=1, max_length=80)
    email: str = Field(min_length=3, max_length=160)
    password: str = Field(min_length=8, max_length=200)


class ResendRegistrationRequest(BaseModel):
    identifier: str = Field(min_length=1, max_length=160)
    store_id: int | None = None


class ClaimRequest(BaseModel):
    store_id: int
    email: str = Field(min_length=3, max_length=160)


class CompleteClaimRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    username: str = Field(min_length=1, max_length=80)
    new_password: str = Field(min_length=8, max_length=200)


class LoginRequest(BaseModel):
    store_id: int | None = Field(default=None, description="Optional store ID (1-4). Validates username belongs to this store.")
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


class StoreSummary(BaseModel):
    id: int
    name: str
    latitude: float
    longitude: float


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    token: str
    expires_at: str
    username: str
    email: str
    email_verified: bool
    pending_email: str | None = None
    must_change_password: bool
    store: StoreSummary


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=8, max_length=200)


class ForgotPasswordRequest(BaseModel):
    identifier: str = Field(min_length=1, max_length=160)
    store_id: int | None = None


class ForgotUsernameRequest(BaseModel):
    email: str = Field(min_length=3, max_length=160)
    store_id: int | None = None


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    new_password: str = Field(min_length=8, max_length=200)


class VerifyResetTokenRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class RequestEmailChangeRequest(BaseModel):
    new_email: str = Field(min_length=3, max_length=160)
    current_password: str = Field(min_length=1, max_length=200)


class VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class LogoutAllRequest(BaseModel):
    keep_current: bool = True


def _client_key(request: Request) -> str:
    return request.client.host if request.client else "local"


def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=auth_svc.SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=is_production(),
        samesite="lax",
        max_age=SESSION_TTL_HOURS * 3600,
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=auth_svc.SESSION_COOKIE_NAME,
        httponly=True,
        secure=is_production(),
        samesite="lax",
        path="/",
    )


def _account_payload(ctx: auth_svc.AuthContext) -> dict:
    return {
        "username": ctx.username,
        "email": ctx.account.email,
        "email_verified": ctx.account.email_verified,
        "pending_email": ctx.account.pending_email,
        "must_change_password": ctx.account.must_change_password,
        "expires_at": ctx.session.expires_at.isoformat(),
        "store": {
            "id": ctx.store.id,
            "name": ctx.store.name,
            "latitude": ctx.store.latitude,
            "longitude": ctx.store.longitude,
        },
    }


@router.get("/stores")
def login_stores(db: Session = Depends(get_db)):
    """Public store selector metadata for the login screen (no inventory or credentials)."""
    stores = db.scalars(select(Store).order_by(Store.id)).all()
    return [{"id": s.id, "name": s.name} for s in stores]


@router.post("/register", status_code=201)
def register(body: RegisterRequest, request: Request, db: Session = Depends(get_db)):
    return auth_svc.register_store_account(
        db,
        store_id=body.store_id,
        username=body.username,
        email=body.email,
        password=body.password,
        client_key=_client_key(request),
    )


@router.post("/register/verify")
def verify_registration(body: VerifyEmailRequest, request: Request, db: Session = Depends(get_db)):
    return auth_svc.verify_registration_token(db, body.token, client_key=_client_key(request))


@router.post("/register/resend")
def resend_registration(body: ResendRegistrationRequest, request: Request, db: Session = Depends(get_db)):
    auth_svc.resend_registration_verification(
        db,
        body.identifier,
        store_id=body.store_id,
        client_key=_client_key(request),
    )
    return {
        "status": "ok",
        "message": "If an unactivated registration matches those details, a new verification email has been sent.",
    }


@router.post("/claim/request")
def request_claim(body: ClaimRequest, request: Request, db: Session = Depends(get_db)):
    auth_svc.request_store_claim(db, body.store_id, body.email, client_key=_client_key(request))
    return {
        "status": "ok",
        "message": (
            "If this store has an unclaimed preinitialized account matching that registered email, "
            "an onboarding verification link has been sent."
        ),
    }


@router.post("/claim/complete")
def complete_claim(body: CompleteClaimRequest, request: Request, db: Session = Depends(get_db)):
    return auth_svc.complete_store_claim(
        db,
        raw_token=body.token,
        username=body.username,
        new_password=body.new_password,
        client_key=_client_key(request),
    )


async def _parse_login_body(request: Request) -> LoginRequest:
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/x-www-form-urlencoded" in content_type:
        raw_body = (await request.body()).decode("utf-8", errors="replace")
        parsed = parse_qs(raw_body, keep_blank_values=True)
        form = {k: v[0] for k, v in parsed.items() if v}
        raw_store = form.get("store_id") or form.get("client_id")
        store_val = None
        if raw_store not in (None, ""):
            try:
                store_val = int(raw_store)
            except (TypeError, ValueError):
                raise RequestValidationError([{"loc": ("body", "store_id"), "msg": "store_id must be an integer", "type": "int_parsing"}])
        payload = {
            "store_id": store_val,
            "username": str(form.get("username") or ""),
            "password": str(form.get("password") or ""),
        }
    else:
        try:
            payload = await request.json()
        except Exception:
            raise RequestValidationError([{"loc": ("body",), "msg": "Invalid JSON body", "type": "json_invalid"}])
    try:
        return LoginRequest.model_validate(payload)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors())


@router.post(
    "/login",
    response_model=LoginResponse,
    summary="Sign in to a store (returns Bearer access token)",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {
                        "type": "object",
                        "required": ["username", "password"],
                        "properties": {
                            "store_id": {"type": "integer", "nullable": True, "example": 1},
                            "username": {"type": "string", "example": "store1"},
                            "password": {"type": "string", "format": "password", "example": "YourPassword#1"},
                        },
                    },
                },
                "application/x-www-form-urlencoded": {
                    "schema": {
                        "type": "object",
                        "required": ["username", "password"],
                        "properties": {
                            "username": {"type": "string"},
                            "password": {"type": "string", "format": "password"},
                            "store_id": {"type": "integer", "nullable": True},
                        },
                    },
                },
            },
        }
    },
)
async def login(request: Request, response: Response, db: Session = Depends(get_db)):
    """Authenticate a pharmacy store account and issue an HttpOnly session cookie + Bearer token.

    Browser sessions receive an HttpOnly SameSite=Lax cookie automatically; Swagger UI and API
    clients may also use the returned `access_token` as a Bearer token.
    """
    body = await _parse_login_body(request)
    token, sess, store, acc = auth_svc.login(
        db,
        body.username,
        body.password,
        store_id=body.store_id,
        client_key=_client_key(request),
    )
    _set_session_cookie(response, token)
    return {
        "access_token": token,
        "token_type": "bearer",
        "token": token,
        "expires_at": sess.expires_at.isoformat(),
        "username": sess.username,
        "email": acc.email,
        "email_verified": acc.email_verified,
        "pending_email": acc.pending_email,
        "must_change_password": acc.must_change_password,
        "store": {"id": store.id, "name": store.name, "latitude": store.latitude, "longitude": store.longitude},
    }


@router.post("/logout")
def logout(
    response: Response,
    raw_token: str | None = Depends(auth_svc.extract_bearer_token),
    db: Session = Depends(get_db),
):
    if raw_token:
        auth_svc.logout(db, raw_token)
    _clear_session_cookie(response)
    return {"status": "logged_out"}


@router.post("/logout-all")
def logout_all(
    response: Response,
    body: LogoutAllRequest = LogoutAllRequest(),
    ctx: auth_svc.AuthContext = Depends(auth_svc.require_auth),
    db: Session = Depends(get_db),
):
    revoked = auth_svc.logout_all_store_sessions(
        db,
        ctx.store.id,
        keep_session_id=ctx.session.id if body.keep_current else None,
    )
    if not body.keep_current:
        _clear_session_cookie(response)
    return {"status": "ok", "revoked_sessions": revoked}


@router.get("/me")
def me(ctx: auth_svc.AuthContext = Depends(auth_svc.require_session)):
    return _account_payload(ctx)


@router.post("/change-password")
def change_password(
    body: ChangePasswordRequest,
    response: Response,
    ctx: auth_svc.AuthContext = Depends(auth_svc.require_session),
    db: Session = Depends(get_db),
):
    new_token, new_sess = auth_svc.change_password(db, ctx, body.current_password, body.new_password)
    _set_session_cookie(response, new_token)
    return {
        "status": "password_updated",
        "access_token": new_token,
        "token_type": "bearer",
        "token": new_token,
        "expires_at": new_sess.expires_at.isoformat(),
        "must_change_password": False,
    }


@router.post("/forgot-password")
def forgot_password(body: ForgotPasswordRequest, request: Request, db: Session = Depends(get_db)):
    auth_svc.request_password_reset(
        db,
        body.identifier,
        store_id=body.store_id,
        client_key=_client_key(request),
    )
    return {
        "status": "ok",
        "message": "If a store account with a verified registered email matches those details, a password reset verification link has been sent.",
    }


@router.post("/forgot-username")
def forgot_username(body: ForgotUsernameRequest, request: Request, db: Session = Depends(get_db)):
    try:
        auth_svc.request_username_recovery(
            db,
            body.email,
            store_id=body.store_id,
            client_key=_client_key(request),
        )
    except HTTPException:
        raise
    except Exception:
        logger.exception("Unexpected error during forgot-username recovery.")
    return {
        "status": "ok",
        "message": "If a store account with that verified registered email exists, your username has been sent to that email address.",
    }


@router.post("/verify-reset-token")
def verify_reset_token(body: VerifyResetTokenRequest, request: Request, db: Session = Depends(get_db)):
    return auth_svc.verify_reset_token(db, body.token, client_key=_client_key(request))


@router.post("/reset-password")
def reset_password(body: ResetPasswordRequest, request: Request, db: Session = Depends(get_db)):
    auth_svc.reset_password_with_token(
        db,
        body.token,
        body.new_password,
        client_key=_client_key(request),
    )
    return {"status": "password_reset", "message": "Password reset complete. Please sign in with your new password."}


@router.post("/email/request-change")
def request_email_change(
    body: RequestEmailChangeRequest,
    ctx: auth_svc.AuthContext = Depends(auth_svc.require_auth),
    db: Session = Depends(get_db),
):
    res = auth_svc.request_email_verification(db, ctx, body.new_email, body.current_password)
    return {
        "status": "verification_sent",
        "pending_email": res["pending_email"],
        "message": f"Verification instructions sent to {res['pending_email']}.",
    }


@router.post("/email/verify")
def verify_email(
    body: VerifyEmailRequest,
    ctx: auth_svc.AuthContext = Depends(auth_svc.require_auth),
    db: Session = Depends(get_db),
):
    acc = auth_svc.verify_email_token(db, ctx, body.token)
    return {
        "status": "email_verified",
        "email": acc.email,
        "email_verified": acc.email_verified,
        "pending_email": acc.pending_email,
    }
