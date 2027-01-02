"""Qualified passers ranked by EPA per dropback, with CPOE beside it, any season since 1999."""

import pandas as pd
import streamlit as st

import components as ui
from components import Col
from warehouse import qb_seasons, season_table, team_games, teams

LEAD = ("Which quarterbacks help their team most each time they drop back to pass ([[EPA per dropback]])? "
        "Since 2006 it also shows what the Explorer doesn't: [[CPOE]], accuracy judged against how hard the throws were.")

SEASONS = sorted(team_games()["season"].unique().tolist(), reverse=True)
top = st.container()  # the title states the chosen season, so it is written once that is read
if not SEASONS:
    ui.page("QB Efficiency", LEAD)
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()

with ui.controls():
    box, _ = st.columns([1, 3])  # keeps the select a sensible width
asked = {str(y): i for i, y in enumerate(SEASONS)}.get(st.query_params.get("season"), 0)
season = box.selectbox("Season", SEASONS, index=asked, key="season_qb")

# the qualifier and the CPOE approximation are explained where the query lives (queries.py)
qbs = qb_seasons()
qbs = qbs[qbs["SEASON"] == season].reset_index(drop=True)

# byes leave teams on different game counts mid-season, so the bar can be a range
bar_games = qbs["TEAM_GAMES"].astype(int)  # a file may hold them in 8 bits, too few for 14 times 17
lo, hi = bar_games.min(), bar_games.max()
if pd.isna(lo):
    bar = "no qualifying passers yet"
elif lo == hi:
    bar = f"{14 * lo} attempts through {lo} games"
else:
    bar = f"{14 * lo}-{14 * hi} attempts through {lo}-{hi} games"
has_cpoe = season >= 2006
with top:
    ui.page("QB Efficiency", LEAD, f"<b>{season}</b> regular season · <b>{len(qbs)}</b> qualified passers"
            + ("" if has_cpoe else " · CPOE isn't recorded before 2006"))

ui.section("Ranked by EPA per dropback", "higher is better · blue adds points, orange costs them",
           graphic="" if qbs.empty else ui.graphic("leaders", pos="QB", season=season, by="epa_per_dropback", on="qb"))
if qbs.empty:
    ui.note("No qualifying passers yet.")
else:
    q, info = ui.full_names(qbs, season).set_index("PLAYER_ID", drop=False), teams()
    s = season_table()
    q["RATING"] = q["PLAYER_ID"].map(s[s["season"] == season].set_index("player_id")["passer_rating"])
    ui.table(q, [Col("PLAYER_NAME", "Player", left=True, phone=True), Col("TEAM", "Team", left=True, kind="dim"),
                 Col("EPA_PER_DROPBACK", "EPA / dropback", "+.3f", kind="sign", phone=True),
                 Col("EPA_PER_DROPBACK", "", kind="div", phone=True)]
             + ([Col("CPOE", "CPOE approx.", "+.2f", kind="sign", term="cpoe")] if has_cpoe else [])
             + [Col("RATING", "Passer rating", ".1f"), Col("COMPLETION_PCT", "Completion %", ".1f"), Col("ATTEMPTS", "Attempts", ",.0f", kind="dim"),
                Col("DROPBACKS", "Dropbacks", ",.0f", kind="dim"), Col("GAMES", "G", ".0f", kind="dim")],
             rank="EPA_PER_DROPBACK", links=pd.Series({pid: ui.link("player", player=pid, season=season) for pid in q.index}),
             swatches=pd.Series({pid: ui.team_swatch(t, info) for pid, t in q["MAIN_TEAM"].items()}))
ui.note(f"Qualifier: 14 attempts per team game (NFL standard): {bar}."
        + (" CPOE is approximate: it averages each game's figure, weighted by attempts. Above zero means more "
           "completions than expected." if has_cpoe else ""))
