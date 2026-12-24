"""Published rest-of-season projections and their backtest (moved from the tab)."""

import pandas as pd
import streamlit as st

from components import coverage_note
from warehouse import latest_snapshot, snapshot_caption

GROUP_LABELS = {"QB": "QB", "RB": "RB", "WRTE": "WR/TE"}


def interval(mid, lo, hi, digits=0) -> str:
    return f"{mid:,.{digits}f} ({lo:,.{digits}f}–{hi:,.{digits}f})"


st.title("Player Projections")

proj = latest_snapshot("PLAYER_PROJECTIONS")
if proj.empty:
    st.info("No projections published yet. The weekly pipeline's project task writes them.")
else:
    st.caption(snapshot_caption(proj))
    group = st.selectbox("Position", list(GROUP_LABELS), format_func=GROUP_LABELS.get,
                         key="proj_group")
    g = proj[proj["POSITION_GROUP"] == group].sort_values("PROJ_YARDS_TOTAL", ascending=False)
    player = st.selectbox("Player", ["All players"] + g["PLAYER_NAME"].tolist(), key="proj_player")
    if player != "All players":
        g = g[g["PLAYER_NAME"] == player]

    table = pd.DataFrame({
        "Player": g["PLAYER_NAME"], "Team": g["TEAM"], "Games": g["GAMES_TO_DATE"],
        "Yards": g["TOTAL_YARDS"].round(0), "TDs": g["TOTAL_TDS"].round(0),
        "EPA": g["TOTAL_EPA"].round(1), "Team games left": g["TEAM_GAMES_REMAINING"],
        "Proj. yards (80%)": [interval(*v) for v in g[["PROJ_YARDS_TOTAL", "PROJ_YARDS_TOTAL_LO", "PROJ_YARDS_TOTAL_HI"]].to_numpy()],
        "Proj. TDs (80%)": [interval(*v, digits=1) for v in g[["PROJ_TDS_TOTAL", "PROJ_TDS_TOTAL_LO", "PROJ_TDS_TOTAL_HI"]].to_numpy()],
        "Proj. EPA (80%)": [interval(*v, digits=1) for v in g[["PROJ_EPA_TOTAL", "PROJ_EPA_TOTAL_LO", "PROJ_EPA_TOTAL_HI"]].to_numpy()],
    })
    st.dataframe(table, hide_index=True)
    # the season-total ranges under-cover because players miss games; say so next to
    # the numbers, using the latest backtest so the figure stays true after retraining
    st.caption(
        coverage_note() +
        " Yards, TDs and EPA combine passing, rushing and receiving."
    )

    bt = latest_snapshot("PROJECTION_BACKTEST")
    if not bt.empty:
        b = bt[bt["POSITION_GROUP"] == group]
        st.subheader("Held-out error, per game")
        st.dataframe(pd.DataFrame({
            "Target": b["TARGET"], "Ridge MAE": b["MAE_PRED"].round(3),
            "Pace MAE": b["MAE_PACE"].round(3), "Shrunk-pace MAE": b["MAE_SHRUNK"].round(3),
            "Ridge R²": b["R2_PRED"].round(3), "80% interval coverage": b["COVERAGE_80"].round(3),
            "Snapshots": b["N"],
        }), hide_index=True)
        losses = b[b["MAE_PRED"] >= b["MAE_SHRUNK"]]["TARGET"].tolist()
        note = (f" It does not beat shrunk pace on: {', '.join(losses)}." if losses
                else " It beats both baselines on every target here.")
        st.caption(
            f"Each season {b['SEASONS'].iloc[0]} was predicted by a model trained only on "
            "earlier seasons. Pace = the player's per-game rate so far; shrunk pace pulls "
            "that rate toward the position average." + note
        )
