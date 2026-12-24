"""Games: every game since 1999 by week or round, and a page per game (?game=<game_id>).

Playoff games are included here, unlike the season totals elsewhere in the app.
"""

from html import escape

import pandas as pd
import streamlit as st

import components as ui
import gamepage as gp
from components import Col
from warehouse import game_plays, games, player_games, season_table, team_games, teams_in

all_games = games()
if all_games.empty:
    st.title("Games")
    st.info("No games to show yet. They appear after the next weekly data load.")
    st.stop()
by_id = all_games.set_index("game_id", drop=False)

requested = (st.query_params.get("game") or "").strip().upper()
if requested and requested not in by_id.index:
    st.warning("No played game with that id. Pick one from the list below.")


def date_text(day) -> str:
    return f"{pd.Timestamp(day):%-d %B %Y}"


def query_int(name: str) -> int | None:
    v = st.query_params.get(name) or ""
    return int(v) if v.isascii() and v.isdigit() else None


if requested not in by_id.index:
    st.title("Games")
    kicker = st.empty()
    a, b, c = st.columns(3)
    years = sorted(all_games["season"].unique(), reverse=True)
    with a:
        asked = query_int("season")
        season = st.selectbox("Season", years, index=years.index(asked) if asked in years else 0, key="gm_season")
    info = teams_in(season)
    nick = info["team_nick"].to_dict()
    d = all_games[all_games["season"] == season]
    with c:
        codes = sorted(set(d["home_team"]) | set(d["away_team"]), key=lambda t: info["team_name"].get(t, t))
        team = st.selectbox("Team", codes, index=None, placeholder="All teams", key=f"gm_team_{season}",
                            format_func=lambda t: info["team_name"].get(t, t))
    if team:
        d = d[(d["home_team"] == team) | (d["away_team"] == team)]
    weeks = {int(r.week): gp.round_name(r.week, r.game_type) for r in d.drop_duplicates("week").itertuples()}
    options = [0] + sorted(weeks, reverse=True)
    asked = query_int("week")
    # choosing a team is asking for its season; without one, the latest week played
    default = options.index(asked) if asked in weeks and not team else 0 if team else 1
    with b:
        week = st.selectbox("Week or round", options, index=default, key=f"gm_week_{season}_{team}",
                            format_func=lambda w: weeks.get(w, "All weeks"))
    if week:
        d = d[d["week"] == week]
    shown = weeks.get(week, "all weeks")
    kicker.markdown(f'<div class="gw-kicker"><b>{season}</b> season · <b>{shown}</b> · {len(d)} '
                    f'game{"" if len(d) == 1 else "s"} · regular season and playoffs</div>', unsafe_allow_html=True)

    d = d.sort_values(["gameday", "game_id"], ascending=[not team and bool(week), True]).set_index("game_id")
    rows = list(d.itertuples())
    d["match"] = [gp.game_label(g, nick) for g in rows]
    d["score"] = [f"{int(g.away_score)}–{int(g.home_score)}" for g in rows]
    d["result"] = [gp.result_text(g) for g in rows]
    d["round"] = [gp.round_name(g.week, g.game_type) for g in rows]
    d["date"] = [f"{pd.Timestamp(g.gameday):%a %-d %b %Y}" for g in rows]
    cols = [Col("match", "Game", left=True), Col("score", "Score"), Col("result", "Winner", left=True)]
    if not week:
        cols.append(Col("round", "Week", left=True))
    cols.append(Col("date", "Date", left=True))
    if not d["has_plays"].all():
        d["note"] = ["" if h else "no play-by-play" for h in d["has_plays"]]
        cols.append(Col("note", "Note", left=True))
    ui.table(d, cols,
             links=pd.Series({i: ui.link("games", game=i) for i in d.index}),
             swatches=pd.Series({g.Index: ui.team_swatch(g.away_team, info) + ui.team_swatch(g.home_team, info)
                                 for g in rows}))
    st.caption("The second team is the one the schedule lists as home, also at neutral sites.")
    st.stop()

# --- one game -------------------------------------------------------------------
g = by_id.loc[requested]
season, home, away = int(g["season"]), g["home_team"], g["away_team"]
info = teams_in(season)
names = {t: info["team_nick"].get(t, t) for t in (home, away)}
swatches = {t: ui.team_swatch(t, info) for t in (home, away)}
round_ = gp.round_name(g["week"], g["game_type"])
tied = g["home_score"] == g["away_score"]

st.title(gp.score_text(names[away], g["away_score"], names[home], g["home_score"]))
full = [f'{swatches[t]}<a href="{escape(ui.link("teams", team=t, season=season))}" target="_self">'
        f'{escape(info["team_name"].get(t, t))}</a>' for t in (away, home)]
final = "Tie" if tied else "Final"
if g["overtime"]:
    final += " after overtime"
st.markdown(
    f'<div class="gw-kicker">{" v ".join(full)} · <b>{final}</b> · {round_}, {season} season · '
    f'{date_text(g["gameday"])} · <a href="{escape(ui.link("games", season=season, week=int(g["week"])))}" '
    f'target="_self">all games in this {"round" if g["season_type"] == "POST" else "week"}</a></div>',
    unsafe_allow_html=True)

notes = []
if g["season_type"] == "POST":
    notes.append("A playoff game: it doesn't count in the regular-season totals on the other pages.")
if g["game_type"] == "SB":
    notes.append(f"Played at a neutral site; the schedule lists the {names[home]} as home.")
if notes:
    st.caption(" ".join(notes))

if not g["has_plays"]:
    st.info("nflverse has no play-by-play for this game, so there is no win probability or box score.")
    st.stop()

ui.section("Win probability", "nflverse's model estimate")
plays = game_plays(season, requested)
line = gp.wp_line(plays, g["home_score"], g["away_score"])
big = gp.biggest_plays(line)
if line.empty:
    st.info("Win probability for this game isn't in the data loaded here yet.")
else:
    st.altair_chart(gp.wp_chart(line, big, names[home], names[away]), theme=None, width="stretch",
                    key=f"gm_wp_{requested}")
    caption = ("Win probability is nflverse's estimate from the game situation, such as score, time and field "
               "position. It doesn't know how strong the teams are. White steps are the numbered plays below. The line ends at the result"
               + (": a tie counts as 50%." if tied else "."))
    if season <= 2000:
        caption += (" In 1999 and 2000 the estimate for the opening kick-off, and for some penalties on kicks, is "
                    "plainly wrong and left out.")
    if season == 1999:
        caption += " The 1999 files record the clock on only about one play in four, so the steps are coarse."
    st.caption(caption)

    ui.section("Biggest plays", "by percentage points of win probability")
    if big.empty:
        st.info("No single play stands out in this game's estimates.")
    else:
        st.markdown(gp.plays_html(big, names, home, away, swatches), unsafe_allow_html=True)
        st.caption("Scores are before the play, with the score after it where the play changed it.")

ui.section("Team box score", "offence, scrimmage plays only")
t = team_games()
t = t[t["game_id"] == requested]
if t.empty:
    st.info("No team totals for this game.")
else:
    ui.table(gp.team_box(t, away, home), [Col("measure", "", left=True), Col("away", names[away]),
                                          Col("home", names[home])])
    st.caption("Passing yards are before sack yardage is taken off; total yards are after. Returns, "
               "kneel-downs, spikes and two-point tries are not counted, and first downs include those given by "
               "a penalty only when the play itself stood, so these can differ from the official box score. EPA (expected points added) is how much a play "
               "changed the points the offence could expect.")

ui.section("Player box scores", "this game only · names open the player page")
players = player_games(season)
if players.empty or not (players["game_id"] == requested).any():
    st.info("No player lines for this game.")
    st.stop()
players = players[players["game_id"] == requested]
# the player page covers players with a regular-season game
has_page = set(season_table()["player_id"])
ROLES = [
    ("passing", "Passing", [Col("completions", "Cmp", ".0f"), Col("attempts", "Att", ".0f"),
                            Col("passing_yards", "Yds", ",.0f"), Col("passing_tds", "TD", ".0f"),
                            Col("interceptions", "INT", ".0f"), Col("sacks", "Sacked", ".0f")]),
    ("rushing", "Rushing", [Col("carries", "Car", ".0f"), Col("rushing_yards", "Yds", ",.0f"),
                            Col("rushing_tds", "TD", ".0f")]),
    ("receiving", "Receiving", [Col("receptions", "Rec", ".0f"), Col("targets", "Tgt", ".0f"),
                                Col("receiving_yards", "Yds", ",.0f"), Col("receiving_tds", "TD", ".0f")]),
]
for col, code in zip(st.columns(2, gap="large"), (away, home)):
    with col:
        st.markdown(f'<div class="gw-kicker" style="margin-top:12px">{swatches[code]}'
                    f'<b>{escape(info["team_name"].get(code, code))}</b></div>',
                    unsafe_allow_html=True)
        for role, title, cols in ROLES:
            box = gp.player_box(players[players["team"] == code], role)
            if box.empty:
                continue
            links = pd.Series({p: ui.link("player", player=p, season=season) if p in has_page else None
                               for p in box.index}, dtype=object)
            ui.table(box, [Col("player_name", title, left=True)] + cols, links=links)
st.caption("Rushing includes kneel-downs, which the team totals leave out.")
