from datetime import datetime, timezone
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
from app.models import AdminUser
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
    monkeypatch.setattr(get_settings(), "image_storage_dir", tmp_path / "images")
    monkeypatch.setattr(get_settings(), "mobile_api_token", "test-mobile-key")
    monkeypatch.setattr(get_settings(), "jwt_secret", "test-secret-with-more-than-thirty-two-characters")
    monkeypatch.setattr(get_settings(), "admin_cookie_secure", False)
    with TestingSession.begin() as db:
        db.add(AdminUser(email="admin@example.com", password_hash=hash_password("test-password-123")))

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
    assert client.patch(f"/api/admin/reports/{report_id}/status", json={"status": "Resolved"}).json()["status"] == "Resolved"
    assert client.get("/api/admin/dashboard").json() == {"total": 1, "submitted": 0, "in_progress": 0, "resolved": 1}
    client.post("/api/admin/auth/logout")
    assert client.get("/api/reports").status_code == 401


@pytest.mark.parametrize(
    ("payload", "filename", "content_type", "expected"),
    [
        (mobile_payload(confidence="0.69"), "road.png", "image/png", 422),
        ({**mobile_payload(), "latitude": "91"}, "road.png", "image/png", 422),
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

    changed_payload = {**payload, "latitude": "10.0160"}
    collision = client.post(
        "/api/mobile/reports",
        headers=headers,
        data=changed_payload,
        files=files,
    )
    assert collision.status_code == 409
