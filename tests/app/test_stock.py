from datetime import date, timedelta

import pytest
from sqlalchemy import select

from bloodapp import forecast, stock
from bloodapp.db import SessionLocal
from bloodapp.models import Bank, DailyStock
from bloodapp.settings import set_clock

from .conftest import FIXED_NOW, auth, login, make_donor

BANK = {"code": "HYD-001", "name": "City General Blood Centre", "city": "Hyderabad", "lat": 17.4, "lon": 78.48}
TODAY = date(2026, 6, 1)


@pytest.fixture
def bank_and_staff(client, admin_token):
    h = auth(admin_token)
    bank_id = client.post("/admin/banks", json=BANK, headers=h).json()["id"]
    client.post("/admin/staff", json={"phone": "9111111111", "name": "Nurse", "bank_id": bank_id}, headers=h)
    return bank_id, auth(login(client, "9111111111"))


def at(day: date):
    set_clock(lambda: FIXED_NOW + timedelta(days=(day - TODAY).days))


def test_donation_usage_and_live_stock(client, bank_and_staff):
    bank_id, h = bank_and_staff
    r = client.post(f"/banks/{bank_id}/stock/donations", json={"blood_group": "A+", "units": 10}, headers=h)
    assert r.status_code == 201
    r = client.post(f"/banks/{bank_id}/stock/usage", json={"blood_group": "a+", "units": 4}, headers=h)
    assert r.json()["served"] == 4 and r.json()["unmet"] == 0
    r = client.post(f"/banks/{bank_id}/stock/usage", json={"blood_group": "A+", "units": 9}, headers=h)
    assert r.json()["served"] == 6 and r.json()["unmet"] == 3
    g = {x["blood_group"]: x for x in client.get(f"/banks/{bank_id}/stock", headers=h).json()["groups"]}
    assert g["A+"]["stock"] == 0 and g["A+"]["level"] == "shortage"


def test_staff_scoped_to_own_bank(client, admin_token, bank_and_staff):
    bank_id, h = bank_and_staff
    other = client.post("/admin/banks", json={**BANK, "code": "HYD-002"}, headers=auth(admin_token)).json()["id"]
    assert client.post(f"/banks/{other}/stock/donations", json={"blood_group": "A+", "units": 1},
                       headers=h).status_code == 403
    donor = auth(make_donor(client))
    assert client.get(f"/banks/{bank_id}/stock", headers=donor).status_code == 403
    assert client.get("/risk", headers=donor).status_code == 403


def test_fifo_by_expiry_and_expiry_day():
    with SessionLocal() as db:
        b = Bank(code="T1", name="t", city="c", lat=17.4, lon=78.4)
        db.add(b)
        db.flush()
        stock.create_default_levels(db, b.id)
        d0 = date(2026, 1, 1)
        stock.add_donation(db, b.id, "O+", 5, day=d0, shelf_life_days=35)          # expires 2026-02-05
        stock.add_donation(db, b.id, "O+", 5, day=d0 + timedelta(days=2), shelf_life_days=21)  # expires 2026-01-24
        db.flush()
        # shorter-shelf-life batch expires first, so it is issued first even though it is newer
        stock.issue(db, b.id, "O+", 3, day=d0 + timedelta(days=3))
        db.flush()
        assert stock.current_stock(db, b.id, d0 + timedelta(days=3))["O+"] == 7
        assert stock.current_stock(db, b.id, date(2026, 1, 23))["O+"] == 7   # last usable day of the 21-day batch
        assert stock.current_stock(db, b.id, date(2026, 1, 24))["O+"] == 5   # its 2 remaining units expired
        assert stock.current_stock(db, b.id, date(2026, 2, 5))["O+"] == 0
        db.rollback()


def test_day_close_reconstructs_past_days_exactly(client, bank_and_staff):
    bank_id, h = bank_and_staff
    at(date(2026, 6, 1))
    client.post(f"/banks/{bank_id}/stock/donations", json={"blood_group": "B+", "units": 8, "shelf_life_days": 21}, headers=h)
    at(date(2026, 6, 2))
    client.post(f"/banks/{bank_id}/stock/usage", json={"blood_group": "B+", "units": 3}, headers=h)
    at(date(2026, 6, 25))  # closes 1..24 June in one go, long after the fact
    assert client.get(f"/banks/{bank_id}/stock", headers=h).status_code == 401  # 7-day session expired
    h = auth(login(client, "9111111111"))
    assert client.get(f"/banks/{bank_id}/stock", headers=h).status_code == 200
    with SessionLocal() as db:
        rows = {r.day: r for r in db.scalars(select(DailyStock).where(
            DailyStock.bank_id == bank_id, DailyStock.blood_group == "B+"))}
    assert rows[date(2026, 6, 1)].inventory_end == 8 and rows[date(2026, 6, 1)].donations_in == 8
    assert rows[date(2026, 6, 2)].inventory_end == 5 and rows[date(2026, 6, 2)].units_used == 3
    # expires at the start of 22 June: counted as "expiring within 3 days" from the end of 19 June
    assert rows[date(2026, 6, 18)].expiring_3d == 0 and rows[date(2026, 6, 19)].expiring_3d == 5
    assert rows[date(2026, 6, 22)].units_expired == 5 and rows[date(2026, 6, 22)].inventory_end == 0
    assert len(rows) == 24                                    # every day closed, including quiet ones


def test_discard_cannot_exceed_stock(client, bank_and_staff):
    bank_id, h = bank_and_staff
    client.post(f"/banks/{bank_id}/stock/donations", json={"blood_group": "O-", "units": 2}, headers=h)
    r = client.post(f"/banks/{bank_id}/stock/discards", json={"blood_group": "O-", "units": 3, "reason": "damaged"}, headers=h)
    assert r.status_code == 409
    r = client.post(f"/banks/{bank_id}/stock/discards", json={"blood_group": "O-", "units": 1,
                                                                "reason": "tti_reactive"}, headers=h)
    assert r.status_code == 201


def test_linked_donation_updates_donor_eligibility(client, bank_and_staff):
    bank_id, h = bank_and_staff
    donor = make_donor(client, phone="9333333333", group="O+")
    r = client.post(f"/banks/{bank_id}/stock/donations", json={"blood_group": "O+", "units": 1,
                                                                 "donor_phone": "9333333333"}, headers=h)
    assert r.status_code == 201
    p = client.get("/me", headers=auth(donor)).json()["donor_profile"]
    assert p["last_donation_date"] == "2026-06-01" and p["group_verified"] is True
    assert p["eligibility"]["eligible"] is False
    r = client.post(f"/banks/{bank_id}/stock/donations", json={"blood_group": "A+", "units": 1,
                                                                 "donor_phone": "9333333333"}, headers=h)
    assert r.status_code == 409  # group mismatch must be resolved, not silently recorded


def test_levels_validation(client, bank_and_staff):
    bank_id, h = bank_and_staff
    r = client.put(f"/banks/{bank_id}/levels", json={"levels": {"A+": {"safe_level": 10, "target_level": 5}}}, headers=h)
    assert r.status_code == 422
    r = client.put(f"/banks/{bank_id}/levels", json={"levels": {"a+": {"safe_level": 8, "target_level": 30}}}, headers=h)
    assert r.status_code == 200 and r.json()["A+"] == [8, 30]


@pytest.mark.parametrize("units,safe,target,demand,exp3,level", [
    (1, 2, 6, None, 0, "shortage"),
    (10, 5, 15, 6.0, 0, "high"),     # 1.7 days of stock
    (16, 5, 15, 6.0, 0, "watch"),    # 2.7 days
    (40, 5, 15, 6.0, 0, "ok"),
    (8, 5, 15, 1.0, 4, "high"),      # expiring units would push it below safe
    (6, 5, 15, None, 0, "watch"),    # below half of target with no demand history
])
def test_rule_levels(units, safe, target, demand, exp3, level):
    assert forecast.rule_level(units, safe, target, demand, exp3)[0] == level
