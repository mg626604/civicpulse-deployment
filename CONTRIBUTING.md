# Contributing to CivicPulse

This guide helps a teammate run and change the website, API, and replacement Android app locally. Do not put production credentials, private user data, or generated APKs in GitHub.

## What you can edit

- `src/`: React/Vite operator website and public citizen receipt-check page.
- `backend/`: FastAPI service, database models, worker/citizen APIs, and backend tests.
- `mobile_replacement/`: editable Flutter Android replacement app, including its tests.
- `Dockerfile`, `fly.toml`, `render.yaml`: deployment configuration. Coordinate production changes with the repository owner.

The original signed Android app is available only as `CivicPulseLocal.apk`; its original Flutter source is not in this repository. The editable mobile project is the separate replacement in `mobile_replacement/`. `CivicPulseWorker.apk` is intentionally excluded because it can contain a compiled-in API token; build your own local APK using the instructions below.

## Get access and clone

The repository is public, so anyone can clone it. To push branches directly, the owner must grant your GitHub account **Write** access. Otherwise, fork the repository and open a pull request.

```powershell
git clone https://github.com/mg626604/civicpulse-deployment.git
cd civicpulse-deployment
```

Create a feature branch before making changes:

```powershell
git switch -c feature/short-description
```

## Prerequisites

- Node.js 20+ and npm for the website.
- Python 3.11+ for the API and tests.
- Docker Desktop with Compose for PostgreSQL and the API.
- Flutter 3.47+ and Android SDK only if working on the Android app.

## Run the website and API locally

1. Copy `backend/.env.example` to `backend/.env`. Replace the local database password, `JWT_SECRET`, and `MOBILE_API_TOKEN` with fresh development-only values. Keep `backend/.env` private; it is ignored by Git.
2. From `backend/`, start the local PostgreSQL database and API:

   ```powershell
   docker compose up --build
   ```

3. In a separate terminal, create a local admin account in the running API container. The command prompts for a password and stores its hash in the local database:

   ```powershell
   cd backend
   docker compose exec api python -m app.seed_admin --email admin@local.com
   ```

4. From the repository root in another terminal, install frontend dependencies and start the website:

   ```powershell
   cd path\to\civicpulse-deployment
   npm install
   npm run dev
   ```

5. Open the Vite URL (normally `http://localhost:5173`). The Vite development server proxies API calls to `http://127.0.0.1:8000`. Health check: `http://localhost:8000/api/health`.

The API and frontend can also be run with the development-only SQLite script documented in the root `README.md`. That database is local test data and is not the deployed database.

## Run and build the Android app

Follow [`mobile_replacement/README.md`](./mobile_replacement/README.md) for emulator or phone setup. Configure a local API URL and the matching local development token when running/building. A phone must be able to reach the development computer over the network; `localhost` on the phone points to the phone itself.

Never commit a built APK that has an API token embedded in it. The token is extractable and local development tokens must not be used for production.

## Validate changes

Run the checks for the component you changed, starting from the repository root:

```powershell
# Website type-check and production build
npm run build

# Backend tests
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install pytest
python -m pytest

# Flutter tests and static analysis
cd ..\mobile_replacement
flutter pub get
flutter test
flutter analyze
```

Include a short description of the change and relevant test results in your pull request. For API behavior changes, update the related tests and documentation.

## Production and private data

- Local `.env` files, databases, uploads, generated builds, and token-bearing worker APKs are intentionally excluded from Git.
- Do not request or publish production passwords, mobile API tokens, sync secrets, database credentials, or private citizen photos in code, issues, or pull requests.
- Local development uses newly generated local credentials. The repository owner should provide any separately authorized deployment access through GitHub/Fly.io or another approved secrets manager.
- Do not deploy to or modify the live service without coordinating with the repository owner. A source change on GitHub alone does not guarantee deployment.
