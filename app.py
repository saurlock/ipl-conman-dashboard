"""
app.py
======
IPL Conman Dashboard — Streamlit application.

Behaviour:
  1. Detects today's date automatically.
  2. Tries to fetch today's IPL match(es) live from ESPN Cricinfo.
  3. Falls back to bundled match data (data/matches.json) if scraping
     is blocked — which is normal on cloud hosts like Render.
  4. Supports multi-match days (April 11, April 25, etc.).
  5. User can pick any past date in the season from the sidebar.

Run locally:   streamlit run app.py
Run on Render: configured via render.yaml
"""

from __future__ import annotations

import datetime as dt
from typing import List, Tuple

import pandas as pd
import streamlit as st

from scoring import score_players, get_conman_of_match
from fetcher import (
    get_matches_for_date,
    list_bundled_dates,
)

# ---------------------------------------------------------------------------
# Streamlit page config
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="IPL Conman Dashboard",
    page_icon="🏏",
    layout="wide",
    initial_sidebar_state="expanded",
)

IPL_SEASON_START = dt.date(2026, 3, 28)
IPL_SEASON_END = dt.date(2026, 5, 24)

# ---------------------------------------------------------------------------
# Cached fetch
# ---------------------------------------------------------------------------

@st.cache_data(ttl=900, show_spinner=False)
def cached_get_matches(iso_date: str, try_live: bool) -> Tuple[List[dict], str]:
    d = dt.date.fromisoformat(iso_date)
    return get_matches_for_date(d, try_live=try_live)

# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------

today = dt.date.today()

# clamp the date input safely
default_date = today
if default_date > IPL_SEASON_END:
    default_date = IPL_SEASON_END
if default_date < IPL_SEASON_START:
    default_date = IPL_SEASON_START

with st.sidebar:
    st.title("🏏 IPL Conman")
    st.caption("Find the most overpaid underperformer of the day")

    selected_date = st.date_input(
        "Pick a match date",
        value=default_date,
        min_value=IPL_SEASON_START,
        max_value=min(today, IPL_SEASON_END),
    )

    try_live = st.toggle(
        "Try live fetch first",
        value=True,
        help="When ON, tries ESPN Cricinfo first, then falls back to the bundled "
             "dataset if blocked. Cloud hosts (like Render) often get blocked, "
             "so the bundled data is what you'll usually see.",
    )

    st.markdown("---")
    st.markdown("**Conman formula**")
    st.markdown(
        "`0.45 × salary_norm`  \n"
        "`+ 0.30 × underperformance`  \n"
        "`+ 0.25 × negative_impact`  \n"
        "all scaled to 100"
    )

    st.markdown("---")
    bundled = list_bundled_dates()
    if bundled:
        st.caption(f"📦 Bundled data: {len(bundled)} dates")
        with st.expander("Show all bundled dates"):
            for d in bundled:
                st.write(f"• {d}")

# ---------------------------------------------------------------------------
# Main panel
# ---------------------------------------------------------------------------

st.title("🏏 IPL Conman Dashboard")
st.caption(
    f"IPL 2026 — auto-detects today's match · "
    f"Today's date on this server: **{today.isoformat()}**"
)

iso = selected_date.isoformat()

with st.spinner(f"Loading matches for {iso}…"):
    matches, source = cached_get_matches(iso, try_live)

if not matches:
    # Try a graceful fallback to the latest bundled date
    bundled_dates = list_bundled_dates()
    if bundled_dates:
        latest_iso = bundled_dates[-1]
        st.warning(
            f"No match data available for **{iso}**. "
            f"Showing latest bundled match instead: **{latest_iso}**."
        )
        matches, source = cached_get_matches(latest_iso, try_live=False)
        iso = latest_iso

if not matches:
    st.error(
        "I couldn't find any match data — neither live nor bundled. "
        "If you're hosting this on Render, the live fetch is most likely "
        "being blocked by ESPN. Add this date's data to `data/matches.json` "
        "and redeploy."
    )
    st.stop()

# Source indicator
src_badge = {
    "live":    "🟢 Live from ESPN Cricinfo",
    "bundled": "📦 From bundled dataset",
    "none":    "⚪ No data",
}[source]
st.info(f"**Source:** {src_badge} · **Date:** {iso} · **Matches:** {len(matches)}")

# ---------------------------------------------------------------------------
# Render each match
# ---------------------------------------------------------------------------

day_summary: list[dict] = []

for idx, m in enumerate(matches, start=1):
    raw_df = pd.DataFrame(m["players"])
    if raw_df.empty:
        continue

    scored = score_players(raw_df)
    conman = get_conman_of_match(scored)
    day_summary.append({"title": m["title"], "conman": conman})

    st.markdown("---")
    st.subheader(f"Match {idx}  ·  {m['title']}")

    # KPI strip
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Date", iso)
    c2.metric("Venue", m.get("venue", "—"))
    c3.metric("Result", m.get("result", "—"))
    c4.metric("Players", len(scored))

    # Conman card
    st.markdown("##### 🎭 Conman of this Match")
    st.error(
        f"**{conman['player']}** ({conman['team']}, {conman['role']})  ·  "
        f"Conman Score: **{conman['conman_score']:.1f}**  ·  "
        f"Salary: **₹{conman['salary_inr_crore']:.2f} Cr**  ·  "
        f"Value over salary: **{conman['value_over_salary']:+.1f}**"
    )
    st.caption(conman["reason"])

    # Tables
    left, right = st.columns([1.4, 1])

    with left:
        st.markdown("##### Full player table")
        cols = [
            "player", "team", "role", "salary_inr_crore",
            "runs", "balls_faced", "strike_rate",
            "wickets", "dot_balls", "runs_conceded", "economy",
            "commentary_impact",
            "actual_match_value", "expected_match_value",
            "value_over_salary", "conman_score",
        ]
        cols = [c for c in cols if c in scored.columns]
        st.dataframe(
            scored[cols],
            use_container_width=True,
            hide_index=True,
        )

    with right:
        st.markdown("##### 🚩 Top 5 conmen")
        st.dataframe(
            scored[[
                "player", "team", "salary_inr_crore",
                "value_over_salary", "conman_score",
            ]].head(5),
            use_container_width=True,
            hide_index=True,
        )

        st.markdown("##### 💎 Top 5 best value")
        best = (scored[[
            "player", "team", "salary_inr_crore",
            "actual_match_value", "value_over_salary",
        ]].sort_values("value_over_salary", ascending=False).head(5))
        st.dataframe(best, use_container_width=True, hide_index=True)

# ---------------------------------------------------------------------------
# Day-level roundup
# ---------------------------------------------------------------------------

if len(day_summary) >= 1:
    st.markdown("---")
    if len(day_summary) == 1:
        st.subheader("🎭 Conman of the Day")
    else:
        st.subheader(f"🎭 {len(day_summary)} Conmen of the Day")

    for entry in day_summary:
        c = entry["conman"]
        st.warning(
            f"**{entry['title']}** → "
            f"**{c['player']}** ({c['team']})  ·  "
            f"Conman Score: **{c['conman_score']:.1f}**  ·  "
            f"Salary: ₹{c['salary_inr_crore']:.2f} Cr"
        )

# ---------------------------------------------------------------------------
# Footer / how-it-works
# ---------------------------------------------------------------------------

st.markdown("---")
with st.expander("How does this work?"):
    st.markdown(
        """
**The flow:**
1. The app reads the date you picked.
2. It tries to fetch that day's IPL match(es) live from ESPN Cricinfo.
3. If ESPN blocks the request (common on cloud hosts), it falls back to a
   bundled dataset shipped with the app.
4. Each player gets three sub-scores:
   - **Production** — runs, boundaries, wickets, dot balls, etc.
   - **Impact** — bonus / penalty from commentary phrases like
     *"match-winning"* or *"expensive spell"*.
   - **Salary pressure** — how expensive the player is vs the priciest in the match.
5. The player with the highest **Conman Score** is the Conman of the Match.

**The formula** (from your knowledge base):

```
Conman Score = 100 × (
    0.45 × salary_norm
  + 0.30 × underperformance_norm
  + 0.25 × negative_impact_norm
)
```

**Adding a new match date:**
Either let the live fetcher pull it (when ESPN isn't blocking), or
add an entry to `data/matches.json` and redeploy. See `README.md`.
        """
    )

st.caption(
    "Built from the IPL Conman knowledge base · "
    "Live fetch · Bundled fallback · Render-deployable"
)
