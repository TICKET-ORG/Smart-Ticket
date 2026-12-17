# SmartTicket — Smart Event Ticketing Web

Face-verified event ticketing. One ticket is a single-use QR pass, and entry
requires the face at the gate to match the enrolled owner of that pass.

Stack: FastAPI + Jinja2 server-rendered pages, vanilla JS (ES modules, no build
step), SQLAlchemy (SQLite by default, MySQL-ready), Argon2 passwords, signed
session cookie, OpenCV / MediaPipe / scikit-learn for the HOG, KNN, and PSO
pipeline.

## Flow

1. **Register & sign in** — `/auth/register` or `/auth/login`
   (`POST /auth/login`). Participant, operator, and admin each have their own
   workspace; opening another role's workspace returns the 403 page.
2. **Register for an event** — `/events/{id}` → `POST /events/{id}/register`
   creates a `Registration` (CONFIRMED, capacity-checked). If the participant
   is already enrolled, the ticket is issued immediately; otherwise they are
   sent to `/participant/enrollment`.
3. **Face enrollment** — `/participant/enrollment` captures guided poses and
   posts each frame to `POST /api/enrollment/sample`. The server detects the
   face (BlazeFace TFLite, Haar fallback), checks quality (blur, brightness,
   position, single face), crops the ROI, preprocesses to 128×128 grayscale,
   extracts the 8,100-d HOG vector, saves the ROI photo to
   `storage/private_faces/`, and appends the vector to
   `storage/features/gallery.npz`.
   `POST /api/enrollment/complete` requires consent and **at least 3 samples**
   (the UI guides nine poses), marks the profile COMPLETED, and issues tickets
   for the participant's pending registrations. A ticket is never issued before
   enrollment is complete (`app/services/ticket_service.py`).
4. **Gate check-in (two stages)** — `/operator/scanner`:
   - `POST /api/checkin/validate-qr` checks the ticket (active, correct event,
     event not cancelled, inside the event's check-in window, registration
     CONFIRMED, holder enrolled) and opens a 3-minute check-in session.
   - `POST /api/checkin/verify-face` runs the same detection → preprocessing →
     HOG pipeline on the live frame, compares it with the gallery via KNN
     (Euclidean distance to the claimed owner) and the active threshold, and
     marks the ticket USED atomically on a match. A mismatch is logged as
     DENIED and leaves the ticket ACTIVE for a retry. Gate frames are never
     written to disk.
5. **Admin** — `/admin/dashboard`, `/admin/events` (create/edit events with
   capacity and check-in window), `/admin/registrations`,
   `POST /api/admin/calibrate-pso` (splits the gallery 70/30 and runs PSO to
   store `k` and `threshold` in `storage/model_artifacts/active_model.json`),
   `/api/cv-lab/*` (inspect pipeline stages on one image).

PSO is offline calibration, not a per-request step. Without an active model
file the pipeline falls back to `KNN_DEFAULT_K` and `RECOGNITION_THRESHOLD`
from `.env` (3 and 0.68).

## Quickstart

```bash
python -m venv .venv
# Windows: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
./run.sh            # Windows: .\run.ps1  ->  http://127.0.0.1:8000
```

Copy `.env.example` to `.env` to override settings. The database and storage
folders are created on first start; seeded accounts:

| Account | Password | Role |
| --- | --- | --- |
| `admin@smartticket.com` | `admin123` | Admin |
| `operator@smartticket.com` | `operator123` | Operator |

Register a participant from `/auth/register`.

## Routes

| Route | Purpose |
| --- | --- |
| `/` | Public landing page |
| `/events` | Event catalog with search and category filter |
| `/events/{id}` | Event detail and register action |
| `/auth/login`, `/auth/register`, `/auth/logout` | Account screens |
| `/participant/dashboard` | Overview, enrollment state, next pass |
| `/participant/enrollment` | Guided face capture (posts samples to the API) |
| `/participant/tickets`, `/tickets/{id}`, `/tickets/{id}/qr.png` | Passes and QR image |
| `/operator/dashboard` | Venues, gate totals, latest scans |
| `/operator/scanner` | Two-stage QR + face verification |
| `/operator/history` | Recorded scans, filterable by event |
| `/admin/dashboard` | Totals, upcoming events, recent gate activity |
| `/admin/events`, `/admin/events/{id}/edit` | Event list and create/edit form |
| `/admin/registrations` | Registration roster, filterable |
| `/dev/styleguide` | Design tokens and components |
| `/api/*` | JSON API: auth, events, enrollment, checkin, admin, cv-lab |
| `/healthz`, `/api/docs` | Health check and OpenAPI (dev) |

## Demo mode

`DEMO_MODE=true` serves workspace pages from an in-memory fixture repository
(`app/mock/`) and lets anonymous visitors preview each workspace with a role
switcher (never writes a session). `DEMO_MODE=false` (the committed `.env`)
uses the database repository and has no fallback: workspaces require a session
and a signed-in user only reaches their own role's pages.

## Project structure

```
app/
├── main.py              # App factory, static mount, security headers, error handlers
├── config.py            # Settings from environment / .env
├── biometrics/          # ML pipeline: s1 detection, s2 preprocessing, s3 HOG,
│                        #   s4 gallery + KNN, s5 PSO + model artifacts, pipeline.py
├── domain/              # SQLAlchemy models, schemas, database, security helpers
├── services/            # auth, enrollment, ticket, check-in, repositories
├── routes/pages/        # HTML routes (public, auth, participant, operator, admin)
├── routes/api/          # JSON endpoints (auth, events, enrollment, checkin, admin, cv-lab)
├── web/                 # Session gating, navigation/shell context, templating, deps
├── mock/                # Demo fixtures and in-memory repository
├── research/            # Experiment runner, results, and the HOG/KNN/PSO notebook
├── templates/           # Jinja2 pages and components
└── static/              # CSS, JS modules, vendored fonts/jsQR, BlazeFace model
docs/                    # Pipeline walkthrough, diagram, design system, integration contract
tests/                   # Pytest suite (pages, auth, roles, check-in window, CSRF)
storage/                 # Runtime data: SQLite DB, private faces, gallery, model artifacts
```

The ML walkthrough lives in `app/research/notebooks/01_hog_knn_pso_experiment.ipynb`
(Part A enrollment, Part B gate verification) and the rendered pipeline diagram
in `docs/pipeline-diagram.html` / `docs/pipeline-diagram.png`.

## Tests

```bash
python -m pytest -q
```

## Privacy note

Do not commit real facial images, biometric features, model artifacts, or
secrets — `storage/` runtime data and `.env` are ignored. The browser captures
frames and displays verdicts; face handling and matching run server-side.

## Credits

- Methodology reference: Hardjianto, M., Aryasanti, A., & Hayati, P. (2026).
  *Attendance System with Face Recognition Using K-Nearest Neighbor, Particle
  Swarm Optimization, and Histogram of Oriented Gradients*, JESSI 7(4), 50-66.
- Instrument Sans and Instrument Serif are licensed under the SIL Open Font
  License; license files are in `app/static/vendor/fonts/`.
