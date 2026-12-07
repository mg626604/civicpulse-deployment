import hashlib
import hmac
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
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import Base, SessionLocal, engine, get_db
from app.models import AdminUser, PotholeReport, ReportStatus, utc_now
from app.schemas import AdminLogin, AdminView, DashboardSummary, MobileReportResult, ReportView, StatusUpdate
from app.security import ADMIN_COOKIE_NAME, create_access_token, hash_password, require_admin, require_mobile_token, verify_password

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
DEVICE_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{1,100}$")


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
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


def report_view(report: PotholeReport) -> ReportView:
    return ReportView.model_validate(report).model_copy(update={"image_url": f"/api/reports/{report.report_id}/image"})


def ensure_report_image_path(storage_dir: Path, image_path: str) -> Path:
    path = (storage_dir / image_path).resolve()
    if path.parent != storage_dir.resolve():
        raise HTTPException(status_code=500, detail="Invalid stored image path")
    return path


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
) -> MobileReportResult:
    require_mobile_token(request)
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
            )
            if same_submission:
                return MobileReportResult(
                    report_id=UUID(existing.report_id),
                    latitude=existing.latitude,
                    longitude=existing.longitude,
                    gps_accuracy=existing.gps_accuracy,
                    status=existing.status,
                    upload_result="already_uploaded",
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

    app.mount("/", StaticFiles(directory=frontend_dist, html=True), name="frontend")
