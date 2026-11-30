# SmartTicket — Smart Event Ticketing Web

Frontend for a face-verified event ticketing system. A ticket is a single-use
QR pass, and entry requires a match between the pass owner and the face at the
gate.

The recognition pipeline (HOG descriptor, K-NN matching, PSO-tuned threshold)
runs on the Python backend. Accounts, sessions, and the JSON API are wired; the
workspace records still come from the demo repository while the database-backed
one is built.

> **Status — session wiring.** The application shell, design system, landing
> page, event catalog, event detail, account screens, component style guide,
> demo data repository, participant workspace (overview, face enrollment,
> passes), operator workspace (overview, gate scanner, scan history), and admin
> workspace (overview, events, registrations) are in place. Sign-in,
> registration, and sign-out now use real accounts and a signed session cookie;
> page records are still fixtures. The CV lab and research screens are next.

## Frontend scope

Identity is real; records are still sample data:

- Sign-in checks the password against the stored Argon2 hash and sets the same
  signed cookie the JSON API uses. Registration creates a participant account.
  Sign-out clears the cookie. Failed sign-in returns the form with an error and
  sets nothing.
- Participant, operator, and admin pages read the session. A signed-in user only
  reaches their own workspace; anyone else gets the designed 403 page. With
  `DEMO_MODE=false`, anonymous visitors are redirected to sign-in.
- With `DEMO_MODE=true`, an anonymous visitor still sees the fixture account for
  each workspace, and the topbar shows a role switcher instead of an account.
  That switcher is a preview control: it never writes a cookie.
- Registration buttons on event pages lead to sign-in. There is no booking
  transaction, and event, registration, pass, and scan records are fixtures.
- Face enrollment asks the browser for camera access and draws nine frames to a
  local canvas so the participant can see progress. Nothing is uploaded: the
  save button reports that the endpoint is not connected.
- Face recognition is not simulated anywhere. The operator scanner previews the
  camera and looks up a demo token, but it never produces a verdict: the face
  stage ends in an explicit "verification not connected" state and the pass is
  left untouched.
- Scan history is hand-written sample data, labelled as such on the page. It is
  not output from a model run.
- The admin event form validates in the browser, then re-renders with a demo
  notice. Nothing is written: the event list is the same before and after a
  submit.
- The admin registration roster is read-only sample data. Filters narrow the
  rows; no row can be confirmed, cancelled, or refunded from this build.

The endpoints in `docs/integration-contract.md` exist under `/api/*`. The pages
are wired to `/auth/*`; enrollment and check-in wiring comes next.

---

## Stack

- FastAPI + Jinja2 server-rendered pages
- HTML5, CSS3 custom properties, vanilla JavaScript ES modules
- No Node.js runtime and no build step
- Fonts vendored locally (Instrument Sans / Instrument Serif, OFL)
- SQLAlchemy + SQLite (MySQL-ready), Argon2 passwords, signed session cookies
- Demo records served from an in-memory repository until the database repository
  replaces it
- OpenCV / scikit-image / scikit-learn for the HOG, K-NN, and PSO pipeline

## Quickstart

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
./run.sh                           # Windows: .\run.ps1
```

Open <http://127.0.0.1:8000>.

Useful routes:

| Route | Purpose |
| --- | --- |
| `/` | Public landing page |
| `/events` | Event catalog with search and category filter |
| `/events/{id}` | Event detail with schedule and entry steps |
| `/auth/login` | Sign in against a stored account; `next` returns you to the page you asked for |
| `/auth/register` | Create a participant account and sign in |
| `/auth/logout` | Clear the session and return to sign-in |
| `/participant/dashboard` | Participant overview, next pass, enrollment state |
| `/participant/enrollment` | Guided nine-pose face capture (local only) |
| `/participant/tickets` | Every pass on the signed-in account |
| `/participant/tickets/{id}` | Pass sheet with QR and entry notes |
| `/participant/tickets/{id}/qr.png` | Server-rendered QR image for the pass |
| `/operator/dashboard` | Assigned venues, gate totals, latest scans |
| `/operator/scanner` | Two-stage gate check; camera preview only |
| `/operator/history` | Every recorded scan, filterable by venue |
| `/admin/dashboard` | Programme totals, next events, latest gate activity |
| `/admin/events` | Every event, capacity, and the create form (preview) |
| `/admin/registrations` | Registration roster, filterable by venue and status |
| `/dev/styleguide` | Design tokens and component catalogue |
| `/healthz` | Application health check |
| `/api/docs` | OpenAPI docs (development only) |

## Demo mode

`DEMO_MODE=true` (default) keeps two things available without credentials:

- Records come from `app/mock/repository.py`. Fixtures are shaped like the
  backend ORM models so templates do not need to change when the real
  repository replaces the demo one.
- An anonymous visitor to a workspace sees that workspace's fixture account, and
  the topbar offers the role switcher instead of an account menu.

With `DEMO_MODE=false` there is no fallback: workspaces require a session and
redirect to sign-in, and a signed-in user is limited to their own role. Seeded
accounts on a fresh database:

| Account | Password | Role |
| --- | --- | --- |
| `admin@smartticket.com` | `admin123` | Admin |
| `operator@smartticket.com` | `operator123` | Operator |

Register a participant from `/auth/register`, or through
`POST /api/auth/register`.

To move to live data, implement the same repository methods against the backend
and switch the dependency in `app/web/deps.py`. Do not scatter fixture imports
through routes or templates.

Copy `.env.example` to `.env` to override configuration.

## Project structure

```
app/
├── main.py                  # App factory, static mount, error handlers
├── config.py                # Environment settings
├── mock/                    # Temporary demo data layer
│   ├── fixtures.py
│   └── repository.py
├── web/
│   ├── deps.py              # Repository dependency (integration seam)
│   ├── session.py           # Session identity and workspace gating
│   ├── navigation.py        # Role labels, sidebar nav, role switcher
│   ├── enrollment.py        # Guided pose copy for the capture UI
│   ├── face_guide.py        # Whether the browser framing guide can load
│   ├── templating.py        # Jinja environment and render helper
│   └── routes/              # Page controllers
├── templates/
│   ├── base.html            # Public shell
│   ├── base_app.html        # Signed-in shell: sidebar, topbar, demo strip
│   ├── components/          # Navbar, footer, cards, app shell, icon macro
│   ├── public/              # Landing, catalog, event detail, account screens
│   ├── participant/         # Overview, enrollment, passes
│   ├── operator/            # Overview, gate scanner, scan history
│   ├── admin/               # Overview, events, registrations
│   ├── dev/                 # Style guide (development only)
│   └── errors/
└── static/
    ├── css/                 # tokens, base, layout, components, app shell, pages
    ├── js/                  # ES modules, no bundler (core/ and pages/)
    ├── images/              # Sprite, favicon, demo QR
    └── vendor/fonts/
docs/                        # Architecture, design system, integration notes
tests/                       # Smoke tests for page rendering
```

See [`docs/frontend-architecture.md`](docs/frontend-architecture.md),
[`docs/design-system.md`](docs/design-system.md), and
[`docs/integration-contract.md`](docs/integration-contract.md).

## Development workflow

Work happens on the personal branch `rachmad`, with Conventional Commits and a
pull request per coherent slice:

```bash
git checkout rachmad
git add <files>
git commit -m "feat(public): build landing page from design system"
git push -u origin rachmad
```

Keep commits scoped: scaffold, design system, page, docs. Avoid mixing template
rewrites with data-layer changes. The PR template includes a review checklist.

Current branch plan:

1. `rachmad` — foundation, design system, landing, style guide
2. Event catalog, event detail, and account screens
3. Participant dashboard, enrollment, tickets
4. Operator dashboard, gate scanner, scan history
5. Admin dashboard, events, registrations
6. CV lab and research screens
7. Polish, accessibility audit, integration

## Design direction

Editorial and event-poster inspired: warm paper, near-black ink, one vermilion
accent, hairlines instead of shadows, and a serif display face. Typographic
event covers replace stock photography. See the live catalogue at
`/dev/styleguide`.

## Privacy note

Do not commit real facial images, biometric features, model artifacts, or
secrets. The final pipeline runs server-side; the browser only captures frames
and displays verdicts.

## Credits

- Methodology reference: *Attendance System with Face Recognition Using K-Nearest
  Neighbor, Particle Swarm Optimization, and Histogram of Oriented Gradients*,
  JESSI Vol. 7 No. 4, 2026.
- Instrument Sans and Instrument Serif are licensed under the SIL Open Font
  License; license files are in `app/static/vendor/fonts/`.