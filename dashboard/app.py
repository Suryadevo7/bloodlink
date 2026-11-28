"""bloodlink operations dashboard (Streamlit). All data shown is synthetic."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd
import pydeck as pdk
import requests
import streamlit as st

API = os.environ.get("API_URL", "http://localhost:8000")
ROOT = Path(__file__).resolve().parents[1]
REPORTS = Path(os.environ.get("BLOODLINK_REPORT_DIR", ROOT / "reports"))
GROUPS = ["O+", "O-", "A+", "A-", "B+", "B-", "AB+", "AB-"]
LEVELS = ["ok", "watch", "high", "shortage"]
# reserved status colours, always shown with a text label
LEVEL_HEX = {"ok": "#0aac23", "watch": "#fbb315", "high": "#f18a59", "shortage": "#dc3c3d"}
LEVEL_ICON = {"ok": "● ok", "watch": "▲ watch", "high": "◆ high", "shortage": "✖ shortage"}
LEVEL_TEXT = {"ok": "#ffffff", "watch": "#0b0b0b", "high": "#0b0b0b", "shortage": "#ffffff"}

st.set_page_config(page_title="bloodlink", page_icon="🩸", layout="wide")


@st.cache_data(ttl=10)
def get(path: str, **params):
    r = requests.get(f"{API}{path}", params=params, timeout=30)
    r.raise_for_status()
    return r.json()


def hex_rgb(h: str, alpha: int = 230):
    h = h.lstrip("#")
    return [int(h[i:i + 2], 16) for i in (0, 2, 4)] + [alpha]


try:
    health = get("/health")
    risk = get("/risk")
    banks = pd.DataFrame(get("/banks"))
except requests.RequestException as exc:
    st.error(f"Cannot reach the bloodlink API at {API}: {exc}")
    st.stop()

df = pd.DataFrame(risk["items"])
st.title("🩸 bloodlink — 72-hour blood shortage outlook")
st.caption(f"Risk as of end of **{risk['as_of']}** · horizon {risk['horizon_hours']}h · "
           f"alert threshold {risk['threshold']:.3f} · events processed {health['events_processed']:,} · "
           "**all data is synthetic**")

counts = df.level.value_counts().reindex(LEVELS, fill_value=0)
cols = st.columns(4)
for c, lvl in zip(cols, reversed(LEVELS)):
    c.metric(LEVEL_ICON[lvl].title(), int(counts[lvl]), help="bank × blood-group pairs")

tab_map, tab_donors, tab_metrics = st.tabs(["City risk", "Donor shortlist", "Model metrics & monitoring"])

with tab_map:
    group_sel = st.selectbox("Blood group shown on map", ["Worst of all groups"] + GROUPS, index=0)
    if group_sel == "Worst of all groups":
        sub = df.assign(rank=df.level.map({l: i for i, l in enumerate(LEVELS)}))
        worst = sub.sort_values(["rank", "risk"]).groupby("bank_id").tail(1)
    else:
        worst = df[df.blood_group == group_sel].assign(rank=0)
    m = banks.merge(worst, on="bank_id")
    m["color"] = m.level.map(lambda l: hex_rgb(LEVEL_HEX[l]))
    m["label"] = m.level.map(LEVEL_ICON)
    m["radius"] = 250 + 40 * m.daily_demand_units
    layer = pdk.Layer("ScatterplotLayer", m, get_position=["lon", "lat"], get_fill_color="color",
                      get_radius="radius", pickable=True, stroked=True, get_line_color=[255, 255, 255, 255],
                      line_width_min_pixels=2)
    text = pdk.Layer("TextLayer", m, get_position=["lon", "lat"], get_text="bank_id", get_size=12,
                     get_color=[20, 20, 20, 255], get_pixel_offset=[0, -18])
    view = pdk.ViewState(latitude=float(banks.lat.mean()), longitude=float(banks.lon.mean()), zoom=10.6)
    left, right = st.columns([3, 2])
    with left:
        st.pydeck_chart(pdk.Deck(layers=[layer, text], initial_view_state=view, map_style="light",
                                 tooltip={"text": "{name} ({bank_id})\n{blood_group}: {label}\n"
                                                  "stock {inventory_end} / safe {safe_level}\nrisk {risk}"}))
        st.caption("Marker colour = risk level (legend: " +
                   " · ".join(LEVEL_ICON[l] for l in LEVELS) + "); marker size = bank's daily demand.")
    with right:
        st.subheader("Banks needing action")
        act = m[m.level != "ok"].sort_values(["rank", "risk"], ascending=False)
        st.dataframe(act[["bank_id", "name", "blood_group", "label", "inventory_end", "safe_level", "risk"]]
                     .rename(columns={"label": "level", "inventory_end": "stock"}),
                     hide_index=True, width="stretch")

    st.subheader("Risk by bank and blood group")
    piv_level = df.pivot(index="bank_id", columns="blood_group", values="level")[GROUPS]
    piv_risk = df.pivot(index="bank_id", columns="blood_group", values="risk")[GROUPS]
    piv_stock = df.pivot(index="bank_id", columns="blood_group", values="inventory_end")[GROUPS]
    shown = piv_level.copy()
    for g in GROUPS:
        shown[g] = [f"{LEVEL_ICON[l].split()[0]} {s}u · {r:.0%}" if l != "shortage" else f"✖ {s}u · short"
                    for l, r, s in zip(piv_level[g], piv_risk[g], piv_stock[g])]

    def style(_):
        return pd.DataFrame([[f"background-color:{LEVEL_HEX[l]};color:{LEVEL_TEXT[l]}" for l in row]
                             for row in piv_level.values], index=shown.index, columns=shown.columns)

    st.dataframe(shown.style.apply(style, axis=None), width="stretch", height=740)
    st.caption("Each cell: level icon, units in stock, probability of falling below the safe level within 72h.")

with tab_donors:
    c1, c2, c3 = st.columns(3)
    alerts = df[df.alert].sort_values("risk", ascending=False)
    default = alerts.iloc[0] if len(alerts) else df.iloc[0]
    bank = c1.selectbox("Bank", banks.bank_id.tolist(), index=banks.bank_id.tolist().index(default.bank_id))
    group = c2.selectbox("Blood group needed", GROUPS, index=GROUPS.index(default.blood_group))
    hour = c3.slider("Planned call hour", 8, 22, 18)
    row = df[(df.bank_id == bank) & (df.blood_group == group)].iloc[0]
    st.markdown(f"**{banks.set_index('bank_id').at[bank, 'name']}** · {group} · "
                f"stock {row.inventory_end} (safe {row.safe_level}) · level **{LEVEL_ICON[row.level]}**")
    res = get(f"/donors/{bank}/{group.replace('+', '%2B')}", hour=hour, preview=True)
    don = pd.DataFrame(res["donors"])
    st.caption(f"Urgency **{res['urgency']}** · search radius {res['search_radius_km']:.0f} km · donors "
               f"shortlisted in the last {res['fatigue_window_days']} days are down-weighted · preview mode "
               "(viewing does not count as a contact)")
    if don.empty:
        st.warning("No eligible compatible donors found.")
    else:
        st.dataframe(don.rename(columns={"p_response": "P(respond)", "days_since_last_donation": "days since donation"}),
                     hide_index=True, width="stretch",
                     column_config={"P(respond)": st.column_config.ProgressColumn(min_value=0, max_value=1, format="%.2f")})
        st.metric("Expected responders if all 10 are called", f"{don.p_response.sum():.1f}")

with tab_metrics:
    mpath = REPORTS / "metrics.json"
    if mpath.exists():
        mt = json.loads(mpath.read_text())
        f = mt["forecast"]
        st.subheader(f"Shortage forecast — held-out test ({f['test_period'][0]} → {f['test_period'][1]})")
        names = {"lightgbm": "LightGBM", "baseline_rule_dos_lt_3": "Rule: days of stock < 3",
                 "baseline_dos_tuned": "Days of stock, tuned to 90% recall"}
        st.dataframe(pd.DataFrame([{"system": names[k], "precision": v["precision"], "recall": v["recall"],
                                    "PR-AUC": v["pr_auc"], "alerts": v["alerts"],
                                    "caught ≥48h early": f"{v['caught_48h_early']}/{v['onsets']} ({v['share_48h_early']:.0%})"}
                                   for k, v in f["systems"].items()]).round(3), hide_index=True, width="stretch")
        fig = REPORTS / "figures" / "pr_curve.png"
        if fig.exists():
            st.image(str(fig), width=560)
        if "donors" in mt:
            d = mt["donors"]
            st.subheader(f"Donor ranking — precision@{d['k']} on {d['test_requests']} test requests")
            st.dataframe(pd.DataFrame([{"policy": k, "expected P@10": v["expected_precision_at_k"],
                                        "realized P@10": v["realized_precision_at_k"],
                                        "mean km": v["mean_distance_km"],
                                        "distinct donors": v["distinct_donors_shortlisted"],
                                        "top-1% share": v["top1pct_donor_share_of_shortlists"]}
                                       for k, v in d["policies"].items()]).round(3), hide_index=True, width="stretch")
    else:
        st.info("Run `make evaluate` to produce reports/metrics.json.")
    mon = REPORTS / "monitoring.json"
    if mon.exists():
        mo = json.loads(mon.read_text())
        st.subheader("Monitoring (from the live prediction log)")
        o = mo["performance"]["overall"]
        r28 = mo["performance"]["last_28_days"]
        a, b, c = st.columns(3)
        a.metric("Live recall (whole replay)", f"{o['recall']:.3f}")
        b.metric("Live precision (whole replay)", f"{o['precision']:.3f}")
        c.metric("Recall, last 28 days", f"{r28['recall']:.3f}")
        wk = pd.DataFrame(mo["performance"]["weekly"]).set_index("week")[["recall", "precision"]]
        st.line_chart(wk, height=240)
        st.dataframe(pd.DataFrame(mo["drift"]["psi"]).head(12), hide_index=True, width="stretch")
    else:
        st.info("Run `make monitor` after a replay to produce reports/monitoring.json.")
