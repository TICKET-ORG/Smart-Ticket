"""
Two-Stage Gate Check-in Service.

Overall role in the system:
Handles entry validation at the venue gate in 2 strict stages:
1. Stage 1 (validate_qr_and_create_session):
   Verifies the scanned QR token, ticket status (must be ACTIVE), selected venue match,
   event status, the published check-in window (event day & gate hours), registration
   status (CONFIRMED), and completed facial enrollment. Creates a 3-minute CheckinSession.
2. Stage 2 (verify_face_and_consume_ticket):
   Re-checks entry rules (including the check-in window), runs
   biometric_pipeline.verify_claimed_identity() on the live camera frame, logs the
   attempt (GRANTED/DENIED), and atomically marks the ticket USED only when the face matches.
"""

from datetime import datetime, timedelta
from typing import Any, Dict, Optional

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.biometrics.pipeline import biometric_pipeline as inference_engine
from app.domain.models import (
    CheckinLog,
    CheckinResult,
    CheckinSession,
    EnrollmentStatus,
    Event,
    FaceProfile,
    Registration,
    SessionStatus,
    Ticket,
    TicketStatus,
    User,
)
from app.domain.security.token import hash_token


def _find_ticket(db: Session, clean_token: str) -> Optional[Ticket]:
    """
    Look up a Ticket by raw QR token (hashed with SHA-256), stored token_hash,
    ticket UUID, or an unambiguous 8-character short code suffix.
    """
    if not clean_token:
        return None
    token_hashed = hash_token(clean_token)
    ticket = (
        db.query(Ticket)
        .filter(
            (Ticket.token_hash == token_hashed)
            | (Ticket.token_hash == clean_token)
            | (Ticket.id == clean_token)
        )
        .first()
    )
    if ticket is not None:
        return ticket

    # Fallback: match 8-character short code suffix if exactly 1 ticket matches.
    upper_needle = clean_token.upper()
    if len(upper_needle) == 8:
        matches = [t for t in db.query(Ticket).all() if t.token_hash[-8:].upper() == upper_needle]
        if len(matches) == 1:
            return matches[0]
    return None


def _checkin_window_failure(event: Optional[Event], now: datetime) -> Optional[Dict[str, Any]]:
    """
    Return a failure payload when ``now`` is outside the event's entry window.

    Check-in is only allowed between ``checkin_open_at`` and ``checkin_close_at``,
    i.e. on the event day during the published gate hours. Both stages call this
    so a session opened just before the gate closed cannot be completed after it.
    """
    if event is None:
        return None

    if event.checkin_open_at and now < event.checkin_open_at:
        return {
            "message": "Check-in window for this event has not opened yet",
            "failure_code": "CHECKIN_NOT_OPEN",
        }

    if event.checkin_close_at and now > event.checkin_close_at:
        return {
            "message": "Check-in window for this event has already closed",
            "failure_code": "CHECKIN_CLOSED",
        }

    return None

# check qr
def validate_qr_and_create_session(
    db: Session,
    raw_token: str,
    operator_id: str,
    expected_event_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Stage 1 of gate check-in: validate QR token & entry eligibility, then open a 3-minute session.

    Inputs:
        db: Active database session.
        raw_token: QR token or short code scanned/typed by operator.
        operator_id: Logged-in operator's user ID.
        expected_event_id: Optional venue/event ID selected by the operator.
    Output:
        Dict with valid=True and session_id, or valid=False with failure_code & reason.
    """
    clean_token = (raw_token or "").strip()
    ticket = _find_ticket(db, clean_token)

    if not ticket:
        return {
            "valid": False,
            "message": "Invalid QR Code: ticket not found",
            "failure_code": "TICKET_NOT_FOUND",
        }

    # Block already used or cancelled tickets immediately.
    if ticket.status == TicketStatus.USED:
        return {
            "valid": False,
            "message": f"Ticket has already been used on {ticket.used_at.strftime('%Y-%m-%d %H:%M') if ticket.used_at else 'previous entry'}",
            "failure_code": "TICKET_ALREADY_USED",
            "ticket_id": ticket.id,
        }

    if ticket.status == TicketStatus.CANCELLED:
        return {
            "valid": False,
            "message": "Ticket has been cancelled",
            "failure_code": "TICKET_CANCELLED",
            "ticket_id": ticket.id,
        }

    event = db.query(Event).filter(Event.id == ticket.event_id).first()
    owner = db.query(User).filter(User.id == ticket.user_id).first()
    registration = db.query(Registration).filter(Registration.id == ticket.registration_id).first()

    # Ensure the ticket belongs to the gate's selected event (if one is chosen).
    if expected_event_id and ticket.event_id != expected_event_id:
        return {
            "valid": False,
            "message": f"Ticket belongs to '{event.title if event else 'another event'}', not the selected gate venue",
            "failure_code": "WRONG_EVENT",
            "ticket_id": ticket.id,
        }

    # Block cancelled events or entry outside the published gate window.
    if event and str(event.status).upper() == "CANCELLED":
        return {
            "valid": False,
            "message": "This event has been cancelled",
            "failure_code": "EVENT_CANCELLED",
            "ticket_id": ticket.id,
        }

    # The gate window is stored in server local time (same clock as the admin
    # form and the operator page); sessions still expire on utcnow.
    window_failure = _checkin_window_failure(event, datetime.now())
    if window_failure:
        return {
            "valid": False,
            "message": window_failure["message"],
            "failure_code": window_failure["failure_code"],
            "ticket_id": ticket.id,
        }

    # Registration must be CONFIRMED, and holder must have completed facial enrollment.
    if registration and str(registration.status).upper() != "CONFIRMED":
        return {
            "valid": False,
            "message": f"Registration status is {registration.status}; entry not permitted",
            "failure_code": "REGISTRATION_NOT_CONFIRMED",
            "ticket_id": ticket.id,
        }

    face_profile = db.query(FaceProfile).filter(FaceProfile.user_id == ticket.user_id).first()
    if not face_profile or face_profile.enrollment_status != EnrollmentStatus.COMPLETED:
        return {
            "valid": False,
            "message": "Ticket holder has not completed facial enrollment",
            "failure_code": "NO_ENROLLED_SAMPLES",
            "ticket_id": ticket.id,
        }

    # Expire any older pending sessions for this ticket before opening a fresh one.
    db.query(CheckinSession).filter(
        CheckinSession.ticket_id == ticket.id,
        CheckinSession.status == SessionStatus.PENDING,
    ).update({"status": SessionStatus.EXPIRED})

    # Create a new 3-minute verification session.
    session = CheckinSession(
        ticket_id=ticket.id,
        operator_id=operator_id,
        event_id=ticket.event_id,
        expires_at=datetime.utcnow() + timedelta(minutes=3),
        status=SessionStatus.PENDING,
    )
    db.add(session)
    db.commit()
    db.refresh(session)

    return {
        "valid": True,
        "session_id": session.id,
        "ticket_id": ticket.id,
        "event_id": ticket.event_id,
        "event_title": event.title if event else "Event",
        "owner_name": owner.name if owner else "Participant",
        "owner_id": owner.id if owner else None,
        "expires_at": session.expires_at.isoformat(),
    }

# verifikasi wajah 
def verify_face_and_consume_ticket(
    db: Session,
    session_id: str,
    image_base64: str,
    operator_id: str,
) -> Dict[str, Any]:
    """
    Stage 2 of gate check-in: verify live camera face against ticket owner and consume ticket.

    Inputs:
        db: Active database session.
        session_id: Pending CheckinSession ID from Stage 1.
        image_base64: Live camera frame captured automatically by the gate scanner.
        operator_id: Logged-in operator's user ID.
    Output:
        Dict with authorized (True/False), verdict ('ACCESS GRANTED'/'ACCESS DENIED'),
        message, and biometric distance metrics.
    """
    session = db.query(CheckinSession).filter(CheckinSession.id == session_id).first()
    if not session:
        return {
            "authorized": False,
            "message": "Check-in session not found",
            "failure_code": "SESSION_NOT_FOUND",
        }

    # Check if session is still pending and within its 3-minute lifetime.
    if session.status != SessionStatus.PENDING or datetime.utcnow() > session.expires_at:
        session.status = SessionStatus.EXPIRED
        db.commit()
        return {
            "authorized": False,
            "message": "Verification session has expired. Please rescan QR code.",
            "failure_code": "SESSION_EXPIRED",
        }

    # Re-verify ticket, event, and registration rules before running biometric inference.
    ticket = db.query(Ticket).filter(Ticket.id == session.ticket_id).first()
    if not ticket or ticket.status != TicketStatus.ACTIVE:
        return {
            "authorized": False,
            "verdict": "ACCESS DENIED",
            "message": "Ticket is no longer active",
            "failure_code": "TICKET_NOT_ACTIVE",
        }

    event = db.query(Event).filter(Event.id == ticket.event_id).first()
    registration = db.query(Registration).filter(Registration.id == ticket.registration_id).first()

    if session.event_id and ticket.event_id != session.event_id:
        return {
            "authorized": False,
            "verdict": "ACCESS DENIED",
            "message": "Ticket does not belong to the session venue",
            "failure_code": "WRONG_EVENT",
        }

    if event and str(event.status).upper() == "CANCELLED":
        return {
            "authorized": False,
            "verdict": "ACCESS DENIED",
            "message": "This event has been cancelled",
            "failure_code": "EVENT_CANCELLED",
        }

    window_failure = _checkin_window_failure(event, datetime.now())
    if window_failure:
        return {
            "authorized": False,
            "verdict": "ACCESS DENIED",
            "message": window_failure["message"],
            "failure_code": window_failure["failure_code"],
        }

    if registration and str(registration.status).upper() != "CONFIRMED":
        return {
            "authorized": False,
            "verdict": "ACCESS DENIED",
            "message": f"Registration status is {registration.status}; entry not permitted",
            "failure_code": "REGISTRATION_NOT_CONFIRMED",
        }

    # Run biometric pipeline (Stages 1-5) comparing live frame against ticket.user_id.
    verdict = inference_engine.verify_claimed_identity(image_base64, claimed_user_id=ticket.user_id)

    if not verdict["verified"]:
        # Log failed attempt, but leave ticket ACTIVE so the legitimate owner can retry.
        log = CheckinLog(
            ticket_id=ticket.id,
            operator_id=operator_id,
            result=CheckinResult.DENIED,
            failure_reason=verdict["reason"],
            created_at=datetime.utcnow(),
        )
        db.add(log)
        db.commit()

        return {
            "authorized": False,
            "verdict": "ACCESS DENIED",
            "message": verdict["reason"],
            "failure_code": verdict.get("failure_code"),
            "owner_distance": verdict.get("owner_distance"),
            "threshold": verdict.get("threshold"),
            "confidence": verdict.get("confidence"),
        }

    # Face matched! Atomically mark ticket as USED (prevents double-entry race conditions).
    now = datetime.utcnow()
    stmt = (
        update(Ticket)
        .where(Ticket.id == ticket.id)
        .where(Ticket.status == TicketStatus.ACTIVE)
        .values(status=TicketStatus.USED, used_at=now)
    )
    result = db.execute(stmt)

    if result.rowcount == 0:
        db.rollback()
        return {
            "authorized": False,
            "verdict": "ACCESS DENIED",
            "message": "Concurrent check-in detected: ticket was already consumed",
            "failure_code": "CONCURRENT_USAGE",
        }

    # Complete session and record GRANTED log entry.
    session.status = SessionStatus.COMPLETED
    log = CheckinLog(
        ticket_id=ticket.id,
        operator_id=operator_id,
        result=CheckinResult.GRANTED,
        created_at=now,
    )
    db.add(log)
    db.commit()

    owner = db.query(User).filter(User.id == ticket.user_id).first()
    event = db.query(Event).filter(Event.id == ticket.event_id).first()

    return {
        "authorized": True,
        "verdict": "ACCESS GRANTED",
        "message": "Face verified successfully. Welcome to the venue!",
        "owner_name": owner.name if owner else "Participant",
        "event_title": event.title if event else "Event",
        "checkin_time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "owner_distance": verdict.get("owner_distance"),
        "threshold": verdict.get("threshold"),
        "confidence": verdict.get("confidence"),
    }
