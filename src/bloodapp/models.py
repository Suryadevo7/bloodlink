"""Database models."""
from __future__ import annotations

import enum
import uuid
from datetime import date, datetime

from sqlalchemy import (JSON, Boolean, CheckConstraint, Date, DateTime, Enum, Float, ForeignKey, Index, Integer,
                        String, Text, func)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class Role(str, enum.Enum):
    donor = "donor"
    staff = "staff"
    admin = "admin"


class Sex(str, enum.Enum):
    male = "male"
    female = "female"
    other = "other"


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    phone: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    name: Mapped[str | None] = mapped_column(String(120))
    role: Mapped[Role] = mapped_column(Enum(Role, name="role"), default=Role.donor)
    bank_id: Mapped[str | None] = mapped_column(ForeignKey("banks.id"), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    donor: Mapped[DonorProfile | None] = relationship(back_populates="user", uselist=False,
                                                      cascade="all, delete-orphan")
    bank: Mapped[Bank | None] = relationship()


class DonorProfile(Base):
    __tablename__ = "donor_profiles"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    blood_group: Mapped[str] = mapped_column(String(3))
    group_verified: Mapped[bool] = mapped_column(Boolean, default=False)  # set by bank staff after testing
    sex: Mapped[Sex] = mapped_column(Enum(Sex, name="sex"))
    date_of_birth: Mapped[date] = mapped_column(Date)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    last_donation_date: Mapped[date | None] = mapped_column(Date)
    available: Mapped[bool] = mapped_column(Boolean, default=True)
    # history used by the response model (imported/self-reported totals before joining the app)
    donations_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    prior_contacts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    prior_responses: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    push_token: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(),
                                                 onupdate=func.now())
    user: Mapped[User] = relationship(back_populates="donor")


class Consent(Base):
    """Append-only consent ledger: the latest row per (user, purpose) is the current state."""
    __tablename__ = "consents"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(40))
    policy_version: Mapped[str] = mapped_column(String(20))
    granted: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OtpChallenge(Base):
    __tablename__ = "otp_challenges"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    phone: Mapped[str] = mapped_column(String(16), index=True)
    code_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    consumed: Mapped[bool] = mapped_column(Boolean, default=False)


class Bank(Base):
    __tablename__ = "banks"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(40), default="hospital")
    city: Mapped[str] = mapped_column(String(80))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    license_no: Mapped[str | None] = mapped_column(String(60))
    phone: Mapped[str | None] = mapped_column(String(16))
    is_demo: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # 'rule' (days-of-stock) until a model has been validated on this bank's own data; 'model' for demo banks
    forecast_method: Mapped[str] = mapped_column(String(10), default="rule", server_default="rule")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class GroupLevel(Base):
    """Per bank and blood group: below `safe_level` is a shortage; `target_level` is the stock the bank aims for."""
    __tablename__ = "group_levels"
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id", ondelete="CASCADE"), primary_key=True)
    blood_group: Mapped[str] = mapped_column(String(3), primary_key=True)
    safe_level: Mapped[int] = mapped_column(Integer)
    target_level: Mapped[int] = mapped_column(Integer)


class StockEvent(Base):
    """Every stock movement entered by staff (or the demo feeder)."""
    __tablename__ = "stock_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), index=True)
    blood_group: Mapped[str] = mapped_column(String(3))
    kind: Mapped[str] = mapped_column(String(12))            # donation | usage | discard
    source: Mapped[str | None] = mapped_column(String(20))   # walk_in | camp | recall (donations); reason (discards)
    units: Mapped[int] = mapped_column(Integer)              # requested units
    units_applied: Mapped[int] = mapped_column(Integer)      # units actually added / issued / removed
    unmet: Mapped[int] = mapped_column(Integer, default=0)   # usage that could not be served
    day: Mapped[date] = mapped_column(Date, index=True)      # local (IST) business day
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[str | None] = mapped_column(String(36))
    donor_user_id: Mapped[str | None] = mapped_column(String(36))
    __table_args__ = (Index("ix_stock_events_bank_day", "bank_id", "day"),)


class Batch(Base):
    """A lot of red-cell units with one collection date. Units are issued oldest-expiry first."""
    __tablename__ = "batches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), index=True)
    blood_group: Mapped[str] = mapped_column(String(3))
    collected_on: Mapped[date] = mapped_column(Date)
    expires_on: Mapped[date] = mapped_column(Date)   # first day the units are no longer usable
    units_initial: Mapped[int] = mapped_column(Integer)
    units_remaining: Mapped[int] = mapped_column(Integer)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("stock_events.id"))
    __table_args__ = (CheckConstraint("units_remaining >= 0"),
                      Index("ix_batches_bank_group_exp", "bank_id", "blood_group", "expires_on"))


class BatchDraw(Base):
    """Units taken out of a batch (issued or discarded). Lets stock be reconstructed for any past day."""
    __tablename__ = "batch_draws"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"), index=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("stock_events.id"))
    day: Mapped[date] = mapped_column(Date)
    units: Mapped[int] = mapped_column(Integer)


class DailyStock(Base):
    """One closed business day per bank and blood group: the forecaster's input history."""
    __tablename__ = "daily_stock"
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id", ondelete="CASCADE"), primary_key=True)
    blood_group: Mapped[str] = mapped_column(String(3), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    donations_in: Mapped[int] = mapped_column(Integer)
    donations_walkin: Mapped[int] = mapped_column(Integer)
    donations_recalled: Mapped[int] = mapped_column(Integer)
    units_used: Mapped[int] = mapped_column(Integer)
    unmet_units: Mapped[int] = mapped_column(Integer)
    units_expired: Mapped[int] = mapped_column(Integer)
    units_discarded: Mapped[int] = mapped_column(Integer, default=0)
    expiring_3d: Mapped[int] = mapped_column(Integer)
    inventory_end: Mapped[int] = mapped_column(Integer)
    safe_level: Mapped[int] = mapped_column(Integer)
    target_level: Mapped[int] = mapped_column(Integer)


class RiskSnapshot(Base):
    """The forecast made at the close of each day (kept for monitoring and audits)."""
    __tablename__ = "risk_snapshots"
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id", ondelete="CASCADE"), primary_key=True)
    blood_group: Mapped[str] = mapped_column(String(3), primary_key=True)
    as_of: Mapped[date] = mapped_column(Date, primary_key=True)
    method: Mapped[str] = mapped_column(String(10))
    risk: Mapped[float | None] = mapped_column(Float)
    level: Mapped[str] = mapped_column(String(10))
    inventory_end: Mapped[int] = mapped_column(Integer)
    safe_level: Mapped[int] = mapped_column(Integer)
    days_of_stock: Mapped[float | None] = mapped_column(Float)
    features: Mapped[dict | None] = mapped_column(JSON)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class DonationRequest(Base):
    """A bank asks registered donors to come and donate."""
    __tablename__ = "donation_requests"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    bank_id: Mapped[str] = mapped_column(ForeignKey("banks.id"), index=True)
    blood_group: Mapped[str] = mapped_column(String(3))
    units_needed: Mapped[int] = mapped_column(Integer)
    urgency: Mapped[str] = mapped_column(String(10))          # critical | high | standard
    status: Mapped[str] = mapped_column(String(10), default="open")  # open | fulfilled | cancelled | expired
    note: Mapped[str | None] = mapped_column(String(280))
    created_by: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class RequestContact(Base):
    """One donor notified about one request, and what happened."""
    __tablename__ = "request_contacts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(ForeignKey("donation_requests.id", ondelete="CASCADE"), index=True)
    donor_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    rank: Mapped[int] = mapped_column(Integer)
    p_response: Mapped[float] = mapped_column(Float)
    score: Mapped[float] = mapped_column(Float)
    distance_km: Mapped[float] = mapped_column(Float)
    # notified | accepted | declined | donated | no_show | expired
    status: Mapped[str] = mapped_column(String(10), default="notified")
    push_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    notified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    __table_args__ = (Index("uq_request_donor", "request_id", "donor_user_id", unique=True),)


class AppMeta(Base):
    __tablename__ = "app_meta"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    actor_id: Mapped[str | None] = mapped_column(String(36), index=True)
    action: Mapped[str] = mapped_column(String(60))
    entity: Mapped[str | None] = mapped_column(String(40))
    entity_id: Mapped[str | None] = mapped_column(String(64))
    detail: Mapped[dict | None] = mapped_column(JSON)
    ip: Mapped[str | None] = mapped_column(String(64))


__all__ = ["Role", "Sex", "User", "DonorProfile", "Consent", "OtpChallenge", "Bank", "GroupLevel", "StockEvent",
           "Batch", "BatchDraw", "DailyStock", "RiskSnapshot", "DonationRequest", "RequestContact", "AppMeta", "AuditLog"]
