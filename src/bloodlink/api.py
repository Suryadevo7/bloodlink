"""FastAPI service: ingest events, serve shortage risk and donor shortlists."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

from fastapi import FastAPI, HTTPException, Path, Query
from pydantic import BaseModel, Field, field_validator, model_validator

from . import config as C
from .live import LiveStore

log = logging.getLogger("bloodlink.api")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

GROUP_ALIASES = {g.replace("+", "pos").replace("-", "neg").lower(): g for g in C.BLOOD_GROUPS}
STATE: dict[str, LiveStore] = {}


def normalize_group(g: str) -> str:
    g = g.strip().upper().replace(" ", "+")  # a raw '+' in a query string decodes to a space
    if g in C.BLOOD_GROUPS:
        return g
    alias = GROUP_ALIASES.get(g.lower())
    if alias:
        return alias
    raise ValueError(f"unknown blood group {g!r}; expected one of {C.BLOOD_GROUPS}")


class Event(BaseModel):
    event_type: Literal["donation", "usage"]
    bank_id: str = Field(pattern=r"^B\d{2}$")
    blood_group: str
    units: int = Field(ge=1, le=500)
    timestamp: datetime
    donor_id: str | None = Field(default=None, pattern=r"^D\d{5}$")
    source: Literal["walk_in", "recall"] | None = None

    @field_validator("blood_group")
    @classmethod
    def _group(cls, v: str) -> str:
        return normalize_group(v)

    @model_validator(mode="after")
    def _donor_only_on_donation(self):
        if self.event_type == "usage" and (self.donor_id or self.source):
            raise ValueError("donor_id/source are only valid for donation events")
        return self


class EventBatch(BaseModel):
    events: list[Event] = Field(min_length=1, max_length=5000)


class RiskItem(BaseModel):
    bank_id: str
    blood_group: str
    inventory_end: int
    safe_level: int
    days_of_stock: float
    expiring_3d: int
    in_shortage: bool
    risk: float
    alert: bool
    level: str


class RiskResponse(BaseModel):
    as_of: str
    horizon_hours: int
    threshold: float
    items: list[RiskItem]


def store() -> LiveStore:
    if "store" not in STATE:
        STATE["store"] = LiveStore()
    return STATE["store"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = store()
    log.info("live store ready: last closed day %s", s.health()["last_closed_day"])
    yield


app = FastAPI(title="bloodlink", version="1.0.0", lifespan=lifespan,
              description="72-hour blood shortage forecasts and donor recommendations (synthetic data).")


@app.get("/health")
def health():
    return store().health()


@app.post("/events")
def post_events(payload: Event | EventBatch):
    s = store()
    events = payload.events if isinstance(payload, EventBatch) else [payload]
    banks = set(s.banks.bank_id)
    for e in events:
        if e.bank_id not in banks:
            raise HTTPException(404, f"unknown bank {e.bank_id}")
        if e.donor_id and e.donor_id not in s.donor_state.idx:
            raise HTTPException(404, f"unknown donor {e.donor_id}")
    try:
        res = s.ingest([e.model_dump() for e in events])
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if res["days_closed"]:
        log.info("closed %d day(s); risk now as of %s", res["days_closed"], res["last_closed_day"])
    return res


@app.get("/risk", response_model=RiskResponse)
def get_risk(bank_id: str | None = Query(default=None, pattern=r"^B\d{2}$"),
             blood_group: str | None = None):
    s = store()
    if blood_group:
        try:
            blood_group = normalize_group(blood_group)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    if bank_id and bank_id not in set(s.banks.bank_id):
        raise HTTPException(404, f"unknown bank {bank_id}")
    df = s.risk(bank_id, blood_group)
    items = df.drop(columns=["date"]).round({"risk": 6, "days_of_stock": 2}).to_dict(orient="records")
    return {"as_of": str(df.date.iloc[0].date()) if len(df) else "", "horizon_hours": C.HORIZON_DAYS * 24,
            "threshold": s.forecast["threshold"], "items": items}


@app.get("/donors/{bank_id}/{blood_group}")
def get_donors(bank_id: str = Path(pattern=r"^B\d{2}$"), blood_group: str = Path(),
               k: int = Query(default=10, ge=1, le=50), hour: int = Query(default=18, ge=0, le=23),
               preview: bool = False):
    s = store()
    try:
        group = normalize_group(blood_group)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if bank_id not in set(s.banks.bank_id):
        raise HTTPException(404, f"unknown bank {bank_id}")
    return s.donors(bank_id, group, k=k, hour=hour, preview=preview)


@app.get("/banks")
def get_banks():
    return store().banks.to_dict(orient="records")
