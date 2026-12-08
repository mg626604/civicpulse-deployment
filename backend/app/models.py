from datetime import datetime, timezone
from enum import StrEnum
from uuid import uuid4

from sqlalchemy import CheckConstraint, DateTime, Enum, Float, Index, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ReportStatus(StrEnum):
    SUBMITTED = "Submitted"
    IN_PROGRESS = "In Progress"
    RESOLVED = "Resolved"


class AdminUser(Base):
    __tablename__ = "admin_users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class Worker(Base):
    __tablename__ = "workers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(255))
    active: Mapped[bool] = mapped_column(default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class PotholeReport(Base):
    __tablename__ = "pothole_reports"
    __table_args__ = (
        CheckConstraint("latitude >= -90 AND latitude <= 90", name="ck_report_latitude"),
        CheckConstraint("longitude >= -180 AND longitude <= 180", name="ck_report_longitude"),
        CheckConstraint("gps_accuracy >= 0", name="ck_report_gps_accuracy"),
        CheckConstraint("detection_confidence >= 0.7 AND detection_confidence <= 1", name="ck_report_confidence"),
        UniqueConstraint("device_report_id", name="uq_report_device_report_id"),
        Index("ix_pothole_reports_coordinates", "latitude", "longitude"),
        Index("ix_pothole_reports_status_uploaded", "status", "uploaded_at"),
    )

    report_id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid4()))
    image_path: Mapped[str] = mapped_column(String(500), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    gps_accuracy: Mapped[float] = mapped_column(Float, nullable=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    detection_confidence: Mapped[float] = mapped_column(Float, nullable=False)
    detection_model: Mapped[str] = mapped_column(String(120), nullable=False)
    device_report_id: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[ReportStatus] = mapped_column(
        Enum(ReportStatus, native_enum=False, length=20, values_callable=lambda enum: [item.value for item in enum]),
        default=ReportStatus.SUBMITTED,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False)
    assigned_worker_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    resolution_image_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    resolution_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolution_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolution_gps_accuracy: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    citizen_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolution_distance_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    resolution_allowed_radius_m: Mapped[float | None] = mapped_column(Float, nullable=True)
