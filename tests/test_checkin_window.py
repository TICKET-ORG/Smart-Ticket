"""Check-in is only allowed inside the event's published gate window.

The gate must refuse to open a session (and must refuse to consume a ticket)
outside ``checkin_open_at``..``checkin_close_at`` — i.e. only on the event day,
during the hours the doors are open.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.domain.database import Base
from app.domain.models import (
    EnrollmentStatus,
    Event,
    FaceProfile,
    Registration,
    Ticket,
    TicketStatus,
    User,
    UserRole,
)
from app.domain.security.token import hash_token
from app.mock.fixtures import DemoEvent
from app.services.checkin_service import validate_qr_and_create_session

RAW_TOKEN = "ST-WINDOW-TEST-0001"


def _make_db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    return engine, Session()


def _seed(db, *, checkin_open_at: datetime, checkin_close_at: datetime):
    now = datetime.utcnow()
    holder = User(
        id="usr-holder",
        name="Alya Prameswari",
        email="alya@example.com",
        password_hash="x",
        role=UserRole.PARTICIPANT,
    )
    operator = User(
        id="usr-operator",
        name="Raka Pratama",
        email="raka@example.com",
        password_hash="x",
        role=UserRole.OPERATOR,
    )
    event = Event(
        id="evt-window",
        title="Window Test Night",
        location="Test Hall",
        start_at=now - timedelta(hours=1),
        end_at=now + timedelta(hours=3),
        registration_open_at=now - timedelta(days=10),
        registration_close_at=now - timedelta(days=1),
        checkin_open_at=checkin_open_at,
        checkin_close_at=checkin_close_at,
        capacity=100,
        status="ACTIVE",
    )
    registration = Registration(
        id="reg-window",
        event_id=event.id,
        user_id=holder.id,
        status="CONFIRMED",
    )
    profile = FaceProfile(
        id="face-window",
        user_id=holder.id,
        enrollment_status=EnrollmentStatus.COMPLETED,
    )
    ticket = Ticket(
        id="tkt-window",
        event_id=event.id,
        registration_id=registration.id,
        user_id=holder.id,
        token_hash=hash_token(RAW_TOKEN),
        status=TicketStatus.ACTIVE,
    )
    db.add_all([holder, operator, event, registration, profile, ticket])
    db.commit()
    return operator


def test_checkin_rejected_before_window_opens() -> None:
    engine, db = _make_db()
    try:
        now = datetime.utcnow()
        operator = _seed(
            db,
            checkin_open_at=now + timedelta(hours=2),
            checkin_close_at=now + timedelta(hours=5),
        )

        result = validate_qr_and_create_session(db, RAW_TOKEN, operator.id)

        assert result["valid"] is False
        assert result["failure_code"] == "CHECKIN_NOT_OPEN"
        assert "not opened yet" in result["message"]
    finally:
        db.close()
        engine.dispose()


def test_checkin_rejected_after_window_closes() -> None:
    engine, db = _make_db()
    try:
        now = datetime.utcnow()
        operator = _seed(
            db,
            checkin_open_at=now - timedelta(hours=5),
            checkin_close_at=now - timedelta(hours=2),
        )

        result = validate_qr_and_create_session(db, RAW_TOKEN, operator.id)

        assert result["valid"] is False
        assert result["failure_code"] == "CHECKIN_CLOSED"
        assert "already closed" in result["message"]
    finally:
        db.close()
        engine.dispose()


def test_checkin_allowed_inside_window() -> None:
    engine, db = _make_db()
    try:
        now = datetime.utcnow()
        operator = _seed(
            db,
            checkin_open_at=now - timedelta(hours=1),
            checkin_close_at=now + timedelta(hours=2),
        )

        result = validate_qr_and_create_session(db, RAW_TOKEN, operator.id)

        assert result["valid"] is True
        assert result["session_id"]
    finally:
        db.close()
        engine.dispose()


def _demo_event(*, open_hours: int, close_hours: int) -> DemoEvent:
    now = datetime.now()
    return DemoEvent(
        id="evt-demo",
        title="Demo",
        category="Test",
        description="",
        organizer="Test",
        location="Hall",
        city="Malang",
        start_at=now,
        end_at=now + timedelta(hours=3),
        registration_open_at=now - timedelta(days=10),
        registration_close_at=now - timedelta(days=1),
        checkin_open_at=now + timedelta(hours=open_hours),
        checkin_close_at=now + timedelta(hours=close_hours),
        capacity=10,
        registered_count=1,
        status="ON SALE",
        accent="#000000",
    )


@pytest.mark.parametrize(
    ("open_hours", "close_hours", "state"),
    [
        (2, 5, "not_open"),
        (-5, -2, "closed"),
        (-1, 2, "open"),
    ],
)
def test_demo_event_reports_checkin_state(open_hours: int, close_hours: int, state: str) -> None:
    event = _demo_event(open_hours=open_hours, close_hours=close_hours)

    assert event.checkin_state == state
    assert event.checkin_allowed is (state == "open")
    assert event.checkin_state_label
