from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database.connection import get_db
from app.schemas.schemas import UserLoginRequest, UserRegisterRequest
from app.security.session import create_session_token, get_current_user_from_session
from app.services.auth_service import authenticate_user, register_user

router = APIRouter(prefix="/api/auth", tags=["api-auth"])


@router.post("/register")
def api_register(req: UserRegisterRequest, db: Session = Depends(get_db)):
    # Self-service registration always creates a participant. The request
    # schema has no role field, and none is passed here on purpose.
    try:
        user = register_user(
            db=db,
            name=req.name,
            email=req.email,
            password=req.password,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None

    token = create_session_token({
        "user_id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role.value,
    })

    response = JSONResponse(
        content={
            "success": True,
            "user": {
                "id": user.id,
                "name": user.name,
                "email": user.email,
                "role": user.role.value,
            },
        }
    )
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        httponly=True,
        max_age=settings.session_max_age_seconds,
        samesite="lax",
        secure=settings.secure_cookie,
    )
    return response


@router.post("/login")
def api_login(req: UserLoginRequest, db: Session = Depends(get_db)):
    user = authenticate_user(db, req.email, req.password)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid email or password")

    token = create_session_token({
        "user_id": user.id,
        "name": user.name,
        "email": user.email,
        "role": user.role.value,
    })

    response = JSONResponse(
        content={
            "success": True,
            "user": {
                "id": user.id,
                "name": user.name,
                "email": user.email,
                "role": user.role.value,
            },
        }
    )
    response.set_cookie(
        key=settings.session_cookie_name,
        value=token,
        httponly=True,
        max_age=settings.session_max_age_seconds,
        samesite="lax",
        secure=settings.secure_cookie,
    )
    return response


@router.post("/logout")
def api_logout(response: Response):
    response.delete_cookie(key=settings.session_cookie_name)
    return {"success": True, "message": "Signed out"}


@router.get("/me")
def api_me(request: Request):
    user = get_current_user_from_session(request)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return {"user": user}
