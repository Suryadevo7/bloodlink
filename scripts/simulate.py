"""Replay the held-out test period to the API as a live event stream.

For each simulated day: post that day's donations (registry donors tagged with
donor_id) and usage as events, then read back /risk (which reflects the
previous, now closed, day) and request donor shortlists for the riskiest
bank/group pairs. The API's inventory is checked against the warehouse.
"""
from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime, time as dtime
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from bloodlink import config as C  # noqa: E402
from bloodlink.store import load_table  # noqa: E402


def day_events(day: int, daily, dd) -> list[dict]:
    d = C.day_to_date(day)
    ts_morning = datetime.combine(d, dtime(9, 0)).isoformat()
    ts_evening = datetime.combine(d, dtime(20, 0)).isoformat()
    today = daily[daily.day == day]
    reg = dd[dd.day == day]
    ev = []
    # registry donors: one unit each, tagged so the API can update eligibility
    donor_group = DONOR_GROUP
    tagged = {}
    for r in reg.itertuples(index=False):
        g = donor_group[r.donor_id]
        tagged[(r.bank_id, g, r.source)] = tagged.get((r.bank_id, g, r.source), 0) + 1
        ev.append({"event_type": "donation", "bank_id": r.bank_id, "blood_group": g, "units": 1,
                   "timestamp": ts_morning, "donor_id": r.donor_id, "source": r.source})
    for r in today.itertuples(index=False):
        anon = int(r.donations_walkin) - tagged.get((r.bank_id, r.blood_group, "walk_in"), 0)
        assert anon >= 0 and tagged.get((r.bank_id, r.blood_group, "recall"), 0) == r.donations_recalled
        if anon:
            ev.append({"event_type": "donation", "bank_id": r.bank_id, "blood_group": r.blood_group,
                       "units": anon, "timestamp": ts_morning, "source": "walk_in"})
    for r in today.itertuples(index=False):
        demand = int(r.units_used + r.unmet_units)
        if demand:
            ev.append({"event_type": "usage", "bank_id": r.bank_id, "blood_group": r.blood_group,
                       "units": demand, "timestamp": ts_evening})
    return ev


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", default="http://localhost:8000")
    ap.add_argument("--days", type=int, default=None, help="limit number of days replayed")
    ap.add_argument("--sleep", type=float, default=0.0, help="seconds to wait between simulated days")
    ap.add_argument("--donor-requests", type=int, default=3, help="donor shortlists requested per day")
    args = ap.parse_args()

    global DONOR_GROUP
    daily = load_table("daily")
    dd = load_table("donor_donations")
    DONOR_GROUP = load_table("donors").set_index("donor_id").blood_group.to_dict()
    truth = daily.set_index(["date", "bank_id", "blood_group"]).inventory_end

    s = requests.Session()
    h = s.get(f"{args.api}/health", timeout=30).json()
    start = C.date_to_day(datetime.fromisoformat(h["open_day"]).date())
    last = int(daily.day.max())
    days = range(start, last + 1) if args.days is None else range(start, min(last + 1, start + args.days))
    print(f"replaying {len(days)} days starting {C.day_to_date(start)} against {args.api}")

    t0 = time.perf_counter()
    n_events = mismatches = checked = alerts = shortlists = 0
    for i, day in enumerate(days):
        ev = day_events(day, daily, dd)
        r = s.post(f"{args.api}/events", json={"events": ev}, timeout=120)
        r.raise_for_status()
        n_events += len(ev)
        risk = s.get(f"{args.api}/risk", timeout=60).json()
        as_of = risk["as_of"]
        for it in risk["items"]:
            checked += 1
            want = truth.loc[(datetime.fromisoformat(as_of), it["bank_id"], it["blood_group"])]
            mismatches += int(want != it["inventory_end"])
        n_alert = sum(it["alert"] for it in risk["items"])
        alerts += n_alert
        top = sorted(risk["items"], key=lambda it: -it["risk"])[: args.donor_requests]
        for it in top:
            g = it["blood_group"].replace("+", "%2B")
            s.get(f"{args.api}/donors/{it['bank_id']}/{g}", timeout=60).raise_for_status()
            shortlists += 1
        if i % 15 == 0 or i == len(days) - 1:
            lvl = {}
            for it in risk["items"]:
                lvl[it["level"]] = lvl.get(it["level"], 0) + 1
            print(f"  posted {C.day_to_date(day)}  events={len(ev):4d}  risk as_of {as_of}: {lvl}")
        if args.sleep:
            time.sleep(args.sleep)
    el = time.perf_counter() - t0
    h = s.get(f"{args.api}/health", timeout=30).json()
    print(f"done: {len(days)} days, {n_events:,} events, {shortlists} donor shortlists in {el:.1f}s "
          f"({n_events / el:,.0f} events/s)")
    print(f"inventory check vs warehouse: {checked - mismatches:,}/{checked:,} bank-group-days match")
    print(f"mean alerts per day: {alerts / len(days):.1f} of 160 bank-group pairs")
    print(f"health: {h}")
    if mismatches:
        sys.exit(1)


if __name__ == "__main__":
    main()
