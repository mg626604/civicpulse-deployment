# CivicPulse Android reporting client

This is a **separate replacement Flutter app**, not source recovered from the signed APK. It reuses the embedded `assets/models/best.tflite` model from the supplied APK and connects accepted, camera-only captures to the Phase 1 FastAPI endpoint. It does not alter `E:\srp\CivicPulseLocal.apk`.

The APK identified as package `com.civicpulse.civic_pulse`, version `1.0.0`, target SDK 36. Its model has float32 input `[1, 3, 640, 640]`, output `[1, 5, 8400]`, and labels `Pothole, Normal Road`. The replacement verifies those tensor dimensions when loading. It treats the fifth output plane as the single pothole class score and accepts only when its best score is at least 0.70. This interpretation is based on the packaged tensor layout; detector parity should still be confirmed on-device against the original app using known pothole and normal-road captures.

## What the replacement does

- Opens the back camera; there is no gallery picker.
- Captures a new photograph and runs the bundled TFLite model on-device.
- Requires at least 70% confidence before enabling reporting.
- Requests a current device GPS fix and records reported accuracy in metres.
- Requires GPS accuracy of 50 metres or better; the threshold is in `lib/main.dart`.
- Uploads the captured JPEG plus timestamps, confidence, model ID, stable UUID `device_report_id`, and a securely generated 256-bit citizen receipt code to `POST /api/mobile/reports`.
- Shows upload progress, server ticket ID, private receipt code, clear permission/network/validation errors, and disables repeated submissions while a request is in flight.
- Reuses the same device report ID and receipt code on retry. The server idempotently returns the existing report only when the upload and receipt code both match, and rejects conflicting reuse.
- Lets citizens use the ticket ID and private receipt code at `/check` on the CivicPulse website to see status and the worker's resolution photo; the receipt code is not an admin or worker credential.
- Never uploads from the gallery or when model confidence is below threshold.

The original Flutter source and its internal upload implementation were not present in the workspace; the APK contained only compiled Flutter AOT, the TFLite asset, and Firebase-related symbols. This app therefore **rebuilds the camera/inference UI** around the packaged model; it does not preserve the original UI or guarantee exact inference parity.

## Start the backend and website

Follow `E:\srp\README.md` and `E:\srp\backend\.env.example` to configure the PostgreSQL password, `JWT_SECRET`, `MOBILE_API_TOKEN`, CORS, and image storage. For the required PostgreSQL setup, run the API on all interfaces:

```powershell
cd E:\srp\backend
docker compose up --build
```

Port 8000 must be reachable from the phone; allow it in Windows Firewall for a trusted private network if needed. The dashboard can run separately with `npm run dev` from `E:\srp`. The mobile app uploads directly to FastAPI; the website reads those saved reports and authenticated image URLs from the same API.

If Docker is unavailable, you can start the API with the development-only SQLite database using `E:\srp\backend\run-local-sqlite.ps1`. The admin account and reports in SQLite will not automatically transfer to PostgreSQL.

## Build and install

From `E:\srp\mobile_replacement`, with Flutter 3.47+ and Android SDK configured:

### Android emulator

The default API base is `http://10.0.2.2:8000`, which points from the standard Android emulator to the host computer. For local debug builds, Android cleartext HTTP is permitted by `android/app/src/debug/AndroidManifest.xml`.

```powershell
flutter test
flutter analyze
flutter run --dart-define=CIVICPULSE_MOBILE_TOKEN=YOUR_LOCAL_MOBILE_TOKEN
```

### Physical Android phone

Find the computer's LAN IPv4 address with `ipconfig`; use that address, **not `localhost`**:

```powershell
flutter run `
  --dart-define=CIVICPULSE_API_BASE_URL=http://192.168.1.20:8000 `
  --dart-define=CIVICPULSE_MOBILE_TOKEN=YOUR_LOCAL_MOBILE_TOKEN
```

Replace `192.168.1.20` with the computer's LAN IP and make sure phone and computer share the same network. Confirm `http://<LAN-IP>:8000/api/health` is reachable from the phone's browser. The app package ID is `com.civicpulse.civicpulse_mobile`; it is different from the original APK's `com.civicpulse.civic_pulse`, so both can be installed side-by-side.

To build a local debug APK:

```powershell
flutter build apk --debug `
  --split-per-abi `
  --dart-define=CIVICPULSE_API_BASE_URL=http://192.168.1.20:8000 `
  --dart-define=CIVICPULSE_MOBILE_TOKEN=YOUR_LOCAL_MOBILE_TOKEN
```

For a typical modern Android phone, install `build\app\outputs\flutter-apk\app-arm64-v8a-debug.apk`.

The current workspace arm64 APK was built for the detected phone-network address and with the local `MOBILE_API_TOKEN` from `backend\.env`. Rebuild it if the computer's network address or backend mobile token changes. The token is embedded in the APK and is only suitable for a local development demonstration; never distribute this build as a production app. You can also use `flutter run` to build and launch directly on a connected emulator or phone.

Build variables embedded in an APK can be extracted. The shared bearer token is for local demonstration only. Do not ship it as a production secret; use HTTPS plus an app attestation/device credential design (e.g. verified Play Integrity/App Check or a suitable per-device credential strategy) before public deployment. Production/release builds do not enable cleartext traffic; use a valid HTTPS API base URL.

## Integration and acceptance checks

1. Start PostgreSQL and FastAPI, create an admin using `python -m app.seed_admin --email ...`, and start the React site.
2. Build/install this separate app with the API URL and matching development mobile token configured.
3. Use a physical phone. Grant camera and fine-location permissions, enable location services, and capture a known pothole.
4. Confirm a detection below 70% cannot submit. Confirm accepted detections obtain an actual GPS reading and poor accuracy requires retry.
5. Submit and verify the app receives a report ID and receipt code. Open `/check` on the website, enter both, and confirm the citizen-safe status is shown.
6. Assign a worker, resolve the report with a proof photo at the report location, and verify the operator sees the image, coordinates, GPS accuracy, capture time, measured distance, and allowed match radius.
7. Recheck the report at `/check` and confirm the resolved status and proof photo are available; confirm the receipt code cannot access the admin or worker APIs.

Automated `flutter test` verifies the 70% confidence boundary and output-plane selection. `flutter analyze` checks the Dart sources. Neither replaces testing the rebuilt app on an actual Android phone.
