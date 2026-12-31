from datetime import datetime, timedelta, timezone
import secrets
from asyncio import to_thread
from typing import Optional
from urllib.parse import urlparse

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from google.auth.exceptions import GoogleAuthError, TransportError
from google.auth.transport.requests import Request as GoogleRequest
from google.oauth2.id_token import verify_oauth2_token
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.dependencies import get_current_user
from app.services.activation import after_save
from app.models.user import GoogleIdentity, User
from app.schemas.auth import GoogleLogin
from app.schemas.auth import RegisterRequest, LoginRequest, TokenResponse, RefreshRequest, ForgotPasswordRequest, ResetPasswordRequest
from app.services.auth import hash_password, verify_password, create_access_token, create_refresh_token, decode_token
from app.services.password_reset import create_reset_token, validate_reset_token
from app.services.email import send_password_reset_email
from app.limiter import limiter

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _cookie_kwargs(request: Request) -> dict[str, object]:
    secure = request.url.scheme == "https"
    # Browsers drop `SameSite=None` cookies unless `Secure` is also set.
    # For local HTTP development, use `Lax` so auth works on localhost/127.0.0.1.
    kwargs: dict[str, object] = dict(
        httponly=True, secure=secure, samesite="none" if secure else "lax"
    )

    # The backend runs on api.penkeep.io but the frontend + Edge middleware
    # live on penkeep.io / app.penkeep.io. Without an explicit Domain, the
    # cookie is scoped to api.penkeep.io only — invisible to the middleware
    # handling penkeep.io/dashboard, which then redirects a freshly-registered
    # user straight back to /login?from=/dashboard. Setting Domain to the
    # apex .penkeep.io makes the cookie shared across every subdomain we
    # deploy. Skipped for localhost since browsers reject Domain= there.
    host = request.url.hostname or ""
    if host.endswith(".penkeep.io") or host == "penkeep.io":
        kwargs["domain"] = ".penkeep.io"
    return kwargs


def _is_local_dev_request(request: Request) -> bool:
    return request.url.hostname in {"127.0.0.1", "localhost"}


def _safe_local_redirect(target: str | None) -> str:
    fallback = f"{settings.frontend_url.rstrip('/')}/dashboard"
    if not target:
        return fallback

    parsed = urlparse(target)
    if parsed.scheme not in {"http", "https"}:
        return fallback
    if parsed.hostname not in {"127.0.0.1", "localhost"}:
        return fallback
    return target


def _set_auth_cookies(
    request: Request,
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
) -> None:
    cookie_kwargs = _cookie_kwargs(request)
    response.set_cookie(
        key="access_token",
        value=access_token,
        max_age=settings.jwt_access_token_expire_minutes * 60,
        **cookie_kwargs,
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        max_age=settings.jwt_refresh_token_expire_days * 24 * 60 * 60,
        **cookie_kwargs,
    )


async def _user_by_email(db: AsyncSession, email: str) -> User | None:
    # Older accounts may share a spelling apart from case. Keep exact logins
    # working, but never guess which account should receive a reset or session.
    exact = await db.scalar(select(User).where(User.email == email))
    if exact is not None:
        return exact
    matches = (await db.scalars(select(User).where(func.lower(User.email) == email.lower()).limit(2))).all()
    return matches[0] if len(matches) == 1 else None


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("3/minute")
async def register(request: Request, body: RegisterRequest, response: Response, background_tasks: BackgroundTasks,
                   db: AsyncSession = Depends(get_db)):
    if not settings.enable_public_registration:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Public registration is currently closed. Join the waitlist and we'll email you access.",
        )

    email = body.email.lower()
    exists = select(User.id).where(func.lower(User.email) == email)
    if await db.scalar(exists):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    user = User(email=email, password_hash=hash_password(body.password))
    db.add(user)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        if not await db.scalar(exists):
            raise
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered") from None
    after_save(request, background_tasks, db, "signed_up")
    await db.refresh(user)

    access_token = create_access_token(str(user.id))
    refresh_token = create_refresh_token(str(user.id))
    _set_auth_cookies(request, response, access_token=access_token, refresh_token=refresh_token)
    return TokenResponse(access_token=access_token, refresh_token=refresh_token)


@router.post("/login", response_model=TokenResponse)
@limiter.limit("5/minute")
async def login(request: Request, body: LoginRequest, response: Response, db: AsyncSession = Depends(get_db)):
    user = await _user_by_email(db, body.email)
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    user.last_seen_at = datetime.now(timezone.utc)
    access_token = create_access_token(str(user.id))
    refresh_token = create_refresh_token(str(user.id))
    await db.commit()

    _set_auth_cookies(request, response, access_token=access_token, refresh_token=refresh_token)
    return TokenResponse(access_token=access_token, refresh_token=refresh_token)


@router.post("/google/challenge")
@limiter.limit("20/minute")
async def google_challenge(request: Request, response: Response):
    if not settings.google_client_id:
        raise HTTPException(404, "Google sign-in is not configured.")
    nonce = secrets.token_urlsafe(32)
    response.set_cookie("google_nonce", nonce, max_age=600, path="/api/auth/google",
                        httponly=True, secure=request.url.scheme == "https", samesite="lax")
    response.headers["Cache-Control"] = "no-store"
    return {"nonce": nonce}


@router.post("/google", response_model=TokenResponse)
@limiter.limit("10/minute")
async def google_login(request: Request, response: Response, body: GoogleLogin, background_tasks: BackgroundTasks,
                       db: AsyncSession = Depends(get_db)):
    if not settings.google_client_id:
        raise HTTPException(404, "Google sign-in is not configured.")
    nonce = request.cookies.get("google_nonce")
    if not nonce:
        raise HTTPException(400, "Sign-in expired. Refresh this page and try again.")
    try:
        claims = await to_thread(verify_oauth2_token, body.credential, GoogleRequest(), settings.google_client_id)
    except TransportError:
        raise HTTPException(503, "Google is unavailable. Try again or use email.") from None
    except (ValueError, GoogleAuthError):
        raise HTTPException(400, "We couldn't verify your Google sign-in.") from None
    subject = claims.get("sub")
    email = (claims.get("email") or "").strip().lower()
    if (not subject or not email or len(email) > 255 or claims.get("email_verified") is not True
            or not secrets.compare_digest(str(claims.get("nonce", "")).encode(), nonce.encode())):
        raise HTTPException(400, "We couldn't verify your Google sign-in. Refresh and try again.")
    identity = await db.get(GoogleIdentity, subject)
    if identity:
        user = await db.get(User, identity.user_id)
        if not user:
            raise HTTPException(403, "Account unavailable.")
    else:
        # A matching address alone must never grant access to a password account.
        if await db.scalar(select(User.id).where(func.lower(User.email) == email)):
            raise HTTPException(409, "You already have an account. Sign in with your email and password.")
        if not settings.enable_public_registration:
            raise HTTPException(403, "Registration is closed. Join the waitlist for access.")
        user = User(email=email, password_hash=hash_password(secrets.token_urlsafe(32)))
        db.add(user)
    user.last_seen_at = datetime.now(timezone.utc)
    try:
        if not identity:
            await db.flush()
            db.add(GoogleIdentity(subject=subject, user_id=user.id))
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, "Account changed. Please sign in again.") from None
    if not identity:
        after_save(request, background_tasks, db, "signed_up")
    response.delete_cookie("google_nonce", path="/api/auth/google")
    tokens = TokenResponse(access_token=create_access_token(str(user.id)), refresh_token=create_refresh_token(str(user.id)))
    _set_auth_cookies(request, response, access_token=tokens.access_token, refresh_token=tokens.refresh_token)
    return tokens


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    body: Optional[RefreshRequest] = None,
    db: AsyncSession = Depends(get_db),
):
    refresh_token = request.cookies.get("refresh_token")
    if not refresh_token and body:
        refresh_token = body.refresh_token

    if not refresh_token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")

    payload = decode_token(refresh_token)
    if payload is None or payload.get("type") != "refresh":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token")

    user_id = payload.get("sub")
    access_token = create_access_token(user_id)
    new_refresh_token = create_refresh_token(user_id)
    _set_auth_cookies(request, response, access_token=access_token, refresh_token=new_refresh_token)
    return TokenResponse(access_token=access_token, refresh_token=new_refresh_token)


@router.post("/logout")
async def logout(request: Request, response: Response):
    cookie_kwargs = _cookie_kwargs(request)
    response.delete_cookie(key="access_token", **cookie_kwargs)
    response.delete_cookie(key="refresh_token", **cookie_kwargs)
    return {"message": "Logged out successfully"}


@router.get("/dev-login")
async def dev_login(
    request: Request,
    email: str = Query(...),
    redirect: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    if not _is_local_dev_request(request):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")

    normalized_email = email.strip().lower()
    result = await db.execute(select(User).where(User.email == normalized_email))
    user = result.scalar_one_or_none()
    if user is None:
        user = User(email=normalized_email, password_hash=hash_password("dev-login-only"))
        db.add(user)
        await db.commit()
        await db.refresh(user)

    user.last_seen_at = datetime.now(timezone.utc)
    access_token = create_access_token(str(user.id))
    refresh_token = create_refresh_token(str(user.id))
    response = RedirectResponse(url=_safe_local_redirect(redirect), status_code=status.HTTP_303_SEE_OTHER)
    _set_auth_cookies(request, response, access_token=access_token, refresh_token=refresh_token)
    await db.commit()
    return response


@router.get("/me")
async def me(user: User = Depends(get_current_user)):
    return {"id": str(user.id), "email": user.email}


@router.post("/foreground", status_code=status.HTTP_204_NO_CONTENT)
async def foreground_visit(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    """Suppress inactive reminders. Session probes and refreshes never call this."""
    now = datetime.now(timezone.utc)
    if user.last_foreground_at is None or user.last_foreground_at < now - timedelta(minutes=15):
        user.last_foreground_at = now
        await db.commit()


@router.post("/forgot-password")
@limiter.limit("3/10minute")
async def forgot_password(request: Request, body: ForgotPasswordRequest, db: AsyncSession = Depends(get_db)):
    user = await _user_by_email(db, body.email)
    if user is not None:
        raw_token = await create_reset_token(user.id, db)
        await send_password_reset_email(user.email, raw_token)
    # Always return 200 to avoid email enumeration
    return {"message": "If that email exists, a reset link has been sent."}


@router.post("/reset-password")
async def reset_password(body: ResetPasswordRequest, db: AsyncSession = Depends(get_db)):
    user_id = await validate_reset_token(body.token, db)
    if user_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset token")

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid or expired reset token")

    user.password_hash = hash_password(body.new_password)
    # Single commit: token marked as used + password changed atomically
    await db.commit()
    return {"message": "Password has been reset."}
