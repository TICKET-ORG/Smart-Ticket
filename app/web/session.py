"""Page identity and workspace gating.

Pages read the signed session cookie that the account endpoints set on login.
While ``DEMO_MODE`` is on, a visitor without a session is shown the fixture
account for the requested workspace so the interface can still be reviewed
without credentials. With ``DEMO_MODE`` off there is no fallback: anonymous
visitors are sent to the sign-in screen, and a signed-in user only reaches the
workspaces their role allows.
"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import HTTPException, Request

from app.config import settings
from app.mock.fixtures import DemoUser
from app.mock.repository import DemoRepository
from app.domain.security.session import get_current_user_from_session

# Which session roles may open each workspace. Operators share the admin
# workspace only through the JSON API, not through these pages.
WORKSPACE_ROLES: dict[str, tuple[str, ...]] = {
    "participant": ("participant", "superadmin"),
    "operator": ("operator", "admin", "superadmin"),
    "admin": ("admin", "superadmin"),
}

ROLE_HOME = {
    "participant": "/participant/dashboard",
    "operator": "/operator/dashboard",
    "admin": "/admin/dashboard",
    "superadmin": "/admin/dashboard",
}


@dataclass(frozen=True)
class SessionUser:
    """The signed-in user, shaped like the fixture user the templates expect."""

    id: str
    name: str
    email: str
    role: str

    @property
    def first_name(self) -> str:
        return self.name.split(" ")[0]

    @property
    def initials(self) -> str:
        parts = [part for part in self.name.split(" ") if part]
        return "".join(part[0] for part in parts[:2]).upper()


class LoginRequired(Exception):
    """Raised when a page needs a session and the visitor has none."""

    def __init__(self, next_path: str) -> None:
        super().__init__(next_path)
        self.next_path = next_path


class ForbiddenRole(Exception):
    """Raised when a signed-in user opens a workspace their role cannot reach."""

    def __init__(self, workspace: str) -> None:
        super().__init__(workspace)
        self.workspace = workspace


def current_session_user(request: Request) -> SessionUser | None:
    """Return the signed-in user, or ``None`` when the cookie is absent/invalid."""

    payload = get_current_user_from_session(request)
    if not payload:
        return None
    try:
        return SessionUser(
            id=str(payload["user_id"]),
            name=str(payload["name"]),
            email=str(payload["email"]),
            role=str(payload["role"]),
        )
    except KeyError:
        return None


def home_for(role: str | None) -> str:
    """The landing route for a role, or the event catalog for anyone else."""

    return ROLE_HOME.get(role or "", "/events")


def resolve_identity(
    request: Request,
    repository: DemoRepository,
    workspace: str,
) -> SessionUser | DemoUser:
    """Return the identity the shell should render for ``workspace``.

    A valid session always wins. Without one, demo mode falls back to the
    fixture account; otherwise the request is redirected to sign-in.
    """

    user = current_session_user(request)
    if user is not None:
        if user.role not in WORKSPACE_ROLES[workspace]:
            raise ForbiddenRole(workspace)
        return user

    if not settings.demo_mode:
        raise LoginRequired(next_path=_next_path(request))

    fallback = repository.user_for_role(workspace)
    if fallback is None:
        raise HTTPException(status_code=404, detail="Not found")
    return fallback


def _next_path(request: Request) -> str:
    if request.url.query:
        return f"{request.url.path}?{request.url.query}"
    return request.url.path
