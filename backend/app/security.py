from datetime import datetime, timedelta, timezone
import hmac

import jwt
from fastapi import HTTPException, Request, status
from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import AdminUser, Worker

password_hash = PasswordHash.recommended()
JWT_ALGORITHM = "HS256"
ADMIN_COOKIE_NAME = "civicpulse_admin"


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed_password: str) -> bool:
    return password_hash.verify(password, hashed_password)


def create_access_token(subject: str, role: str = "admin") -> str:
    settings = get_settings()
    expires = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    return jwt.encode({"sub": subject, "role": role, "exp": expires, "iat": datetime.now(timezone.utc)}, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def require_admin(request: Request, db: Session) -> AdminUser:
    settings = get_settings()
    token = request.cookies.get(ADMIN_COOKIE_NAME)
    if not token:
        authorization = request.headers.get("Authorization", "")
        scheme, _, credentials = authorization.partition(" ")
        if scheme.lower() == "bearer":
            token = credentials
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin authentication required")
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[JWT_ALGORITHM])
        subject = payload.get("sub")
        role = payload.get("role", "admin")
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired admin session") from exc
    if role != "admin" or not isinstance(subject, str):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid admin session")
    admin = db.get(AdminUser, subject)
    if admin is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Admin account no longer exists")
    return admin


def require_worker(request: Request, db: Session) -> Worker:
    settings = get_settings()
    authorization = request.headers.get("Authorization", "")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Worker authentication required")
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[JWT_ALGORITHM])
        subject = payload.get("sub")
        role = payload.get("role")
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired worker session") from exc
    if role != "worker" or not isinstance(subject, str):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid worker session")
    worker = db.get(Worker, subject)
    if worker is None or not worker.active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Worker account is unavailable")
    return worker


def require_mobile_token(request: Request) -> None:
    settings = get_settings()
    authorization = request.headers.get("Authorization", "")
    scheme, _, credentials = authorization.partition(" ")
    if scheme.lower() != "bearer" or not credentials or not hmac.compare_digest(credentials, settings.mobile_api_token):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Valid mobile app credentials required")
