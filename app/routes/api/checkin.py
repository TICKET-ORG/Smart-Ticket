from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.domain.database import get_db
from app.domain.schemas import FaceVerificationRequest, ValidateQRRequest
from app.domain.security.session import get_current_user_from_session
from app.services.checkin_service import (
    validate_qr_and_create_session,
    verify_face_and_consume_ticket,
)

router = APIRouter(prefix="/api/checkin", tags=["api-checkin"])


@router.post("/validate-qr")
def validate_qr_api(
    req: ValidateQRRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    user = get_current_user_from_session(request)
    if not user or user.get("role") not in ["operator", "admin", "superadmin"]:
        raise HTTPException(status_code=403, detail="Operator authorization required")

    result = validate_qr_and_create_session(
        db=db,
        raw_token=req.qr_token,
        operator_id=user["user_id"],
        expected_event_id=req.event_id,
    )
    return JSONResponse(content=result)


@router.post("/verify-face")
def verify_face_api(
    req: FaceVerificationRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    user = get_current_user_from_session(request)
    if not user or user.get("role") not in ["operator", "admin", "superadmin"]:
        raise HTTPException(status_code=403, detail="Operator authorization required")

    result = verify_face_and_consume_ticket(
        db=db,
        session_id=req.session_id,
        image_base64=req.image_base64,
        operator_id=user["user_id"],
    )
    return JSONResponse(content=result)
