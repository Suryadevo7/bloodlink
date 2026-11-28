"""Blood banks (public directory) and admin onboarding of banks and staff."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import stock
from ..db import get_db
from ..deps import audit, require
from ..models import Bank, Role, User
from ..schemas import BankIn, StaffIn

router = APIRouter(tags=["banks"])


def bank_out(b: Bank) -> dict:
    return {"id": b.id, "code": b.code, "name": b.name, "kind": b.kind, "city": b.city,
            "lat": b.lat, "lon": b.lon, "phone": b.phone, "is_demo": b.is_demo}


@router.get("/banks")
def list_banks(city: str | None = None, db: Session = Depends(get_db)):
    q = select(Bank).where(Bank.is_active.is_(True)).order_by(Bank.code)
    if city:
        q = q.where(Bank.city.ilike(city))
    return [bank_out(b) for b in db.scalars(q)]


@router.post("/admin/banks", status_code=201)
def create_bank(body: BankIn, request: Request, admin: User = Depends(require(Role.admin)),
                db: Session = Depends(get_db)):
    if db.scalar(select(Bank).where(Bank.code == body.code)):
        raise HTTPException(409, f"bank code {body.code} already exists")
    b = Bank(**body.model_dump())
    db.add(b)
    db.flush()
    stock.create_default_levels(db, b.id)
    audit(db, admin, "bank.create", "bank", b.id, {"code": b.code}, request)
    db.commit()
    return bank_out(b)


@router.post("/admin/staff", status_code=201)
def create_staff(body: StaffIn, request: Request, admin: User = Depends(require(Role.admin)),
                 db: Session = Depends(get_db)):
    role = Role(body.role)
    if role == Role.staff:
        if not body.bank_id or db.get(Bank, body.bank_id) is None:
            raise HTTPException(422, "staff accounts need an existing bank_id")
    user = db.scalar(select(User).where(User.phone == body.phone))
    if user and user.donor is not None:
        raise HTTPException(409, "this phone is registered as a donor; staff need a separate work number")
    if user is None:
        user = User(phone=body.phone)
        db.add(user)
    user.name, user.role, user.bank_id = body.name, role, body.bank_id if role == Role.staff else None
    db.flush()
    audit(db, admin, "staff.upsert", "user", user.id, {"role": role.value, "bank_id": user.bank_id}, request)
    db.commit()
    return {"id": user.id, "phone": user.phone, "name": user.name, "role": user.role.value, "bank_id": user.bank_id}
