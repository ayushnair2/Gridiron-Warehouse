"""Published rest-of-season projections, as a leaderboard. Backtests are on the Methods page."""

import pandas as pd
import streamlit as st

import components as ui
from components import Col
from warehouse import latest_snapshot, snapshot_caption

GROUP_LABELS = {"QB": "QB", "RB": "RB", "WRTE": "WR/TE"}


def interval(lo, hi, digits=0) -> str:
    return f"{lo:,.{digits}f}–{hi:,.{digits}f}"


st.title("Projections")
proj = latest_snapshot("PLAYER_PROJECTIONS")
if proj.empty:
    st.info("No projections published yet. The weekly pipeline's project task writes them.")
    st.stop()

st.markdown(f'<div class="gw-kicker">{snapshot_caption(proj)} · rest-of-season ridge regression · '
            'held-out accuracy on <a href="methods" target="_self">Methods</a></div>',
            unsafe_allow_html=True)
group = st.segmented_control("Position", list(GROUP_LABELS), format_func=GROUP_LABELS.get,
                             default="QB", key="proj_group") or "QB"
g = proj[proj["POSITION_GROUP"] == group].sort_values("PROJ_YARDS_TOTAL", ascending=False)
season = int(proj["SEASON"].iloc[0])
g = g.set_index("PLAYER_ID", drop=False)
g["yards_range"] = [interval(lo, hi) for lo, hi in g[["PROJ_YARDS_TOTAL_LO", "PROJ_YARDS_TOTAL_HI"]].to_numpy()]
g["tds_range"] = [interval(lo, hi, 1) for lo, hi in g[["PROJ_TDS_TOTAL_LO", "PROJ_TDS_TOTAL_HI"]].to_numpy()]
g["epa_range"] = [interval(lo, hi, 1) for lo, hi in g[["PROJ_EPA_TOTAL_LO", "PROJ_EPA_TOTAL_HI"]].to_numpy()]

ui.section("Projected season totals", "point estimate, then the 80% range · names open the player")
ui.table(g, [Col("PLAYER_NAME", "Player", left=True), Col("TEAM", "Team", left=True),
             Col("GAMES_TO_DATE", "G", ".0f"), Col("TEAM_GAMES_REMAINING", "Left", ".0f"),
             Col("TOTAL_YARDS", "Yds so far", ",.0f"), Col("PROJ_YARDS_TOTAL", "Proj. yds", ",.0f"),
             Col("yards_range", "80% range"), Col("TOTAL_TDS", "TD so far", ".0f"),
             Col("PROJ_TDS_TOTAL", "Proj. TD", ".1f"), Col("tds_range", "80% range"),
             Col("TOTAL_EPA", "EPA so far", ".1f"), Col("PROJ_EPA_TOTAL", "Proj. EPA", ".1f"),
             Col("epa_range", "80% range")],
         rank=True,
         links=pd.Series({pid: ui.link("player", player=pid, season=season) for pid in g.index}))
# the season-total ranges under-cover because players miss games; say so next to
# the numbers, using the latest backtest so the figure stays true after retraining
st.caption(ui.coverage_note() + " Yards, TDs and EPA combine passing, rushing and receiving.")
