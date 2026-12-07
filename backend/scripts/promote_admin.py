"""Promote a signed-up user to Admin (Level 1, Department All) without needing psql."""

from __future__ import annotations

import sys
from pathlib import Path

from sqlalchemy import select

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.db.models import UserAccess  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402


def main() -> int:
    if len(sys.argv) < 2:
        print("Usage: python scripts/promote_admin.py <email>")
        return 1
    email = sys.argv[1].strip().lower()
    db = SessionLocal()
    try:
        user = db.scalar(select(UserAccess).where(UserAccess.email == email))
        if user is None:
            print(f"No user found with email '{email}'. Sign in and visit /chat once first.")
            return 1
        user.role = "admin"
        user.level = 1
        user.department = "all"
        user.updated_by = "promote_admin_cli"
        db.commit()
        print(f"Promoted {email} ({user.user_id}) -> role=admin, level=1, department=all")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
