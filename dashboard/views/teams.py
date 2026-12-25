"""Teams: offence against defence for every team, rankings, and a page per team (?team=KC).

Defence is the opponent's offensive row in the same game (fct_team_game has offence
only), so it is EPA per play allowed: lower is better, and the chart flips that axis.
"""

from html import escape

import altair as alt
import pandas as pd
import streamlit as st

import charts
import components as ui
import gamepage as gp
import situations
import teamstats
import theme
from components import Col
from warehouse import games as all_games
from warehouse import season_table, splits, team_games, teams, teams_in

DEF_NOTE = ("Defence = the opponent's offensive EPA per play in the same games (EPA allowed), so lower is better. "
            "Scrimmage plays only, regular season.")


def period_codes(season: int) -> dict[str, str]:
    """Each team's code in that season (the 1999 Rams were STL): game ids keep it, team rows don't."""
    g = games[games["season"] == season]
    return {t: i.split("_")[3 if h == t else 2] for t, h, i in zip(g["team"], g["home_team"], g["game_id"])}


def no_plays(played: pd.DataFrame) -> pd.DataFrame:
    """The regular-season games among these that the source has no plays for."""
    return played[(played["season_type"] == "REG") & ~played["has_plays"].astype(bool)] if len(played) else played


def record(won: int, lost: int, tied: int) -> str:
    return f"{won}–{lost}" + (f"–{tied}" if tied else "")


def dot_places(d: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Roughly where each dot falls in pixels on a wide screen, to keep names off other dots."""
    def at(col, size):
        return (d[col] - d[col].min()) / ((d[col].max() - d[col].min()) or 1) * size / 1.15
    return at("off_epa_play", 1300), at("def_epa_play", 400)


def wide_labels(d: pd.DataFrame, chart: alt.LayerChart) -> alt.LayerChart:
    """Names for the teams the chart leaves out, where the screen is wide enough and there is
    room beside the dot."""
    px, py = dot_places(d)
    taken = [(x - 7, x + 7, y) for x, y in zip(px, py)]
    taken += [(px[i], px[i] + 34, py[i] - 6) for i in d.index if d.at[i, "label"]]
    names = {"left": [], "right": []}
    for i in d.index[d["label"] == ""]:
        for align, lo in (("left", px[i] + 8), ("right", px[i] - 34)):
            box = (lo, lo + 26, py[i])
            if all(box[1] < a or box[0] > b or abs(box[2] - y) > 14 for a, b, y in taken):
                taken.append(box)
                names[align].append(i)
                break
    show = alt.expr("width > 900 ? 1 : 0")
    return alt.layer(chart, *[
        alt.Chart(d.loc[rows]).mark_text(align=align, dx=9 if align == "left" else -9, color=theme.TEXT_2, opacity=show)
        .encode(x="off_epa_play:Q", y="def_epa_play:Q", text="code:N") for align, rows in names.items() if rows]
    ).properties(height=chart.height)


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
season_default = {str(y): y for y in years}.get(req_season, years[0])

if requested and team is None:
    st.warning("No team with that code. Pick one from the rankings below.")

if team is None:
    top = st.container()
    with ui.controls():
        season = st.selectbox("Season", years, index=years.index(season_default), key="tm_season")
    info = teams_in(season)
    s = seasons_all[seasons_all["season"] == season].set_index("team", drop=False)
    with top:
        ui.page("Teams", "Which teams were good, and at what? Each is measured by [[EPA per play|epa_play]]: what its offence gained "
                "and what its defence allowed.", f"<b>{season}</b> regular season · <b>{len(s)}</b> teams")
    if s.empty:
        st.info(f"No team games for {season} yet.")
        st.stop()

    ui.section("Offence vs defence", "up and right is better · dashed lines are medians · select a dot to name its team",
               graphic=ui.graphic("teams", season=season, t="scatter"))
    d = s.reset_index(drop=True)
    codes = period_codes(season)
    d["code"], d["name"] = d["team"].map(codes), d["team"].map(info["team_name"])
    d["dot"] = [theme.identity_color(info.at[t, "color"], info.at[t, "color2"]) for t in d["team"]]
    # a phone names the standouts only, since 32 labels collide there. Every dot has a tooltip
    # and the rankings below name every team
    named = charts.standouts(d, "off_epa_play", "def_epa_play", 12, True, False)
    px, py = dot_places(d)
    crowded = {i for i in named if (px.between(px[i] + 1, px[i] + 40) & py.between(py[i] - 16, py[i] + 6)).any()}
    d["label"] = [t if i in named - crowded else "" for i, t in d["code"].items()]
    tip = [alt.Tooltip("name:N", title="Team"), alt.Tooltip("games:Q", title="Games"),
           alt.Tooltip("off_epa_play:Q", title="Offence EPA/play", format=".3f"),
           alt.Tooltip("def_epa_play:Q", title="Defence EPA/play allowed", format=".3f"),
           alt.Tooltip("net_rank:Q", title="Net rank")]
    pick = alt.selection_point(fields=["team"], name="pick", nearest=True)  # a dot is too small for a thumb
    chart = charts.scatter(d, "off_epa_play", "def_epa_play", "Offence: EPA per play",
                           "Defence: EPA per play allowed (up = better)", "dot", "label",
                           tip, select=pick, height=480, reverse_y=True)
    event = st.altair_chart(wide_labels(d, chart), theme=None, width="stretch", on_select="rerun", key=f"tm_scatter_{season}")
    picked = event.selection.get("pick") if event and event.selection else None
    if picked and picked[0]["team"] in s.index:
        # named here rather than opened at once: a tap has no hover to say which dot it is
        p = s.loc[picked[0]["team"]]
        st.markdown(f'<div class="gw-lead"><b>{escape(info.at[p["team"], "team_name"])}</b> · offence {p["off_epa_play"]:+.3f}, defence '
                    f'{p["def_epa_play"]:+.3f} allowed, net {theme.ordinal(int(p["net_rank"]))} of {len(s)} · <a href="'
                    f'{escape(ui.link("teams", team=p["team"], season=season))}" target="_self">open the team page</a></div>',
                    unsafe_allow_html=True)

    ui.section("Rankings", "by [[net]] EPA per play · a team's name opens its page",
               graphic=ui.graphic("teams", season=season, by="net", t="leaderboard"))
    r = s.sort_values("net_epa_play", ascending=False)
    r["name"] = [info.at[t, "team_name"] for t in r["team"]]
    played = all_games()
    absent = no_plays(played[played["season"] == season]) if len(played) else played
    short = [info.at[t, "team_name"] for t in r["team"] if len(absent) and ((absent["home_team"] == t) | (absent["away_team"] == t)).any()]
    r["g"] = [f"{g}{'*' if n in short else ''}" for g, n in zip(r["games"], r["name"])]
    ui.table(r, [Col("name", "Team", left=True, phone=True), Col("net_epa_play", "Net", "+.3f", kind="sign", phone=True),
                 Col("net_epa_play", "", kind="div", phone=True),
                 Col("off_epa_play", "Off EPA/play", "+.3f"), Col("off_rank", "Off rank", ".0f", kind="dim"),
                 Col("def_epa_play", "Def EPA/play allowed", "+.3f"), Col("def_rank", "Def rank", ".0f", kind="dim"),
                 Col("off_success", "Off success", ".1%"), Col("def_success", "Def success allowed", ".1%"),
                 Col("g", "G", kind="dim")],
             rank=True,
             links=pd.Series({t: ui.link("teams", team=t, season=season) for t in r.index}),
             swatches=pd.Series({t: ui.team_swatch(t, info) for t in r.index}))
    if short:
        ui.note(f"* 1 game missing from the source for the {' and the '.join([', the '.join(short[:-1]), short[-1]] if len(short) > 1 else short)}, "
                "so their figures cover one game fewer than they played.")
    ui.note(DEF_NOTE + " Net = offence minus defence. Success rate is stored per game, so the season rate weights each game "
            "by its plays.")
    st.stop()

# --- one team -------------------------------------------------------------------
mine = seasons_all[seasons_all["team"] == team]
t_years = sorted(mine["season"].unique(), reverse=True)
top = st.container()
with ui.controls():
    season = st.selectbox("Season", t_years, index=t_years.index(season_default) if season_default in t_years else 0,
                          key=f"tm_season_{team}")
if req_season and season_default not in t_years:
    st.info(f"No {info.at[team, 'team_name']} games in {season_default}: this team's first season here is {t_years[-1]}.")
info = teams_in(season)
name = info.at[team, "team_name"]
st.query_params.update({"team": team, "season": str(season)})
row = mine[mine["season"] == season].iloc[0]
played = all_games()
if len(played):
    played = played[(played["season"] == season) & ((played["home_team"] == team) | (played["away_team"] == team))]
won_lost = ""
if len(played):
    reg = played[played["season_type"] == "REG"]
    margin = (reg["home_score"] - reg["away_score"]) * (reg["home_team"] == team).map({True: 1, False: -1})
    won_lost = f"<b>{record(int((margin > 0).sum()), int((margin < 0).sum()), int((margin == 0).sum()))}</b> · "
absent = len(no_plays(played))
count = f"{int(row['games'])} games" + (f" in the data, {absent} game{'' if absent == 1 else 's'} missing from the source" if absent else "")
with top:
    ui.page(name, "How good this team was, in which games, and who did it. The headline is [[net EPA per play|net]]: "
            "what the offence gained minus what the defence allowed.",
            f'<b>{season}</b> regular season · {won_lost}{count} · {info.at[team, "division"]} · '
            f'<a href="teams?season={season}" target="_self">all teams</a>')
n_teams = int((seasons_all["season"] == season).sum())


def of(rank):
    return f"{theme.ordinal(int(rank))} of {n_teams}"


ui.hero([
    ("Net EPA / play", f"{row['net_epa_play']:+.3f}", f"{of(row['net_rank'])} teams"),
    ("Offence EPA / play", f"{row['off_epa_play']:+.3f}", of(row["off_rank"])),
    ("Defence EPA / play allowed", f"{row['def_epa_play']:+.3f}", f"{of(row['def_rank'])}, lower is better"),
    ("Offence success", f"{row['off_success']:.1%}", f"{int(row['plays']):,} plays"),
    ("Defence success allowed", f"{row['def_success']:.1%}", f"{int(row['def_plays']):,} plays"),
])
ui.graphic_link(ui.graphic("teams", team=team, season=season, t="card"))

left, right = st.columns(2)
w = teamstats.team_weeks(games[games["season_type"] == "REG"], team, season)
with left:
    ui.section("Week by week", "[[EPA per play|epa_play]] in each game · defence = allowed, lower is better",
               graphic=ui.graphic("teams", team=team, season=season, t="trend"))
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
                                     "EPA per play", tip, height=320), theme=None, width="stretch")
        st.markdown(charts.legend_html([(charts.SERIES[0], "Offence"), (charts.SERIES[1], "Defence allowed")],
                                       "offence above defence is a good game"), unsafe_allow_html=True)

with right:
    ui.section("Top players", "by [[total EPA|epa]]",
               graphic=ui.graphic("leaders", pos="ALL", season=season, by="total_epa", main=team))
    players = season_table()
    p = players[(players["season"] == season) & (players["team"] == team)].sort_values("total_epa", ascending=False).head(12)
    if p.empty:
        st.info("No player rows for this team-season.")
    else:
        p = p.set_index("player_id", drop=False)
        ui.table(p, [Col("player_name", "Player", left=True, phone=True), Col("position", "Pos", left=True, kind="dim"),
                     Col("games", "G", ".0f", kind="dim"), Col("total_epa", "Total EPA", "+.1f", kind="sign", phone=True),
                     Col("epa_per_play", "EPA/play", "+.3f", phone=True), Col("passing_yards", "Pass yds", ",.0f"),
                     Col("rushing_yards", "Rush yds", ",.0f"), Col("receiving_yards", "Rec yds", ",.0f"),
                     Col("total_tds", "TD", ".0f")],
                 rank=True,
                 links=pd.Series({pid: ui.link("player", player=pid, season=season) for pid in p.index}))
        ui.note("Players are listed under the team they played most for.")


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
    g["when"] = [gp.short_round(w, t) for w, t in zip(g["week"], g["game_type"])]
    # the Super Bowl has a designated home team but a neutral field
    g["versus"] = [f"{'vs' if h or t == 'SB' else 'at'} {info.at[o, 'team_nick'] if o in info.index else o}"
                   for h, t, o in zip(home, g["game_type"], g["opponent"])]
    g["result"] = ["W" if a > b else "L" if a < b else "T" for a, b in zip(g["us"], g["them"])]
    g["score"] = [f"{a:.0f}–{b:.0f}{' OT' if ot else ''}" for a, b, ot in zip(g["us"], g["them"], g["overtime"])]
    g["date"] = pd.to_datetime(g["gameday"]).dt.strftime("%a %-d %b %Y")

    def tally(rows):
        return record(*((rows["result"] == r).sum() for r in "WLT"))
    reg, post = g[g["season_type"] == "REG"], g[g["season_type"] != "REG"]
    each = teamstats.team_weeks(games, team, season).set_index("game_id")
    g["off"], g["def"] = g["game_id"].map(each["off_epa_play"]), g["game_id"].map(each["def_epa_play"])
    g["net"] = (g["off"] - g["def"]).round(3) + 0.0  # no "-0.000"
    ui.table(g, [Col("when", "Game", left=True, phone=True), Col("versus", "Opponent", left=True, phone=True),
                 Col("result", "Result", left=True, phone=True), Col("score", "Score", phone=True),
                 Col("off", "Off EPA/play", "+.3f"), Col("def", "Def EPA/play allowed", "+.3f"),
                 Col("net", "Net", "+.3f", kind="sign"), Col("net", "", kind="div"), Col("date", "Date", kind="dim")],
             links=pd.Series({i: ui.link("games", game=x) for i, x in g["game_id"].items()}),
             bold=pd.DataFrame({"result": g["result"] == "W"}))
    ui.note(f"**{tally(reg)}** in the regular season" + (f", **{tally(post)}** in the playoffs" if len(post) else "")
            + ". Scores put this team first; the game's name opens its page.")
    unplotted = g[~g["has_plays"].astype(bool)]
    if len(unplotted):
        ui.note(f"The source has no play-by-play for {', '.join(unplotted['when'] + ' ' + unplotted['versus'])}, so "
                   "that game counts in the record but not in the EPA figures on this page.")


# one section at a time: only the chosen view's data is loaded
ui.section(f"Inside the {season} season")
view = st.segmented_control("Show", ["Games", "Situations"], required=True, key=f"tm_view_{team}",
                            default="Situations" if st.query_params.get("view") == "situations" else "Games")
if view == "Games":
    st.query_params.pop("view", None)
else:
    st.query_params["view"] = "situations"
if view == "Games":
    game_list()
else:
    situations.render_team(splits(season), team, season)
ui.note(DEF_NOTE + (" Playoff games are listed but don't count in the season's figures." if view == "Games" else ""))
