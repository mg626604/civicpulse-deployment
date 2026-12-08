# CivicPulse — Phase 1

Phase 1 connects an existing pothole-detection mobile app to a FastAPI service, PostgreSQL, private image-file storage, and an authenticated React operations website.

## What exists in this workspace

- **React admin site:** protected login, live report dashboard, report filtering/details, authenticated original and worker-proof images, resolution GPS/time and match verification, Leaflet/OpenStreetMap map markers, and status management.
- **FastAPI backend:** authenticated multipart mobile report ingestion, JPEG/PNG/WebP validation, GPS/detection metadata validation, PostgreSQL persistence, private image-file storage, role-protected admin/worker APIs, and citizen receipt-authorized status/proof access.
- **PostgreSQL model:** `pothole_reports` with required metadata, bounds/confidence constraints, unique device report IDs, and status/location indexes; `admin_users` stores Argon2id password hashes.
- **Security behavior:** mobile upload uses a server-configured bearer token (not a caller-supplied identity); admin routes and images require a valid admin session. Admin accounts are created only with a backend CLI; no public registration exists.
- **Replacement Flutter client:** [`mobile_replacement`](./mobile_replacement/README.md) is a separate camera-only app that reuses the TFLite model extracted from the supplied APK and submits captures to the FastAPI endpoint. It is not the original signed APK or recovered original Flutter source; the original APK is unchanged.

For teammate onboarding, local setup, validation commands, and collaboration guidance, see [`CONTRIBUTING.md`](./CONTRIBUTING.md).

## Requirements

- Node.js 20+ and npm.
- Python 3.11+.
- Docker Desktop with Docker Compose (recommended for local PostgreSQL), or an existing PostgreSQL 14+ server.

## Configure and start PostgreSQL + API

In PowerShell:

```powershell
cd E:\srp\backend
Copy-Item .env.example .env
```

Edit `backend\.env`. Set a local database password and generate two separate high-entropy secrets (for example with a trusted password manager): `JWT_SECRET` and `MOBILE_API_TOKEN`. Do not reuse the example values or commit `.env`. Docker Compose connects the API to the `db` service; the `DATABASE_URL` host for direct local Python runs should be `localhost`. Leave `ADMIN_COOKIE_SECURE=false` only for local HTTP development; set it to `true` behind HTTPS in production. Add the deployed admin website origin to `ALLOWED_ORIGINS` as a comma-separated list.

Start the database and API:

```powershell
docker compose up --build
```

Compose starts PostgreSQL on port `5432`, the FastAPI service on port `8000`, and persistent database/image volumes. The API creates its tables at startup. Swagger documentation is available at `http://localhost:8000/docs`; health check: `http://localhost:8000/api/health`.

### Temporary local run without Docker

If Docker Desktop is not installed, use the development-only SQLite database to run the API and website locally:

```powershell
cd E:\srp\backend
.\run-local-sqlite.ps1
```

In another terminal, start the website as described below. The SQLite database is saved in `backend\civicpulse-dev.db`; this mode is for local testing only and does not satisfy the PostgreSQL deployment requirement. The admin account and reports in this SQLite file are separate from any later PostgreSQL database.

To run the API without Compose, create a Python virtual environment, install dependencies, configure `.env` to point to a running PostgreSQL server, then run from `backend`:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

The database URL uses SQLAlchemy's psycopg v3 driver, for example:

```text
postgresql+psycopg://user:password@localhost:5432/civicpulse
```

### Create the first admin

In a second terminal:

```powershell
cd E:\srp\backend
python -m app.seed_admin --email admin@local.com
```

The command prompts for the password twice, requires at least 12 characters, and stores an Argon2id hash. It creates or resets that admin account. Run it in the API container if using Compose:

```powershell
docker compose exec api python -m app.seed_admin --email admin@local.com
```

### Database migrations

The development API initializes the current schema with SQLAlchemy `create_all`. This creates missing tables and indexes but is **not** a versioned production migration system and does not alter existing tables. Before a production upgrade that changes the schema, add and review a versioned migration (Alembic is recommended), take a database backup, and apply the migration explicitly. Do not rely on `create_all` to evolve a production database.

## Run the admin website

In another PowerShell terminal:

```powershell
cd E:\srp
npm install
npm run dev
```

Open the Vite URL (normally `http://localhost:5173`). In development, Vite proxies `/api` requests to `http://127.0.0.1:8000`; the website and API therefore use same-origin HttpOnly admin cookies. For production, serve both behind one HTTPS origin/reverse proxy and route `/api` to FastAPI. If hosting on separate origins, configure exact CORS origins, credentials, and appropriate secure cookie/CSRF protections; do not enable wildcard credentialed CORS.

Run the production frontend build:

```powershell
npm run build
```

## Deploy across networks with Render

The repository includes [render.yaml](render.yaml) and a combined Docker deployment. One public HTTPS service hosts both the React website and FastAPI API, while Render PostgreSQL stores reports and a Render persistent disk stores uploaded images.

1. Push this repository to GitHub.
2. In Render, select **New > Blueprint** and connect the repository.
3. Set `ADMIN_INITIAL_EMAIL` to `admin@local.com` and `ADMIN_INITIAL_PASSWORD` to the deployment password supplied separately.
4. Deploy the Blueprint. Render generates the JWT and mobile API secrets automatically.
5. Open the generated `https://...onrender.com` website and sign in.

For the Flutter app, rebuild it with the generated HTTPS API URL and the Render `MOBILE_API_TOKEN` value:

```powershell
flutter build apk --release `
  --dart-define=CIVICPULSE_API_BASE_URL=https://your-civicpulse-service.onrender.com `
  --dart-define=CIVICPULSE_MOBILE_TOKEN=your-render-mobile-api-token
```

Do not use `localhost` or the PC's LAN address in a deployed app.

## Field-worker completion workflow

The Android app includes a **Field worker** mode. After the admin assigns a report to a worker through `/api/admin/reports/{report_id}/assignment`, the worker signs in and sees only assigned open tickets.

To close a ticket, the worker must:

1. Stand within the configured completion radius of the original report coordinate.
2. Capture a fresh JPEG, PNG, or WebP from the road camera.
3. Upload the proof photo with the worker's live GPS position.

The backend rejects the completion when the Haversine distance exceeds `WORKER_RESOLUTION_RADIUS_M` (default `25` m). GPS uncertainty can expand the threshold, but is capped at 50 m; worker GPS accuracy worse than 50 m is rejected. The operator sees the proof photo, resolution coordinates, GPS accuracy, capture time, measured distance, and allowed radius. Admins cannot mark a report resolved without a worker proof photo. These evidence fields are synchronized with the report.

## Citizen report receipt and status checking

Each mobile submission includes a client-generated 256-bit random receipt code. The backend stores only its SHA-256 hash alongside the report and returns the raw code once in the upload receipt; retries must reuse the same code. The replacement app displays the ticket number and receipt code after a successful upload. Citizens can open `/check` on the CivicPulse website and enter both values to check the latest `Submitted`, `In Progress`, or `Resolved` status and view the worker proof photo after resolution.

Citizens can use the **Track a submitted report** link on the website's front page, or open `/check` directly; this public page does not require an account login. The citizen APIs require the private code as a bearer token and do not provide report listings, original report images, GPS coordinates, worker identities, or admin/worker access:

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/api/citizen/reports/{report_id}` | Verify a report/code pair and return citizen-safe status and resolution-photo availability |
| `GET` | `/api/citizen/reports/{report_id}/resolution-image` | Stream the proof photo after verifying the same receipt code |

Keep the receipt code private; anyone with both the ticket number and code can view that report’s citizen status and proof photo. It is not an administrator or worker credential. Existing reports migrated from older deployments have no receipt hash and therefore cannot be checked with this flow; new reports receive codes. The API startup adds nullable receipt/location-match columns to existing databases, while production deployments should still use a reviewed versioned migration.

For deployment, configure `WORKER_INITIAL_EMAIL` and `WORKER_INITIAL_PASSWORD`. Both are reset on startup when set, and the password must contain at least 12 characters.

## Bidirectional local/deployed synchronization

Both databases must use the same `SYNC_SECRET` value. The local value is in `backend/.env`; the deployed value is configured as a Fly.io or Render secret.

From the repository root, run:

```powershell
cd E:\srp\backend
$env:CIVICPULSE_SYNC_KEY=(Select-String -Path .env -Pattern '^SYNC_SECRET=(.*)$').Matches[0].Groups[1].Value
python sync_civicpulse.py
```

The command exports both environments, merges workers and reports by ID or email, keeps the newest report by `updated_at`, transfers original and resolution photos, then imports the merged snapshot into both databases. Run it after local and deployed changes whenever you need them aligned. It is intentionally explicit rather than automatic.

## Mobile API contract

The replacement Flutter app at `mobile_replacement` performs camera-only capture and on-device inference using the model extracted from the supplied APK. It submits only after a new capture reaches its **70%** minimum; the backend independently rejects confidence below `0.7`. It has no gallery picker. The API does not accept a client-supplied user identity; it authenticates the app deployment with a bearer credential from `MOBILE_API_TOKEN`.

### `POST /api/mobile/reports`

Send `multipart/form-data` with these fields:

| Field | Type | Constraints |
|---|---|---|
| `image` | file | JPEG, PNG, or WebP; maximum `MAX_IMAGE_BYTES` (default 10 MiB); bytes must match declared type |
| `latitude` | decimal | `-90` through `90` |
| `longitude` | decimal | `-180` through `180` |
| `gps_accuracy` | decimal | metres; `0` through `10000` |
| `captured_at` | ISO 8601 timestamp | Timezone is required; future timestamps rejected |
| `detection_confidence` | decimal | Normalized `0.0`–`1.0`; must be at least `0.7` |
| `detection_model` | string | Non-empty, maximum 120 characters |
| `device_report_id` | string | Stable per capture, maximum 100 characters; identical retries with the same receipt code return the existing report, conflicting reuse returns HTTP 409 |
| `receipt_token` | string | Required; 64 hexadecimal characters generated from 32 cryptographically secure random bytes; reuse unchanged when retrying the same capture |

Headers:

```text
Authorization: Bearer <MOBILE_API_TOKEN>
```

Successful HTTP 201 response:

```json
{
  "report_id": "server-generated-uuid",
  "latitude": 10.0159,
  "longitude": 76.3419,
  "gps_accuracy": 5.5,
  "status": "Submitted",
  "upload_result": "uploaded",
  "citizen_token": "private-32-byte-hex-receipt-code"
}
```

`receipt_token` is the request field; `citizen_token` in the response contains the same private code. A client must retain and reuse it when retrying the same device report ID. The server persists only a SHA-256 hash; citizen status and proof-image requests send the code in `Authorization: Bearer <receipt_token>`, never in a URL.

The report's image is stored as a generated filename under `IMAGE_STORAGE_DIR`, separate from PostgreSQL. Never use a client-supplied filename as a storage path.

### Mobile network setup

- **Android emulator:** the replacement app defaults to `http://10.0.2.2:8000`, the emulator's host-computer address.
- **Physical Android phone:** configure the replacement app with the computer's LAN IP (for example `http://192.168.1.20:8000`), allow inbound TCP port 8000 in the computer firewall, and ensure both devices are on the same network. Do not use `localhost` from a phone.
- **Run/configure the app:** see [`mobile_replacement/README.md`](./mobile_replacement/README.md) for Flutter commands, build variables, GPS threshold, and the development token setup. Debug builds allow local HTTP; production must use HTTPS. Do not ship the shared development bearer token in a public app.

The supplied `CivicPulseLocal.apk` was inspected without running it. It is package `com.civicpulse.civic_pulse` (version `1.0.0`, target SDK 36) and includes Flutter AOT libraries, `assets/models/best.tflite`, camera/internet/fine-location permissions, and compiled symbols including `FirebaseReportService` and `uploadPotholeReport`. The APK does **not** contain the Dart project or a visible Firebase project configuration resource. Binary symbols cannot establish whether the Firebase report flow succeeds at runtime. The app also uses Android's default cleartext policy, so a phone build should use HTTPS for API requests.

An APK is a compiled, signed deliverable; it is not the editable Flutter project. The new client is therefore a separate replacement based on the extracted TFLite model. It has a different package ID (`com.civicpulse.civicpulse_mobile`) and installs alongside rather than upgrading the original package. Its confidence-output interpretation and end-to-end GPS/API behavior still require verification on a physical Android device.

For production, do not treat a shared bearer string embedded in an APK as a secret: APK contents can be inspected. Replace the development mobile token with a suitable app/device attestation and credential strategy (for example, Firebase App Check backed by Play Integrity, with backend verification) before shipping real upload credentials.

## Admin API

All report/admin APIs below require the HttpOnly JWT cookie established by login. `Authorization: Bearer <JWT>` is also accepted for non-browser admin clients. There is no anonymous report listing or image access.

| Method | Endpoint | Purpose |
|---|---|---|
| `POST` | `/api/admin/auth/login` | Verify admin email/password; set HttpOnly, SameSite=Strict JWT cookie |
| `GET` | `/api/admin/auth/me` | Validate the current admin session |
| `POST` | `/api/admin/auth/logout` | Clear the browser session cookie |
| `GET` | `/api/admin/dashboard` | Return total, submitted, in-progress, and resolved counts |
| `GET` | `/api/reports?status=Submitted&search=<id>` | List reports newest first; optional status and report-ID filters |
| `GET` | `/api/reports/{report_id}` | Get report metadata |
| `GET` | `/api/reports/{report_id}/image` | Stream the stored original image |
| `PATCH` | `/api/admin/reports/{report_id}/status` | Persist status; resolution requires a worker's location-verified proof |
| `POST` | `/api/mobile/reports` | Authenticated app submission |
| `GET` | `/api/citizen/reports/{report_id}` | Receipt-code-protected citizen status |
| `GET` | `/api/citizen/reports/{report_id}/resolution-image` | Receipt-code-protected worker proof image |

## Tests

Backend API tests use in-memory SQLite to verify validation and request flows; they do not prove a PostgreSQL service or physical phone is operational. Flutter unit tests verify detector output handling and confidence thresholds; they do not prove model parity on a phone.

```powershell
cd E:\srp\backend
pip install -r requirements.txt pytest
python -m pytest -q
```

Build frontend:

```powershell
cd E:\srp
npm run build
```

## Phase 1 acceptance status

Implemented in code: backend report ingestion and validation, image storage/serving, PostgreSQL model and constraints, mobile bearer authentication, admin JWT cookie authentication, login/logout, protected report/dashboard/image APIs, React API integration, automatic 15-second refresh, real saved-coordinate map markers, report detail/photo view, persisted `Submitted → In Progress → Resolved` updates, and a separate Flutter camera/inference client using the APK's extracted model.

Backend tests, Flutter detector tests and analysis, and the frontend production build pass. An Android APK build, deployment with the actual PostgreSQL service, and complete physical-phone acceptance test (real GPS, photo upload, map marker, and status flow) remain unverified. The replacement's score-plane interpretation is inferred from model tensor dimensions and should be checked against known images on-device. The original signed APK was not modified.
