"""Account screens backed by the real session cookie.

Signing in calls the same auth service as ``/api/auth/login`` and sets the same
signed cookie, so pages and the JSON API share one session. Registration creates
a participant account and signs it in. Neither route invents a session: a failed
password returns the form with an error and no cookie.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import get_db
from app.database.models import User
from app.security.csrf import check as check_csrf
from app.security.ratelimit import login_throttle, throttle_key
from app.security.session import create_session_token
from app.services.auth_service import authenticate_user, register_user
from app.web.session import current_session_user, home_for
from app.web.templating import render

router = APIRouter(prefix="/auth", tags=["auth"])

LOGIN_ERROR = "Email or password is incorrect."
CONSENT_ERROR = "Confirm the consent statement before creating an account."
NAME_ERROR = "Enter the name printed on your ID."
EMAIL_ERROR = "Enter a valid email address."
PASSWORD_ERROR = "Use a password with at least eight characters."
LOCKED_ERROR = "Too many attempts. Wait a few minutes before trying again."


def _safe_next(value: str, role: str) -> str:
    """Only follow local paths; anything else lands on the role's workspace."""

    candidate = value.strip()
    if candidate.startswith("/") and not candidate.startswith("//"):
        return candidate
    return home_for(role)


def _sign_in(user: User, target: str) -> RedirectResponse:
    token = create_session_token(
        {
            "user_id": user.id,
            "name": user.name,
            "email": user.email,
            "role": user.role.value,
        }
    )
    response = RedirectResponse(target, status_code=303)
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        httponly=True,
        max_age=settings.session_max_age_seconds,
        samesite="lax",
        secure=settings.secure_cookie,
    )
    return response


@router.get("/login")
def login_page(request: Request, next: str = ""):
    user = current_session_user(request)
    if user is not None:
        return RedirectResponse(_safe_next(next, user.role), status_code=303)

    return render(
        request,
        "public/login.html",
        {"active_page": "login", "next": next},
    )


@router.post("/login")
async def login_submit(
    request: Request,
    next: str = "",
    db: Session = Depends(get_db),
):
    await check_csrf(request)
    form = await request.form()
    email = str(form.get("email", "")).strip()
    password = str(form.get("password", ""))

    key = throttle_key(email, request.client.host if request.client else None)
    if login_throttle.retry_after(key):
        return render(
            request,
            "public/login.html",
            {
                "active_page": "login",
                "next": next,
                "form_email": email,
                "error": LOCKED_ERROR,
            },
            status_code=429,
        )

    user = authenticate_user(db, email, password)
    if user is None:
        login_throttle.record_failure(key)
        return render(
            request,
            "public/login.html",
            {
                "active_page": "login",
                "next": next,
                "form_email": email,
                "error": LOGIN_ERROR,
            },
            status_code=401,
        )

    login_throttle.reset(key)
    return _sign_in(user, _safe_next(next, user.role.value))


@router.post("/logout")
async def logout(request: Request) -> RedirectResponse:
    await check_csrf(request)
    response = RedirectResponse("/auth/login", status_code=303)
    response.delete_cookie(settings.session_cookie_name)
    return response


@router.get("/register")
def register_page(request: Request, next: str = ""):
    user = current_session_user(request)
    if user is not None:
        return RedirectResponse(_safe_next(next, user.role), status_code=303)

    return render(
        request,
        "public/register.html",
        {"active_page": "register", "next": next},
    )


@router.post("/register")
async def register_submit(
    request: Request,
    next: str = "",
    db: Session = Depends(get_db),
):
    await check_csrf(request)
    form = await request.form()
    name = str(form.get("name", "")).strip()
    email = str(form.get("email", "")).strip()
    password = str(form.get("password", ""))
    consent = form.get("consent")

    def failed(message: str) -> object:
        return render(
            request,
            "public/register.html",
            {
                "active_page": "register",
                "next": next,
                "form_name": name,
                "form_email": email,
                "error": message,
            },
            status_code=400,
        )

    if not consent:
        return failed(CONSENT_ERROR)
    if len(name) < 2:
        return failed(NAME_ERROR)
    if "@" not in email:
        return failed(EMAIL_ERROR)
    if len(password) < 8:
        return failed(PASSWORD_ERROR)

    try:
        user = register_user(db, name, email, password)
    except ValueError as exc:
        return failed(str(exc))

    return _sign_in(user, _safe_next(next, user.role.value))
