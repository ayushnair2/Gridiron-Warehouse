"""Qualified passers by EPA per dropback (moved unchanged from the tab)."""

import pandas as pd
import streamlit as st

import components as ui
from components import Col
from warehouse import A, query

st.title("QB Efficiency")

SEASONS = query(
    f"select distinct season from {A}.FCT_TEAM_GAME order by season desc"
)["SEASON"].tolist()
if not SEASONS:
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()

season = st.selectbox("Season", SEASONS, index=0, key="season_qb")

# cpoe is stored as a per-game mean, so it is reweighted by that game's attempts.
# this is an approximation: cpoe is undefined on ~9% of dropbacks (sacks,
# throwaways), so attempts is not exactly its denominator. measured against
# play-level truth the error averages 0.12 cpoe points; a plain AVG is off by up to 8.
# nflverse pass_attempt is a pass-PLAY flag, so pass_attempts already counts sacks:
# it is dropbacks, and epa/dropback needs no adjustment. official attempts, which
# completion pct is measured against, are dropbacks minus sacks.
# NFL passer qualifier: 14 official attempts per team game, measured against the
# team a QB threw the most for, so a mid-season trade doesn't double the bar.
# grouped by player_id, not name: abbreviated names collide (two J.Daniels in 2026)
qbs = query(f"""
    with team_games as (
        select team, count(*) as team_games
        from {A}.FCT_TEAM_GAME
        where season = {season} and season_type = 'REG'
        group by team
    ),
    primary_team as (
        select player_id, team
        from {A}.FCT_PLAYER_GAME
        where season = {season} and season_type = 'REG'
        group by player_id, team
        qualify row_number() over (
            partition by player_id
            order by sum(pass_attempts) - sum(sacks) desc, team
        ) = 1
    ),
    passers as (
        select
            player_id,
            max(player_name) as player_name,
            sum(passing_epa) / sum(pass_attempts) as epa_per_dropback,
            sum(cpoe * pass_attempts) / sum(pass_attempts) as cpoe,
            sum(completions) / (sum(pass_attempts) - sum(sacks)) * 100 as completion_pct,
            sum(pass_attempts) - sum(sacks) as attempts,
            sum(pass_attempts) as dropbacks,
            count(*) as games
        from {A}.FCT_PLAYER_GAME
        where season = {season} and season_type = 'REG'
        group by player_id
        having sum(pass_attempts) > 0
    )
    select
        player_id, p.player_name, t.team, p.epa_per_dropback, p.cpoe, p.completion_pct,
        p.attempts, p.dropbacks, p.games, g.team_games
    from passers p
    join primary_team t using (player_id)
    join team_games g using (team)
    where p.attempts >= 14 * g.team_games
    order by p.epa_per_dropback desc
""")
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
st.caption(f"Qualifier: 14 attempts per team game (NFL standard): {bar}.")
