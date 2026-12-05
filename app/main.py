from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.config import BASE_DIR, settings
from app.domain.database import Base, SessionLocal, engine
from app.domain.models import Event, User, UserRole
from app.domain.security.csrf import CsrfFailed
from app.domain.security.password import hash_password
from app.routes.api import (
    admin as api_admin,
    auth as api_auth,
    checkin as api_checkin,
    cv_lab as api_cv_lab,
    enrollment as api_enrollment,
    events as api_events,
)
from app.routes.pages import admin, auth, events, frontend, operator, participant
from app.web.session import ForbiddenRole, LoginRequired
from app.web.templating import render

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(self), microphone=(), geolocation=()",
}


def _init_database() -> None:
    """Initializes database tables and seeds default accounts/event if empty."""
    Base.metadata.create_all(bind=engine)

    # Ensure existing MySQL enum includes SUPERADMIN if table was created earlier
    if "mysql" in settings.database_url:
        try:
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "ALTER TABLE users MODIFY COLUMN role "
                        "ENUM('PARTICIPANT','OPERATOR','ADMIN','SUPERADMIN') NOT NULL"
                    )
                )
        except Exception:
            pass

    db = SessionLocal()
    try:
        superadmin = db.query(User).filter(User.email == "superadmin@smartticket.com").first()
        if not superadmin:
            db.add(
                User(
                    name="Super Administrator",
                    email="superadmin@smartticket.com",
                    password_hash=hash_password("superadmin123"),
                    role=UserRole.SUPERADMIN,
                )
            )

        admin = db.query(User).filter(User.email == "admin@smartticket.com").first()
        if not admin:
            db.add(
                User(
                    name="Administrator",
                    email="admin@smartticket.com",
                    password_hash=hash_password("admin123"),
                    role=UserRole.ADMIN,
                )
            )

        operator_user = db.query(User).filter(User.email == "operator@smartticket.com").first()
        if not operator_user:
            db.add(
                User(
                    name="Venue Turnstile Operator",
                    email="operator@smartticket.com",
                    password_hash=hash_password("operator123"),
                    role=UserRole.OPERATOR,
                )
            )

        if db.query(Event).count() == 0:
            now = datetime.utcnow()
            db.add(
                Event(
                    title="International AI & Music Festival 2026",
                    description=(
                        "A premier live music and technology festival featuring top international "
                        "artists. Protected with two-stage biometric QR and facial verification."
                    ),
                    location="Grand Arena Stadium, Main Stage",
                    start_at=now + timedelta(days=14),
                    end_at=now + timedelta(days=14, hours=6),
                    registration_open_at=now - timedelta(days=1),
                    registration_close_at=now + timedelta(days=13),
                    checkin_open_at=now + timedelta(days=14, hours=-3),
                    checkin_close_at=now + timedelta(days=14, hours=5),
                    capacity=500,
                    status="ACTIVE",
                )
            )

        db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _init_database()
    yield


def create_app() -> FastAPI:
    settings.validate_security()

    application = FastAPI(
        title=settings.app_name,
        description=(
            "Smart Event Ticketing System with Biometric Facial Authentication (HOG, KNN, PSO)."
        ),
        version="0.2.0",
        docs_url="/api/docs" if settings.app_debug else None,
        redoc_url=None,
        lifespan=lifespan,
    )

    application.mount(
        "/static",
        StaticFiles(directory=str(BASE_DIR / "app" / "static")),
        name="static",
    )

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        if settings.is_production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    # Frontend page routers
    application.include_router(frontend.router)
    application.include_router(events.router)
    application.include_router(auth.router)
    application.include_router(participant.router)
    application.include_router(operator.router)
    application.include_router(admin.router)

    # Backend JSON API routers
    application.include_router(api_auth.router)
    application.include_router(api_events.router)
    application.include_router(api_enrollment.router)
    application.include_router(api_checkin.router)
    application.include_router(api_cv_lab.router)
    application.include_router(api_admin.router)

    @application.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str | bool]:
        return {"status": "ok", "demo_mode": settings.demo_mode}

    @application.exception_handler(404)
    async def not_found(request: Request, _exc: Exception):
        if request.url.path.startswith("/api/"):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        return render(request, "errors/404.html", status_code=404)

    @application.exception_handler(LoginRequired)
    async def login_required(_request: Request, exc: LoginRequired):
        target = "/auth/login?" + urlencode({"next": exc.next_path})
        return RedirectResponse(target, status_code=303)

    @application.exception_handler(ForbiddenRole)
    async def forbidden_role(request: Request, exc: ForbiddenRole):
        return render(request, "errors/403.html", {"workspace": exc.workspace}, status_code=403)

    @application.exception_handler(CsrfFailed)
    async def csrf_failed(request: Request, _exc: CsrfFailed):
        return render(request, "errors/400.html", status_code=400)

    return application


app = create_app()
