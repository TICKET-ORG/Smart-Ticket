"""Cross-site form posts, password guessing, and response headers."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.domain.security.ratelimit import login_throttle
from tests.helpers import csrf_token, post_form


@pytest.fixture(autouse=True)
def _reset_throttle():
    """The throttle is process-wide; start and end each test with a clean slate."""

    login_throttle.clear()
    yield
    login_throttle.clear()


# --- cross-site form posts -------------------------------------------------


def test_form_post_without_a_token_is_rejected(accounts) -> None:
    client = TestClient(app)

    response = client.post(
        "/auth/login",
        data={"email": "alya@example.com", "password": "secret123"},
    )

    assert response.status_code == 400
    assert "That form timed out." in response.text


def test_form_post_with_a_foreign_token_is_rejected(accounts) -> None:
    client = TestClient(app)
    csrf_token(client, "/auth/login")

    response = client.post(
        "/auth/login",
        data={
            "email": "alya@example.com",
            "password": "secret123",
            "csrf_token": "not-the-issued-token",
        },
    )

    assert response.status_code == 400
    assert "That form timed out." in response.text


def test_form_post_with_the_issued_token_succeeds(accounts) -> None:
    client = TestClient(app)

    response = post_form(
        client,
        "/auth/login",
        {"email": "alya@example.com", "password": "secret123"},
        follow_redirects=False,
    )

    assert response.status_code == 303


def test_logout_without_a_token_is_rejected(accounts) -> None:
    client = TestClient(app)
    post_form(
        client,
        "/auth/login",
        {"email": "alya@example.com", "password": "secret123"},
        follow_redirects=False,
    )

    response = client.post("/auth/logout", follow_redirects=False)

    assert response.status_code == 400


# --- password guessing -----------------------------------------------------


def test_page_login_locks_after_repeated_failures(accounts) -> None:
    client = TestClient(app)
    token = csrf_token(client, "/auth/login")

    for _ in range(5):
        response = client.post(
            "/auth/login",
            data={
                "email": "alya@example.com",
                "password": "wrong-password",
                "csrf_token": token,
            },
        )
        assert response.status_code == 401

    locked = client.post(
        "/auth/login",
        data={
            "email": "alya@example.com",
            "password": "wrong-password",
            "csrf_token": token,
        },
    )

    assert locked.status_code == 429
    assert "Too many attempts" in locked.text


def test_api_login_returns_retry_after_when_locked(accounts) -> None:
    client = TestClient(app)

    for _ in range(5):
        response = client.post(
            "/api/auth/login",
            json={"email": "alya@example.com", "password": "wrong-password"},
        )
        assert response.status_code == 401

    locked = client.post(
        "/api/auth/login",
        json={"email": "alya@example.com", "password": "wrong-password"},
    )

    assert locked.status_code == 429
    assert "Retry-After" in locked.headers


# --- response headers ------------------------------------------------------


def test_security_headers_are_present() -> None:
    client = TestClient(app)

    response = client.get("/")

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert "referrer-policy" in response.headers
    assert "permissions-policy" in response.headers
    # HSTS is only meaningful over HTTPS, so development must not send it.
    assert "strict-transport-security" not in response.headers
