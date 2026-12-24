"""Teams: offence against defence for every team, rankings, and a page per team (?team=KC).

Defence is the opponent's offensive row in the same game (fct_team_game has offence
only), so it is EPA per play allowed: lower is better, and the chart flips that axis.
"""

import altair as alt
import pandas as pd
import streamlit as st

import charts
import components as ui
import situations
import teamstats
import theme
from components import Col
from warehouse import games as all_games
from warehouse import season_table, splits, team_games, teams, teams_in

DEF_NOTE = ("Defence = the opponent's offensive EPA per play in the same games (EPA allowed); "
            "lower is better. Scrimmage plays only, regular season.")

games = team_games()
info = teams()
seasons_all = teamstats.team_seasons(games)
if seasons_all.empty:
    st.title("Teams")
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()
years = sorted(seasons_all["season"].unique(), reverse=True)

requested = (st.query_params.get("team") or "").upper()
team = requested if requested in info.index else None
req_season = st.query_params.get("season")
season_default = int(req_season) if req_season and req_season.isdigit() and int(req_season) in years else years[0]

if requested and team is None:
    st.warning("No team with that code. Pick one from the rankings below.")

if team is None:
    st.title("Teams")
    kicker = st.empty()
    season = st.selectbox("Season", years, index=years.index(season_default), key="tm_season")
    info = teams_in(season)
    s = seasons_all[seasons_all["season"] == season].set_index("team", drop=False)
    kicker.markdown(f'<div class="gw-kicker"><b>{season}</b> regular season · <b>{len(s)}</b> teams · '
                    f'{DEF_NOTE}</div>', unsafe_allow_html=True)
    if s.empty:
        st.info(f"No team games for {season} yet.")
        st.stop()

    ui.section("Offence vs defence", "EPA per play · up and right is better (good offence, good defence) · "
                                         "dashed lines are medians · labels on standouts")
    d = s.reset_index(drop=True)
    d["dot"] = [theme.identity_color(info.at[t, "color"], info.at[t, "color2"]) for t in d["team"]]
    # name the standouts only; at phone width 32 labels collide. Every dot has a tooltip
    # and the rankings below name every team
    named = charts.standouts(d, "off_epa_play", "def_epa_play", 12, True, False)
    d["label"] = [t if i in named else "" for i, t in d["team"].items()]
    tip = [alt.Tooltip("team:N", title="Team"), alt.Tooltip("games:Q", title="Games"),
           alt.Tooltip("off_epa_play:Q", title="Offence EPA/play", format=".3f"),
           alt.Tooltip("def_epa_play:Q", title="Defence EPA/play allowed", format=".3f"),
           alt.Tooltip("net_rank:Q", title="Net rank")]
    pick = alt.selection_point(fields=["team"], name="pick")
    chart = charts.scatter(d, "off_epa_play", "def_epa_play", "Offence: EPA per play",
                           "Defence: EPA per play allowed (axis flipped, up = better)", "dot", "label",
                           tip, select=pick, height=440, reverse_y=True)
    event = st.altair_chart(chart, theme=None, width="stretch", on_select="rerun", key=f"tm_scatter_{season}")
    picked = event.selection.get("pick") if event and event.selection else None
    if picked:
        st.switch_page("views/teams.py", query_params={"team": picked[0]["team"], "season": str(season)})

    ui.section("Rankings", "by net EPA per play · team names open the team page")
    r = s.sort_values("net_epa_play", ascending=False)
    r["name"] = [info.at[t, "team_name"] for t in r["team"]]
    ui.table(r, [Col("name", "Team", left=True), Col("games", "G", ".0f"),
                 Col("off_epa_play", "Off EPA/play", ".3f"), Col("off_rank", "Off rank", ".0f"),
                 Col("def_epa_play", "Def EPA/play allowed", ".3f"), Col("def_rank", "Def rank", ".0f"),
                 Col("net_epa_play", "Net", "+.3f"), Col("off_success", "Off success", ".1%"),
                 Col("def_success", "Def success allowed", ".1%")],
             rank=True,
             links=pd.Series({t: ui.link("teams", team=t, season=season) for t in r.index}),
             swatches=pd.Series({t: ui.team_swatch(t, info) for t in r.index}))
    st.caption("Success rate is stored per game, so the season rate weights each game by its plays.")
    st.stop()

# --- one team -------------------------------------------------------------------
mine = seasons_all[seasons_all["team"] == team]
t_years = sorted(mine["season"].unique(), reverse=True)
title = st.empty()
kicker = st.empty()
season = st.selectbox("Season", t_years, index=t_years.index(season_default) if season_default in t_years else 0,
                      key=f"tm_season_{team}")
if req_season and season_default not in t_years:
    st.info(f"No {info.at[team, 'team_name']} games in {season_default}: this team's first season here is {t_years[-1]}.")
info = teams_in(season)
name = info.at[team, "team_name"]
title.title(name)
st.query_params.update({"team": team, "season": str(season)})
row = mine[mine["season"] == season].iloc[0]
kicker.markdown(f'<div class="gw-kicker"><b>{season}</b> regular season · {info.at[team, "division"]} · '
            f'<a href="teams?season={season}" target="_self">all teams</a></div>', unsafe_allow_html=True)
n_teams = int((seasons_all["season"] == season).sum())


def of(rank):
    return f"{theme.ordinal(int(rank))} of {n_teams}"


ui.stat_tiles([
    ("Offence EPA / play", f"{row['off_epa_play']:.3f}", of(row["off_rank"])),
    ("Defence EPA / play allowed", f"{row['def_epa_play']:.3f}", of(row["def_rank"])),
    ("Net EPA / play", f"{row['net_epa_play']:+.3f}", of(row["net_rank"])),
    ("Offence success", f"{row['off_success']:.1%}", f"{int(row['plays']):,} plays"),
    ("Defence success allowed", f"{row['def_success']:.1%}", f"{int(row['def_plays']):,} plays"),
    ("Games", f"{int(row['games'])}", "regular season"),
])
st.caption(DEF_NOTE)

ui.section("Week by week", "EPA per play in each game · defence = allowed, lower is better")
w = teamstats.team_weeks(games[games["season_type"] == "REG"], team, season)
if w.empty:
    st.info("No games for this season.")
else:
    long = pd.concat([
        w.assign(side="Offence", value=w["off_epa_play"]),
        w.assign(side="Defence allowed", value=w["def_epa_play"]),
    ])[["week", "opponent", "side", "value"]]
    tip = [alt.Tooltip("week:Q", title="Week"), alt.Tooltip("opponent:N", title="Opponent"),
           alt.Tooltip("side:N", title="Side"), alt.Tooltip("value:Q", title="EPA/play", format=".3f")]
    st.altair_chart(charts.trend(long, "week", "value", "side", ["Offence", "Defence allowed"], "Week",
                                 "EPA per play", tip), theme=None, width="stretch")
    st.markdown(charts.legend_html([(charts.SERIES[0], "Offence"), (charts.SERIES[1], "Defence allowed")],
                                   "the gap between the lines is the game's net"), unsafe_allow_html=True)

ui.section("Top players", "by total EPA · players listed under the team they played most for")
players = season_table()
p = players[(players["season"] == season) & (players["team"] == team)].sort_values("total_epa", ascending=False).head(12)
if p.empty:
    st.info("No player rows for this team-season.")
else:
    p = p.set_index("player_id", drop=False)
    ui.table(p, [Col("player_name", "Player", left=True), Col("position", "Pos", left=True),
                 Col("games", "G", ".0f"), Col("total_epa", "Total EPA", ".1f"),
                 Col("epa_per_play", "EPA/play", ".3f"), Col("passing_yards", "Pass yds", ",.0f"),
                 Col("rushing_yards", "Rush yds", ",.0f"), Col("receiving_yards", "Rec yds", ",.0f"),
                 Col("total_tds", "TD", ".0f")],
             rank=True,
             links=pd.Series({pid: ui.link("player", player=pid, season=season) for pid in p.index}))

ROUNDS = {"WC": "Wild card", "DIV": "Divisional", "CON": "Conference", "SB": "Super Bowl"}


def game_list():
    g = all_games()
    if g.empty:
        st.info("The list of games isn't in the data loaded here yet.")
        return
    g = g[(g["season"] == season) & ((g["home_team"] == team) | (g["away_team"] == team))].sort_values("gameday")
    if g.empty:
        st.info(f"No games for {season}.")
        return
    home = g["home_team"] == team
    g = g.assign(us=g["home_score"].where(home, g["away_score"]), them=g["away_score"].where(home, g["home_score"]),
                 opponent=g["away_team"].where(home, g["home_team"]))
    g["when"] = [ROUNDS.get(t, f"Week {w}") for t, w in zip(g["game_type"], g["week"])]
    # the Super Bowl has a designated home team but a neutral field
    g["versus"] = [f"{'vs' if h or t == 'SB' else 'at'} {info.at[o, 'team_name'] if o in info.index else o}"
                   for h, t, o in zip(home, g["game_type"], g["opponent"])]
    g["result"] = ["W" if a > b else "L" if a < b else "T" for a, b in zip(g["us"], g["them"])]
    g["score"] = [f"{a:.0f}–{b:.0f}{' OT' if ot else ''}" for a, b, ot in zip(g["us"], g["them"], g["overtime"])]
    g["date"] = pd.to_datetime(g["gameday"]).dt.strftime("%b %-d, %Y")

    def record(rows):
        won, lost, tied = ((rows["result"] == r).sum() for r in "WLT")
        return f"{won}–{lost}" + (f"–{tied}" if tied else "")
    reg, post = g[g["season_type"] == "REG"], g[g["season_type"] != "REG"]
    st.caption(f"{record(reg)} in the regular season" + (f", {record(post)} in the playoffs" if len(post) else "")
               + ". Scores put this team first; a week links to the game's page.")
    ui.table(g, [Col("when", "Game", left=True), Col("versus", "Opponent", left=True), Col("result", "Result", left=True),
                 Col("score", "Score"), Col("date", "Date")],
             links=pd.Series({i: ui.link("games", game=x) for i, x in g["game_id"].items()}))
    unplotted = g[~g["has_plays"].astype(bool)]
    if len(unplotted):
        st.caption(f"The source has no play-by-play for {', '.join(unplotted['when'] + ' ' + unplotted['versus'])}, so "
                   "that game counts in the record but not in the EPA figures on this page.")


# one section at a time: only the chosen view's data is loaded
ui.section(f"Inside the {season} season")
view = st.segmented_control("Show", ["Games", "Situations"], default="Games", required=True, key=f"tm_view_{team}")
if view == "Games":
    game_list()
else:
    situations.render_team(splits(season), team, season)
