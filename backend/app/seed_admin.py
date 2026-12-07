import argparse
import getpass

from sqlalchemy import select

from app.database import Base, SessionLocal, engine
from app.models import AdminUser
from app.security import hash_password


def main() -> None:
    parser = argparse.ArgumentParser(description="Create or update a CivicPulse administrator account.")
    parser.add_argument("--email", required=True, help="Administrator email address")
    args = parser.parse_args()
    password = getpass.getpass("New admin password (minimum 12 characters): ")
    confirm = getpass.getpass("Confirm password: ")
    if len(password) < 12:
        raise SystemExit("Password must contain at least 12 characters.")
    if password != confirm:
        raise SystemExit("Passwords do not match.")

    Base.metadata.create_all(bind=engine)
    with SessionLocal.begin() as db:
        admin = db.scalar(select(AdminUser).where(AdminUser.email == args.email.lower()))
        if admin is None:
            admin = AdminUser(email=args.email.lower(), password_hash=hash_password(password))
            db.add(admin)
        else:
            admin.password_hash = hash_password(password)
    print(f"Admin account created or updated: {args.email.lower()}")


if __name__ == "__main__":
    main()
