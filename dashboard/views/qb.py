"""Qualified passers by EPA per dropback, any season since 1999."""

import pandas as pd
import streamlit as st

import components as ui
from components import Col
from warehouse import qb_seasons, team_games

st.title("QB Efficiency")

SEASONS = sorted(team_games()["season"].unique().tolist(), reverse=True)
if not SEASONS:
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()

season = st.selectbox("Season", SEASONS, index=0, key="season_qb")

# the qualifier and the CPOE approximation are explained where the query lives (queries.py)
qbs = qb_seasons()
qbs = qbs[qbs["SEASON"] == season].reset_index(drop=True)
if not qbs.empty:
    q = qbs.set_index("PLAYER_ID", drop=False)
    ui.table(q, [Col("PLAYER_NAME", "Player", left=True), Col("TEAM", "Team", left=True),
                 Col("EPA_PER_DROPBACK", "EPA / dropback", ".3f"), Col("CPOE", "CPOE (approx.)", ".2f"),
                 Col("COMPLETION_PCT", "Completion %", ".1f"), Col("ATTEMPTS", "Attempts", ",.0f"),
                 Col("DROPBACKS", "Dropbacks", ",.0f"), Col("GAMES", "G", ".0f")],
             rank=True, links=pd.Series({pid: ui.link("player", player=pid, season=season) for pid in q.index}))

# byes leave teams on different game counts mid-season, so the bar can be a range
lo, hi = qbs["TEAM_GAMES"].min(), qbs["TEAM_GAMES"].max()
if pd.isna(lo):
    bar = "no qualifying passers yet"
elif lo == hi:
    bar = f"{14 * lo} attempts through {lo} games"
else:
    bar = f"{14 * lo}-{14 * hi} attempts through {lo}-{hi} games"
st.caption(f"Qualifier: 14 attempts per team game (NFL standard): {bar}."
           + (" CPOE isn't recorded before 2006." if season < 2006 else ""))
