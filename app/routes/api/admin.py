from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sklearn.model_selection import train_test_split
from sqlalchemy.orm import Session

from app.biometrics.pipeline import biometric_pipeline
from app.biometrics.s4_knn_matching import default_gallery
from app.biometrics.s5_pso_calibration import ParticleSwarmOptimizer, model_manager
from app.config import settings
from app.domain.database import get_db
from app.domain.models import CheckinLog, CheckinResult, Event, Ticket, User
from app.domain.schemas import EventCreateRequest
from app.domain.security.session import get_current_user_from_session

router = APIRouter(prefix="/api/admin", tags=["api-admin"])


def _require_admin(request: Request) -> dict:
    user = get_current_user_from_session(request)
    if not user or user.get("role") not in ("admin", "superadmin"):
        raise HTTPException(status_code=403, detail="Admin permissions required")
    return user


@router.get("/dashboard")
def admin_dashboard_api(request: Request, db: Session = Depends(get_db)):
    _require_admin(request)

    total_events = db.query(Event).count()
    total_users = db.query(User).count()
    total_tickets = db.query(Ticket).count()
    checkin_granted = db.query(CheckinLog).filter(CheckinLog.result == CheckinResult.GRANTED).count()
    checkin_denied = db.query(CheckinLog).filter(CheckinLog.result == CheckinResult.DENIED).count()

    recent_logs = db.query(CheckinLog).order_by(CheckinLog.created_at.desc()).limit(15).all()
    logs_payload = [
        {
            "id": log.id,
            "ticket_id": log.ticket_id,
            "operator_id": log.operator_id,
            "result": log.result.value,
            "failure_reason": log.failure_reason,
            "model_version_id": log.model_version_id,
            "created_at": log.created_at.isoformat(),
        }
        for log in recent_logs
    ]

    return JSONResponse(
        content={
            "metrics": {
                "total_events": total_events,
                "total_users": total_users,
                "total_tickets": total_tickets,
                "checkin_granted": checkin_granted,
                "checkin_denied": checkin_denied,
            },
            "gallery_count": default_gallery.count(),
            "model_info": model_manager.get_active_model_info(),
            "recent_logs": logs_payload,
        }
    )


@router.post("/calibrate-pso")
def admin_calibrate_pso_api(request: Request):
    """Runs PSO tuning on the active gallery and persists optimal (k, threshold) to active_model.json."""
    _require_admin(request)

    features, labels = default_gallery.get_all()
    if len(labels) < 4 or len(set(labels)) < 2:
        raise HTTPException(
            status_code=400,
            detail="Need at least 4 enrolled samples across 2+ users to run PSO calibration.",
        )

    try:
        X_train, X_val, y_train, y_val = train_test_split(
            features, labels, test_size=0.3, random_state=42, stratify=labels
        )
    except ValueError:
        X_train, X_val, y_train, y_val = train_test_split(
            features, labels, test_size=0.3, random_state=42
        )

    pso = ParticleSwarmOptimizer(
        num_particles=settings.pso_num_particles,
        max_iter=settings.pso_max_iterations,
    )
    result = pso.optimize(X_train, y_train, X_val, y_val)

    active_config = model_manager.get_active_model_info()
    active_config["knn"]["k"] = result["optimized_k"]
    active_config["threshold"] = result["optimized_threshold"]
    active_config["activated_at"] = datetime.utcnow().isoformat()
    model_manager.save_active_model_info(active_config)
    model_manager.save_evaluation_report(result)
    biometric_pipeline.refresh_model()

    return JSONResponse(
        content={
            "success": True,
            "optimized_k": result["optimized_k"],
            "optimized_threshold": result["optimized_threshold"],
            "best_fitness": result["best_fitness"],
            "active_model": active_config,
        }
    )


@router.get("/events")
def admin_list_events_api(request: Request, db: Session = Depends(get_db)):
    _require_admin(request)
    events = db.query(Event).order_by(Event.start_at.desc()).all()
    return JSONResponse(
        content={
            "events": [
                {
                    "id": ev.id,
                    "title": ev.title,
                    "description": ev.description,
                    "location": ev.location,
                    "start_at": ev.start_at.isoformat(),
                    "end_at": ev.end_at.isoformat(),
                    "capacity": ev.capacity,
                    "status": ev.status,
                }
                for ev in events
            ]
        }
    )


@router.post("/events")
def admin_create_event_api(
    req: EventCreateRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    _require_admin(request)

    ev = Event(
        title=req.title.strip(),
        description=req.description.strip() if req.description else "",
        location=req.location.strip(),
        start_at=req.start_at,
        end_at=req.end_at,
        registration_open_at=req.registration_open_at,
        registration_close_at=req.registration_close_at,
        checkin_open_at=req.checkin_open_at,
        checkin_close_at=req.checkin_close_at,
        capacity=req.capacity,
        status="ACTIVE",
    )
    db.add(ev)
    db.commit()
    db.refresh(ev)

    return JSONResponse(
        status_code=201,
        content={
            "success": True,
            "event": {
                "id": ev.id,
                "title": ev.title,
                "location": ev.location,
                "start_at": ev.start_at.isoformat(),
                "end_at": ev.end_at.isoformat(),
                "capacity": ev.capacity,
                "status": ev.status,
            },
        },
    )
