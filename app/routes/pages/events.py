from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.domain.database import get_db
from app.domain.models import EnrollmentStatus, Event, FaceProfile, Registration
from app.domain.security.csrf import check as check_csrf
from app.services.ticket_service import issue_ticket_for_registration
from app.web.deps import RepositoryDep
from app.web.session import LoginRequired, current_session_user
from app.web.templating import render

router = APIRouter(tags=["events"])


@router.get("/events")
def event_catalog(
    request: Request,
    repository: RepositoryDep,
    q: str = "",
    category: str = "",
):
    events = repository.search_events(query=q, category=category)

    return render(
        request,
        "public/events.html",
        {
            "events": events,
            "categories": repository.list_categories(),
            "query": q,
            "category": category,
            "total_events": len(repository.list_events()),
            "active_page": "events",
        },
    )


@router.get("/events/{event_id}")
def event_details(request: Request, event_id: str, repository: RepositoryDep):
    event = repository.get_event(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found")

    return render(
        request,
        "public/event_details.html",
        {
            "event": event,
            "related": repository.related_events(event_id),
            "active_page": "events",
        },
    )


@router.post("/events/{event_id}/register")
async def register_for_event(
    event_id: str,
    request: Request,
    db: Session = Depends(get_db),
):
    await check_csrf(request)
    user = current_session_user(request)
    if user is None:
        raise LoginRequired(next_path=f"/events/{event_id}")

    if settings.demo_mode:
        return RedirectResponse(f"/events/{event_id}", status_code=303)

    event = db.query(Event).filter(Event.id == event_id).first()
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found")

    existing = (
        db.query(Registration)
        .filter(Registration.event_id == event_id, Registration.user_id == user.id)
        .first()
    )
    if existing is None:
        count = db.query(Registration).filter(Registration.event_id == event_id).count()
        if count >= event.capacity:
            raise HTTPException(status_code=400, detail="Event has reached maximum capacity")

        existing = Registration(
            event_id=event_id,
            user_id=user.id,
            status="CONFIRMED",
        )
        db.add(existing)
        db.commit()
        db.refresh(existing)

    face_profile = db.query(FaceProfile).filter(FaceProfile.user_id == user.id).first()
    if face_profile and face_profile.enrollment_status == EnrollmentStatus.COMPLETED:
        issue_ticket_for_registration(db, existing.id)
        return RedirectResponse("/participant/tickets", status_code=303)

    return RedirectResponse("/participant/enrollment", status_code=303)
