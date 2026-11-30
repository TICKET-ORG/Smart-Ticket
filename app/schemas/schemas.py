from datetime import datetime

from pydantic import BaseModel, Field


# Authentication
class UserRegisterRequest(BaseModel):
    """Public sign-up payload.

    There is deliberately no ``role`` field. Self-service registration always
    creates a participant; staff accounts are seeded or created by an admin.
    A client that sends ``role`` anyway is ignored, not trusted.
    """

    name: str = Field(..., min_length=2, max_length=100)
    email: str = Field(..., min_length=5, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)


class UserLoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=120)
    password: str


class UserResponse(BaseModel):
    id: str
    name: str
    email: str
    role: str
    created_at: datetime


# Events
class EventCreateRequest(BaseModel):
    title: str = Field(..., min_length=3, max_length=200)
    description: str | None = None
    location: str = Field(..., min_length=2, max_length=200)
    start_at: datetime
    end_at: datetime
    registration_open_at: datetime
    registration_close_at: datetime
    checkin_open_at: datetime
    checkin_close_at: datetime
    capacity: int = Field(default=100, ge=1, le=1_000_000)


class EventResponse(BaseModel):
    id: str
    title: str
    description: str | None
    location: str
    start_at: datetime
    end_at: datetime
    registration_open_at: datetime
    registration_close_at: datetime
    checkin_open_at: datetime
    checkin_close_at: datetime
    capacity: int
    status: str
    registered_count: int | None = 0


# Registration
class EventRegisterRequest(BaseModel):
    event_id: str


# Facial Enrollment
class FacialSampleUpload(BaseModel):
    image_base64: str
    pose_label: str


class CompleteEnrollmentRequest(BaseModel):
    consent: bool


# Checkin
class ValidateQRRequest(BaseModel):
    qr_token: str
    event_id: str | None = None


class FaceVerificationRequest(BaseModel):
    session_id: str
    image_base64: str


# CV Lab Inspection
class CVLabInspectRequest(BaseModel):
    image_base64: str
