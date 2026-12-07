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
    image_url: str = ""


class MobileReportResult(BaseModel):
    report_id: UUID
    latitude: float
    longitude: float
    gps_accuracy: float
    status: ReportStatus
    upload_result: str


class DashboardSummary(BaseModel):
    total: int
    submitted: int
    in_progress: int
    resolved: int
