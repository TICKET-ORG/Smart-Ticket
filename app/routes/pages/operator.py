"""Operator dashboard, gate scanner, and scan history."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.mock.fixtures import DemoUser
from app.services.repository import DatabaseRepository
from app.web.deps import RepositoryDep
from app.web.session import resolve_identity
from app.web.templating import render

router = APIRouter(prefix="/operator", tags=["operator"])


def _shell(user: DemoUser, *, title: str, kicker: str, page: str) -> dict[str, object]:
    return {
        "user": user,
        "nav_role": "operator",
        "page_title": title,
        "page_kicker": kicker,
        "active_page": page,
    }


@router.get("/dashboard")
def operator_dashboard(request: Request, repository: RepositoryDep):
    user = resolve_identity(request, repository, "operator")
    events = (
        repository.operator_events(user.id)
        if isinstance(repository, DatabaseRepository)
        else repository.operator_events()
    )

    context = _shell(user, title="Overview", kicker="Operator", page="dashboard")
    context.update(
        {
            "events": events,
            "summary": repository.checkin_summary(),
            "recent_logs": repository.checkin_log_views(limit=6),
        }
    )
    return render(request, "operator/dashboard.html", context)


@router.get("/scanner")
def operator_scanner(request: Request, repository: RepositoryDep, token: str = "", event: str = ""):
    user = resolve_identity(request, repository, "operator")

    selected = repository.get_event(event) if event else None
    allowed = (
        repository.operator_events(user.id)
        if isinstance(repository, DatabaseRepository)
        else repository.operator_events()
    )
    if selected is not None and selected not in allowed:
        selected = None

    pass_view = repository.ticket_view_by_code(token) if token.strip() else None
    lookup_failed = bool(token.strip()) and pass_view is None
    venue_mismatch = bool(pass_view and selected and pass_view.event.id != selected.id)

    # The gate only opens during the event's published check-in window. When a
    # pass is present its own event decides; otherwise fall back to the venue
    # picked in the form (if any).
    gate_event = pass_view.event if pass_view else selected
    checkin_state = gate_event.checkin_state if gate_event else "open"
    checkin_state_label = gate_event.checkin_state_label if gate_event else ""

    context = _shell(user, title="Scanner", kicker="Operator", page="scanner")
    context.update(
        {
            "events": allowed,
            "event": selected,
            "token": token,
            "pass_view": pass_view,
            "lookup_failed": lookup_failed,
            "venue_mismatch": venue_mismatch,
            "checkin_state": checkin_state,
            "checkin_state_label": checkin_state_label,
            "checkin_blocked": checkin_state != "open",
        }
    )
    return render(request, "operator/scanner.html", context)


@router.get("/history")
def operator_history(request: Request, repository: RepositoryDep, event: str = ""):
    user = resolve_identity(request, repository, "operator")
    events = (
        repository.operator_events(user.id)
        if isinstance(repository, DatabaseRepository)
        else repository.operator_events()
    )

    selected = repository.get_event(event) if event else None
    if selected is not None and selected not in events:
        selected = None

    event_id = selected.id if selected else None
    logs = repository.checkin_log_views(event_id=event_id)

    context = _shell(user, title="History", kicker="Operator", page="history")
    context.update(
        {
            "events": events,
            "event": selected,
            "logs": logs,
            "summary": repository.checkin_summary(event_id),
        }
    )
    return render(request, "operator/history.html", context)
