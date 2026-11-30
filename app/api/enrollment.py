from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.database.models import Registration
from app.schemas.schemas import CompleteEnrollmentRequest, FacialSampleUpload
from app.security.session import get_current_user_from_session
from app.services.enrollment_service import (
    complete_user_enrollment,
    save_sample_and_extract_feature,
)
from app.services.ticket_service import issue_ticket_for_registration

router = APIRouter(prefix="/api/enrollment", tags=["api-enrollment"])


@router.post("/sample")
def upload_sample_endpoint(
    req: FacialSampleUpload,
    request: Request,
    db: Session = Depends(get_db),
):
    user_payload = get_current_user_from_session(request)
    if not user_payload:
        raise HTTPException(status_code=401, detail="Authentication required")

    result = save_sample_and_extract_feature(
        db=db,
        user_id=user_payload["user_id"],
        image_b64=req.image_base64,
        pose_label=req.pose_label,
    )
    return JSONResponse(content=result)


@router.post("/complete")
def complete_enrollment_endpoint(
    req: CompleteEnrollmentRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    user_payload = get_current_user_from_session(request)
    if not user_payload:
        raise HTTPException(status_code=401, detail="Authentication required")

    try:
        complete_user_enrollment(db, user_payload["user_id"], req.consent)

        # Issue tickets for any existing registrations of this user
        registrations = (
            db.query(Registration)
            .filter(Registration.user_id == user_payload["user_id"])
            .all()
        )
        for reg in registrations:
            issue_ticket_for_registration(db, reg.id)

        return JSONResponse(
            content={"success": True, "message": "Biometric enrollment confirmed"}
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
