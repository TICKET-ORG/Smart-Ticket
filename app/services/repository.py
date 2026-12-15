"""SQLAlchemy-backed repository mirroring DemoRepository for live database mode."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from app.domain.models import (
    CheckinLog,
    CheckinResult,
    EnrollmentStatus,
    Event,
    FaceProfile,
    FaceSample,
    OperatorAssignment,
    Registration,
    Ticket,
    User,
    UserRole,
)
from app.mock.fixtures import (
    DemoAdminRegistrationView,
    DemoAdminSummary,
    DemoCheckinLog,
    DemoCheckinLogView,
    DemoCheckinSummary,
    DemoEvent,
    DemoFaceProfile,
    DemoRegistration,
    DemoRegistrationView,
    DemoTicketView,
    DemoUser,
)

ACCENT_PALETTE = (
    "#C93A24",
    "#245C4A",
    "#7A4A12",
    "#34486B",
    "#6B3350",
    "#4C5B32",
)


class DatabaseRepository:
    """Live database repository implementing the same read/query interface as DemoRepository."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def _to_user(self, user: User) -> DemoUser:
        return DemoUser(
            id=user.id,
            name=user.name,
            email=user.email,
            role=user.role.value if isinstance(user.role, UserRole) else str(user.role),
        )

    def _to_event(self, ev: Event) -> DemoEvent:
        reg_count = (
            self.db.query(Registration)
            .filter(Registration.event_id == ev.id, Registration.status == "CONFIRMED")
            .count()
        )
        accent = ACCENT_PALETTE[sum(ord(c) for c in ev.id) % len(ACCENT_PALETTE)]
        parts = [p.strip() for p in ev.location.split(",") if p.strip()]
        venue = parts[0] if parts else ev.location
        city = parts[-1] if len(parts) > 1 else "Venue"

        return DemoEvent(
            id=ev.id,
            title=ev.title,
            category="Event",
            description=ev.description or "",
            organizer="SmartTicket",
            location=venue,
            city=city,
            start_at=ev.start_at,
            end_at=ev.end_at,
            registration_open_at=ev.registration_open_at,
            registration_close_at=ev.registration_close_at,
            checkin_open_at=ev.checkin_open_at,
            checkin_close_at=ev.checkin_close_at,
            capacity=ev.capacity,
            registered_count=reg_count,
            status=ev.status,
            accent=accent,
        )

    def _join_ticket(self, ticket: Ticket) -> Optional[DemoTicketView]:
        ev = self.db.query(Event).filter(Event.id == ticket.event_id).first()
        usr = self.db.query(User).filter(User.id == ticket.user_id).first()
        if ev is None or usr is None:
            return None

        return DemoTicketView(
            id=ticket.id,
            code=ticket.token_hash,
            event=self._to_event(ev),
            user=self._to_user(usr),
            status=ticket.status.value if hasattr(ticket.status, "value") else str(ticket.status),
            issued_at=ticket.issued_at,
            used_at=ticket.used_at,
            seat="General Admission",
        )

    # Public / Events ----------------------------------------------

    def list_events(self, limit: int | None = None) -> list[DemoEvent]:
        q = self.db.query(Event).order_by(Event.start_at.asc())
        if limit:
            q = q.limit(limit)
        return [self._to_event(ev) for ev in q.all()]

    def featured_events(self, limit: int = 3) -> list[DemoEvent]:
        return self.list_events(limit=limit)

    def get_event(self, event_id: str) -> DemoEvent | None:
        ev = self.db.query(Event).filter(Event.id == event_id).first()
        return self._to_event(ev) if ev else None

    def list_categories(self) -> list[str]:
        events = self.list_events()
        return sorted({ev.category for ev in events}) if events else ["Event"]

    def search_events(self, query: str = "", category: str = "") -> list[DemoEvent]:
        needle = query.strip().lower()
        wanted = category.strip().lower()
        events = self.list_events()

        if wanted:
            events = [ev for ev in events if ev.category.lower() == wanted]
        if needle:
            events = [
                ev
                for ev in events
                if needle
                in " ".join((ev.title, ev.description, ev.category, ev.location, ev.city)).lower()
            ]
        return events

    def related_events(self, event_id: str, limit: int = 3) -> list[DemoEvent]:
        rows = (
            self.db.query(Event)
            .filter(Event.id != event_id)
            .order_by(Event.start_at.asc())
            .limit(limit)
            .all()
        )
        return [self._to_event(ev) for ev in rows]

    # Users & Biometrics -------------------------------------------

    def user_for_role(self, role: str) -> DemoUser | None:
        try:
            role_enum = UserRole(role)
        except ValueError:
            return None
        usr = self.db.query(User).filter(User.role == role_enum).first()
        return self._to_user(usr) if usr else None

    def get_user(self, user_id: str) -> DemoUser | None:
        usr = self.db.query(User).filter(User.id == user_id).first()
        return self._to_user(usr) if usr else None

    def face_profile_for(self, user_id: str) -> DemoFaceProfile | None:
        prof = self.db.query(FaceProfile).filter(FaceProfile.user_id == user_id).first()
        if not prof:
            return None
        sample_count = self.db.query(FaceSample).filter(FaceSample.profile_id == prof.id).count()
        status_str = (
            prof.enrollment_status.value
            if hasattr(prof.enrollment_status, "value")
            else str(prof.enrollment_status)
        )
        return DemoFaceProfile(
            id=prof.id,
            user_id=prof.user_id,
            enrollment_status=status_str,
            sample_count=sample_count,
            updated_at=prof.consent_timestamp or datetime.utcnow(),
        )

    # Participant --------------------------------------------------

    def list_ticket_views_for(self, user_id: str) -> list[DemoTicketView]:
        rows = self.db.query(Ticket).filter(Ticket.user_id == user_id).all()
        views = [self._join_ticket(t) for t in rows]
        tickets = [v for v in views if v is not None]
        tickets.sort(key=lambda v: (not v.is_active, v.event.start_at))
        return tickets

    def ticket_view(self, ticket_id: str) -> DemoTicketView | None:
        t = self.db.query(Ticket).filter(Ticket.id == ticket_id).first()
        return self._join_ticket(t) if t else None

    def next_ticket_for(self, user_id: str) -> DemoTicketView | None:
        now = datetime.utcnow()
        upcoming = [
            v
            for v in self.list_ticket_views_for(user_id)
            if v.is_active and v.event.start_at >= now
        ]
        return upcoming[0] if upcoming else None

    def list_registration_views_for(self, user_id: str) -> list[DemoRegistrationView]:
        regs = self.db.query(Registration).filter(Registration.user_id == user_id).all()
        views: list[DemoRegistrationView] = []
        for reg in regs:
            ev = self.db.query(Event).filter(Event.id == reg.event_id).first()
            if ev is None:
                continue
            ticket = self.db.query(Ticket).filter(Ticket.registration_id == reg.id).first()
            views.append(
                DemoRegistrationView(
                    id=reg.id,
                    status=reg.status,
                    created_at=reg.registered_at,
                    event=self._to_event(ev),
                    ticket=self._join_ticket(ticket) if ticket else None,
                )
            )
        views.sort(key=lambda v: v.event.start_at)
        return views

    def list_registrations_for(self, user_id: str) -> list[DemoRegistration]:
        regs = self.db.query(Registration).filter(Registration.user_id == user_id).all()
        result: list[DemoRegistration] = []
        for reg in regs:
            ticket = self.db.query(Ticket).filter(Ticket.registration_id == reg.id).first()
            result.append(
                DemoRegistration(
                    id=reg.id,
                    user_id=reg.user_id,
                    event_id=reg.event_id,
                    status=reg.status,
                    created_at=reg.registered_at,
                    ticket_id=ticket.id if ticket else None,
                )
            )
        return result

    # Operator & Logs ----------------------------------------------

    def list_checkin_logs(self, limit: int | None = None) -> list[DemoCheckinLog]:
        q = self.db.query(CheckinLog).order_by(CheckinLog.created_at.desc())
        if limit:
            q = q.limit(limit)
        items: list[DemoCheckinLog] = []
        for log in q.all():
            ticket = self.db.query(Ticket).filter(Ticket.id == log.ticket_id).first()
            participant = self.db.query(User).filter(User.id == ticket.user_id).first() if ticket else None
            ev = self.db.query(Event).filter(Event.id == ticket.event_id).first() if ticket else None
            op = self.db.query(User).filter(User.id == log.operator_id).first()
            res_str = log.result.value if hasattr(log.result, "value") else str(log.result)
            items.append(
                DemoCheckinLog(
                    id=log.id,
                    participant=participant.name if participant else "Unknown",
                    event_title=ev.title if ev else "Event",
                    result=res_str,
                    reason=log.failure_reason or ("Identity matched" if res_str == "GRANTED" else "Verification denied"),
                    created_at=log.created_at,
                    operator=op.name if op else "Operator",
                    event_id=ev.id if ev else "",
                )
            )
        return items

    def operator_events(self, operator_id: Optional[str] = None) -> list[DemoEvent]:
        if operator_id:
            assigned_ids = [
                a.event_id
                for a in self.db.query(OperatorAssignment)
                .filter(OperatorAssignment.operator_id == operator_id)
                .all()
            ]
            if assigned_ids:
                rows = (
                    self.db.query(Event)
                    .filter(Event.id.in_(assigned_ids))
                    .order_by(Event.start_at.asc())
                    .all()
                )
                return [self._to_event(ev) for ev in rows]
        return self.list_events()

    def checkin_log_views(
        self,
        *,
        event_id: str | None = None,
        limit: int | None = None,
    ) -> list[DemoCheckinLogView]:
        logs = self.list_checkin_logs()
        if event_id:
            logs = [log for log in logs if log.event_id == event_id]
        views = [
            DemoCheckinLogView(
                id=log.id,
                participant=log.participant,
                result=log.result,
                reason=log.reason,
                created_at=log.created_at,
                operator=log.operator,
                event=self.get_event(log.event_id) if log.event_id else None,
            )
            for log in logs
        ]
        return views[:limit] if limit else views

    def checkin_summary(self, event_id: str | None = None) -> DemoCheckinSummary:
        logs = self.list_checkin_logs()
        if event_id:
            logs = [log for log in logs if log.event_id == event_id]
        granted = sum(1 for log in logs if log.result == "GRANTED")
        return DemoCheckinSummary(granted=granted, denied=len(logs) - granted)

    def pass_views_by_event(self) -> dict[str, list[DemoTicketView]]:
        """Every issued pass grouped by event, for the admin pass-code lists.

        ``DemoTicketView.code`` is the stored ``token_hash``: the same value the
        QR encodes and the check-in API accepts, so the admin panel and the gate
        agree on what a "pass code" is.
        """

        grouped: dict[str, list[DemoTicketView]] = {}
        for ticket in self.db.query(Ticket).order_by(Ticket.issued_at.asc()).all():
            view = self._join_ticket(ticket)
            if view is None:
                continue
            grouped.setdefault(ticket.event_id, []).append(view)

        for views in grouped.values():
            views.sort(key=lambda view: view.user.name)
        return grouped

    def ticket_view_by_code(self, code: str) -> DemoTicketView | None:
        needle = code.strip()
        if not needle:
            return None
        ticket = (
            self.db.query(Ticket)
            .filter((Ticket.token_hash == needle) | (Ticket.id == needle))
            .first()
        )
        if ticket is None:
            # Also match 8-character short code suffix
            all_tickets = self.db.query(Ticket).all()
            upper_needle = needle.upper()
            ticket = next(
                (t for t in all_tickets if t.token_hash[-8:].upper() == upper_needle),
                None,
            )
        return self._join_ticket(ticket) if ticket else None

    # Admin --------------------------------------------------------

    def upcoming_events(self, limit: int = 3) -> list[DemoEvent]:
        now = datetime.utcnow()
        rows = (
            self.db.query(Event)
            .filter(Event.start_at >= now)
            .order_by(Event.start_at.asc())
            .limit(limit)
            .all()
        )
        return [self._to_event(ev) for ev in rows]

    def events_with_registrations(self) -> list[DemoEvent]:
        event_ids = [row[0] for row in self.db.query(Registration.event_id).distinct().all()]
        if not event_ids:
            return []
        rows = (
            self.db.query(Event)
            .filter(Event.id.in_(event_ids))
            .order_by(Event.start_at.asc())
            .all()
        )
        return [self._to_event(ev) for ev in rows]

    def all_registration_views(
        self,
        *,
        event_id: str | None = None,
        status: str | None = None,
    ) -> list[DemoAdminRegistrationView]:
        q = self.db.query(Registration).order_by(Registration.registered_at.desc())
        if event_id:
            q = q.filter(Registration.event_id == event_id)
        if status:
            q = q.filter(Registration.status == status.strip().upper())

        views: list[DemoAdminRegistrationView] = []
        for reg in q.all():
            ev = self.db.query(Event).filter(Event.id == reg.event_id).first()
            usr = self.db.query(User).filter(User.id == reg.user_id).first()
            if ev is None or usr is None:
                continue
            ticket = self.db.query(Ticket).filter(Ticket.registration_id == reg.id).first()
            views.append(
                DemoAdminRegistrationView(
                    id=reg.id,
                    status=reg.status,
                    created_at=reg.registered_at,
                    user=self._to_user(usr),
                    event=self._to_event(ev),
                    ticket=self._join_ticket(ticket) if ticket else None,
                )
            )
        return views

    def admin_summary(self) -> DemoAdminSummary:
        events_count = self.db.query(Event).count()
        regs_count = self.db.query(Registration).count()
        confirmed = self.db.query(Registration).filter(Registration.status == "CONFIRMED").count()
        cancelled = self.db.query(Registration).filter(Registration.status == "CANCELLED").count()
        passes_count = self.db.query(Ticket).count()
        granted = (
            self.db.query(CheckinLog)
            .filter(CheckinLog.result == CheckinResult.GRANTED)
            .count()
        )
        return DemoAdminSummary(
            events=events_count,
            registrations=regs_count,
            confirmed=confirmed,
            cancelled=cancelled,
            passes=passes_count,
            granted_entries=granted,
        )

    def enrolled_profile_count(self) -> int:
        return (
            self.db.query(FaceProfile)
            .filter(FaceProfile.enrollment_status == EnrollmentStatus.COMPLETED)
            .count()
        )

    def participant_count(self) -> int:
        return self.db.query(User).filter(User.role == UserRole.PARTICIPANT).count()

    # Write helpers for web routes ---------------------------------

    def create_event(
        self,
        *,
        title: str,
        location: str,
        description: str,
        start_at: datetime,
        end_at: datetime,
        capacity: int,
    ) -> DemoEvent:
        ev = Event(
            title=title.strip(),
            location=location.strip(),
            description=description.strip(),
            start_at=start_at,
            end_at=end_at,
            registration_open_at=datetime.utcnow() - timedelta(days=1),
            registration_close_at=start_at,
            checkin_open_at=start_at - timedelta(hours=3),
            checkin_close_at=end_at,
            capacity=capacity,
            status="ACTIVE",
        )
        self.db.add(ev)
        self.db.commit()
        self.db.refresh(ev)
        return self._to_event(ev)

    def update_event(
        self,
        event_id: str,
        *,
        title: str,
        location: str,
        description: str,
        start_at: datetime,
        end_at: datetime,
        capacity: int,
    ) -> DemoEvent | None:
        ev = self.db.query(Event).filter(Event.id == event_id).first()
        if ev is None:
            return None

        confirmed = (
            self.db.query(Registration)
            .filter(Registration.event_id == event_id, Registration.status == "CONFIRMED")
            .count()
        )
        if capacity < confirmed:
            raise ValueError(
                f"Capacity cannot be lower than the {confirmed} confirmed registrations."
            )

        checkin_started = (
            self.db.query(CheckinLog)
            .join(Ticket, CheckinLog.ticket_id == Ticket.id)
            .filter(Ticket.event_id == event_id)
            .first()
            is not None
        )
        if checkin_started and (start_at != ev.start_at or end_at != ev.end_at):
            raise ValueError(
                "Check-in has already started for this event; the schedule can no longer be changed."
            )

        ev.title = title.strip()
        ev.location = location.strip()
        ev.description = description.strip()
        ev.capacity = capacity
        if not checkin_started:
            ev.start_at = start_at
            ev.end_at = end_at
            ev.registration_close_at = start_at
            ev.checkin_open_at = start_at - timedelta(hours=3)
            ev.checkin_close_at = end_at
        self.db.commit()
        self.db.refresh(ev)
        return self._to_event(ev)
