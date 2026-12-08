from datetime import datetime, timezone
import hashlib
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main
from app.config import get_settings
from app.database import Base, get_db
from app.models import AdminUser, Worker
from app.security import hash_password

png_buffer = BytesIO()
Image.new("RGB", (2, 2), (40, 120, 80)).save(png_buffer, format="PNG")
PNG = png_buffer.getvalue()


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    test_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(test_engine)
    monkeypatch.setattr(main, "engine", test_engine)
    settings = get_settings()
    monkeypatch.setattr(settings, "image_storage_dir", tmp_path / "images")
    monkeypatch.setattr(settings, "mobile_api_token", "test-mobile-key")
    monkeypatch.setattr(settings, "jwt_secret", "test-secret-with-more-than-thirty-two-characters")
    monkeypatch.setattr(settings, "admin_cookie_secure", False)
    monkeypatch.setattr(settings, "sync_secret", "test-sync-secret")
    monkeypatch.setattr(settings, "admin_initial_email", "")
    monkeypatch.setattr(settings, "admin_initial_password", "")
    monkeypatch.setattr(settings, "worker_initial_email", "")
    monkeypatch.setattr(settings, "worker_initial_password", "")
    monkeypatch.setattr(settings, "worker2_initial_email", "")
    monkeypatch.setattr(settings, "worker2_initial_password", "")
    with TestingSession.begin() as db:
        db.add(AdminUser(email="admin@example.com", password_hash=hash_password("test-password-123")))
        db.add(Worker(email="worker@example.com", name="Field Worker", password_hash=hash_password("worker-password-123")))
        db.add(Worker(email="worker2@example.com", name="Field Worker 2", password_hash=hash_password("worker2-test-password-123")))

    def override_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[get_db] = override_db
    with TestClient(main.app) as test_client:
        yield test_client
    main.app.dependency_overrides.clear()
    Base.metadata.drop_all(test_engine)
    test_engine.dispose()


def mobile_payload(report_id: str | None = None, confidence: str = "0.8"):
    return {
        "latitude": "10.0159",
        "longitude": "76.3419",
        "gps_accuracy": "5.5",
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "detection_confidence": confidence,
        "detection_model": "yolov8n-tflite",
        "device_report_id": report_id or str(uuid4()),
        "receipt_token": uuid4().hex + uuid4().hex,
    }


def test_mobile_report_auth_validation_persistence_and_admin_status(client: TestClient):
    denied = client.post("/api/mobile/reports", data=mobile_payload(), files={"image": ("road.png", PNG, "image/png")})
    assert denied.status_code == 401

    created = client.post(
        "/api/mobile/reports",
        headers={"Authorization": "Bearer test-mobile-key"},
        data=mobile_payload(),
        files={"image": ("road.png", PNG, "image/png")},
    )
    assert created.status_code == 201
    body = created.json()
    report_id = body["report_id"]
    assert body["latitude"] == 10.0159
    assert body["status"] == "Submitted"

    assert client.get("/api/reports").status_code == 401
    assert client.get(f"/api/reports/{report_id}/image").status_code == 401
    login = client.post("/api/admin/auth/login", json={"email": "admin@example.com", "password": "test-password-123"})
    assert login.status_code == 200
    report = client.get(f"/api/reports/{report_id}")
    assert report.status_code == 200
    assert report.json()["image_url"] == f"/api/reports/{report_id}/image"
    assert client.get(f"/api/reports/{report_id}/image").content == PNG
    assert client.patch(f"/api/admin/reports/{report_id}/status", json={"status": "In Progress"}).json()["status"] == "In Progress"
    assert client.patch(f"/api/admin/reports/{report_id}/status", json={"status": "Resolved"}).status_code == 409
    assert client.get("/api/admin/dashboard").json() == {"total": 1, "submitted": 0, "in_progress": 1, "resolved": 0}
    client.post("/api/admin/auth/logout")
    assert client.get("/api/reports").status_code == 401


@pytest.mark.parametrize(
    ("payload", "filename", "content_type", "expected"),
    [
        (mobile_payload(confidence="0.69"), "road.png", "image/png", 422),
        ({**mobile_payload(), "latitude": "91"}, "road.png", "image/png", 422),
        ({**mobile_payload(), "receipt_token": "a" * 32 + " " * 32}, "road.png", "image/png", 422),
        (mobile_payload(), "road.png", "image/jpeg", 415),
    ],
)
def test_mobile_report_rejects_invalid_input(client: TestClient, payload, filename, content_type, expected):
    response = client.post(
        "/api/mobile/reports",
        headers={"Authorization": "Bearer test-mobile-key"},
        data=payload,
        files={"image": (filename, PNG, content_type)},
    )
    assert response.status_code == expected


def test_worker_completion_requires_assignment_and_matching_location(client: TestClient):
    created = client.post(
        "/api/mobile/reports",
        headers={"Authorization": "Bearer test-mobile-key"},
        data=mobile_payload(),
        files={"image": ("road.png", PNG, "image/png")},
    )
    assert created.status_code == 201, created.text
    report_id = created.json()["report_id"]
    receipt_token = created.json()["citizen_token"]
    citizen_headers = {"Authorization": f"Bearer {receipt_token}"}
    submitted = client.get(f"/api/citizen/reports/{report_id}", headers=citizen_headers)
    assert submitted.status_code == 200
    assert submitted.json()["status"] == "Submitted"
    assert submitted.json()["resolution_image_available"] is False
    assert "latitude" not in submitted.json()
    assert client.get(
        f"/api/citizen/reports/{report_id}/resolution-image",
        headers=citizen_headers,
    ).status_code == 404

    worker_login = client.post("/api/worker/auth/login", json={"email": "worker@example.com", "password": "worker-password-123"})
    assert worker_login.status_code == 200
    worker_token = worker_login.json()["access_token"]
    worker_headers = {"Authorization": f"Bearer {worker_token}"}

    assert client.get("/api/worker/reports", headers=worker_headers).json() == []

    admin_login = client.post("/api/admin/auth/login", json={"email": "admin@example.com", "password": "test-password-123"})
    assert admin_login.status_code == 200
    worker_id = worker_login.json()["worker_id"]
    assigned = client.patch(f"/api/admin/reports/{report_id}/assignment", json={"worker_id": worker_id})
    assert assigned.status_code == 200
    assert assigned.json()["status"] == "In Progress"
    assert client.get(f"/api/citizen/reports/{report_id}", headers=citizen_headers).json()["status"] == "In Progress"

    tickets = client.get("/api/worker/reports", headers=worker_headers)
    assert tickets.status_code == 200
    assert len(tickets.json()) == 1

    resolution = {
        "latitude": "10.1",
        "longitude": "76.3419",
        "gps_accuracy": "5",
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }
    denied = client.post(
        f"/api/worker/reports/{report_id}/resolve",
        headers=worker_headers,
        data=resolution,
        files={"image": ("fixed.png", PNG, "image/png")},
    )
    assert denied.status_code == 422

    just_outside_radius = {**resolution, "latitude": "10.0162", "gps_accuracy": "5"}
    outside = client.post(
        f"/api/worker/reports/{report_id}/resolve",
        headers=worker_headers,
        data=just_outside_radius,
        files={"image": ("fixed.png", PNG, "image/png")},
    )
    assert outside.status_code == 422

    inaccurate_gps = {**resolution, "latitude": "10.0159", "gps_accuracy": "51"}
    inaccurate = client.post(
        f"/api/worker/reports/{report_id}/resolve",
        headers=worker_headers,
        data=inaccurate_gps,
        files={"image": ("fixed.png", PNG, "image/png")},
    )
    assert inaccurate.status_code == 422

    resolution["latitude"] = "10.0159"
    resolved = client.post(
        f"/api/worker/reports/{report_id}/resolve",
        headers=worker_headers,
        data=resolution,
        files={"image": ("fixed.png", PNG, "image/png")},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "Resolved"
    assert resolved.json()["resolution_latitude"] == 10.0159
    assert resolved.json()["resolution_distance_m"] == 0
    assert resolved.json()["resolution_allowed_radius_m"] == 25
    assert resolved.json()["resolution_image_url"] == f"/api/reports/{report_id}/resolution-image"
    assert client.get(f"/api/reports/{report_id}/resolution-image").content == PNG
    client.post("/api/admin/auth/logout")

    status_result = client.get(f"/api/citizen/reports/{report_id}", headers=citizen_headers)
    assert status_result.status_code == 200
    assert status_result.json()["status"] == "Resolved"
    assert status_result.json()["resolution_image_available"] is True
    assert "resolution_latitude" not in status_result.json()
    assert client.get(
        f"/api/citizen/reports/{report_id}/resolution-image",
        headers=citizen_headers,
    ).content == PNG
    assert client.get(f"/api/citizen/reports/{report_id}").status_code == 404
    assert client.get(
        f"/api/citizen/reports/{report_id}",
        headers={"Authorization": f"Bearer {uuid4().hex + uuid4().hex}"},
    ).status_code == 404
    assert client.get(f"/api/reports/{report_id}", headers=citizen_headers).status_code == 401
    assert client.get(f"/api/reports/{report_id}/resolution-image", headers=citizen_headers).status_code == 401
    assert client.get("/api/worker/reports", headers=citizen_headers).status_code == 401


def test_worker2_login(client: TestClient):
    response = client.post("/api/worker/auth/login", json={"email": "worker2@example.com", "password": "worker2-test-password-123"})
    assert response.status_code == 200
    assert response.json()["email"] == "worker2@example.com"


def test_citizen_status_page_is_available_at_check_route(client: TestClient):
    response = client.get("/check")
    assert response.status_code == 200
    assert "CivicPulse" in response.text


def test_sync_export_import_round_trip(client: TestClient):
    payload = mobile_payload()
    created = client.post(
        "/api/mobile/reports",
        headers={"Authorization": "Bearer test-mobile-key"},
        data=payload,
        files={"image": ("road.png", PNG, "image/png")},
    )
    assert created.status_code == 201

    denied = client.post("/api/sync/export")
    assert denied.status_code == 401

    exported = client.post("/api/sync/export", headers={"X-CivicPulse-Sync-Key": "test-sync-secret"})
    assert exported.status_code == 200
    snapshot = exported.json()
    assert len(snapshot["reports"]) == 1
    exported_report = snapshot["reports"][0]
    expected_hash = hashlib.sha256(payload["receipt_token"].encode()).hexdigest()
    assert exported_report["citizen_token_hash"] == expected_hash
    assert payload["receipt_token"] not in str(exported_report)

    imported = client.post(
        "/api/sync/import",
        headers={"X-CivicPulse-Sync-Key": "test-sync-secret"},
        json=snapshot,
    )
    assert imported.status_code == 200


def test_duplicate_device_report_id_is_rejected(client: TestClient):
    payload = mobile_payload("device-report-1")
    headers = {"Authorization": "Bearer test-mobile-key"}
    files = {"image": ("road.png", PNG, "image/png")}
    first = client.post("/api/mobile/reports", headers=headers, data=payload, files=files)
    retry = client.post("/api/mobile/reports", headers=headers, data=payload, files=files)
    assert first.status_code == 201
    assert retry.status_code == 201
    assert retry.json()["report_id"] == first.json()["report_id"]
    assert retry.json()["upload_result"] == "already_uploaded"
    assert retry.json()["citizen_token"] == payload["receipt_token"]

    changed_payload = {**payload, "latitude": "10.0160"}
    collision = client.post(
        "/api/mobile/reports",
        headers=headers,
        data=changed_payload,
        files=files,
    )
    assert collision.status_code == 409

    wrong_receipt = {**payload, "receipt_token": uuid4().hex + uuid4().hex}
    collision = client.post(
        "/api/mobile/reports",
        headers=headers,
        data=wrong_receipt,
        files=files,
    )
    assert collision.status_code == 409
