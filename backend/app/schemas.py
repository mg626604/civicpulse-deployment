from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models import ReportStatus


class AdminLogin(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class AdminView(BaseModel):
    email: EmailStr


class StatusUpdate(BaseModel):
    status: ReportStatus


class WorkerLogin(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class WorkerView(BaseModel):
    worker_id: UUID
    email: EmailStr
    name: str
    access_token: str = ""


class ReportAssignment(BaseModel):
    worker_id: UUID


class WorkerResolution(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    report_id: UUID
    latitude: float
    longitude: float
    gps_accuracy: float
    status: ReportStatus


class ReportView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    report_id: UUID
    latitude: float
    longitude: float
    gps_accuracy: float
    captured_at: datetime
    uploaded_at: datetime
    detection_confidence: float
    detection_model: str
    device_report_id: str
    status: ReportStatus
    created_at: datetime
    updated_at: datetime
    assigned_worker_id: UUID | None = None
    resolution_latitude: float | None = None
    resolution_longitude: float | None = None
    resolution_gps_accuracy: float | None = None
    resolved_at: datetime | None = None
    resolution_distance_m: float | None = None
    resolution_allowed_radius_m: float | None = None
    resolution_image_url: str = ""
    image_url: str = ""


class MobileReportResult(BaseModel):
    report_id: UUID
    latitude: float
    longitude: float
    gps_accuracy: float
    status: ReportStatus
    upload_result: str
    citizen_token: str


class CitizenReportStatus(BaseModel):
    report_id: UUID
    status: ReportStatus
    submitted_at: datetime
    resolved_at: datetime | None = None
    resolution_image_available: bool


class DashboardSummary(BaseModel):
    total: int
    submitted: int
    in_progress: int
    resolved: int
