from datetime import timedelta

from bloodapp import notify
from bloodapp.security import normalize_phone
from bloodapp.settings import set_clock

from .conftest import FIXED_NOW, POLICY, auth, login, make_donor

import pytest


@pytest.mark.parametrize("raw,ok", [("9876543210", "+919876543210"), ("+91 98765 43210", "+919876543210"),
                                    ("09876543210", "+919876543210"), ("919876543210", "+919876543210")])
def test_phone_normalisation(raw, ok):
    assert normalize_phone(raw) == ok


@pytest.mark.parametrize("raw", ["12345", "5876543210", "+1 415 555 0100", "abc"])
def test_phone_rejected(raw):
    with pytest.raises(ValueError):
        normalize_phone(raw)


def test_otp_login_creates_donor_account(client):
    r = client.post("/auth/otp/request", json={"phone": "98765 43210"})
    assert r.status_code == 200
    phone, code = notify.ConsoleSms.sent[-1]
    assert phone == "+919876543210" and code == r.json()["dev_code"]
    r = client.post("/auth/otp/verify", json={"phone": "9876543210", "code": code})
    body = r.json()
    assert r.status_code == 200 and body["role"] == "donor" and body["is_new_user"] is True
    me = client.get("/me", headers=auth(body["access_token"])).json()
    assert me["phone"] == "+919876543210" and me["donor_profile"] is None
    assert me["consents"] == {"donor_matching": False, "push_notifications": False}


def test_wrong_code_and_attempt_limit(client):
    client.post("/auth/otp/request", json={"phone": "9876543210"})
    for _ in range(5):
        assert client.post("/auth/otp/verify", json={"phone": "9876543210", "code": "000000"}).status_code in (400,)
    r = client.post("/auth/otp/verify", json={"phone": "9876543210", "code": "000000"})
    assert r.status_code == 429


def test_code_expires(client):
    code = client.post("/auth/otp/request", json={"phone": "9876543210"}).json()["dev_code"]
    set_clock(lambda: FIXED_NOW + timedelta(minutes=6))
    assert client.post("/auth/otp/verify", json={"phone": "9876543210", "code": code}).status_code == 400


def test_code_is_single_use(client):
    code = client.post("/auth/otp/request", json={"phone": "9876543210"}).json()["dev_code"]
    assert client.post("/auth/otp/verify", json={"phone": "9876543210", "code": code}).status_code == 200
    assert client.post("/auth/otp/verify", json={"phone": "9876543210", "code": code}).status_code == 400


def test_otp_request_throttled(client):
    for _ in range(3):
        assert client.post("/auth/otp/request", json={"phone": "9876543210"}).status_code == 200
    assert client.post("/auth/otp/request", json={"phone": "9876543210"}).status_code == 429


def test_token_required_and_expiry(client):
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers=auth("garbage")).status_code == 401
    tok = login(client, "9876543210")
    set_clock(lambda: FIXED_NOW + timedelta(days=8))
    assert client.get("/me", headers=auth(tok)).status_code == 401


def test_profile_requires_consent(client):
    h = auth(login(client, "9876543210"))
    body = {"name": "A", "blood_group": "O-", "sex": "female", "date_of_birth": "1990-01-01",
            "lat": 17.4, "lon": 78.5}
    assert client.put("/me/donor-profile", json=body, headers=h).status_code == 403
    assert client.post("/me/consents", headers=h, json={"purpose": "donor_matching", "granted": True,
                                                         "policy_version": "1999-01"}).status_code == 409
    client.post("/me/consents", headers=h, json={"purpose": "donor_matching", "granted": True,
                                                  "policy_version": POLICY})
    r = client.put("/me/donor-profile", json=body, headers=h)
    assert r.status_code == 200 and r.json()["blood_group"] == "O-"


def test_profile_location_is_coarsened_and_validated(client):
    tok = make_donor(client, lat=17.412345, lon=78.476543)
    p = client.get("/me", headers=auth(tok)).json()["donor_profile"]
    assert (p["lat"], p["lon"]) == (17.41, 78.48)
    bad = {"name": "A", "blood_group": "Q+", "sex": "male", "date_of_birth": "1990-01-01", "lat": 17.4, "lon": 78.5}
    assert client.put("/me/donor-profile", json=bad, headers=auth(tok)).status_code == 422
    bad.update(blood_group="A+", lat=51.5, lon=-0.1)  # outside India
    assert client.put("/me/donor-profile", json=bad, headers=auth(tok)).status_code == 422


def test_withdrawing_consent_stops_matching(client):
    tok = make_donor(client, push=True)
    h = auth(tok)
    client.post("/me/consents", headers=h, json={"purpose": "donor_matching", "granted": False,
                                                  "policy_version": POLICY})
    me = client.get("/me", headers=h).json()
    assert me["donor_profile"]["available"] is False
    assert client.put("/me/availability", json={"available": True}, headers=h).status_code == 403


def test_eligibility_shown_on_profile(client):
    tok = make_donor(client, sex="female", last="2026-03-01")  # 92 days before FIXED_NOW
    el = client.get("/me", headers=auth(tok)).json()["donor_profile"]["eligibility"]
    assert el["eligible"] is False and el["next_eligible_date"] == "2026-06-29"  # 120 days for women
