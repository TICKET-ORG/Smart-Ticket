"""Account creation and password checks.

Registration has one public door and it always produces a participant. Staff
accounts are seeded by the application or created deliberately by an admin, so
a request body can never choose its own role.
"""


from sqlalchemy.orm import Session

from app.domain.models import User, UserRole
from app.domain.security.password import hash_password, verify_password

MIN_PASSWORD_LENGTH = 8


def register_user(
    db: Session,
    name: str,
    email: str,
    password: str,
    role: UserRole = UserRole.PARTICIPANT,
) -> User:
    """Create an account.

    ``role`` is a server-side decision. Callers that expose this to the public
    must leave it at the default; nothing in a request body should reach it.
    """

    if not isinstance(role, UserRole):
        raise ValueError("Unknown account role")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Use a password with at least {MIN_PASSWORD_LENGTH} characters")

    existing = db.query(User).filter(User.email == email.lower().strip()).first()
    if existing:
        raise ValueError("An account with this email already exists")

    user = User(
        name=name.strip(),
        email=email.lower().strip(),
        password_hash=hash_password(password),
        role=role,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def authenticate_user(db: Session, email: str, password: str) -> User | None:
    user = db.query(User).filter(User.email == email.lower().strip()).first()
    if not user:
        return None
    if not verify_password(password, user.password_hash):
        return None
    return user
