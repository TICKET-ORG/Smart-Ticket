from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import EnrollmentStatus, Event, FaceProfile, Registration, Ticket
from app.security.session import get_current_user_from_session
from app.services.ticket_service import issue_ticket_for_registration

router = APIRouter(prefix="/api/events", tags=["api-events"])


def _serialize_event(ev: Event, registered_count: int) -> dict:
    return {
        "id": ev.id,
        "title": ev.title,
        "description": ev.description,
        "location": ev.location,
        "start_at": ev.start_at.isoformat(),
        "end_at": ev.end_at.isoformat(),
        "registration_open_at": ev.registration_open_at.isoformat(),
        "registration_close_at": ev.registration_close_at.isoformat(),
        "checkin_open_at": ev.checkin_open_at.isoformat(),
        "checkin_close_at": ev.checkin_close_at.isoformat(),
        "capacity": ev.capacity,
        "registered_count": registered_count,
        "status": ev.status,
    }


@router.get("")
def list_events_api(db: Session = Depends(get_db)):
    events = db.query(Event).order_by(Event.start_at.asc()).all()
    items = []
    for ev in events:
        reg_count = db.query(Registration).filter(Registration.event_id == ev.id).count()
        items.append(_serialize_event(ev, reg_count))
    return JSONResponse(content={"events": items})


@router.get("/{event_id}")
def get_event_api(event_id: str, request: Request, db: Session = Depends(get_db)):
    ev = db.query(Event).filter(Event.id == event_id).first()
    if not ev:
        raise HTTPException(status_code=404, detail="Event not found")

    reg_count = db.query(Registration).filter(Registration.event_id == ev.id).count()
    user = get_current_user_from_session(request)
    is_registered = False
    ticket_id = None

    if user:
        reg = (
            db.query(Registration)
            .filter(Registration.event_id == event_id, Registration.user_id == user["user_id"])
            .first()
        )
        if reg:
            is_registered = True
            ticket = db.query(Ticket).filter(Ticket.registration_id == reg.id).first()
            if ticket:
                ticket_id = ticket.id

    return JSONResponse(
        content={
            "event": _serialize_event(ev, reg_count),
            "is_registered": is_registered,
            "ticket_id": ticket_id,
        }
    )


@router.post("/{event_id}/register")
def register_for_event_api(event_id: str, request: Request, db: Session = Depends(get_db)):
    user = get_current_user_from_session(request)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")

    event = db.query(Event).filter(Event.id == event_id).first()
    if not event:
        raise HTTPException(status_code=404, detail="Event not found")

    # Check capacity
    count = db.query(Registration).filter(Registration.event_id == event_id).count()
    if count >= event.capacity:
        raise HTTPException(status_code=400, detail="Event has reached maximum capacity")

    # Check duplicate registration
    existing = (
        db.query(Registration)
        .filter(Registration.event_id == event_id, Registration.user_id == user["user_id"])
        .first()
    )
    if existing:
        existing_ticket = db.query(Ticket).filter(Ticket.registration_id == existing.id).first()
        return JSONResponse(
            content={
                "success": True,
                "already_registered": True,
                "registration_id": existing.id,
                "ticket_issued": existing_ticket is not None,
                "ticket_id": existing_ticket.id if existing_ticket else None,
            }
        )

    reg = Registration(
        event_id=event_id,
        user_id=user["user_id"],
        status="CONFIRMED",
    )
    db.add(reg)
    db.commit()
    db.refresh(reg)

    # Issue ticket immediately if facial enrollment is already completed
    face_profile = db.query(FaceProfile).filter(FaceProfile.user_id == user["user_id"]).first()
    if face_profile and face_profile.enrollment_status == EnrollmentStatus.COMPLETED:
        ticket, raw_token = issue_ticket_for_registration(db, reg.id)
        return JSONResponse(
            content={
                "success": True,
                "registration_id": reg.id,
                "ticket_issued": True,
                "ticket_id": ticket.id,
                "raw_token": raw_token,
                "next_step": "tickets",
            }
        )

    return JSONResponse(
        content={
            "success": True,
            "registration_id": reg.id,
            "ticket_issued": False,
            "ticket_id": None,
            "next_step": "enrollment",
        }
    )
