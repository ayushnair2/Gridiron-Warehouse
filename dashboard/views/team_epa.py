"""Team EPA per play and success rate by season (moved unchanged from the tab)."""

import streamlit as st

from warehouse import query

st.title("Team EPA Rankings")

SEASONS = query(
    "select distinct season from NFL_ANALYTICS.ANALYTICS.FCT_TEAM_GAME order by season desc"
)["SEASON"].tolist()

season = st.selectbox("Season", SEASONS, index=0, key="season_team")

# rates are weighted by plays, not averaged across games: a 40-play game and a
# 75-play game are not equal evidence. success_rate is stored per game, so it is
# multiplied back by plays to recover the underlying success count.
teams = query(f"""
    select
        team,
        sum(total_epa) / sum(plays) as epa_per_play,
        sum(success_rate * plays) / sum(plays) as success_rate,
        count(*) as games
    from NFL_ANALYTICS.ANALYTICS.FCT_TEAM_GAME
    where season = {season}
      -- regular season only: playoff games would give contenders more games and
      -- grade them against a tougher field than non-playoff teams
      and season_type = 'REG'
    group by team
    order by epa_per_play desc
""")
st.dataframe(
    teams.round({"EPA_PER_PLAY": 3, "SUCCESS_RATE": 3}),
    hide_index=True,
)
