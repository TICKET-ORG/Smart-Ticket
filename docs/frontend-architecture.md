# Frontend architecture

## Goal

Ship the interface for a face-verified ticketing system without inventing a
parallel backend. Pages are server-rendered by FastAPI and Jinja2, and the same
routes will later render live data from the application services.

## Layers

| Layer | Location | Responsibility |
| --- | --- | --- |
| Page controllers | `app/web/routes/` | Parse request, call the repository, choose a template and status code |
| View helpers | `app/web/templating.py` | Shared render context, date filters |
| Data dependency | `app/web/deps.py` | One seam that selects demo or live data |
| Demo data | `app/mock/` | Fixtures and an in-memory repository |
| Presentation | `app/templates/` | Semantic HTML and reusable macros |
| Behaviour | `app/static/js/` | Camera, forms, navigation; no framework |
| Visual system | `app/static/css/` | Tokens first, then layout, components, page overrides |

Controllers stay thin. Templates do not import fixtures, query data, or format
business logic. Formatting that is shared belongs in model properties (for
example `event.capacity_pct`) or in a presenter helper, not inline Jinja.

## Request flow

```
Browser
  └─ GET /
       └─ frontend.landing_page
            ├─ RepositoryDep → DemoRepository
            └─ render("public/landing.html", context)
                 └─ base.html → components → page blocks
```

## Application shell

Public pages extend `base.html`. Signed-in pages extend `base_app.html`, which
overrides the `shell` block and adds a paper sidebar, a sticky topbar, and the
accent demo strip. Sidebar items come from `app/web/navigation.py`; the role
switcher reads `DEMO_ROLES` and marks roles without routes as disabled so the
demo never links to a missing page.

The mobile sidebar is a small state machine in `core/app-shell.js`
(`data-sidebar-open` on the shell, scrim click and Escape close, focus returns
to the toggle). Page controllers pass `nav_role`, `page_title`, `page_kicker`,
and `active_page`; `templating.py` supplies empty defaults for public pages.

## Data contract

`DemoEvent`, `DemoTicket`, `DemoUser`, `DemoFaceProfile`, `DemoRegistration`, and
`DemoCheckinLog` mirror the field names used by the backend ORM. Ticket and
registration views (`DemoTicketView`, `DemoRegistrationView`) are the joined
shapes pages render; they mirror ORM relationships rather than duplicating
columns. Keep that invariant: if the backend adds `Event.slug`, add it to the
fixture too rather than renaming it in the template.

The repository currently exposes:

```python
list_events(limit=None)
featured_events(limit=3)
get_event(event_id)
list_categories()
search_events(query="", category="")
related_events(event_id, limit=3)
user_for_role(role)
get_user(user_id)
face_profile_for(user_id)
list_tickets_for(user_id)
ticket_by_id(ticket_id)
ticket_view(ticket_id)
ticket_view_by_code(code)
list_ticket_views_for(user_id)
next_ticket_for(user_id)
list_registrations_for(user_id)
list_registration_views_for(user_id)
operator_events()
list_checkin_logs(limit=None)
checkin_log_views(event_id=None, limit=None)
checkin_summary(event_id=None)
upcoming_events(limit=3)
events_with_registrations()
all_registration_views(event_id=None, status=None)
admin_summary()
enrolled_profile_count()
participant_count()
```

Add methods only when a page needs them. The live implementation should satisfy
the same signatures.

## Integration seam

`app/web/deps.py` is the only place that knows where data comes from:

```python
def get_repository() -> DemoRepository:
    return _demo_repository()
```

The database and JSON API layers are merged (`app/database`, `app/api`), so the
next step is a repository implementation that reads from the session's database
instead of the fixtures. Routes keep depending on `RepositoryDep`, and no
template or page function branches on `DEMO_MODE`.

Page identity no longer comes from the repository: `app/web/session.py` reads
the signed cookie and decides which workspace a visitor may open. The
repository only supplies records, plus the fixture account used as a preview
fallback while `DEMO_MODE=true`.

The interactive endpoints already exist under `/api/*` and are gated by
`require_auth()` / `require_role()`. The pages have not been wired to them yet:
the JavaScript callers are still the demo versions described below.

## Routes

Implemented (`frontend`, `events`, `auth`, `participant`, `operator`, `admin`
routers):

| Route | Notes |
| --- | --- |
| `/` | Landing page |
| `/events` | Catalog with `q` and `category` query params |
| `/events/{id}` | Detail; unknown ids fall through to the designed 404 |
| `/auth/login` | GET redirects a signed-in visitor to their workspace; POST checks the password |
| `/auth/register` | POST creates a participant account and signs it in |
| `/auth/logout` | POST clears the cookie and returns to sign-in |
| `/participant/dashboard` | Participant overview; session role `participant` |
| `/participant/enrollment` | Camera capture UI; frames never leave the page |
| `/participant/tickets` | Pass list for the signed-in participant |
| `/participant/tickets/{id}` | Pass sheet; other users' ids return 404 |
| `/participant/tickets/{id}/qr.png` | QR image generated from the pass token |
| `/operator/dashboard` | Assigned venues, gate totals, latest scans; `operator` or `admin` |
| `/operator/scanner` | Two-stage check; `token` and `event` query params |
| `/operator/history` | All scans; `event` query param filters by venue |
| `/admin/dashboard` | Programme totals, next events, latest gate activity; `admin` only |
| `/admin/events` | Event table plus the create form; POST re-renders with a notice |
| `/admin/registrations` | Roster with `event` and `status` query params |

Anonymous visitors to a workspace are redirected to `/auth/login?next=…` when
`DEMO_MODE=false`; a signed-in user in the wrong workspace gets the 403 page.
With `DEMO_MODE=true` an anonymous visitor still sees the fixture account so the
interface can be reviewed without credentials.

The scanner's `token` param is a read-only demo lookup, not a check-in: it never
consumes a pass and the face stage never produces a verdict.

Planned:

| Area | Planned routes |
| --- | --- |
| Admin | `/admin/operators`, `/admin/analytics`, `/admin/model` |
| Lab | `/cv-lab`, `/research/results` |
| Dev | `/dev/styleguide` (404 in production) |

## JavaScript

Use ES modules and `type="module"` scripts. Each module exports an `init…`
function and is imported from `app/static/js/app.js` or a page-level script.
Keep DOM queries scoped to the component; no global jQuery-style helpers.

Current modules: `core/nav.js` (public mobile menu), `core/app-shell.js`
(sidebar and role switcher), `pages/enrollment.js` (camera and pose capture),
`pages/scanner.js` (gate camera preview), and `modules/face-overlay.js`
(optional framing box, loaded lazily). Page modules are self-initializing
because they are loaded only by their own page.

Camera modules must handle permission denial, missing devices, and stream
cleanup. Never upload a frame silently: show the session state and the result.
The enrollment page draws frames to a local canvas, keeps them as data URLs in
the DOM, and stops tracks on `pagehide`. The scanner page never captures or
sends anything at all — its capture button only reveals the "not connected"
notice.

## CSS

Load order is fixed: `tokens.css`, `base.css`, `layout.css`, `components.css`,
then one optional page stylesheet. Page CSS may extend components but must not
redefine tokens. Use BEM-ish class names and data attributes for state.

## Testing

`pytest` smoke tests render every page, check the session gate, and touch the
main static assets. `tests/test_session.py` covers sign-in, sign-out, the
`next` redirect, the 403 workspace boundary, and registration; it runs against a
throwaway SQLite database through the `accounts` fixture in `tests/conftest.py`.
`tests/test_participant.py` covers the pass joins, the
unknown-ticket 404, and the PNG response. `tests/test_operator.py` covers the
venue filter, token lookup (including used and unknown tokens), the scan summary
counts, and the guarantee that a lookup never mutates a pass.
`tests/test_admin.py` covers the programme totals, the roster filters, the
unassigned-event and unknown-status fallbacks, and the guarantee that the event
form writes nothing. Add tests when a
route gains branching behaviour. Browser automation is reserved for the
enrollment and scanner flows, where a camera mock is required; both have been
checked with Chrome's fake media stream and must stay free of non-GET requests.

## Conventions

- Conventional Commits: `feat(scope): …`, `fix(scope): …`, `docs: …`,
  `chore: …`.
- One concern per commit; keep the demo data layer separate from UI commits.
- No biometric assets or secrets in git.
- Every new page needs an empty state, an error state, and a mobile check.