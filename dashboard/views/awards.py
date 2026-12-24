"""Published award-race probabilities and their held-out accuracy (moved from the tab)."""

import pandas as pd
import streamlit as st

from warehouse import latest_snapshot, snapshot_caption

AWARD_LABELS = {"MVP": "Most Valuable Player", "OPOY": "Offensive Player of the Year",
                "OROY": "Offensive Rookie of the Year"}
FACTOR_LABELS = {"epa_z": "EPA vs position", "yards_z": "yards vs position",
                 "tds_z": "TDs vs position", "win_pct": "team win %", "is_qb": "QB",
                 "is_rb": "RB", "is_rookie": "rookie"}


MVP_ASSUMPTION = (
    "**MVP field: quarterbacks only.** Every MVP from 2014 to 2025 was a quarterback, so "
    "there is no data to estimate another position's chance; the model gives them 0%. "
    "A running back or receiver can still win in reality."
)
MVP_KNOWN_MISS = (
    "Known miss: Lamar Jackson, 2023 MVP. Scored with that season held out, the model gave "
    "him 0.6% (7th of 36 qualifying quarterbacks), and 0.1% (8th) from week 15. Baltimore's "
    "13–4 was the best record in the field, but he ranked 9th in EPA (45), 6th in yards "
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
else:
    st.caption(snapshot_caption(races))
    award = st.selectbox("Award", list(AWARD_LABELS), format_func=AWARD_LABELS.get, key="award")
    r = races[races["AWARD"] == award].sort_values("PROB", ascending=False).head(10)
    st.dataframe(pd.DataFrame({
        "Rank": r["RACE_RANK"], "Player": r["PLAYER_NAME"], "Pos": r["POSITION"],
        "Team": r["TEAM"], "Proj. EPA": r["EPA"].round(1), "Proj. yards": r["YARDS"].round(0),
        "Proj. TDs": r["TDS"].round(1), "Team win %": (r["WIN_PCT"] * 100).round(0),
        "Probability": (r["PROB"] * 100).round(1).astype(str) + "%",
        "Main factors": [main_factors(row) for _, row in r.iterrows()],
    }), hide_index=True)
    st.caption(
        "Probabilities come from a logistic regression per award, normalized to sum to "
        "100% across the field. Main factors are the two features pushing hardest on a "
        "player's odds (+ helps, − hurts). Stats are projected season totals."
    )
    if award == "MVP":
        mvp_field = races[races["AWARD"] == "MVP"]
        # a snapshot published before award-logit-v2 still has non-QBs in the field
        if (mvp_field["POSITION_GROUP"] == "QB").all():
            st.info(MVP_ASSUMPTION)
        else:
            st.info("This snapshot predates the quarterback-only MVP field; the next "
                    "pipeline run replaces it.")
        st.caption(MVP_KNOWN_MISS)

    hist = latest_snapshot("AWARD_BACKTEST")
    live = latest_snapshot("AWARD_IN_PROGRESS_BACKTEST")
    if not hist.empty:
        h = hist[hist["AWARD"] == award].iloc[0]
        n = int(h["SEASONS"])
        st.subheader("Held-out accuracy")
        c1, c2, c3 = st.columns(3)
        c1.metric("Winner ranked 1st", f"{int(h['TOP1_MODEL'])} of {n}",
                  f"EPA ranking: {int(h['TOP1_EPA'])}", delta_color="off")
        c2.metric("Winner in top 3", f"{int(h['TOP3_MODEL'])} of {n}",
                  f"EPA ranking: {int(h['TOP3_EPA'])}", delta_color="off")
        c3.metric("Log loss (lower is better)", f"{h['LOGLOSS_MODEL']:.2f}",
                  f"EPA baseline: {h['LOGLOSS_EPA']:.2f}", delta_color="off")
        text = (f"Final-season accuracy: each season was scored by a model trained on the "
                f"other {n - 1}. ")
        if not live.empty:
            week = int(races["AS_OF_WEEK"].iloc[0])
            lw = live[(live["AWARD"] == award) & (live["WEEK"] <= week)]
            if not lw.empty:
                lw = lw.sort_values("WEEK").iloc[-1]
                text += (f"From week-{int(lw['WEEK'])} snapshots, which is closer to a race in "
                         f"progress: winner ranked 1st in {int(lw['TOP1_MODEL'])} of "
                         f"{int(lw['SEASONS'])} seasons, top 3 in {int(lw['TOP3_MODEL'])} "
                         f"(EPA ranking: {int(lw['TOP1_EPA'])} and {int(lw['TOP3_EPA'])}). ")
        st.caption(text)
    st.warning(
        "Small sample: each award has only 12 past winners (2014–2025), so one race "
        "changes these accuracy figures a lot. Voting results weren't available, so "
        "the model only knows who won, not how close the votes were."
    )
