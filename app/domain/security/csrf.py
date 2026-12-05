"""Cross-site request forgery protection for the server-rendered forms."""

from __future__ import annotations

import secrets

from fastapi import Request

COOKIE_NAME = "smartticket_csrf"
FIELD_NAME = "csrf_token"


class CsrfFailed(Exception):
    """Raised when a POST arrives without a matching token."""


def issue_token() -> str:
    return secrets.token_urlsafe(32)


def token_for(request: Request) -> str | None:
    return request.cookies.get(COOKIE_NAME)


def verify(request: Request, submitted: str | None) -> bool:
    """Constant-time comparison of the form field and the cookie."""
    cookie = request.cookies.get(COOKIE_NAME)
    if not cookie or not submitted:
        return False
    return secrets.compare_digest(cookie, submitted)


async def check(request: Request) -> None:
    """Read the form and raise ``CsrfFailed`` when the token does not match."""
    form = await request.form()
    if not verify(request, str(form.get(FIELD_NAME, ""))):
        raise CsrfFailed()
