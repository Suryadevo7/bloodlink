"""API request/response schemas (Pydantic v2)."""
from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field, field_validator

from .eligibility import BLOOD_GROUPS
from .security import normalize_phone


class PhoneIn(BaseModel):
    phone: str

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        return normalize_phone(v)


class OtpVerifyIn(PhoneIn):
    code: str = Field(pattern=r"^\d{6}$")


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    is_new_user: bool


class ConsentIn(BaseModel):
    purpose: str = Field(pattern=r"^(donor_matching|push_notifications)$")
    granted: bool
    policy_version: str = Field(min_length=1, max_length=20)


class DonorProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    blood_group: str
    sex: str = Field(pattern=r"^(male|female|other)$")
    date_of_birth: date
    lat: float = Field(ge=6.0, le=38.0)     # India bounding box
    lon: float = Field(ge=68.0, le=98.0)
    last_donation_date: date | None = None
    available: bool = True

    @field_validator("blood_group")
    @classmethod
    def _group(cls, v: str) -> str:
        v = v.strip().upper()
        if v not in BLOOD_GROUPS:
            raise ValueError(f"blood_group must be one of {BLOOD_GROUPS}")
        return v


class AvailabilityIn(BaseModel):
    available: bool


class PushTokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=4096)


class BankIn(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9\-]{2,20}$")
    name: str = Field(min_length=2, max_length=160)
    kind: str = "hospital"
    city: str = Field(min_length=2, max_length=80)
    lat: float = Field(ge=6.0, le=38.0)
    lon: float = Field(ge=68.0, le=98.0)
    license_no: str | None = None
    phone: str | None = None


class StaffIn(PhoneIn):
    name: str = Field(min_length=1, max_length=120)
    bank_id: str | None = None
    role: str = Field(default="staff", pattern=r"^(staff|admin)$")


def _norm_group(v: str) -> str:
    v = v.strip().upper()
    if v not in BLOOD_GROUPS:
        raise ValueError(f"blood_group must be one of {BLOOD_GROUPS}")
    return v


class DonationIn(BaseModel):
    blood_group: str
    units: int = Field(ge=1, le=200)
    source: str = Field(default="walk_in", pattern=r"^(walk_in|camp|recall)$")
    shelf_life_days: int = Field(default=35, ge=21, le=42)
    donor_phone: str | None = None  # links the donation to a registered donor (updates eligibility)

    @field_validator("blood_group")
    @classmethod
    def _group(cls, v: str) -> str:
        return _norm_group(v)

    @field_validator("donor_phone")
    @classmethod
    def _p(cls, v):
        return None if v in (None, "") else normalize_phone(v)


class UsageIn(BaseModel):
    blood_group: str
    units: int = Field(ge=1, le=200)

    @field_validator("blood_group")
    @classmethod
    def _group(cls, v: str) -> str:
        return _norm_group(v)


class DiscardIn(UsageIn):
    reason: str = Field(pattern=r"^(tti_reactive|damaged|quality|other)$")


class LevelIn(BaseModel):
    safe_level: int = Field(ge=0, le=10000)
    target_level: int = Field(ge=1, le=10000)


class LevelsIn(BaseModel):
    levels: dict[str, LevelIn]

    @field_validator("levels")
    @classmethod
    def _keys(cls, v):
        out = {}
        for k, lv in v.items():
            g = _norm_group(k)
            if lv.target_level < lv.safe_level:
                raise ValueError(f"{g}: target_level must be >= safe_level")
            out[g] = lv
        return out


class RequestIn(BaseModel):
    blood_group: str
    units_needed: int = Field(ge=1, le=50)
    urgency: str | None = Field(default=None, pattern=r"^(critical|high|standard)$")
    notify_count: int = Field(default=10, ge=1, le=30)
    note: str | None = Field(default=None, max_length=280)

    @field_validator("blood_group")
    @classmethod
    def _group(cls, v: str) -> str:
        return _norm_group(v)


class NotifyMoreIn(BaseModel):
    count: int = Field(default=10, ge=1, le=30)


class CloseRequestIn(BaseModel):
    status: str = Field(pattern=r"^(fulfilled|cancelled)$")


class OutcomeIn(BaseModel):
    outcome: str = Field(pattern=r"^(donated|no_show)$")
    shelf_life_days: int = Field(default=35, ge=21, le=42)


class RespondIn(BaseModel):
    accept: bool
