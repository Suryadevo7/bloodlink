from datetime import timedelta

import pytest

from bloodapp import notify
from bloodapp.settings import set_clock

from .conftest import FIXED_NOW, POLICY, auth, login, make_donor

BANK = {"code": "HYD-001", "name": "City General Blood Centre", "city": "Hyderabad", "lat": 17.40, "lon": 78.48,
        "phone": "04012345678"}


@pytest.fixture
def setup(client, admin_token):
    h = auth(admin_token)
    bank_id = client.post("/admin/banks", json=BANK, headers=h).json()["id"]
    client.post("/admin/staff", json={"phone": "9111111111", "name": "Nurse", "bank_id": bank_id}, headers=h)
    staff = auth(login(client, "9111111111"))
    return bank_id, staff


def _req(client, bank_id, staff, **kw):
    body = {"blood_group": "A+", "units_needed": 2, "urgency": "high", "notify_count": 10, **kw}
    r = client.post(f"/banks/{bank_id}/requests", json=body, headers=staff)
    assert r.status_code == 201, r.text
    return r.json()


def test_only_compatible_eligible_consenting_donors_are_notified(client, setup):
    bank_id, staff = setup
    ok1 = make_donor(client, phone="9800000001", group="A+", push=True)
    make_donor(client, phone="9800000002", group="O-")                          # compatible
    make_donor(client, phone="9800000003", group="B+")                          # incompatible with A+
    make_donor(client, phone="9800000004", group="A+", last="2026-05-01")       # donated 31 days ago
    make_donor(client, phone="9800000005", group="A+", dob="2010-01-01")        # 16 years old
    far = make_donor(client, phone="9800000006", group="A+", lat=19.07, lon=72.88)  # Mumbai, 600+ km
    off = make_donor(client, phone="9800000007", group="A+")
    client.put("/me/availability", json={"available": False}, headers=auth(off))
    withdrawn = make_donor(client, phone="9800000008", group="A+")
    client.post("/me/consents", json={"purpose": "donor_matching", "granted": False, "policy_version": POLICY},
                headers=auth(withdrawn))
    out = _req(client, bank_id, staff)
    groups = sorted(c["blood_group"] for c in out["contacts"])
    assert groups == ["A+", "O-"]
    assert all(c["phone"] is None for c in out["contacts"])     # no phone before acceptance
    assert all("." in c["donor"] for c in out["contacts"])      # names are masked
    assert len(notify.ConsolePush.sent) == 1                    # only the donor with push consent + token
    assert notify.ConsolePush.sent[0]["data"]["type"] == "donation_request"
    assert far and ok1


def test_accept_shares_phones_both_ways(client, setup):
    bank_id, staff = setup
    donor = auth(make_donor(client, phone="9800000001", group="A+"))
    out = _req(client, bank_id, staff)
    inbox = client.get("/me/requests", headers=donor).json()
    assert len(inbox) == 1 and inbox[0]["bank"]["phone"] is None
    r = client.post(f"/me/requests/{inbox[0]['contact_id']}/respond", json={"accept": True}, headers=donor)
    assert r.json()["bank"]["phone"] == "04012345678"
    detail = client.get(f"/banks/{bank_id}/requests/{out['id']}", headers=staff).json()
    assert detail["contacts"][0]["status"] == "accepted" and detail["contacts"][0]["phone"] == "+919800000001"
    assert detail["counts"]["accepted"] == 1
    # cannot answer twice
    assert client.post(f"/me/requests/{inbox[0]['contact_id']}/respond", json={"accept": False},
                       headers=donor).status_code == 409


def test_donated_outcome_adds_stock_and_updates_eligibility(client, setup):
    bank_id, staff = setup
    donor = auth(make_donor(client, phone="9800000001", group="A+"))
    out = _req(client, bank_id, staff)
    cid = client.get("/me/requests", headers=donor).json()[0]["contact_id"]
    url = f"/banks/{bank_id}/requests/{out['id']}/contacts/{cid}/outcome"
    assert client.post(url, json={"outcome": "donated"}, headers=staff).status_code == 409  # not accepted yet
    client.post(f"/me/requests/{cid}/respond", json={"accept": True}, headers=donor)
    assert client.post(url, json={"outcome": "donated"}, headers=staff).status_code == 200
    g = {x["blood_group"]: x for x in client.get(f"/banks/{bank_id}/stock", headers=staff).json()["groups"]}
    assert g["A+"]["stock"] == 1
    p = client.get("/me", headers=donor).json()["donor_profile"]
    assert p["last_donation_date"] == "2026-06-01" and p["eligibility"]["eligible"] is False


def test_notify_more_skips_already_contacted(client, setup):
    bank_id, staff = setup
    for i in range(5):
        make_donor(client, phone=f"98000000{i:02d}", group="B+")
    out = _req(client, bank_id, staff, blood_group="B+", notify_count=3)
    assert len(out["contacts"]) == 3
    more = client.post(f"/banks/{bank_id}/requests/{out['id']}/notify-more", json={"count": 10}, headers=staff).json()
    ids = [c["contact_id"] for c in more["contacts"]]
    assert len(more["contacts"]) == 5 and len(set(ids)) == 5
    assert [c["rank"] for c in more["contacts"]] == [1, 2, 3, 4, 5]


def test_monthly_contact_cap_protects_donors(client, setup):
    bank_id, staff = setup
    make_donor(client, phone="9800000001", group="O+")
    for i in range(4):
        out = _req(client, bank_id, staff, blood_group="O+")
        assert len(out["contacts"]) == 1
        client.post(f"/banks/{bank_id}/requests/{out['id']}/close", json={"status": "cancelled"}, headers=staff)
    assert _req(client, bank_id, staff, blood_group="O+")["contacts"] == []   # 5th request within 30 days
    set_clock(lambda: FIXED_NOW + timedelta(days=31))
    staff2 = auth(login(client, "9111111111"))
    assert len(_req(client, bank_id, staff2, blood_group="O+")["contacts"]) == 1


def test_requests_expire_after_48_hours(client, setup):
    bank_id, staff = setup
    donor = auth(make_donor(client, phone="9800000001", group="A+"))
    _req(client, bank_id, staff)
    cid = client.get("/me/requests", headers=donor).json()[0]["contact_id"]
    set_clock(lambda: FIXED_NOW + timedelta(hours=49))
    assert client.post(f"/me/requests/{cid}/respond", json={"accept": True}, headers=donor).status_code == 409
    item = client.get("/me/requests", headers=donor).json()[0]
    assert item["request_status"] == "expired" and item["status"] == "expired"


def test_quiet_hours_skip_push_unless_critical(client, setup):
    bank_id, staff = setup
    make_donor(client, phone="9800000001", group="A+", push=True)
    make_donor(client, phone="9800000002", group="A+", push=True)
    set_clock(lambda: FIXED_NOW.replace(hour=18))   # 23:30 IST
    staff = auth(login(client, "9111111111"))
    _req(client, bank_id, staff, notify_count=1)
    assert notify.ConsolePush.sent == []
    _req(client, bank_id, staff, urgency="critical", notify_count=1)
    assert len(notify.ConsolePush.sent) == 1


def test_staff_of_other_bank_cannot_see_request(client, admin_token, setup):
    bank_id, staff = setup
    make_donor(client, phone="9800000001", group="A+")
    out = _req(client, bank_id, staff)
    other = client.post("/admin/banks", json={**BANK, "code": "HYD-002"}, headers=auth(admin_token)).json()["id"]
    client.post("/admin/staff", json={"phone": "9122222222", "name": "B", "bank_id": other}, headers=auth(admin_token))
    s2 = auth(login(client, "9122222222"))
    assert client.get(f"/banks/{bank_id}/requests/{out['id']}", headers=s2).status_code == 403
    assert client.get(f"/banks/{other}/requests/{out['id']}", headers=s2).status_code == 404


def test_websocket_pushes_live_updates(client, setup):
    bank_id, staff_h = setup
    staff_tok = staff_h["Authorization"].split()[1]
    donor = auth(make_donor(client, phone="9800000001", group="A+"))
    with client.websocket_connect(f"/ws?token={staff_tok}") as ws:
        hello = ws.receive_json()
        assert f"bank:{bank_id}" in hello["channels"]
        out = _req(client, bank_id, staff_h)
        assert ws.receive_json()["event"] == "request.updated"
        cid = client.get("/me/requests", headers=donor).json()[0]["contact_id"]
        client.post(f"/me/requests/{cid}/respond", json={"accept": True}, headers=donor)
        msg = ws.receive_json()
        assert msg["event"] == "request.updated" and msg["data"]["status"] == "accepted"
        client.post(f"/banks/{bank_id}/stock/donations", json={"blood_group": "A+", "units": 3}, headers=staff_h)
        msg = ws.receive_json()
        assert msg["event"] == "risk.updated" and msg["data"]["bank_id"] == bank_id
    assert out["id"]


def test_websocket_rejects_bad_token(client):
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws?token=nope") as ws:
            ws.receive_json()
