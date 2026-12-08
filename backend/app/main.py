import base64
import hashlib
import hmac
import math
import os
import re
import tempfile
import warnings
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from PIL import Image, UnidentifiedImageError
from sqlalchemy import inspect, text, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import Base, SessionLocal, engine, get_db
from app.models import AdminUser, PotholeReport, ReportStatus, Worker, utc_now
from app.schemas import AdminLogin, AdminView, CitizenReportStatus, DashboardSummary, MobileReportResult, ReportAssignment, ReportView, StatusUpdate, WorkerLogin, WorkerResolution, WorkerView
from app.security import ADMIN_COOKIE_NAME, create_access_token, hash_password, require_admin, require_mobile_token, require_worker, verify_password

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
DEVICE_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,100}$")
RECEIPT_TOKEN_PATTERN = re.compile(r"^[0-9a-fA-F]{64}$")


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)

    existing_columns = {column["name"] for column in inspect(engine).get_columns("pothole_reports")}
    missing_columns = {
        "assigned_worker_id": "VARCHAR(36)",
        "resolution_image_path": "VARCHAR(500)",
        "resolution_latitude": "FLOAT",
        "resolution_longitude": "FLOAT",
        "resolution_gps_accuracy": "FLOAT",
        "resolved_at": "TIMESTAMP",
        "citizen_token_hash": "VARCHAR(64)",
        "resolution_distance_m": "FLOAT",
        "resolution_allowed_radius_m": "FLOAT",
    }
    if engine.dialect.name == "postgresql":
        missing_columns["resolved_at"] = "TIMESTAMP WITH TIME ZONE"
    with engine.begin() as connection:
        for column_name, column_type in missing_columns.items():
            if column_name not in existing_columns:
                connection.execute(text(f'ALTER TABLE pothole_reports ADD COLUMN {column_name} {column_type}'))

    settings = get_settings()
    settings.image_storage_dir.mkdir(parents=True, exist_ok=True)

    if settings.admin_initial_email and settings.admin_initial_password:
        if len(settings.admin_initial_password) < 12:
            raise RuntimeError("ADMIN_INITIAL_PASSWORD must contain at least 12 characters")
        with SessionLocal() as db:
            email = settings.admin_initial_email.lower()
            admin = db.scalar(select(AdminUser).where(func.lower(AdminUser.email) == email))
            if admin is None:
                db.add(AdminUser(email=email, password_hash=hash_password(settings.admin_initial_password)))
            else:
                admin.password_hash = hash_password(settings.admin_initial_password)
            db.commit()

    if settings.worker_initial_email and settings.worker_initial_password:
        if len(settings.worker_initial_password) < 12:
            raise RuntimeError("WORKER_INITIAL_PASSWORD must contain at least 12 characters")
        with SessionLocal() as db:
            email = settings.worker_initial_email.lower()
            worker = db.scalar(select(Worker).where(func.lower(Worker.email) == email))
            if worker is None:
                db.add(Worker(email=email, name="Field Worker", password_hash=hash_password(settings.worker_initial_password)))
            else:
                worker.password_hash = hash_password(settings.worker_initial_password)
                worker.active = True
            db.commit()

    if settings.worker2_initial_email and settings.worker2_initial_password:
        if len(settings.worker2_initial_password) < 12:
            raise RuntimeError("WORKER2_INITIAL_PASSWORD must contain at least 12 characters")
        with SessionLocal() as db:
            email = settings.worker2_initial_email.lower()
            worker = db.scalar(select(Worker).where(func.lower(Worker.email) == email))
            if worker is None:
                db.add(Worker(email=email, name="Field Worker 2", password_hash=hash_password(settings.worker2_initial_password)))
            else:
                worker.password_hash = hash_password(settings.worker2_initial_password)
                worker.active = True
            db.commit()

    yield


app = FastAPI(title="CivicPulse Phase 1 API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


def admin_user(request: Request, db: Annotated[Session, Depends(get_db)]) -> AdminUser:
    return require_admin(request, db)


def worker_user(request: Request, db: Annotated[Session, Depends(get_db)]) -> Worker:
    return require_worker(request, db)


def validate_image(content_type: str | None, data: bytes, max_bytes: int) -> str:
    if not data:
        raise HTTPException(status_code=422, detail="Image file is empty")
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=f"Image exceeds the {max_bytes // (1024 * 1024)} MB limit")
    if content_type not in ALLOWED_IMAGE_TYPES:
        raise HTTPException(status_code=415, detail="Image must be JPEG, PNG, or WebP")
    expected_format = {"image/jpeg": "JPEG", "image/png": "PNG", "image/webp": "WEBP"}[content_type]
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as decoded:
                if decoded.format != expected_format:
                    raise HTTPException(status_code=415, detail="Image contents do not match the declared format")
                if decoded.width * decoded.height > 40_000_000:
                    raise HTTPException(status_code=413, detail="Image dimensions exceed the supported limit")
                decoded.verify()
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise HTTPException(status_code=415, detail="Image is corrupt or is not a supported image format") from exc
    return {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}[expected_format]


def utc_report_datetime(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def report_view(report: PotholeReport) -> ReportView:
    update = {
        "image_url": f"/api/reports/{report.report_id}/image",
        "captured_at": utc_report_datetime(report.captured_at),
        "uploaded_at": utc_report_datetime(report.uploaded_at),
        "created_at": utc_report_datetime(report.created_at),
        "updated_at": utc_report_datetime(report.updated_at),
        "resolved_at": utc_report_datetime(report.resolved_at),
        "resolution_distance_m": report.resolution_distance_m,
        "resolution_allowed_radius_m": report.resolution_allowed_radius_m,
    }
    if report.resolution_image_path:
        update["resolution_image_url"] = f"/api/reports/{report.report_id}/resolution-image"
    return ReportView.model_validate(report).model_copy(update=update)


def ensure_report_image_path(storage_dir: Path, image_path: str) -> Path:
    path = (storage_dir / image_path).resolve()
    if path.parent != storage_dir.resolve():
        raise HTTPException(status_code=500, detail="Invalid stored image path")
    return path


def haversine_metres(latitude_a: float, longitude_a: float, latitude_b: float, longitude_b: float) -> float:
    earth_radius_m = 6_371_000
    lat_a = math.radians(latitude_a)
    lat_b = math.radians(latitude_b)
    delta_lat = math.radians(latitude_b - latitude_a)
    delta_lon = math.radians(longitude_b - longitude_a)
    value = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat_a) * math.cos(lat_b) * math.sin(delta_lon / 2) ** 2
    )
    return earth_radius_m * 2 * math.atan2(math.sqrt(value), math.sqrt(max(0.0, 1 - value)))


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/admin/auth/login", response_model=AdminView)
def admin_login(payload: AdminLogin, response: Response, db: Annotated[Session, Depends(get_db)]) -> AdminView:
    admin = db.scalar(select(AdminUser).where(func.lower(AdminUser.email) == payload.email.lower()))
    if admin is None or not verify_password(payload.password, admin.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Email or password is incorrect")
    settings = get_settings()
    response.set_cookie(
        key=ADMIN_COOKIE_NAME,
        value=create_access_token(admin.id),
        httponly=True,
        secure=settings.admin_cookie_secure,
        samesite="strict",
        max_age=settings.jwt_expire_minutes * 60,
        path="/",
    )
    return AdminView(email=admin.email)


@app.get("/api/admin/auth/me", response_model=AdminView)
def admin_me(admin: Annotated[AdminUser, Depends(admin_user)]) -> AdminView:
    return AdminView(email=admin.email)


@app.post("/api/admin/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
def admin_logout(response: Response) -> Response:
    response.delete_cookie(key=ADMIN_COOKIE_NAME, path="/", httponly=True, secure=get_settings().admin_cookie_secure, samesite="strict")
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


def require_sync(request: Request) -> None:
    secret = get_settings().sync_secret
    if not secret:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Sync secret is not configured")
    supplied = request.headers.get("X-CivicPulse-Sync-Key", "")
    if not hmac.compare_digest(supplied, secret):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid sync key")


def require_citizen_report(report_id: UUID, request: Request, db: Session) -> PotholeReport:
    authorization = request.headers.get("Authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not RECEIPT_TOKEN_PATTERN.fullmatch(token):
        raise HTTPException(status_code=404, detail="Report not found or receipt is invalid")

    report = db.get(PotholeReport, str(report_id))
    supplied_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    if report is None or report.citizen_token_hash is None or not hmac.compare_digest(
        supplied_hash, report.citizen_token_hash
    ):
        raise HTTPException(status_code=404, detail="Report not found or receipt is invalid")
    return report


def sync_datetime(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat()


def sync_datetime_value(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


@app.post("/api/sync/export")
def export_sync_data(request: Request, db: Annotated[Session, Depends(get_db)]) -> dict:
    require_sync(request)
    storage_dir = get_settings().image_storage_dir.resolve()

    workers = []
    for worker in db.scalars(select(Worker).order_by(Worker.id)).all():
        workers.append({
            "id": worker.id,
            "email": worker.email,
            "name": worker.name,
            "password_hash": worker.password_hash,
            "active": worker.active,
            "created_at": sync_datetime(worker.created_at),
        })

    reports = []
    for report in db.scalars(select(PotholeReport).order_by(PotholeReport.report_id)).all():
        report_payload = {
            "report_id": report.report_id,
            "latitude": report.latitude,
            "longitude": report.longitude,
            "gps_accuracy": report.gps_accuracy,
            "captured_at": sync_datetime(report.captured_at),
            "uploaded_at": sync_datetime(report.uploaded_at),
            "detection_confidence": report.detection_confidence,
            "detection_model": report.detection_model,
            "device_report_id": report.device_report_id,
            "status": report.status.value,
            "created_at": sync_datetime(report.created_at),
            "updated_at": sync_datetime(report.updated_at),
            "assigned_worker_id": report.assigned_worker_id,
            "resolution_latitude": report.resolution_latitude,
            "resolution_longitude": report.resolution_longitude,
            "resolution_gps_accuracy": report.resolution_gps_accuracy,
            "resolved_at": sync_datetime(report.resolved_at),
            "citizen_token_hash": report.citizen_token_hash,
            "resolution_distance_m": report.resolution_distance_m,
            "resolution_allowed_radius_m": report.resolution_allowed_radius_m,
            "image_filename": report.image_path,
            "resolution_image_filename": report.resolution_image_path,
        }
        for field_name, image_path in (
            ("image", report.image_path),
            ("resolution_image", report.resolution_image_path),
        ):
            report_payload[field_name] = ""
            if image_path:
                path = ensure_report_image_path(storage_dir, image_path)
                if path.is_file():
                    report_payload[field_name] = base64.b64encode(path.read_bytes()).decode("ascii")
        reports.append(report_payload)

    return {"workers": workers, "reports": reports}


@app.post("/api/sync/import")
async def import_sync_data(request: Request, db: Annotated[Session, Depends(get_db)]) -> dict[str, int]:
    require_sync(request)
    payload = await request.json()
    storage_dir = get_settings().image_storage_dir.resolve()
    storage_dir.mkdir(parents=True, exist_ok=True)

    worker_count = 0
    sync_worker_ids: dict[str, str] = {}
    for worker_payload in payload.get("workers", []):
        worker = db.get(Worker, str(worker_payload["id"]))
        if worker is None:
            worker = db.scalar(select(Worker).where(func.lower(Worker.email) == str(worker_payload["email"]).lower()))
        if worker is None:
            worker = Worker(
                id=str(worker_payload["id"]),
                email=worker_payload["email"],
                name=worker_payload["name"],
                password_hash=worker_payload["password_hash"],
                active=bool(worker_payload["active"]),
                created_at=sync_datetime_value(worker_payload.get("created_at")) or utc_now(),
            )
            db.add(worker)
            worker_count += 1
        else:
            worker.email = worker_payload["email"]
            worker.name = worker_payload["name"]
            worker.password_hash = worker_payload["password_hash"]
            worker.active = bool(worker_payload["active"])
        sync_worker_ids[str(worker_payload["id"])] = worker.id

    report_count = 0
    for report_payload in payload.get("reports", []):
        report = db.get(PotholeReport, str(report_payload["report_id"]))
        incoming_updated = sync_datetime_value(report_payload.get("updated_at")) or utc_now()
        if report is not None:
            current_updated = report.updated_at
            if current_updated.tzinfo is None:
                current_updated = current_updated.replace(tzinfo=timezone.utc)
            if incoming_updated <= current_updated:
                continue

        source_image = report_payload.get("image", "")
        if not source_image:
            if report is None:
                continue
        else:
            source_bytes = base64.b64decode(source_image)
            image_filename = str(report_payload.get("image_filename") or f"{report_payload['report_id']}.jpg")
            image_path = ensure_report_image_path(storage_dir, image_filename)
            image_path.write_bytes(source_bytes)

        resolution_image_path = None
        resolution_source = report_payload.get("resolution_image", "")
        if resolution_source:
            resolution_bytes = base64.b64decode(resolution_source)
            resolution_image_path = str(report_payload.get("resolution_image_filename") or f"resolution-{report_payload['report_id']}.jpg")
            ensure_report_image_path(storage_dir, resolution_image_path).write_bytes(resolution_bytes)

        values = {
            "latitude": report_payload["latitude"],
            "longitude": report_payload["longitude"],
            "gps_accuracy": report_payload["gps_accuracy"],
            "captured_at": sync_datetime_value(report_payload["captured_at"]),
            "uploaded_at": sync_datetime_value(report_payload["uploaded_at"]),
            "detection_confidence": report_payload["detection_confidence"],
            "detection_model": report_payload["detection_model"],
            "device_report_id": report_payload["device_report_id"],
            "status": ReportStatus(report_payload["status"]),
            "created_at": sync_datetime_value(report_payload["created_at"]),
            "updated_at": incoming_updated,
            "assigned_worker_id": sync_worker_ids.get(str(report_payload.get("assigned_worker_id") or ""), report_payload.get("assigned_worker_id")),
            "resolution_latitude": report_payload.get("resolution_latitude"),
            "resolution_longitude": report_payload.get("resolution_longitude"),
            "resolution_gps_accuracy": report_payload.get("resolution_gps_accuracy"),
            "resolved_at": sync_datetime_value(report_payload.get("resolved_at")),
            "citizen_token_hash": report_payload.get(
                "citizen_token_hash",
                report.citizen_token_hash if report is not None else None,
            ),
            "resolution_distance_m": report_payload.get("resolution_distance_m"),
            "resolution_allowed_radius_m": report_payload.get("resolution_allowed_radius_m"),
        }
        if report is None:
            report_image_path = str(report_payload.get("image_filename") or f"{report_payload['report_id']}.jpg")
            report = PotholeReport(report_id=str(report_payload["report_id"]), image_path=report_image_path, resolution_image_path=resolution_image_path, **values)
            db.add(report)
        else:
            for key, value in values.items():
                setattr(report, key, value)
            report.image_path = str(report_payload.get("image_filename") or report.image_path)
            if resolution_image_path:
                report.resolution_image_path = resolution_image_path
        report_count += 1

    db.commit()
    return {"workers": worker_count, "reports": report_count}


@app.post("/api/mobile/reports", response_model=MobileReportResult, status_code=status.HTTP_201_CREATED)
async def create_mobile_report(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    image: Annotated[UploadFile, File()],
    latitude: Annotated[float, Form(ge=-90, le=90)],
    longitude: Annotated[float, Form(ge=-180, le=180)],
    gps_accuracy: Annotated[float, Form(ge=0, le=10000)],
    captured_at: Annotated[datetime, Form()],
    detection_confidence: Annotated[float, Form(ge=0.7, le=1)],
    detection_model: Annotated[str, Form(min_length=1, max_length=120)],
    device_report_id: Annotated[str, Form(min_length=1, max_length=100)],
    receipt_token: Annotated[str, Form(min_length=64, max_length=64)],
) -> MobileReportResult:
    require_mobile_token(request)
    if not RECEIPT_TOKEN_PATTERN.fullmatch(receipt_token):
        raise HTTPException(status_code=422, detail="receipt_token must be a 64-character hexadecimal value")
    if not DEVICE_ID_PATTERN.fullmatch(device_report_id):
        raise HTTPException(status_code=422, detail="device_report_id contains unsupported characters")
    if not detection_model.strip():
        raise HTTPException(status_code=422, detail="detection_model cannot be blank")
    if captured_at.tzinfo is None or captured_at.utcoffset() is None:
        raise HTTPException(status_code=422, detail="captured_at must include a timezone")
    captured_utc = captured_at.astimezone(timezone.utc)
    if captured_utc > utc_now():
        raise HTTPException(status_code=422, detail="captured_at cannot be in the future")

    settings = get_settings()
    contents = await image.read(settings.max_image_bytes + 1)
    extension = validate_image(image.content_type, contents, settings.max_image_bytes)
    content_digest = hashlib.sha256(contents).hexdigest()
    report_id = str(uuid4())
    filename = f"{report_id}{extension}"
    storage_dir = settings.image_storage_dir.resolve()
    storage_dir.mkdir(parents=True, exist_ok=True)
    final_path = storage_dir / filename

    try:
        with tempfile.NamedTemporaryFile(dir=storage_dir, prefix=".upload-", delete=False) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(contents)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        os.replace(temp_path, final_path)
        report = PotholeReport(
            report_id=report_id,
            image_path=filename,
            latitude=latitude,
            longitude=longitude,
            gps_accuracy=gps_accuracy,
            captured_at=captured_utc,
            detection_confidence=detection_confidence,
            detection_model=detection_model.strip(),
            device_report_id=device_report_id,
            status=ReportStatus.SUBMITTED,
            citizen_token_hash=hashlib.sha256(receipt_token.encode("ascii")).hexdigest(),
        )
        db.add(report)
        db.commit()
        db.refresh(report)
    except IntegrityError as exc:
        db.rollback()
        final_path.unlink(missing_ok=True)
        existing = db.scalar(
            select(PotholeReport).where(
                PotholeReport.device_report_id == device_report_id,
            ),
        )
        if existing is not None:
            existing_path = ensure_report_image_path(storage_dir, existing.image_path)
            existing_digest = (
                hashlib.sha256(existing_path.read_bytes()).hexdigest()
                if existing_path.is_file()
                else ""
            )
            same_submission = (
                hmac.compare_digest(content_digest, existing_digest)
                and existing.latitude == latitude
                and existing.longitude == longitude
                and existing.gps_accuracy == gps_accuracy
                and (
                    existing.captured_at.replace(tzinfo=timezone.utc)
                    if existing.captured_at.tzinfo is None
                    else existing.captured_at.astimezone(timezone.utc)
                )
                == captured_utc
                and existing.detection_confidence == detection_confidence
                and existing.detection_model == detection_model.strip()
                and existing.citizen_token_hash is not None
                and hmac.compare_digest(
                    existing.citizen_token_hash,
                    hashlib.sha256(receipt_token.encode("ascii")).hexdigest(),
                )
            )
            if same_submission:
                return MobileReportResult(
                    report_id=UUID(existing.report_id),
                    latitude=existing.latitude,
                    longitude=existing.longitude,
                    gps_accuracy=existing.gps_accuracy,
                    status=existing.status,
                    upload_result="already_uploaded",
                    citizen_token=receipt_token,
                )
        raise HTTPException(status_code=409, detail="This device_report_id was already used for a different report") from exc
    except Exception:
        db.rollback()
        final_path.unlink(missing_ok=True)
        raise
    return MobileReportResult(
        report_id=UUID(report.report_id),
        latitude=report.latitude,
        longitude=report.longitude,
        gps_accuracy=report.gps_accuracy,
        status=report.status,
        upload_result="uploaded",
        citizen_token=receipt_token,
    )


@app.get("/api/reports", response_model=list[ReportView])
def list_reports(
    _: Annotated[AdminUser, Depends(admin_user)],
    db: Annotated[Session, Depends(get_db)],
    status_filter: Annotated[ReportStatus | None, Query(alias="status")] = None,
    search: Annotated[str | None, Query(max_length=100)] = None,
) -> list[ReportView]:
    query = select(PotholeReport).order_by(PotholeReport.uploaded_at.desc())
    if status_filter is not None:
        query = query.where(PotholeReport.status == status_filter)
    if search:
        query = query.where(PotholeReport.report_id.ilike(f"%{search}%"))
    return [report_view(report) for report in db.scalars(query).all()]


@app.get("/api/reports/{report_id}", response_model=ReportView)
def get_report(report_id: UUID, _: Annotated[AdminUser, Depends(admin_user)], db: Annotated[Session, Depends(get_db)]) -> ReportView:
    report = db.get(PotholeReport, str(report_id))
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    return report_view(report)


@app.get("/api/citizen/reports/{report_id}", response_model=CitizenReportStatus)
def get_citizen_report_status(
    report_id: UUID,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
) -> CitizenReportStatus:
    report = require_citizen_report(report_id, request, db)
    response.headers["Cache-Control"] = "private, no-store"
    return CitizenReportStatus(
        report_id=UUID(report.report_id),
        status=report.status,
        submitted_at=utc_report_datetime(report.uploaded_at),
        resolved_at=utc_report_datetime(report.resolved_at),
        resolution_image_available=bool(report.resolution_image_path),
    )


@app.get("/api/citizen/reports/{report_id}/resolution-image")
def get_citizen_resolution_image(
    report_id: UUID,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    from fastapi.responses import FileResponse

    report = require_citizen_report(report_id, request, db)
    if not report.resolution_image_path:
        raise HTTPException(status_code=404, detail="Resolution image is not available yet")
    path = ensure_report_image_path(get_settings().image_storage_dir.resolve(), report.resolution_image_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Stored resolution image is missing")
    media_type = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}.get(path.suffix)
    if media_type is None:
        raise HTTPException(status_code=500, detail="Stored resolution image format is unsupported")
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@app.get("/api/reports/{report_id}/image")
def get_report_image(
    report_id: UUID,
    _: Annotated[AdminUser, Depends(admin_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    from fastapi.responses import FileResponse

    report = db.get(PotholeReport, str(report_id))
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    path = ensure_report_image_path(get_settings().image_storage_dir.resolve(), report.image_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Stored report image is missing")
    media_type = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}.get(path.suffix)
    if media_type is None:
        raise HTTPException(status_code=500, detail="Stored image format is unsupported")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@app.patch("/api/admin/reports/{report_id}/status", response_model=ReportView)
def update_report_status(
    report_id: UUID,
    payload: StatusUpdate,
    _: Annotated[AdminUser, Depends(admin_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ReportView:
    report = db.get(PotholeReport, str(report_id))
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    if payload.status == ReportStatus.RESOLVED and (
        not report.resolution_image_path
        or report.resolution_distance_m is None
        or report.resolution_allowed_radius_m is None
        or report.resolution_distance_m > report.resolution_allowed_radius_m
    ):
        raise HTTPException(status_code=409, detail="A worker must submit a location-verified proof photo before a report can be resolved")
    report.status = payload.status
    report.updated_at = utc_now()
    db.commit()
    db.refresh(report)
    return report_view(report)


@app.get("/api/admin/dashboard", response_model=DashboardSummary)
def dashboard(_: Annotated[AdminUser, Depends(admin_user)], db: Annotated[Session, Depends(get_db)]) -> DashboardSummary:
    counts = dict(db.execute(select(PotholeReport.status, func.count()).group_by(PotholeReport.status)).all())
    return DashboardSummary(
        total=sum(counts.values()),
        submitted=counts.get(ReportStatus.SUBMITTED, 0),
        in_progress=counts.get(ReportStatus.IN_PROGRESS, 0),
        resolved=counts.get(ReportStatus.RESOLVED, 0),
    )


@app.post("/api/mobile/auth/check")
def check_mobile_credentials(request: Request) -> dict[str, str]:
    require_mobile_token(request)
    return {"status": "authenticated"}


@app.post("/api/worker/auth/login", response_model=WorkerView)
def worker_login(payload: WorkerLogin, db: Annotated[Session, Depends(get_db)]) -> WorkerView:
    worker = db.scalar(select(Worker).where(func.lower(Worker.email) == payload.email.lower()))
    if worker is None or not worker.active or not verify_password(payload.password, worker.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Email or password is incorrect")
    return WorkerView(
        worker_id=UUID(worker.id),
        email=worker.email,
        name=worker.name,
        access_token=create_access_token(worker.id, role="worker"),
    )


@app.get("/api/worker/auth/me", response_model=WorkerView)
def worker_me(worker: Annotated[Worker, Depends(worker_user)]) -> WorkerView:
    return WorkerView(worker_id=UUID(worker.id), email=worker.email, name=worker.name)


@app.get("/api/worker/reports", response_model=list[ReportView])
def list_worker_reports(
    worker: Annotated[Worker, Depends(worker_user)],
    db: Annotated[Session, Depends(get_db)],
) -> list[ReportView]:
    query = (
        select(PotholeReport)
        .where(PotholeReport.assigned_worker_id == worker.id)
        .where(PotholeReport.status != ReportStatus.RESOLVED)
        .order_by(PotholeReport.uploaded_at.desc())
    )
    return [report_view(report) for report in db.scalars(query).all()]


@app.get("/api/admin/workers", response_model=list[WorkerView])
def list_workers(_: Annotated[AdminUser, Depends(admin_user)], db: Annotated[Session, Depends(get_db)]) -> list[WorkerView]:
    workers = db.scalars(select(Worker).where(Worker.active == True).order_by(Worker.name)).all()
    return [WorkerView(worker_id=UUID(worker.id), email=worker.email, name=worker.name) for worker in workers]


@app.patch("/api/admin/reports/{report_id}/assignment", response_model=ReportView)
def assign_report(
    report_id: UUID,
    payload: ReportAssignment,
    _: Annotated[AdminUser, Depends(admin_user)],
    db: Annotated[Session, Depends(get_db)],
) -> ReportView:
    report = db.get(PotholeReport, str(report_id))
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    worker = db.get(Worker, str(payload.worker_id))
    if worker is None or not worker.active:
        raise HTTPException(status_code=404, detail="Worker not found")
    if report.status == ReportStatus.RESOLVED:
        raise HTTPException(status_code=409, detail="Resolved reports cannot be reassigned")
    report.assigned_worker_id = worker.id
    report.status = ReportStatus.IN_PROGRESS
    report.updated_at = utc_now()
    db.commit()
    db.refresh(report)
    return report_view(report)


@app.post("/api/worker/reports/{report_id}/resolve", response_model=ReportView)
async def resolve_report(
    report_id: UUID,
    worker: Annotated[Worker, Depends(worker_user)],
    db: Annotated[Session, Depends(get_db)],
    image: Annotated[UploadFile, File()],
    latitude: Annotated[float, Form(ge=-90, le=90)],
    longitude: Annotated[float, Form(ge=-180, le=180)],
    gps_accuracy: Annotated[float, Form(ge=0, le=10000)],
    captured_at: Annotated[datetime, Form()],
) -> ReportView:
    report = db.get(PotholeReport, str(report_id))
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    if report.assigned_worker_id != worker.id:
        raise HTTPException(status_code=403, detail="This report is not assigned to you")
    if report.status == ReportStatus.RESOLVED:
        raise HTTPException(status_code=409, detail="This report is already resolved")
    if captured_at.tzinfo is None or captured_at.utcoffset() is None:
        raise HTTPException(status_code=422, detail="captured_at must include a timezone")

    distance = haversine_metres(report.latitude, report.longitude, latitude, longitude)
    if gps_accuracy > 50:
        raise HTTPException(status_code=422, detail="Worker GPS accuracy must be 50 m or better")
    allowed_radius = min(
        50,
        max(get_settings().worker_resolution_radius_m, min(report.gps_accuracy, 50), gps_accuracy),
    )
    if distance > allowed_radius:
        raise HTTPException(
            status_code=422,
            detail=f"You are {distance:.1f} m from the ticket location. Move within {allowed_radius:.1f} m and retry.",
        )

    settings = get_settings()
    contents = await image.read(settings.max_image_bytes + 1)
    extension = validate_image(image.content_type, contents, settings.max_image_bytes)
    storage_dir = settings.image_storage_dir.resolve()
    storage_dir.mkdir(parents=True, exist_ok=True)
    resolution_filename = f"resolution-{report.report_id}{extension}"
    final_path = storage_dir / resolution_filename

    try:
        with tempfile.NamedTemporaryFile(dir=storage_dir, prefix=".resolution-", delete=False) as temp_file:
            temp_path = Path(temp_file.name)
            temp_file.write(contents)
            temp_file.flush()
            os.fsync(temp_file.fileno())
        os.replace(temp_path, final_path)
        resolved_time = captured_at.astimezone(timezone.utc)
        if resolved_time > utc_now():
            final_path.unlink(missing_ok=True)
            raise HTTPException(status_code=422, detail="captured_at cannot be in the future")
        report.resolution_image_path = resolution_filename
        report.resolution_latitude = latitude
        report.resolution_longitude = longitude
        report.resolution_gps_accuracy = gps_accuracy
        report.resolution_distance_m = distance
        report.resolution_allowed_radius_m = allowed_radius
        report.resolved_at = resolved_time
        report.status = ReportStatus.RESOLVED
        report.updated_at = utc_now()
        db.commit()
        db.refresh(report)
    except Exception:
        db.rollback()
        final_path.unlink(missing_ok=True)
        raise
    return report_view(report)


@app.get("/api/reports/{report_id}/resolution-image")
def get_resolution_image(
    report_id: UUID,
    _: Annotated[AdminUser, Depends(admin_user)],
    db: Annotated[Session, Depends(get_db)],
) -> Response:
    from fastapi.responses import FileResponse

    report = db.get(PotholeReport, str(report_id))
    if report is None:
        raise HTTPException(status_code=404, detail="Report not found")
    if not report.resolution_image_path:
        raise HTTPException(status_code=404, detail="Resolution image not found")
    path = ensure_report_image_path(get_settings().image_storage_dir.resolve(), report.resolution_image_path)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Stored resolution image is missing")
    media_type = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}.get(path.suffix)
    if media_type is None:
        raise HTTPException(status_code=500, detail="Stored resolution image format is unsupported")
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


frontend_dist = next(
    (
        path
        for path in (
            Path("/app/frontend/dist"),
            Path(__file__).resolve().parents[2] / "dist",
        )
        if path.is_dir()
    ),
    None,
)
if frontend_dist is not None:
    from starlette.responses import FileResponse
    from starlette.staticfiles import StaticFiles

    @app.get("/check", include_in_schema=False)
    @app.get("/check/", include_in_schema=False)
    def citizen_status_page() -> FileResponse:
        return FileResponse(frontend_dist / "index.html")

    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")
