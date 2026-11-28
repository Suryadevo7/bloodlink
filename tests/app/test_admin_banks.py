from .conftest import auth, login, make_donor

BANK = {"code": "HYD-001", "name": "City General Blood Centre", "city": "Hyderabad", "lat": 17.4, "lon": 78.48}


def test_admin_creates_bank_and_staff(client, admin_token):
    h = auth(admin_token)
    r = client.post("/admin/banks", json=BANK, headers=h)
    assert r.status_code == 201
    bank_id = r.json()["id"]
    assert client.post("/admin/banks", json=BANK, headers=h).status_code == 409
    r = client.post("/admin/staff", json={"phone": "9111111111", "name": "Nurse A", "bank_id": bank_id}, headers=h)
    assert r.status_code == 201 and r.json()["role"] == "staff"
    staff_tok = login(client, "9111111111")
    me = client.get("/me", headers=auth(staff_tok)).json()
    assert me["role"] == "staff" and me["bank"]["id"] == bank_id
    assert [b["code"] for b in client.get("/banks").json()] == ["HYD-001"]


def test_only_admin_can_onboard(client, admin_token):
    donor = make_donor(client)
    assert client.post("/admin/banks", json=BANK, headers=auth(donor)).status_code == 403
    assert client.post("/admin/banks", json=BANK).status_code == 401


def test_staff_needs_bank_and_cannot_reuse_donor_phone(client, admin_token):
    h = auth(admin_token)
    assert client.post("/admin/staff", json={"phone": "9111111111", "name": "X"}, headers=h).status_code == 422
    bank_id = client.post("/admin/banks", json=BANK, headers=h).json()["id"]
    make_donor(client, phone="9222222222")
    r = client.post("/admin/staff", json={"phone": "9222222222", "name": "X", "bank_id": bank_id}, headers=h)
    assert r.status_code == 409


def test_staff_cannot_create_donor_profile(client, admin_token):
    h = auth(admin_token)
    bank_id = client.post("/admin/banks", json=BANK, headers=h).json()["id"]
    client.post("/admin/staff", json={"phone": "9111111111", "name": "Nurse", "bank_id": bank_id}, headers=h)
    staff = auth(login(client, "9111111111"))
    r = client.put("/me/donor-profile", headers=staff, json={
        "name": "N", "blood_group": "A+", "sex": "female", "date_of_birth": "1990-01-01", "lat": 17.4, "lon": 78.5})
    assert r.status_code == 403


def test_audit_log_records_actions(client, admin_token):
    from sqlalchemy import select

    from bloodapp.db import SessionLocal
    from bloodapp.models import AuditLog
    client.post("/admin/banks", json=BANK, headers=auth(admin_token))
    with SessionLocal() as db:
        actions = [a.action for a in db.scalars(select(AuditLog).order_by(AuditLog.id))]
    assert "admin.bootstrap" in actions and "auth.login" in actions and "bank.create" in actions
