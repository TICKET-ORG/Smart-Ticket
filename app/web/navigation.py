"""Role-aware navigation for the signed-in application shell.

The dashboard routes are still interface-only, so the role switcher is a demo
control, not an authorization boundary. When the session layer lands, the
current role must come from the session and this module keeps only the labels
and paths.
"""

from __future__ import annotations

PARTICIPANT_NAV = (
    {
        "label": "Overview",
        "href": "/participant/dashboard",
        "page": "dashboard",
        "icon": "activity",
    },
    {
        "label": "Enrollment",
        "href": "/participant/enrollment",
        "page": "enrollment",
        "icon": "scan-face",
    },
    {
        "label": "Tickets",
        "href": "/participant/tickets",
        "page": "tickets",
        "icon": "ticket",
    },
)

OPERATOR_NAV = (
    {
        "label": "Overview",
        "href": "/operator/dashboard",
        "page": "dashboard",
        "icon": "activity",
    },
    {
        "label": "Scanner",
        "href": "/operator/scanner",
        "page": "scanner",
        "icon": "scan-face",
    },
    {
        "label": "History",
        "href": "/operator/history",
        "page": "history",
        "icon": "clock",
    },
)

ADMIN_NAV = (
    {
        "label": "Overview",
        "href": "/admin/dashboard",
        "page": "dashboard",
        "icon": "activity",
    },
    {
        "label": "Events",
        "href": "/admin/events",
        "page": "events",
        "icon": "calendar",
    },
    {
        "label": "Registrations",
        "href": "/admin/registrations",
        "page": "registrations",
        "icon": "users",
    },
)

ROLE_NAV = {
    "participant": PARTICIPANT_NAV,
    "operator": OPERATOR_NAV,
    "admin": ADMIN_NAV,
    "superadmin": ADMIN_NAV,
}

ROLE_LABELS = {
    "participant": "Participant",
    "operator": "Operator",
    "admin": "Admin",
    "superadmin": "Super Admin",
}

# Roles that have pages in this build. The others are shown in the switcher as
# disabled so the demo never links to a route that does not exist yet.
DEMO_ROLES = (
    {
        "id": "participant",
        "label": ROLE_LABELS["participant"],
        "description": "Attend events",
        "href": "/participant/dashboard",
        "available": True,
    },
    {
        "id": "operator",
        "label": ROLE_LABELS["operator"],
        "description": "Check passes at the gate",
        "href": "/operator/dashboard",
        "available": True,
    },
    {
        "id": "admin",
        "label": ROLE_LABELS["admin"],
        "description": "Manage events and people",
        "href": "/admin/dashboard",
        "available": True,
    },
)


def nav_for(role: str) -> tuple[dict[str, str], ...]:
    return ROLE_NAV.get(role, ())


def build_shell(
    user: object, *, role: str, title: str, kicker: str, page: str
) -> dict[str, object]:
    """Template context shared by every signed-in workspace page."""
    return {
        "user": user,
        "nav_role": role,
        "page_title": title,
        "page_kicker": kicker,
        "active_page": page,
    }


def role_label(role: str | None) -> str:
    return ROLE_LABELS.get(role or "", "Guest")
