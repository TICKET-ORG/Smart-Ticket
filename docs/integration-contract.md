# Integration contract

This document is the hand-off seam between the frontend and the backend team.
It records the data each page expects and the endpoints the interactive modules
will call. Keep it updated when a page changes its context.

## Rules

1. Templates never import fixtures, ORM models, or services.
2. Page controllers return plain objects whose attribute names match the backend
   model fields. Add derived presentation fields as properties on the object.
3. The demo repository and the live repository must expose the same methods.
4. Mock endpoints live under `app/mock/` and are registered only when
   `DEMO_MODE=true`. Removing the registration is the only change required to
   switch to the real API.
5. A failed face verification must never mark a ticket as used.

## Identity

Pages read the signed session cookie that `/auth/login`, `/auth/register`, and
`/api/auth/login` set (`app/security/session.py`). `app/web/session.py` is the
only page-side reader:

- `resolve_identity(request, repository, workspace)` returns the session user
  when the cookie is valid, and only then enforces the workspace role:
  participant pages accept `participant`, operator pages accept `operator` and
  `admin`, admin pages accept `admin`.
- With no session, `DEMO_MODE=true` falls back to
  `repository.user_for_role(workspace)` so the interface can be reviewed without
  credentials. With `DEMO_MODE=false` the visitor is redirected to
  `/auth/login?next=…`.
- A signed-in user in the wrong workspace gets the designed 403 page.

The topbar renders the account and a sign-out button when a session exists, and
the role switcher only when there is none. The switcher is a preview control,
not an authorization boundary: it never writes a cookie.

Still to replace:

- `repository.user_for_role()` is now a fallback only; records stay fixture data
  until the database-backed repository lands.
- Replace `repository.operator_events()` with the operator's real assignment
  query. The demo constant `OPERATOR_EVENT_IDS` exists only to mimic that.
- Keep the demo strip only while `DEMO_MODE=true`; it is rendered from
  `base_app.html` and names the signed-in role when there is one.

## Page context

| Template | Context keys | Notes |
| --- | --- | --- |
| every page | `current_user`, `signed_in`, `dashboard_href`, `demo_mode` | Provided by `render()` from the session cookie; templates never read the cookie themselves |
| `public/landing.html` | `events`, `hero_event` | `events` is a curated list, not the next three by date |
| `public/events.html` | `events`, `categories`, `query`, `category`, `total_events` | Filtering is server-side; `total_events` is the unfiltered count |
| `public/event_details.html` | `event`, `related` | No ticket state yet; the CTA links to sign-in |
| `public/login.html` | `next`, `form_email`, `error` | `error` is set after a rejected POST; `next` only accepts local paths |
| `public/register.html` | `next`, `form_name`, `form_email`, `error` | Same shape; the account is created as a participant |
| `participant/dashboard.html` | `user`, `face_profile`, `sample_count`, `target_samples`, `tickets`, `active_ticket_count`, `registrations`, `next_ticket` | `next_ticket` is the soonest active pass for an event that has not started |
| `participant/enrollment.html` | `user`, `face_profile`, `sample_count`, `poses`, `target_samples`, `face_guide` | Poses are labels and instructions, not coordinates; `face_guide` is true only when the browser-side model asset exists |
| `participant/tickets.html` | `user`, `tickets` | Active passes first, then the most recent events |
| `participant/ticket_detail.html` | `user`, `ticket` | QR is fetched from `participant_ticket_qr`, never embedded as a data URI |
| `operator/dashboard.html` | `user`, `events`, `summary`, `recent_logs` | Only assigned events; `summary` counts the demo scan log |
| `operator/scanner.html` | `user`, `events`, `event`, `token`, `pass_view`, `lookup_failed`, `face_guide` | `pass_view` is a read-only lookup, never a check-in |
| `operator/history.html` | `user`, `events`, `event`, `logs`, `summary` | Filtering happens server-side through `?event=` |
| `admin/dashboard.html` | `user`, `summary`, `upcoming`, `recent_logs`, `enrolled_profiles`, `participant_count`, `event_count` | `summary` counts fixture records, not the aggregate seat numbers on the event cards |
| `admin/events.html` | `user`, `events`, `form`, `notice`, `enrolled_profiles` | `form` echoes the submitted values back; `notice` is set after a demo POST |
| `admin/registrations.html` | `user`, `events`, `event`, `status`, `rows`, `confirmed_count`, `cancelled_count`, `summary` | Filtering happens server-side through `?event=` and `?status=` |
| `cv_lab/index.html` | `pipeline_report` | Only after the backend returns real values |
| `cv_lab/experiments.html` | `report` | Rendered from `experiment_report.json` |

## Model fields

### Event

Backend: `id`, `title`, `description`, `location`, `start_at`, `end_at`,
`registration_open_at`, `registration_close_at`, `checkin_open_at`,
`checkin_close_at`, `capacity`, `status`, `created_at`.

Presentation-only fields currently on `DemoEvent`: `category`, `city`, `organizer`,
`accent`, `registered_count`, `date_short`, `date_long`, `time_short`, `initial`,
`capacity_pct`, `spots_left`, `is_sold_out`, `is_registration_open`, `schedule`,
`url`.

`registered_count` is a count of confirmed registrations; `accent`, `city`, and
`organizer` must be added to the event record or derived from a small
presentation map. Do not hard-code them in the template.

### Ticket

`id`, `event_id`, `registration_id`, `user_id`, `token_hash`, `status`,
`issued_at`, `used_at`. `status` is one of `ACTIVE`, `USED`, `CANCELLED`.

The demo fixture carries `code` (the raw token) so the pass sheet can show a
manual entry token and generate a QR. A real backend should expose the raw token
only at issuance, serve the QR from a ticket-scoped endpoint, and keep
`token_hash` as the stored value. `seat` is optional; when absent, hide the seat
row instead of inventing a value.

Presentation fields on the demo views: `DemoTicketView.short_code`, `is_active`,
`is_used`; `DemoRegistrationView.ticket_status` (falls back to `PENDING`).

### Face profile and registration

Backend `FaceProfile`: `id`, `user_id`, `enrollment_status`
(`PENDING`, `IN_PROGRESS`, `COMPLETED`, `FAILED`), `sample_count`, `updated_at`.
`FaceSample` rows stay server-side; never send descriptors or images to the
browser.

Backend `Registration`: `id`, `user_id`, `event_id`, `status`, `created_at`,
`ticket_id`. The dashboard joins it with the event and the ticket.

The admin roster uses `DemoAdminRegistrationView`, which joins the registration
to its holder, event, and pass. `DemoAdminSummary` carries the record counts the
overview renders (`events`, `registrations`, `confirmed`, `cancelled`, `passes`,
`granted_entries`, `cancelled_rate`). It deliberately does not reuse the
`registered_count` totals printed on the event cards: those are aggregate demo
numbers, and mixing them with row-level counts would make the two pages
disagree. Once the backend owns registrations, derive both from the same table.

### User

`id`, `name`, `email`, `role` (`participant`, `operator`, `admin`), plus
`face_profile` and enrollment state on participant pages.

### Check-in log

`ticket_id`, `operator_id`, `result` (`GRANTED`, `DENIED`), `failure_reason`,
`model_version_id`, `created_at`. The admin table joins ticket → event and user.

The demo log stores `participant`, `event_title`, `event_id`, `reason`, and
`operator` as display strings so the operator pages can render without a
session. `DemoCheckinLogView` is the joined shape pages use, and
`DemoCheckinSummary` carries `granted` / `denied` / `total` / `grant_rate`.

**These are hand-written sample records.** The reasons deliberately read
"Sample record · …" instead of a distance or threshold, because the frontend
must never imply that a verification ran. When the real log lands, replace the
strings with `failure_reason` and the model version id; do not add a fake
distance to the demo fixture.

## Interactive endpoints

| Module | Endpoint | Payload | Response |
| --- | --- | --- | --- |
| Auth | `POST /auth/login` | `email`, `password` form | Session cookie + redirect |
| Auth | `POST /auth/register` | `name`, `email`, `password` form | Session cookie + redirect |
| Auth | `GET /auth/logout` | — | Clears cookie |
| Participant | `GET /participant/tickets/{id}/qr.png` | — | PNG QR for the ticket token; `Cache-Control: no-store` |
| Enrollment | `POST /api/enrollment/sample` | `image_base64`, `pose_label` | Quality result, accepted flag |
| Enrollment | `POST /api/enrollment/complete` | `consent` | Success or rejection reason |
| Check-in | `POST /api/checkin/validate-qr` | `qr_token` | Ticket summary + session id + expiry |
| Check-in | `POST /api/checkin/verify-face` | `session_id`, `image_base64` | Verdict, distance, threshold, reason |
| CV lab | `POST /api/cv-lab/inspect` | `image_base64` | Visualization maps + ML decision |
| Admin | `POST /admin/events` | `title`, `location`, `description`, `start_at`, `end_at`, `capacity` | Redirect to `/admin/events` or re-render with field errors |
| Admin | `PATCH /admin/registrations/{id}` | `status` | Updated registration; requires an admin session |

All state-changing browser requests must carry the session cookie and, in
production, a CSRF token. The frontend will read the CSRF token from a meta tag
or a cookie set by the backend, not from a hard-coded value.

## JavaScript callers

| File | Depends on | Notes |
| --- | --- | --- |
| `js/core/nav.js` | DOM only | No backend |
| `js/core/app-shell.js` | DOM only | Mobile sidebar and role switcher |
| `js/pages/enrollment.js` | `navigator.mediaDevices` | Local capture only; no fetch, no descriptor. Replace the save handler when `/api/enrollment/*` exists |
| `js/pages/scanner.js` | `navigator.mediaDevices` | Camera preview only. Capture shows the "not connected" notice; wire it to `/api/checkin/verify-face` later |
| `js/core/api.js` (next) | `fetch`, session cookie | Central JSON/error handling |
| `js/modules/camera.js` (next) | `navigator.mediaDevices` | Releases tracks on unmount |
| `js/modules/scanner.js` (next) | `/api/checkin/*` | Two-stage wizard, countdown |
| `js/modules/cv-lab.js` (next) | `/api/cv-lab/inspect` | Never claims results without a response |

## Current wiring state

Identity is wired; data is not.

- `/auth/login`, `/auth/register`, and `/auth/logout` run against the real
  accounts table and set/clear the same signed cookie the JSON API uses.
  `/api/auth/me` returns the same user a page sees.
- Participant, operator, and admin pages resolve their user from that cookie.
  `DEMO_MODE=true` keeps a fixture fallback for anonymous previews; with it off,
  anonymous visitors are redirected to sign-in and wrong-role visitors get 403.
- Every workspace still reads `app/mock/repository.py` for records, so event,
  registration, pass, and scan content remains fixture data.
- The interactive endpoints under `/api/*` exist and are gated by
  `require_auth()` / `require_role()`, but no page calls them yet: enrollment
  saves locally and the scanner stops at its "not connected" notice.

Next: a database-backed repository behind `RepositoryDep`, then wiring
enrollment and check-in so verdicts come only from API responses. Until then,
do not let a page claim a result that only the API can produce.

## Error shape

Use a consistent JSON body for API failures:

```json
{
  "detail": "Face distance above threshold",
  "code": "FACE_MISMATCH",
  "attempt_id": "chk-…"
}
```

The UI shows `detail` to the operator, logs `code` for the audit trail, and
never exposes raw distances to participants.