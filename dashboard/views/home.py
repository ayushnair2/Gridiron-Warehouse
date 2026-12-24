"""Home: where the season stands, who leads, who's rising, and the award favourites."""

import pandas as pd
import streamlit as st

import components as ui
import metrics
import teamstats
from components import Col
from warehouse import last_updated, latest_snapshot, player_weeks, season_table, team_games, teams

RISER_WINDOW = 4

games = team_games()
if games.empty:
    st.title("Gridiron Warehouse")
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()
season, week = teamstats.current_week(games)
updated = last_updated()
st.title(f"{season} season · week {week}")
st.markdown(
    f'<div class="gw-kicker">Regular season through week <b>{week}</b> · data updated '
    f'<b>{updated:%b %-d, %Y %H:%M} UTC</b></div>' if updated is not None else
    f'<div class="gw-kicker">Regular season through week <b>{week}</b></div>', unsafe_allow_html=True)

question = st.text_input("Ask a question", key="home_q", max_chars=160,
                         placeholder="most passing yards 2024 · Allen vs Mahomes 2025 · best offense 2023")
if question.strip():
    st.switch_page("views/search.py", query_params={"q": question})
seasons = season_table()
index = metrics.player_index(seasons)
pid = st.selectbox("Find a player", index.index.tolist(), index=None,
                   format_func=lambda p: index.at[p, "label"], key="home_player",
                   placeholder="Type a name: position, team and latest season are shown")
if pid:
    st.switch_page("views/player.py", query_params={"player": pid})

info = teams()
now = seasons[seasons["season"] == season].set_index("player_id", drop=False)


def leaders(col: str, title: str, fmt: str, n: int = 5) -> None:
    ui.section(title, f"{season}, top {n}")
    t = now.sort_values(col, ascending=False).head(n)
    if t.empty or t[col].fillna(0).eq(0).all():
        st.caption("No games yet.")
        return
    ui.table(t, [Col("player_name", "Player", left=True), Col("teams", "Team", left=True),
                 Col("games", "G", ".0f"), Col(col, title, fmt)],
             rank=True, links=pd.Series({p: ui.link("player", player=p, season=season) for p in t.index}),
             swatches=pd.Series({p: ui.team_swatch(t.at[p, "team"], info) for p in t.index}))


a, b = st.columns(2, gap="large")
with a:
    leaders("passing_yards", "Passing yards", ",.0f")
    leaders("receiving_yards", "Receiving yards", ",.0f")
with b:
    leaders("rushing_yards", "Rushing yards", ",.0f")
    leaders("total_epa", "Total EPA", ".1f")

ui.section("Award favourites", "model estimates · details on Award Races")
races = latest_snapshot("AWARD_PROBABILITIES")
if races.empty:
    st.caption("No award estimates published yet.")
else:
    cols = st.columns(3, gap="large")
    for col, award in zip(cols, ["MVP", "OPOY", "OROY"]):
        r = races[races["AWARD"] == award].sort_values("PROB", ascending=False).head(3)
        with col:
            st.markdown(f"**{award}**")
            r = r.assign(est=(r["PROB"] * 100).map(lambda v: f"{v:.1f}%")).set_index("PLAYER_ID", drop=False)
            ui.table(r, [Col("PLAYER_NAME", "Player", left=True), Col("TEAM", "Team", left=True),
                         Col("est", "Model est.")],
                     links=pd.Series({p: ui.link("player", player=p, season=int(r.at[p, "SEASON"])) for p in r.index}))
    st.caption(f"Snapshot as of week {int(races['AS_OF_WEEK'].iloc[0])}. How often each model's "
               "favourite went on to win is on Award Races.")

ui.section("Rising", f"biggest jump in EPA-per-play percentile: last {RISER_WINDOW} weeks vs weeks 1–{week - RISER_WINDOW}")
groups = now.set_index("player_id")["group"] if not now.empty else pd.Series(dtype=object)
rise = teamstats.risers(player_weeks(season), groups, week, RISER_WINDOW)
if rise.empty:
    st.caption("Not enough games yet to compare two spans.")
else:
    top = rise.head(6).join(now[["player_name", "teams", "team"]], how="inner")
    top["pct"] = [f"{b:.0f} → {r:.0f}" for b, r in zip(top["pct_before"], top["pct_recent"])]
    top["vs"] = [f"{nb} / {nr} {metrics.GROUP_NAMES[g]}" for nb, nr, g in
                 zip(top["group_n_before"], top["group_n_recent"], top["group"])]
    ui.table(top, [Col("player_name", "Player", left=True), Col("group", "Pos", left=True),
                   Col("teams", "Team", left=True), Col("pct", "Percentile"), Col("change", "Change", "+.0f"),
                   Col("epa_play_before", "EPA/play before", ".3f"), Col("epa_play_recent", "EPA/play recent", ".3f"),
                   Col("plays_before", "Plays before", ".0f"), Col("plays_recent", "Plays recent", ".0f"),
                   Col("vs", "Compared with")],
             rank=True, links=pd.Series({p: ui.link("player", player=p, season=season) for p in top.index}),
             swatches=pd.Series({p: ui.team_swatch(top.at[p, "team"], info) for p in top.index}))
    floors = ", ".join(f"{g} {n}" for g, n in teamstats.RISER_MIN_PER_WEEK.items())
    st.caption("Percentile of EPA per play (dropbacks, carries and targets; totals over totals) among "
               "players at the same position who cleared the volume floor in that span: plays per "
               f"week of {floors}, times the weeks in the span. Compared with = group size before / "
               "recent.")
