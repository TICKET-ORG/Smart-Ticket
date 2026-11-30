from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_login_and_register_pages_render() -> None:
    login = client.get("/auth/login")
    register = client.get("/auth/register")

    assert login.status_code == 200
    assert "Welcome back" in login.text
    assert register.status_code == 200
    assert "Create your account" in register.text


def test_login_preserves_next_destination() -> None:
    response = client.get("/auth/login", params={"next": "/events/evt-senja-kala"})

    assert response.status_code == 200
    assert "next=/events/evt-senja-kala" in response.text


def test_login_form_posts_to_the_account_endpoint() -> None:
    response = client.get("/auth/login")

    assert response.status_code == 200
    assert 'action="/auth/login"' in response.text
    assert "accounts are not connected yet" not in response.text


def test_register_form_collects_consent() -> None:
    response = client.get("/auth/register")

    assert response.status_code == 200
    assert 'name="consent"' in response.text
    assert "accounts are not connected yet" not in response.text
