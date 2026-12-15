"""Admin overview, event management, and the registration roster."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse

from app.config import settings
from app.domain.security.csrf import check as check_csrf
from app.mock.fixtures import DemoEvent, DemoUser
from app.mock.repository import DemoRepository
from app.services.repository import DatabaseRepository
from app.web.deps import RepositoryDep
from app.web.session import resolve_identity
from app.web.templating import render

router = APIRouter(prefix="/admin", tags=["admin"])

EVENT_FORM_NOTICE = (
    "Demo mode — events are not connected yet. Nothing was saved and no event was created."
)

EVENT_FORM_FIELDS = ("title", "location", "description", "start_at", "end_at", "capacity")

REGISTRATION_STATUSES = ("CONFIRMED", "CANCELLED")


def _shell(user: DemoUser, *, title: str, kicker: str, page: str) -> dict[str, object]:
    return {
        "user": user,
        "nav_role": "admin",
        "page_title": title,
        "page_kicker": kicker,
        "active_page": page,
    }


def _empty_form() -> dict[str, str]:
    return {field: "" for field in EVENT_FORM_FIELDS}


def _parse_event_payload(payload: dict[str, str]) -> dict[str, Any]:
    """Validate the event form and coerce the types the repository expects."""
    start_dt = datetime.fromisoformat(payload["start_at"])
    end_dt = datetime.fromisoformat(payload["end_at"])
    cap = int(payload["capacity"] or 100)
    if cap < 1 or cap > 1_000_000:
        raise ValueError("Capacity must be between 1 and 1,000,000.")
    if len(payload["title"].strip()) < 3 or len(payload["location"].strip()) < 2:
        raise ValueError("Title and venue are required.")
    if end_dt <= start_dt:
        raise ValueError("End time must be after start time.")
    return {
        "title": payload["title"],
        "location": payload["location"],
        "description": payload["description"],
        "start_at": start_dt,
        "end_at": end_dt,
        "capacity": cap,
    }


def _form_for_event(event: DemoEvent) -> dict[str, str]:
    return {
        "title": event.title,
        "location": event.location,
        "description": event.description,
        "start_at": event.start_at.strftime("%Y-%m-%dT%H:%M"),
        "end_at": event.end_at.strftime("%Y-%m-%dT%H:%M"),
        "capacity": str(event.capacity),
    }


def _events_context(
    repository: DemoRepository,
    user: DemoUser,
    *,
    form: dict[str, str],
    notice: str | None,
) -> dict[str, object]:
    context = _shell(user, title="Events", kicker="Admin", page="events")
    context.update(
        {
            "events": repository.list_events(),
            "passes_by_event": repository.pass_views_by_event(),
            "form": form,
            "notice": notice,
            "enrolled_profiles": repository.enrolled_profile_count(),
        }
    )
    return context


@router.get("/dashboard")
def admin_dashboard(request: Request, repository: RepositoryDep):
    user = resolve_identity(request, repository, "admin")

    context = _shell(user, title="Overview", kicker="Admin", page="dashboard")
    context.update(
        {
            "summary": repository.admin_summary(),
            "upcoming": repository.upcoming_events(limit=3),
            "recent_logs": repository.checkin_log_views(limit=6),
            "enrolled_profiles": repository.enrolled_profile_count(),
            "participant_count": repository.participant_count(),
            "event_count": len(repository.list_events()),
        }
    )
    return render(request, "admin/dashboard.html", context)


@router.get("/events")
def admin_events(request: Request, repository: RepositoryDep):
    user = resolve_identity(request, repository, "admin")

    context = _events_context(repository, user, form=_empty_form(), notice=None)
    return render(request, "admin/events.html", context)


@router.post("/events")
async def admin_events_submit(request: Request, repository: RepositoryDep):
    user = resolve_identity(request, repository, "admin")
    await check_csrf(request)

    form = await request.form()
    payload = {field: str(form.get(field, "")) for field in EVENT_FORM_FIELDS}

    if isinstance(repository, DatabaseRepository) and not settings.demo_mode:
        try:
            repository.create_event(**_parse_event_payload(payload))
            return RedirectResponse("/admin/events", status_code=303)
        except ValueError as exc:
            context = _events_context(repository, user, form=payload, notice=str(exc))
            return render(request, "admin/events.html", context, status_code=400)

    context = _events_context(repository, user, form=payload, notice=EVENT_FORM_NOTICE)
    return render(request, "admin/events.html", context)


@router.get("/events/{event_id}/edit")
def admin_event_edit(request: Request, event_id: str, repository: RepositoryDep):
    user = resolve_identity(request, repository, "admin")
    event = repository.get_event(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found")

    context = _events_context(repository, user, form=_form_for_event(event), notice=None)
    context["editing"] = event
    return render(request, "admin/events.html", context)


@router.post("/events/{event_id}")
async def admin_event_update(request: Request, event_id: str, repository: RepositoryDep):
    user = resolve_identity(request, repository, "admin")
    await check_csrf(request)

    form = await request.form()
    payload = {field: str(form.get(field, "")) for field in EVENT_FORM_FIELDS}
    event = repository.get_event(event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Event not found")

    if isinstance(repository, DatabaseRepository) and not settings.demo_mode:
        try:
            updated = repository.update_event(event_id, **_parse_event_payload(payload))
            if updated is None:
                raise HTTPException(status_code=404, detail="Event not found")
            return RedirectResponse("/admin/events", status_code=303)
        except ValueError as exc:
            context = _events_context(repository, user, form=payload, notice=str(exc))
            context["editing"] = event
            return render(request, "admin/events.html", context, status_code=400)

    context = _events_context(repository, user, form=payload, notice=EVENT_FORM_NOTICE)
    context["editing"] = event
    return render(request, "admin/events.html", context)


@router.get("/registrations")
def admin_registrations(
    request: Request,
    repository: RepositoryDep,
    event: str = "",
    status: str = "",
):
    user = resolve_identity(request, repository, "admin")

    filterable = repository.events_with_registrations()
    selected = repository.get_event(event) if event else None
    if selected is not None and selected.id not in {item.id for item in filterable}:
        selected = None

    wanted = status.strip().upper()
    if wanted not in REGISTRATION_STATUSES:
        wanted = ""

    rows = repository.all_registration_views(
        event_id=selected.id if selected else None,
        status=wanted or None,
    )

    context = _shell(user, title="Registrations", kicker="Admin", page="registrations")
    context.update(
        {
            "events": filterable,
            "event": selected,
            "status": wanted,
            "rows": rows,
            "confirmed_count": sum(1 for row in rows if row.status == "CONFIRMED"),
            "cancelled_count": sum(1 for row in rows if row.status == "CANCELLED"),
            "summary": repository.admin_summary(),
        }
    )
    return render(request, "admin/registrations.html", context)
