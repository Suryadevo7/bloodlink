"""Operator commands: python -m bloodapp.cli migrate | create-admin --phone ... --name ..."""
from __future__ import annotations

import argparse
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import select

from .db import SessionLocal
from .deps import audit
from .models import Role, User
from .security import normalize_phone

ROOT = Path(__file__).resolve().parents[2]


def migrate(url: str | None = None) -> None:
    cfg = Config(str(ROOT / "alembic.ini"))
    if url:
        cfg.attributes["url"] = url
    command.upgrade(cfg, "head")


def create_admin(phone: str, name: str) -> User:
    phone = normalize_phone(phone)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.phone == phone)) or User(phone=phone)
        user.name, user.role, user.bank_id = name, Role.admin, None
        db.add(user)
        db.flush()
        audit(db, None, "admin.bootstrap", "user", user.id)
        db.commit()
        return user


def main() -> None:
    ap = argparse.ArgumentParser(prog="bloodapp")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate")
    a = sub.add_parser("create-admin")
    a.add_argument("--phone", required=True)
    a.add_argument("--name", required=True)
    args = ap.parse_args()
    if args.cmd == "migrate":
        migrate()
        print("database migrated to head")
    elif args.cmd == "create-admin":
        u = create_admin(args.phone, args.name)
        print(f"admin ready: {u.phone} ({u.id})")


if __name__ == "__main__":
    main()
