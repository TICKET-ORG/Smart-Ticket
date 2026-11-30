"""Production must refuse the settings that ship in the repository."""

from __future__ import annotations

import pytest

from app.config import Settings


def test_production_rejects_the_published_defaults() -> None:
    insecure = Settings(
        app_env="production",
        app_debug=True,
        demo_mode=True,
        secure_cookie=False,
        secret_key="dev-only-secret-change-in-production",
    )

    with pytest.raises(RuntimeError) as excinfo:
        insecure.validate_security()

    message = str(excinfo.value)
    assert "SECRET_KEY" in message
    assert "DEMO_MODE" in message
    assert "SECURE_COOKIE" in message
    assert "APP_DEBUG" in message


def test_production_accepts_a_hardened_configuration() -> None:
    hardened = Settings(
        app_env="production",
        app_debug=False,
        demo_mode=False,
        secure_cookie=True,
        secret_key="a" * 48,
    )

    hardened.validate_security()


def test_development_keeps_the_convenient_defaults() -> None:
    Settings(app_env="development").validate_security()
