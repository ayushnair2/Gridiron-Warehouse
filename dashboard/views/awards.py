"""Award races: each candidate's model estimate, what drives it, and how far to trust it."""

import altair as alt
import pandas as pd
import streamlit as st

import components as ui
import theme
from components import Col
from warehouse import latest_snapshot, snapshot_caption

AWARD_LABELS = {"MVP": "Most Valuable Player", "OPOY": "Offensive Player of the Year",
                "OROY": "Offensive Rookie of the Year"}
FACTOR_LABELS = {"epa_z": "EPA vs position", "yards_z": "yards vs position",
                 "tds_z": "TDs vs position", "win_pct": "team win %", "is_qb": "QB",
                 "is_rb": "RB", "is_rookie": "rookie"}
SHOWN = 10

MVP_ASSUMPTION = (
    "**MVP field: quarterbacks only.** Every MVP from 2014 to 2025 was a quarterback, so "
    "there is no data to estimate another position's chance; the model gives them 0%. "
    "A running back or receiver can still win in reality."
)
MVP_KNOWN_MISS = (
    "Known miss: Lamar Jackson, 2023 MVP. Scored with that season held out, the model gave "
    "Jackson 0.6% (7th of 36 qualifying quarterbacks), and 0.1% (8th) from week 15. Baltimore's "
    "13–4 was the best record in the field, but Jackson ranked 9th in EPA (45), 6th in yards "
    "(4,499) and tied-8th in touchdowns (29), and the model weighs production more than "
    "team record."
)


def main_factors(row: pd.Series, n: int = 2) -> str:
    """The features pushing hardest on this candidate's odds, with their direction."""
    contrib = {c[len("CONTRIB_"):].lower(): row[c] for c in row.index
               if c.startswith("CONTRIB_") and pd.notna(row[c])}
    top = sorted(contrib.items(), key=lambda kv: abs(kv[1]), reverse=True)[:n]
    return ", ".join(f"{'+' if v > 0 else '−'} {FACTOR_LABELS.get(k, k)}" for k, v in top)


st.title("Award Races")
races = latest_snapshot("AWARD_PROBABILITIES")
if races.empty:
    st.info("No award probabilities published yet. The weekly pipeline's project task writes them.")
    st.stop()

st.markdown(f'<div class="gw-kicker">{snapshot_caption(races)} · <b>percentages are model '
            'estimates</b>, not betting odds or polls</div>', unsafe_allow_html=True)
award = st.segmented_control("Award", list(AWARD_LABELS), default="MVP", key="award") or "MVP"
r = races[races["AWARD"] == award].sort_values("PROB", ascending=False)
if r.empty:
    st.info(f"No candidates published for {AWARD_LABELS[award]}.")
    st.stop()

qb_only = award == "MVP" and (r["POSITION_GROUP"] == "QB").all()
if award == "MVP":
    # a snapshot published before award-logit-v2 still has non-QBs in the field
    if qb_only:
        st.info(MVP_ASSUMPTION)
    else:
        st.info("This snapshot predates the quarterback-only MVP field; the next "
                "pipeline run replaces it.")

top = r.head(SHOWN).copy()
top["label"] = top["PLAYER_NAME"] + "  " + top["POSITION"] + " · " + top["TEAM"]
top["pct"] = top["PROB"] * 100
top["text"] = top["pct"].map(lambda v: f"{v:.1f}%")
top["factors"] = [main_factors(row) for _, row in top.iterrows()]
order = top["label"].tolist()

ui.section(AWARD_LABELS[award], f"top {min(SHOWN, len(r))} of {len(r)} candidates · model estimate of winning")
y = alt.Y("label:N", sort=order, title=None, axis=alt.Axis(labelLimit=260, labelFontSize=12))
tip = [alt.Tooltip("PLAYER_NAME:N", title="Player"), alt.Tooltip("text:N", title="Model estimate"),
       alt.Tooltip("factors:N", title="Main factors"), alt.Tooltip("EPA:Q", title="Proj. EPA", format=".1f")]
base = alt.Chart(top)
bars = base.mark_bar(color=theme.ACCENT, height={"band": 0.6}).encode(
    x=alt.X("pct:Q", title="Model estimate, %", scale=alt.Scale(domain=[0, max(100, top["pct"].max())])),
    y=y, tooltip=tip)
labels = base.mark_text(align="left", dx=6, fontSize=12, color=theme.TEXT).encode(x="pct:Q", y=y, text="text:N")
st.altair_chart((bars + labels).properties(height=34 * len(top) + 40), theme=None, width="stretch")

ui.section("Why", "the two features pushing hardest on each estimate (+ helps, − hurts)")
season = int(r["SEASON"].iloc[0])
t = top.set_index("PLAYER_ID", drop=False)
t["win"] = t["WIN_PCT"] * 100
ui.table(t, [Col("PLAYER_NAME", "Player", left=True), Col("POSITION", "Pos", left=True),
             Col("TEAM", "Team", left=True), Col("text", "Model estimate"),
             Col("factors", "Main factors", left=True), Col("EPA", "Proj. EPA", ".1f"),
             Col("YARDS", "Proj. yds", ",.0f"), Col("TDS", "Proj. TD", ".1f"), Col("win", "Team win %", ".0f")],
         rank=True,
         links=pd.Series({pid: ui.link("player", player=pid, season=season) for pid in t.index}))
st.caption("Stats are projected season totals (to date plus the projection for the games left). "
           "Each award's logistic regression scores every candidate; scores are normalised to sum "
           "to 100% across the field.")

ui.section("How far to trust it", "held-out accuracy")
hist = latest_snapshot("AWARD_BACKTEST")
live = latest_snapshot("AWARD_IN_PROGRESS_BACKTEST")
if hist.empty:
    st.caption("No backtest published yet.")
else:
    h = hist[hist["AWARD"] == award].iloc[0]
    n = int(h["SEASONS"])
    tiles = [("Winner ranked 1st", f"{int(h['TOP1_MODEL'])} of {n}", f"EPA ranking: {int(h['TOP1_EPA'])}"),
             ("Winner in top 3", f"{int(h['TOP3_MODEL'])} of {n}", f"EPA ranking: {int(h['TOP3_EPA'])}"),
             ("Log loss (lower is better)", f"{h['LOGLOSS_MODEL']:.2f}", f"EPA baseline: {h['LOGLOSS_EPA']:.2f}")]
    text = f"Final-season stats; each season scored by a model trained on the other {n - 1}. "
    if not live.empty:
        week = int(races["AS_OF_WEEK"].iloc[0])
        lw = live[(live["AWARD"] == award) & (live["WEEK"] <= week)]
        if not lw.empty:
            lw = lw.sort_values("WEEK").iloc[-1]
            tiles.append((f"From week {int(lw['WEEK'])}: ranked 1st", f"{int(lw['TOP1_MODEL'])} of {int(lw['SEASONS'])}",
                          f"top 3: {int(lw['TOP3_MODEL'])} · EPA ranking: {int(lw['TOP1_EPA'])}"))
            text += (f"The week-{int(lw['WEEK'])} line scores past races from projected totals, which is "
                     "closer to a race in progress.")
    ui.stat_tiles(tiles)
    st.caption(text)

ui.section("Assumptions")
notes = [
    "Small sample: each award has only 12 past winners (2014–2025), so one race moves these "
    "figures a lot.",
    "Winners only: no reachable source had full voting results, so the model can't tell a "
    "landslide from a near miss.",
    "Projected totals assume every remaining game is played.",
]
if qb_only:
    notes.insert(0, "MVP is a quarterback-only field (see above).")
st.warning(" ".join(notes))
if award == "MVP":
    st.caption(MVP_KNOWN_MISS)
