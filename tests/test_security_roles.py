"""Registration must never let a client pick its own role."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_api_registration_cannot_choose_a_role(accounts) -> None:
    client = TestClient(app)

    response = client.post(
        "/api/auth/register",
        json={
            "name": "Attacker",
            "email": "attacker@example.com",
            "password": "attacker123",
            "role": "admin",
        },
    )

    assert response.status_code == 200
    assert response.json()["user"]["role"] == "participant"


def test_registered_account_cannot_reach_the_admin_api(accounts) -> None:
    client = TestClient(app)

    client.post(
        "/api/auth/register",
        json={
            "name": "Attacker",
            "email": "attacker@example.com",
            "password": "attacker123",
            "role": "admin",
        },
    )

    assert client.get("/api/admin/dashboard").status_code == 403
