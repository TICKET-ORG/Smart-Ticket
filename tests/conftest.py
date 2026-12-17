"""Shared fixtures for tests that need real accounts.

The page tests normally run against the fixture repository and never touch the
database. Sign-in, registration, and role gating do need accounts, so this
fixture builds a throwaway SQLite database and overrides the ``get_db``
dependency for the duration of a test.
"""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.domain.database import Base, get_db
from app.domain.models import User, UserRole
from app.config import settings
from app.main import app
from app.domain.security.password import hash_password

ACCOUNTS = {
    "participant": ("Alya Prameswari", "alya@example.com"),
    "operator": ("Raka Pratama", "raka@example.com"),
    "admin": ("Sari Administrator", "sari@example.com"),
}

PASSWORD = "secret123"
# One hash is enough: every test account uses the same password.
PASSWORD_HASH = hash_password(PASSWORD)


@pytest.fixture(autouse=True)
def _page_tests_use_fixture_repository(monkeypatch):
    """Page tests expect the demo fixture repository unless a test opts into the DB."""

    monkeypatch.setattr(settings, "demo_mode", True)


@pytest.fixture
def accounts(tmp_path):
    """A database with one account per role, plus the shared credentials."""

    engine = create_engine(
        f"sqlite:///{tmp_path / 'accounts.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    session = session_factory()
    try:
        for role, (name, email) in ACCOUNTS.items():
            session.add(
                User(
                    name=name,
                    email=email,
                    password_hash=PASSWORD_HASH,
                    role=UserRole(role),
                )
            )
        session.commit()
    finally:
        session.close()

    def override_get_db():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield {"password": PASSWORD, "users": ACCOUNTS, "session_factory": session_factory}
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()
