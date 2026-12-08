"""
Ticket Issuance and QR Code Generation Service.

Overall role in the system:
Issues single-use event tickets after a participant has both:
1. A confirmed event registration, and
2. A completed facial enrollment profile.
Stores only the SHA-256 hash of the QR token in the database for security.
"""

import base64
from datetime import datetime
import io
from typing import Optional, Tuple

import qrcode
from sqlalchemy.orm import Session

from app.domain.models import (
    EnrollmentStatus,
    FaceProfile,
    Registration,
    Ticket,
    TicketStatus,
)
from app.domain.security.token import generate_qr_token, hash_token


def generate_qr_code_image_base64(raw_token: str) -> str:
    """
    Encode a raw ticket token into a base64 PNG QR code image for display in the browser.

    Input:
        raw_token: Plaintext secret QR token.
    Output:
        Base64 Data URI string ('data:image/png;base64,...').
    """
    qr = qrcode.QRCode(
        version=1,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=3,
    )
    qr.add_data(raw_token)
    qr.make(fit=True)

    img = qr.make_image(fill_color="black", back_color="white")
    buffer = io.BytesIO()
    img.save(buffer)
    b64 = base64.b64encode(buffer.getvalue()).decode("utf-8")
    return f"data:image/png;base64,{b64}"


def issue_ticket_for_registration(
    db: Session,
    registration_id: str,
    raw_token_override: Optional[str] = None,
) -> Tuple[Ticket, str]:
    """
    Create a single-use ACTIVE ticket for a confirmed registration if enrollment is complete.

    Inputs:
        db: Active database session.
        registration_id: Confirmed Registration ID.
        raw_token_override: Optional fixed token (mainly for seeding/testing).
    Output:
        (ticket, raw_qr_token): Returns the Ticket row and raw token (or '' if already issued).
    """
    reg = db.query(Registration).filter(Registration.id == registration_id).first()
    if not reg:
        raise ValueError("Registration record not found")

    # Enforce rule: participant must complete facial enrollment before receiving a ticket.
    face_prof = db.query(FaceProfile).filter(FaceProfile.user_id == reg.user_id).first()
    if not face_prof or face_prof.enrollment_status != EnrollmentStatus.COMPLETED:
        raise ValueError("Facial enrollment must be completed before ticket issuance")

    # Prevent duplicate tickets for the same registration.
    existing_ticket = db.query(Ticket).filter(Ticket.registration_id == registration_id).first()
    if existing_ticket:
        return existing_ticket, ""

    # Generate random token and store only its SHA-256 hash in the database.
    raw_token = raw_token_override or generate_qr_token()
    token_hashed = hash_token(raw_token)

    ticket = Ticket(
        event_id=reg.event_id,
        registration_id=reg.id,
        user_id=reg.user_id,
        token_hash=token_hashed,
        status=TicketStatus.ACTIVE,
        issued_at=datetime.utcnow(),
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)

    return ticket, raw_token
