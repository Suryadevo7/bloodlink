import json

import pytest
from fastapi.testclient import TestClient

from bloodlink import api
from bloodlink.live import LiveStore


@pytest.fixture(scope="module")
def client(pipeline, tmp_path_factory):
    tmp = tmp_path_factory.mktemp("live")
    api.STATE["store"] = LiveStore(live_db=str(tmp / "live.duckdb"), log_path=str(tmp / "pred.jsonl"))
    with TestClient(api.app) as c:
        c.log_path = tmp / "pred.jsonl"
        yield c
    api.STATE.clear()


def test_health(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["banks"] == 20


def test_risk_covers_all_banks_and_groups(client):
    r = client.get("/risk")
    assert r.status_code == 200
    body = r.json()
    assert body["horizon_hours"] == 72
    assert len(body["items"]) == 160
    for it in body["items"]:
        assert 0.0 <= it["risk"] <= 1.0
        assert it["level"] in {"ok", "watch", "high", "shortage"}
        assert it["in_shortage"] == (it["inventory_end"] < it["safe_level"])


def test_risk_filters(client):
    r = client.get("/risk", params={"bank_id": "B01", "blood_group": "O+"})
    assert r.status_code == 200 and len(r.json()["items"]) == 1
    assert client.get("/risk", params={"blood_group": "X+"}).status_code == 422
    assert client.get("/risk", params={"bank_id": "B99"}).status_code == 404


def test_post_single_and_batch_events_and_day_close(client):
    h = client.get("/health").json()
    day = h["open_day"]
    r = client.post("/events", json={"event_type": "donation", "bank_id": "B02", "blood_group": "A+",
                                     "units": 3, "timestamp": f"{day}T10:00:00"})
    assert r.status_code == 200 and r.json()["days_closed"] == 0
    before = client.get("/risk", params={"bank_id": "B02", "blood_group": "A+"}).json()["as_of"]
    nxt = client.post("/events", json={"events": [
        {"event_type": "usage", "bank_id": "B02", "blood_group": "A+", "units": 1,
         "timestamp": f"{day}T18:00:00"},
        {"event_type": "donation", "bank_id": "B02", "blood_group": "Apos", "units": 1,
         "timestamp": f"{day}T19:00:00"},
    ]})
    assert nxt.status_code == 200 and nxt.json()["accepted"] == 2
    assert client.get("/risk").json()["as_of"] == before  # day still open
    from datetime import date, timedelta
    tomorrow = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    r = client.post("/events", json={"event_type": "usage", "bank_id": "B02", "blood_group": "A+",
                                     "units": 1, "timestamp": f"{tomorrow}T09:00:00"})
    assert r.json()["days_closed"] == 1
    assert client.get("/risk").json()["as_of"] == day  # risk now reflects the day just closed


def test_event_validation(client):
    day = client.get("/health").json()["open_day"]
    base = {"event_type": "usage", "bank_id": "B02", "blood_group": "A+", "units": 1,
            "timestamp": f"{day}T10:00:00"}
    assert client.post("/events", json={**base, "units": 0}).status_code == 422
    assert client.post("/events", json={**base, "event_type": "theft"}).status_code == 422
    assert client.post("/events", json={**base, "blood_group": "C+"}).status_code == 422
    assert client.post("/events", json={**base, "bank_id": "X1"}).status_code == 422
    assert client.post("/events", json={**base, "donor_id": "D00001"}).status_code == 422
    assert client.post("/events", json={**base, "bank_id": "B77"}).status_code == 404
    past = {**base, "timestamp": "2024-01-05T10:00:00"}
    assert client.post("/events", json=past).status_code == 409  # closed day


def test_donors_shortlist(client):
    r = client.get("/donors/B05/A%2B")
    assert r.status_code == 200
    body = r.json()
    assert len(body["donors"]) == 10
    ranks = [d["rank"] for d in body["donors"]]
    assert ranks == list(range(1, 11))
    scores = [d["score"] for d in body["donors"]]
    assert scores == sorted(scores, reverse=True)
    for d in body["donors"]:
        assert d["blood_group"] in {"O-", "O+", "A-", "A+"}  # compatible with A+
        assert d["days_since_last_donation"] is None or d["days_since_last_donation"] >= 90
    assert client.get("/donors/B05/Q%2B").status_code == 422
    assert client.get("/donors/B88/A%2B").status_code == 404


def test_repeat_shortlist_rotates_donors(client):
    first = {d["donor_id"] for d in client.get("/donors/B07/O%2B").json()["donors"]}
    second = {d["donor_id"] for d in client.get("/donors/B07/O%2B").json()["donors"]}
    assert first != second  # fatigue rule pushes just-shortlisted donors down


def test_predictions_are_logged(client):
    lines = [json.loads(x) for x in open(client.log_path)]
    risk = [x for x in lines if x["type"] == "risk"]
    assert len(risk) >= 160 and "features" in risk[0]
    assert any(x["type"] == "donors" for x in lines)


def test_preview_does_not_rotate(client):
    a = [d["donor_id"] for d in client.get("/donors/B09/B%2B", params={"preview": True}).json()["donors"]]
    b = [d["donor_id"] for d in client.get("/donors/B09/B%2B", params={"preview": True}).json()["donors"]]
    assert a == b
