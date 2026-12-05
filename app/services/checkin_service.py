from datetime import datetime, timedelta
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import update
from app.domain.models import (
    Ticket, TicketStatus, CheckinSession, SessionStatus,
    CheckinLog, CheckinResult, Event, User, Registration,
    FaceProfile, EnrollmentStatus
)
from app.domain.security.token import hash_token
from app.biometrics.pipeline import biometric_pipeline as inference_engine


def _find_ticket(db: Session, clean_token: str) -> Optional[Ticket]:
    if not clean_token:
        return None
    token_hashed = hash_token(clean_token)
    ticket = db.query(Ticket).filter(
        (Ticket.token_hash == token_hashed) |
        (Ticket.token_hash == clean_token) |
        (Ticket.id == clean_token)
    ).first()
    if ticket is not None:
        return ticket

    # Fallback: match 8-character short code suffix if unambiguous
    upper_needle = clean_token.upper()
    if len(upper_needle) == 8:
        matches = [
            t for t in db.query(Ticket).all()
            if t.token_hash[-8:].upper() == upper_needle
        ]
        if len(matches) == 1:
            return matches[0]
    return None


def validate_qr_and_create_session(
    db: Session,
    raw_token: str,
    operator_id: str,
    expected_event_id: Optional[str] = None
) -> Dict[str, Any]:
    """
    Step 1 of check-in: validates QR token, entry eligibility, and creates a short-lived verification session.
    Supports raw token, pre-hashed token, ticket UUID, or 8-char short code.
    """
    clean_token = (raw_token or "").strip()
    ticket = _find_ticket(db, clean_token)

    if not ticket:
        return {
            "valid": False,
            "message": "Invalid QR Code: ticket not found",
            "failure_code": "TICKET_NOT_FOUND"
        }

    if ticket.status == TicketStatus.USED:
        return {
            "valid": False,
            "message": f"Ticket has already been used on {ticket.used_at.strftime('%Y-%m-%d %H:%M') if ticket.used_at else 'previous entry'}",
            "failure_code": "TICKET_ALREADY_USED",
            "ticket_id": ticket.id
        }

    if ticket.status == TicketStatus.CANCELLED:
        return {
            "valid": False,
            "message": "Ticket has been cancelled",
            "failure_code": "TICKET_CANCELLED",
            "ticket_id": ticket.id
        }

    event = db.query(Event).filter(Event.id == ticket.event_id).first()
    owner = db.query(User).filter(User.id == ticket.user_id).first()
    registration = db.query(Registration).filter(Registration.id == ticket.registration_id).first()

    if expected_event_id and ticket.event_id != expected_event_id:
        return {
            "valid": False,
            "message": f"Ticket belongs to '{event.title if event else 'another event'}', not the selected gate venue",
            "failure_code": "WRONG_EVENT",
            "ticket_id": ticket.id
        }

    if event and str(event.status).upper() == "CANCELLED":
        return {
            "valid": False,
            "message": "This event has been cancelled",
            "failure_code": "EVENT_CANCELLED",
            "ticket_id": ticket.id
        }

    if event and event.checkin_close_at and datetime.utcnow() > event.checkin_close_at:
        return {
            "valid": False,
            "message": "Check-in window for this event has already closed",
            "failure_code": "CHECKIN_CLOSED",
            "ticket_id": ticket.id
        }

    if registration and str(registration.status).upper() != "CONFIRMED":
        return {
            "valid": False,
            "message": f"Registration status is {registration.status}; entry not permitted",
            "failure_code": "REGISTRATION_NOT_CONFIRMED",
            "ticket_id": ticket.id
        }

    face_profile = db.query(FaceProfile).filter(FaceProfile.user_id == ticket.user_id).first()
    if not face_profile or face_profile.enrollment_status != EnrollmentStatus.COMPLETED:
        return {
            "valid": False,
            "message": "Ticket holder has not completed facial enrollment",
            "failure_code": "NO_ENROLLED_SAMPLES",
            "ticket_id": ticket.id
        }

    # Expire any old pending sessions for this ticket
    db.query(CheckinSession).filter(
        CheckinSession.ticket_id == ticket.id,
        CheckinSession.status == SessionStatus.PENDING
    ).update({"status": SessionStatus.EXPIRED})

    # Create new 3-minute session
    session = CheckinSession(
        ticket_id=ticket.id,
        operator_id=operator_id,
        event_id=ticket.event_id,
        expires_at=datetime.utcnow() + timedelta(minutes=3),
        status=SessionStatus.PENDING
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
        "expires_at": session.expires_at.isoformat()
    }


def verify_face_and_consume_ticket(
    db: Session,
    session_id: str,
    image_base64: str,
    operator_id: str
) -> Dict[str, Any]:
    """
    Step 2 of check-in: verifies face against ticket owner and atomically consumes the ticket.
    """
    session = db.query(CheckinSession).filter(CheckinSession.id == session_id).first()
    if not session:
        return {
            "authorized": False,
            "message": "Check-in session not found",
            "failure_code": "SESSION_NOT_FOUND"
        }

    if session.status != SessionStatus.PENDING or datetime.utcnow() > session.expires_at:
        session.status = SessionStatus.EXPIRED
        db.commit()
        return {
            "authorized": False,
            "message": "Verification session has expired. Please rescan QR code.",
            "failure_code": "SESSION_EXPIRED"
        }

    ticket = db.query(Ticket).filter(Ticket.id == session.ticket_id).first()
    if not ticket or ticket.status != TicketStatus.ACTIVE:
        return {
            "authorized": False,
            "verdict": "ACCESS DENIED",
            "message": "Ticket is no longer active",
            "failure_code": "TICKET_NOT_ACTIVE"
        }

    event = db.query(Event).filter(Event.id == ticket.event_id).first()
    registration = db.query(Registration).filter(Registration.id == ticket.registration_id).first()

    if session.event_id and ticket.event_id != session.event_id:
        return {
            "authorized": False,
            "verdict": "ACCESS DENIED",
            "message": "Ticket does not belong to the session venue",
            "failure_code": "WRONG_EVENT"
        }

    if event and str(event.status).upper() == "CANCELLED":
        return {
            "authorized": False,
            "verdict": "ACCESS DENIED",
            "message": "This event has been cancelled",
            "failure_code": "EVENT_CANCELLED"
        }

    if event and event.checkin_close_at and datetime.utcnow() > event.checkin_close_at:
        return {
            "authorized": False,
            "verdict": "ACCESS DENIED",
            "message": "Check-in window for this event has already closed",
            "failure_code": "CHECKIN_CLOSED"
        }

    if registration and str(registration.status).upper() != "CONFIRMED":
        return {
            "authorized": False,
            "verdict": "ACCESS DENIED",
            "message": f"Registration status is {registration.status}; entry not permitted",
            "failure_code": "REGISTRATION_NOT_CONFIRMED"
        }

    # Run biometric inference against claimed ticket owner
    verdict = inference_engine.verify_claimed_identity(image_base64, claimed_user_id=ticket.user_id)

    if not verdict["verified"]:
        # Record failure log - Ticket remains ACTIVE!
        log = CheckinLog(
            ticket_id=ticket.id,
            operator_id=operator_id,
            result=CheckinResult.DENIED,
            failure_reason=verdict["reason"],
            created_at=datetime.utcnow()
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
            "confidence": verdict.get("confidence")
        }

    # Biometric match succeeded! Now atomically consume ticket
    # Conditional atomic update prevents double-spending / race conditions
    now = datetime.utcnow()
    stmt = (
        update(Ticket)
        .where(Ticket.id == ticket.id)
        .where(Ticket.status == TicketStatus.ACTIVE)
        .values(status=TicketStatus.USED, used_at=now)
    )
    result = db.execute(stmt)

    if result.rowcount == 0:
        # Another concurrent checkin consumed it first!
        db.rollback()
        return {
            "authorized": False,
            "verdict": "ACCESS DENIED",
            "message": "Concurrent check-in detected: ticket was already consumed",
            "failure_code": "CONCURRENT_USAGE"
        }

    # Mark session completed and record success log
    session.status = SessionStatus.COMPLETED
    log = CheckinLog(
        ticket_id=ticket.id,
        operator_id=operator_id,
        result=CheckinResult.GRANTED,
        created_at=now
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
        "confidence": verdict.get("confidence")
    }
