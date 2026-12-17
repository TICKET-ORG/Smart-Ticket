from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.mock.repository import DemoRepository
from tests.helpers import assert_no_session_cookie, csrf_token, post_form

client = TestClient(app)


def test_admin_dashboard_renders_programme_totals() -> None:
    response = client.get("/admin/dashboard")

    assert response.status_code == 200
    assert "The whole programme, in one place." in response.text
    assert "Records on file" in response.text
    assert "Latest gate activity" in response.text
    assert "Sample history · not produced by a live scan" in response.text
    assert_no_session_cookie(response)


def test_admin_dashboard_links_only_to_implemented_pages() -> None:
    response = client.get("/admin/dashboard")

    assert 'href="/admin/events#new-event"' in response.text
    assert 'href="/admin/registrations"' in response.text
    assert "/cv-lab" not in response.text


def test_admin_events_lists_every_event() -> None:
    response = client.get("/admin/events")

    assert response.status_code == 200
    assert "The programme." in response.text
    assert "Pasar Kreatif Minggu Pagi" in response.text
    assert "Konser Filharmoni Nusantara" in response.text
    assert response.text.count('class="row-title"') >= 6


def test_admin_events_form_is_presentation_only() -> None:
    repository = DemoRepository()
    before = len(repository.list_events())

    response = post_form(
        client,
        "/admin/events",
        {
            "title": "Test Event",
            "location": "Somewhere",
            "description": "A description",
            "start_at": "2026-12-01T19:00",
            "end_at": "2026-12-01T22:00",
            "capacity": "250",
        },
        token=csrf_token(client, "/admin/events"),
    )

    assert response.status_code == 200
    assert "Nothing was saved and no event was created." in response.text
    assert 'value="Test Event"' in response.text
    assert 'value="Somewhere"' in response.text
    assert 'value="250"' in response.text
    assert "Test Event" not in client.get("/admin/events").text
    assert len(repository.list_events()) == before


def test_admin_registrations_lists_every_row() -> None:
    response = client.get("/admin/registrations")

    assert response.status_code == 200
    assert "Who is coming." in response.text
    assert "Sample records · no registration was created here" in response.text
    assert response.text.count('class="row-sub"') >= 16


def _table_body(html: str) -> str:
    """Only the rows, so filter chips and headings do not affect assertions."""

    start = html.index("<tbody>")
    return html[start : html.index("</tbody>", start)]


def test_admin_registrations_filters_by_event() -> None:
    response = client.get("/admin/registrations", params={"event": "evt-malam-puisi"})
    body = _table_body(response.text)

    assert response.status_code == 200
    assert "Malam Puisi: Suara dari Tepi" in body
    assert "Konser Filharmoni Nusantara" not in body
    assert body.count("<tr>") == 3


def test_admin_registrations_filters_by_status() -> None:
    response = client.get("/admin/registrations", params={"status": "cancelled"})

    assert response.status_code == 200
    assert "Raka Pratama" in response.text
    assert "Bimo Saputra" in response.text
    assert "badge--success" not in response.text


def test_admin_registrations_falls_back_for_unassigned_event() -> None:
    response = client.get("/admin/registrations", params={"event": "evt-pasar-kreatif"})

    assert response.status_code == 200
    assert "Alya Prameswari" in response.text
    assert "All venues" in response.text


def test_admin_registrations_ignores_unknown_status() -> None:
    filtered = client.get("/admin/registrations", params={"status": "BOGUS"})
    unfiltered = client.get("/admin/registrations")

    assert filtered.status_code == 200
    assert filtered.text.count("<tr>") == unfiltered.text.count("<tr>")
    assert "Any status" in filtered.text


def test_admin_routes_require_a_session(monkeypatch) -> None:
    monkeypatch.setattr(settings, "demo_mode", False)

    for path in ("/admin/dashboard", "/admin/events", "/admin/registrations"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 303, path
        assert response.headers["location"].startswith("/auth/login?next="), path


def test_repository_admin_summary_counts_records() -> None:
    summary = DemoRepository().admin_summary()

    assert summary.events == 6
    assert summary.registrations == 16
    assert summary.confirmed == 14
    assert summary.cancelled == 2
    assert summary.passes == 7
    assert summary.granted_entries == 3
    assert summary.cancelled_rate == 12


def test_repository_admin_registration_views_join_holder_and_pass() -> None:
    repository = DemoRepository()
    views = repository.all_registration_views()

    assert len(views) == 16
    assert all(view.user.role == "participant" for view in views)
    assert all(view.event is not None for view in views)
    assert [view.created_at for view in views] == sorted(
        (view.created_at for view in views), reverse=True
    )

    confirmed = repository.all_registration_views(status="confirmed")
    assert len(confirmed) == 14
    assert all(view.status == "CONFIRMED" for view in confirmed)

    assert repository.all_registration_views(event_id="evt-nada-timur") != []
    assert repository.all_registration_views(event_id="evt-pasar-kreatif") == []


def test_repository_admin_programme_helpers() -> None:
    repository = DemoRepository()

    upcoming = repository.upcoming_events(limit=3)
    assert len(upcoming) == 3
    assert [event.start_at for event in upcoming] == sorted(event.start_at for event in upcoming)

    filterable = repository.events_with_registrations()
    assert "evt-pasar-kreatif" not in {event.id for event in filterable}
    assert len(filterable) == 5

    assert repository.participant_count() == 8
    assert repository.enrolled_profile_count() == 3


def test_expanded_fixtures_keep_the_demo_participant_intact() -> None:
    repository = DemoRepository()

    tickets = repository.list_ticket_views_for("usr-participant")
    assert [ticket.id for ticket in tickets] == [
        "tkt-senja-kala",
        "tkt-ruang-reka",
        "tkt-nada-timur",
    ]
    assert repository.face_profile_for("usr-participant").sample_count == 9


def test_admin_registrations_show_pass_codes() -> None:
    response = client.get("/admin/registrations")

    assert response.status_code == 200
    assert "Pass code" in response.text
    assert 'class="pass-code__value"' in response.text
    assert 'data-copy-code="ST-2026-4F8K-91QD"' in response.text
    # The short code is the manual entry token the gate accepts.
    assert ">F8K-91QD</code>" in response.text


def test_admin_events_list_pass_codes_per_event() -> None:
    response = client.get("/admin/events")

    assert response.status_code == 200
    assert "Pass codes" in response.text
    assert "pass-codes__list" in response.text
    assert "ST-2026-4F8K-91QD" in response.text
    assert "No passes issued" in response.text


def _sign_in_admin(client: TestClient) -> None:
    token = csrf_token(client, "/auth/login")
    response = client.post(
        "/auth/login",
        data={"email": "sari@example.com", "password": "secret123", "csrf_token": token},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/dashboard"


def _event_form(**overrides: str) -> dict[str, str]:
    payload = {
        "title": "Test Event",
        "location": "Somewhere",
        "description": "A description",
        "start_at": "2026-12-01T19:00",
        "end_at": "2026-12-01T22:00",
        "capacity": "250",
    }
    payload.update(overrides)
    return payload


def test_admin_can_edit_an_event(accounts, monkeypatch) -> None:
    from app.domain.models import Event, Registration, User

    monkeypatch.setattr(settings, "demo_mode", False)
    admin = TestClient(app)
    _sign_in_admin(admin)

    token = csrf_token(admin, "/admin/events")
    created = admin.post(
        "/admin/events",
        data={**_event_form(), "csrf_token": token},
        follow_redirects=False,
    )
    assert created.status_code == 303

    db = accounts["session_factory"]()
    try:
        event = db.query(Event).filter(Event.title == "Test Event").one()
        event_id = event.id
    finally:
        db.close()

    form_page = admin.get(f"/admin/events/{event_id}/edit")
    assert form_page.status_code == 200
    assert 'value="Test Event"' in form_page.text
    assert f'action="/admin/events/{event_id}#new-event"' in form_page.text

    updated = admin.post(
        f"/admin/events/{event_id}",
        data={**_event_form(title="Edited Event", capacity="300"), "csrf_token": token},
        follow_redirects=False,
    )
    assert updated.status_code == 303
    assert updated.headers["location"] == "/admin/events"

    db = accounts["session_factory"]()
    try:
        event = db.query(Event).filter(Event.id == event_id).one()
        assert event.title == "Edited Event"
        assert event.capacity == 300
        assert event.checkin_open_at == event.start_at.replace(hour=16)

        # Two confirmed registrations: capacity below that must be rejected.
        users = db.query(User).filter(User.email.in_(["alya@example.com", "raka@example.com"])).all()
        for user in users:
            db.add(Registration(event_id=event_id, user_id=user.id, status="CONFIRMED"))
        db.commit()
    finally:
        db.close()

    rejected = admin.post(
        f"/admin/events/{event_id}",
        data={**_event_form(title="Edited Event", capacity="1"), "csrf_token": token},
    )
    assert rejected.status_code == 400
    assert "Capacity cannot be lower than the 2 confirmed registrations." in rejected.text
