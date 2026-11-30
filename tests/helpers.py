"""Small helpers shared by the HTTP tests.

Forms are CSRF-protected, so every POST in a test needs the token that the page
issues. These helpers fetch it the way a browser would: load the page, read the
cookie, and mirror it into the form field.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import settings

CSRF_COOKIE = "smartticket_csrf"
CSRF_FIELD = "csrf_token"


def assert_no_session_cookie(response) -> None:
    """A page may issue the CSRF cookie; it must not start a signed-in session."""

    cookie_header = response.headers.get("set-cookie", "")
    assert settings.session_cookie_name not in cookie_header, cookie_header


def csrf_token(client: TestClient, path: str = "/auth/login") -> str:
    """Load a page and return the CSRF token it issued."""

    client.get(path)
    token = client.cookies.get(CSRF_COOKIE)
    assert token, f"{path} did not issue a CSRF cookie"
    return token


def post_form(
    client: TestClient,
    path: str,
    data: dict[str, str],
    *,
    token: str | None = None,
    **kwargs,
):
    """POST a form with the CSRF field filled in."""

    if token is None:
        token = csrf_token(client)
    payload = {CSRF_FIELD: token, **data}
    return client.post(path, data=payload, **kwargs)
