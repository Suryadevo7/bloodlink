"""Backend test fixtures: a real PostgreSQL test database, migrated with Alembic."""
import os

os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("OTP_PROVIDER", "console")
os.environ.setdefault("PUSH_PROVIDER", "console")
os.environ.setdefault("RATE_LIMIT_AUTH_PER_MIN", "100000")
os.environ.setdefault("RATE_LIMIT_PER_MIN", "100000")
TEST_DB = os.environ.get("TEST_DATABASE_URL",
                         "postgresql+psycopg://bloodlink:bloodlink@localhost:5432/bloodlink_test")
os.environ["DATABASE_URL"] = TEST_DB

from datetime import datetime, timezone  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from bloodapp import db as dbmod  # noqa: E402
from bloodapp.cli import create_admin, migrate  # noqa: E402
from bloodapp.db import Base  # noqa: E402
from bloodapp.settings import set_clock  # noqa: E402

FIXED_NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="session", autouse=True)
def database():
    eng = create_engine(TEST_DB)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    eng.dispose()
    migrate(TEST_DB)
    dbmod.configure(TEST_DB)
    yield


@pytest.fixture(autouse=True)
def clean_db():
    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with dbmod.engine().begin() as c:
        c.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    from bloodapp import notify
    notify.ConsoleSms.sent.clear()
    notify.ConsolePush.sent.clear()
    set_clock(lambda: FIXED_NOW)
    yield
    set_clock(None)


@pytest.fixture
def client():
    from bloodapp.main import create_app
    with TestClient(create_app()) as c:
        yield c


def login(client, phone: str) -> str:
    r = client.post("/auth/otp/request", json={"phone": phone})
    assert r.status_code == 200, r.text
    code = r.json()["dev_code"]
    r = client.post("/auth/otp/verify", json={"phone": phone, "code": code})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin_token(client):
    create_admin("9000000001", "Platform Admin")
    return login(client, "9000000001")


POLICY = "2026-11"


def make_donor(client, phone="9876543210", group="A+", sex="male", dob="1995-04-10",
               last=None, lat=17.41, lon=78.47, push=False) -> str:
    tok = login(client, phone)
    h = auth(tok)
    assert client.post("/me/consents", json={"purpose": "donor_matching", "granted": True,
                                              "policy_version": POLICY}, headers=h).status_code == 200
    r = client.put("/me/donor-profile", headers=h, json={
        "name": f"Donor {phone[-4:]}", "blood_group": group, "sex": sex, "date_of_birth": dob,
        "lat": lat, "lon": lon, "last_donation_date": last, "available": True})
    assert r.status_code == 200, r.text
    if push:
        client.post("/me/consents", json={"purpose": "push_notifications", "granted": True,
                                          "policy_version": POLICY}, headers=h)
        assert client.put("/me/push-token", json={"token": f"fcm-token-{phone}"}, headers=h).status_code == 200
    return tok
