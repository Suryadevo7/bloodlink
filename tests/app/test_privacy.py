from datetime import timedelta

from sqlalchemy import select

from bloodapp.db import SessionLocal
from bloodapp.models import AuditLog, OtpChallenge, User
from bloodapp.routers.privacy import purge
from bloodapp.settings import set_clock, settings

from .conftest import FIXED_NOW, auth, login, make_donor


def test_export_contains_my_data_only(client):
    me = auth(make_donor(client, phone="9800000001", group="AB-", push=True))
    make_donor(client, phone="9800000002", group="O+")
    data = client.get("/me/export", headers=me).json()
    assert data["account"]["phone"] == "+919800000001"
    assert data["donor_profile"]["blood_group"] == "AB-"
    assert [c["purpose"] for c in data["consents"]] == ["donor_matching", "push_notifications"]
    assert any(a["action"] == "donor.profile_upsert" for a in data["activity"])
    assert "+919800000002" not in str(data)


def test_delete_account_erases_personal_data(client):
    tok = make_donor(client, phone="9800000001", group="A+", push=True)
    r = client.delete("/me", headers=auth(tok))
    assert r.status_code == 200
    assert client.get("/me", headers=auth(tok)).status_code == 401     # token no longer works
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.deleted_at.is_not(None)))
        assert u.phone.startswith("deleted-") and u.name is None and u.donor is None
        assert db.scalar(select(User).where(User.phone == "+919800000001")) is None
    # the same number can register again as a brand-new, unlinked account
    tok2 = login(client, "9800000001")
    me = client.get("/me", headers=auth(tok2)).json()
    assert me["donor_profile"] is None and me["id"] != u.id


def test_deleted_donor_is_never_matched(client, admin_token):
    h = auth(admin_token)
    bank = client.post("/admin/banks", json={"code": "B1", "name": "Bank", "city": "Hyderabad", "lat": 17.4,
                                             "lon": 78.48}, headers=h).json()["id"]
    tok = make_donor(client, phone="9800000001", group="A+")
    client.delete("/me", headers=auth(tok))
    out = client.post(f"/banks/{bank}/requests", json={"blood_group": "A+", "units_needed": 1}, headers=h).json()
    assert out["contacts"] == []


def test_admin_audit_and_deactivate(client, admin_token):
    h = auth(admin_token)
    donor = make_donor(client, phone="9800000001")
    uid = client.get("/me", headers=auth(donor)).json()["id"]
    assert client.post(f"/admin/users/{uid}/deactivate", headers=h).status_code == 200
    assert client.get("/me", headers=auth(donor)).status_code == 401
    log = client.get("/admin/audit", params={"action": "user.deactivate"}, headers=h).json()
    assert log[0]["entity_id"] == uid
    assert client.get("/admin/audit", headers=auth(login(client, "9800000002"))).status_code == 403


def test_retention_purge():
    with SessionLocal() as db:
        db.add(OtpChallenge(phone="+919800000001", code_hash="x", created_at=FIXED_NOW - timedelta(days=2),
                            expires_at=FIXED_NOW - timedelta(days=2)))
        db.add(AuditLog(action="old", ip="1.2.3.4", at=FIXED_NOW - timedelta(days=200)))
        db.add(AuditLog(action="new", ip="1.2.3.4", at=FIXED_NOW))
        db.commit()
        assert purge(db) == {"otp_deleted": 1, "audit_ips_cleared": 1}
        ips = {a.action: a.ip for a in db.scalars(select(AuditLog))}
    assert ips == {"old": None, "new": "1.2.3.4"}


def test_rate_limit_and_security_headers(client, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_auth_per_min", 3)
    codes = [client.post("/auth/otp/request", json={"phone": f"98000000{i:02d}"}).status_code for i in range(5)]
    assert codes == [200, 200, 200, 429, 429]
    r = client.get("/banks")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"


def test_prod_settings_refuse_insecure_config(monkeypatch):
    import pytest
    monkeypatch.setattr(settings, "app_env", "prod")
    with pytest.raises(RuntimeError):
        settings.validate()            # dev JWT secret
    monkeypatch.setattr(settings, "jwt_secret", "x" * 48)
    with pytest.raises(RuntimeError):
        settings.validate()            # console OTP provider
    monkeypatch.setattr(settings, "otp_provider", "msg91")
    settings.validate()


def test_no_dev_code_in_prod_response(client, monkeypatch):
    monkeypatch.setattr(settings, "app_env", "prod")
    r = client.post("/auth/otp/request", json={"phone": "9800000001"})
    assert r.status_code == 200 and "dev_code" not in r.json()
    set_clock(lambda: FIXED_NOW)
