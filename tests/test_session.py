"""Session, sign-in, sign-out, and workspace gating."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from tests.helpers import assert_no_session_cookie, csrf_token, post_form

COOKIE = settings.session_cookie_name


def sign_in(client: TestClient, email: str, password: str = "secret123", **params):
    token = csrf_token(client, "/auth/login")
    return client.post(
        "/auth/login",
        params=params,
        data={"email": email, "password": password, "csrf_token": token},
        follow_redirects=False,
    )


def test_login_sets_the_session_cookie(accounts) -> None:
    client = TestClient(app)
    response = sign_in(client, "alya@example.com")

    assert response.status_code == 303
    assert response.headers["location"] == "/participant/dashboard?enroll=1"
    assert COOKIE in response.cookies

    page = client.get("/participant/dashboard")
    assert page.status_code == 200
    assert "Alya Prameswari" in page.text
    assert "Sign out" in page.text
    assert "Preview a role" not in page.text


def test_enrolled_participant_skips_the_enrollment_prompt(accounts, monkeypatch) -> None:
    from app.domain.models import EnrollmentStatus, FaceProfile, User

    monkeypatch.setattr(settings, "demo_mode", False)
    db = accounts["session_factory"]()
    try:
        user = db.query(User).filter(User.email == "alya@example.com").one()
        db.add(FaceProfile(user_id=user.id, enrollment_status=EnrollmentStatus.COMPLETED))
        db.commit()
    finally:
        db.close()

    client = TestClient(app)
    response = sign_in(client, "alya@example.com")

    assert response.headers["location"] == "/participant/dashboard"
    assert "not enrolled yet" not in client.get("/participant/dashboard?enroll=1").text


def test_login_returns_to_the_requested_page(accounts) -> None:
    client = TestClient(app)
    response = sign_in(client, "alya@example.com", next="/participant/tickets")

    assert response.status_code == 303
    assert response.headers["location"] == "/participant/tickets"


def test_login_ignores_an_external_next(accounts) -> None:
    client = TestClient(app)
    response = sign_in(client, "alya@example.com", next="https://evil.example/steal")

    assert response.status_code == 303
    assert response.headers["location"] == "/participant/dashboard?enroll=1"


def test_bad_password_keeps_the_form_open(accounts) -> None:
    client = TestClient(app)
    response = sign_in(client, "alya@example.com", password="not-the-password")

    assert response.status_code == 401
    assert "Email or password is incorrect." in response.text
    assert_no_session_cookie(response)


def test_logout_clears_the_session(accounts) -> None:
    client = TestClient(app)
    sign_in(client, "alya@example.com")

    response = post_form(client, "/auth/logout", {}, follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/auth/login"
    assert client.cookies.get(COOKIE) is None


def test_signed_in_visitors_skip_the_login_page(accounts) -> None:
    client = TestClient(app)
    sign_in(client, "raka@example.com")

    response = client.get("/auth/login", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/operator/dashboard"


def test_anonymous_pages_redirect_to_login(accounts, monkeypatch) -> None:
    monkeypatch.setattr(settings, "demo_mode", False)
    client = TestClient(app)

    response = client.get("/admin/dashboard", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/auth/login?next=%2Fadmin%2Fdashboard"


def test_redirect_keeps_the_query_string(accounts, monkeypatch) -> None:
    monkeypatch.setattr(settings, "demo_mode", False)
    client = TestClient(app)

    response = client.get("/operator/scanner?token=ST-2026-4F8K-91QD", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == (
        "/auth/login?next=%2Foperator%2Fscanner%3Ftoken%3DST-2026-4F8K-91QD"
    )


def test_participant_cannot_open_other_workspaces(accounts, monkeypatch) -> None:
    monkeypatch.setattr(settings, "demo_mode", False)
    client = TestClient(app)
    sign_in(client, "alya@example.com")

    assert client.get("/participant/dashboard").status_code == 200

    for path in ("/operator/dashboard", "/admin/dashboard"):
        response = client.get(path)
        assert response.status_code == 403, path
        assert "403 · Wrong workspace" in response.text, path


def test_admin_may_open_the_operator_workspace(accounts, monkeypatch) -> None:
    monkeypatch.setattr(settings, "demo_mode", False)
    client = TestClient(app)
    sign_in(client, "sari@example.com")

    assert client.get("/admin/dashboard").status_code == 200
    assert client.get("/operator/dashboard").status_code == 200
    assert client.get("/participant/dashboard").status_code == 403


def test_registration_creates_a_participant(accounts) -> None:
    client = TestClient(app)

    response = post_form(
        client,
        "/auth/register",
        {
            "name": "Nadia Putri",
            "email": "nadia@example.com",
            "password": "longenough",
            "consent": "on",
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/participant/dashboard?enroll=1"
    assert COOKIE in response.cookies
    assert "Nadia Putri" in client.get("/participant/dashboard").text


def test_registration_rejects_a_taken_email(accounts) -> None:
    client = TestClient(app)

    response = post_form(
        client,
        "/auth/register",
        {
            "name": "Someone Else",
            "email": "alya@example.com",
            "password": "longenough",
            "consent": "on",
        },
    )

    assert response.status_code == 400
    assert "already exists" in response.text
    assert_no_session_cookie(response)


def test_registration_requires_consent(accounts) -> None:
    client = TestClient(app)

    response = post_form(
        client,
        "/auth/register",
        {
            "name": "Nadia Putri",
            "email": "nadia@example.com",
            "password": "longenough",
        },
    )

    assert response.status_code == 400
    assert "consent" in response.text.lower()
    assert_no_session_cookie(response)


def test_demo_preview_renders_without_a_cookie() -> None:
    client = TestClient(app)

    response = client.get("/participant/dashboard")

    assert response.status_code == 200
    assert "Preview a role" in response.text
    assert "role simulated" in response.text
    assert_no_session_cookie(response)
