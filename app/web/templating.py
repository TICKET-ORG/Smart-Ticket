from datetime import date, datetime
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.config import BASE_DIR, settings
from app.domain.security.csrf import COOKIE_NAME as CSRF_COOKIE, issue_token, token_for
from app.web.navigation import DEMO_ROLES, nav_for, role_label
from app.web.session import current_session_user, home_for

templates = Jinja2Templates(directory=str(BASE_DIR / "app" / "templates"))

templates.env.globals["nav_for"] = nav_for
templates.env.globals["role_label"] = role_label


def _strftime(value: datetime | date | None, fmt: str) -> str:
    if value is None:
        return ""
    return value.strftime(fmt)


templates.env.filters["date"] = _strftime
templates.env.filters["date_short"] = lambda value: _strftime(value, "%a, %d %b")
templates.env.filters["date_long"] = lambda value: _strftime(value, "%A, %d %B %Y")
templates.env.filters["time"] = lambda value: _strftime(value, "%H:%M")


def render(
    request: Request,
    template_name: str,
    context: dict[str, Any] | None = None,
    *,
    status_code: int = 200,
) -> Any:
    """Render a template with the globals every page expects."""

    session_user = current_session_user(request)

    # Every page gets a CSRF token. If the visitor has no cookie yet, issue one
    # and attach it to this response so the next POST can be verified.
    csrf_token = token_for(request)
    new_csrf_token = None
    if csrf_token is None:
        csrf_token = issue_token()
        new_csrf_token = csrf_token

    payload: dict[str, Any] = {
        "app_name": settings.app_name,
        "current_user": session_user,
        "signed_in": session_user is not None,
        "dashboard_href": home_for(session_user.role) if session_user else "/auth/login",
        "current_year": date.today().year,
        "demo_mode": settings.demo_mode,
        "csrf_token": csrf_token,
        "active_page": None,
        "nav_role": None,
        "page_title": None,
        "page_kicker": None,
        "demo_roles": DEMO_ROLES,
    }
    if context:
        payload.update(context)

    response = templates.TemplateResponse(
        request=request,
        name=template_name,
        context=payload,
        status_code=status_code,
    )

    if new_csrf_token is not None:
        response.set_cookie(
            key=CSRF_COOKIE,
            value=new_csrf_token,
            httponly=True,
            samesite="lax",
            secure=settings.secure_cookie,
        )

    return response
