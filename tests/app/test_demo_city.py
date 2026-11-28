"""Demo city: seeded from the synthetic world, scored by the trained model, kept moving by the feeder."""
from datetime import timedelta

from sqlalchemy import func, select

from bloodapp import demo
from bloodapp.db import SessionLocal
from bloodapp.models import Bank, RiskSnapshot, StockEvent, User
from bloodapp.settings import set_clock

from .conftest import FIXED_NOW, auth


def test_seed_and_model_risk(pipeline, client, admin_token):
    with SessionLocal() as db:
        info = demo.seed(db)
    assert info["banks"] == 20 and info["donors"] == 5000 and info["anchor"] == "2026-05-31"
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(User).where(User.is_demo.is_(True))) == 5000
        phones = db.scalars(select(User.phone).where(User.is_demo.is_(True)).limit(3)).all()
    assert all(p.startswith("+910") for p in phones)  # never a valid Indian mobile number

    r = client.get("/risk", headers=auth(admin_token)).json()
    assert len(r["items"]) == 160
    methods = {it["method"] for it in r["items"]}
    assert methods == {"model"}
    assert all(0 <= it["risk"] <= 1 for it in r["items"])
    assert sum(r["summary"].values()) == 160

    # next day: the feeder replays synthetic events before closing, and a new forecast is stored
    set_clock(lambda: FIXED_NOW + timedelta(days=1))
    r2 = client.get("/risk", headers=auth(admin_token)).json()
    assert {it["forecast_as_of"] for it in r2["items"]} == {"2026-06-01"}
    with SessionLocal() as db:
        n_ev = db.scalar(select(func.count()).select_from(StockEvent))
        n_snap = db.scalar(select(func.count()).select_from(RiskSnapshot))
        bank = db.scalar(select(Bank).where(Bank.code == "DEMO-B00"))
    assert n_ev > 100 and n_snap == 320
    # calling again does not duplicate anything (idempotent close and forecast)
    client.get("/risk", headers=auth(admin_token))
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(StockEvent)) == n_ev
    assert bank is not None


def test_demo_requests_never_reach_real_donors(pipeline, client, admin_token):
    from .conftest import make_donor
    with SessionLocal() as db:
        demo.seed(db)
        bank = db.scalar(select(Bank).where(Bank.code == "DEMO-B03"))
    make_donor(client, phone="9800000001", group="O+", lat=bank.lat, lon=bank.lon, push=True)
    r = client.post(f"/banks/{bank.id}/requests", json={"blood_group": "O+", "units_needed": 2, "notify_count": 10},
                    headers=auth(admin_token))
    assert r.status_code == 201
    contacts = r.json()["contacts"]
    assert len(contacts) == 10
    from bloodapp import notify
    assert notify.ConsolePush.sent == []
    with SessionLocal() as db:
        from bloodapp.models import RequestContact
        uids = db.scalars(select(RequestContact.donor_user_id)).all()
        assert all(u.startswith("demo-donor-") for u in uids)
