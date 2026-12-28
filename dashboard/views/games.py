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
    return int(v) if v.isascii() and v.isdigit() and len(v) < 5 else None


if requested not in by_id.index:
    top = st.container()
    with ui.controls():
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
    with top:
        ui.page("Games", "Every NFL game since 1999, playoffs included. Pick a week, then open a game for its [[win probability|wp]] "
                "play by play, the plays that decided it, and the box scores.",
                f'<b>{season}</b> season · <b>{shown}</b> · {len(d)} game{"" if len(d) == 1 else "s"}')

    d = d.sort_values(["gameday", "game_id"], ascending=[not team and bool(week), True]).set_index("game_id", drop=False)
    rows = list(d.itertuples())
    if week:
        ui.section(shown, "winner in bold · open a game for the full story")
        st.markdown(gp.slate_html(rows, nick, [ui.link("games", game=i) for i in d.index],
                                  {t: ui.team_swatch(t, info) for t in codes}), unsafe_allow_html=True)
    else:
        ui.section(info["team_name"].get(team, team) if team else "All weeks", "winner in bold · the week opens the game")
        d["round"] = [gp.short_round(g.week, g.game_type) for g in rows]
        d["away"], d["home"] = [nick.get(t, t) for t in d["away_team"]], [nick.get(t, t) for t in d["home_team"]]
        d["result"] = [gp.result_text(g) for g in rows]
        d["date"] = [f"{pd.Timestamp(g.gameday):%a %-d %b %Y}" for g in rows]
        cols = [Col("round", "Week", left=True, phone=True), Col("away", "Away", left=True, phone=True), Col("away_score", "Pts", ".0f", phone=True),
                Col("home", "Home", left=True, phone=True), Col("home_score", "Pts", ".0f", phone=True),
                Col("result", "Result", left=True), Col("date", "Date", kind="dim")]
        if not d["has_plays"].all():
            d["note"] = ["" if h else "no play-by-play" for h in d["has_plays"]]
            cols.append(Col("note", "Note", left=True, kind="dim"))
        home_won, away_won = d["home_score"] > d["away_score"], d["away_score"] > d["home_score"]
        ui.table(d, cols, links=pd.Series({i: ui.link("games", game=i) for i in d.index}),
                 bold=pd.DataFrame({"away": away_won, "away_score": away_won, "home": home_won, "home_score": home_won}),
                 phone_rows=None if team else 32)
    ui.note("The second team is the one the schedule lists as home, also at neutral sites.")
    st.stop()

# --- one game -------------------------------------------------------------------
g = by_id.loc[requested]
season, home, away = int(g["season"]), g["home_team"], g["away_team"]
info = teams_in(season)
names = {t: info["team_nick"].get(t, t) for t in (home, away)}
swatches = {t: ui.team_swatch(t, info) for t in (home, away)}
round_ = gp.round_name(g["week"], g["game_type"])
tied = g["home_score"] == g["away_score"]

playoffs = g["season_type"] == "POST"
ui.page(f"{round_}, {season} season",
        "The final score. The source has no record of this game's plays." if not g["has_plays"] else
        "How the game was won: the final score, each team's chance of winning after every play, the plays that moved it "
        "most, and what every player did.",
        f'<b>{date_text(g["gameday"])}</b> · <a href="{escape(ui.link("games", season=season, week=int(g["week"])))}" '
        f'target="_self">all games in this {"round" if playoffs else "week"}</a>'
        + (" · playoff games don't count in the regular-season totals on the other pages" if playoffs else ""))
st.markdown(gp.scoreline_html(g, {t: info["team_name"].get(t, t) for t in (away, home)},
                              {t: ui.link("teams", team=t, season=season) for t in (away, home)}, swatches),
            unsafe_allow_html=True)

if not g["has_plays"]:
    st.info("nflverse has no play-by-play for this game, so there is no win probability or box score.")
    st.stop()

plays = game_plays(season, requested)
line = gp.wp_line(plays, g["home_score"], g["away_score"])
big = gp.biggest_plays(line)
ui.section("Win probability", f"the line is the [[estimated chance|wp]] that the {names[home]} win · filled toward the likelier winner",
           term="wp", graphic="" if line.empty else ui.graphic("game", game=requested))
if line.empty:
    st.info("Win probability for this game isn't in the data loaded here yet.")
else:
    st.altair_chart(gp.wp_chart(line, big, names[home], names[away]), theme=None, width="stretch",
                    key=f"gm_wp_{requested}")

    ui.section("Biggest plays", "numbered on the chart · points are percentage points of win probability")
    if big.empty:
        ui.note("No single play stands out in this game's estimates.")
    else:
        st.markdown(gp.plays_html(big, names, home, away, swatches), unsafe_allow_html=True)
    about = ("" if big.empty else "Thick steps on the line are the numbered plays. Scores are before the play, with the score after "
             "it where the play changed it. ")
    about += ("Win probability is nflverse's estimate from the game situation, such as score, time and field position; it doesn't "
              "know how strong the teams are. The line ends at the result" + (": a tie counts as 50%." if tied else "."))
    if season <= 2000:
        about += (" In 1999 and 2000 the estimate for the opening kick-off, and for some penalties on kicks, is plainly wrong "
                  "and left out.")
    if season == 1999:
        about += " The 1999 files record the clock on only about one play in four, so the steps are coarse."
    ui.note(about)

t = team_games()
t = t[t["game_id"] == requested]
ui.section("Team box score", "offence, scrimmage plays only",
           graphic="" if t.empty else ui.graphic("game", game=requested, t="versus"))
if t.empty:
    st.info("No team totals for this game.")
else:
    box = gp.team_box(t, away, home).set_index("measure").T
    box["team"] = [names[away], names[home]]
    first = ("Total yards", "Offence's turnovers", "EPA per play")  # on a phone
    ui.table(box, [Col("team", "Team", left=True, phone=True)] + [Col(m, m, phone=m in first) for m in box.columns[:-1]],
             swatches=pd.Series({"away": swatches[away], "home": swatches[home]}))
    ui.note("Passing yards are before sack yardage is taken off; total yards are after. Returns, kneel-downs, spikes and "
            "two-point tries are not counted, and first downs include those given by a penalty only when the play itself "
            "stood, so these can differ from the official box score.")

players = player_games(season)
if players.empty or not (players["game_id"] == requested).any():
    ui.section("Player box scores")
    st.info("No player lines for this game.")
    st.stop()
players = players[players["game_id"] == requested]
# the player page covers players with a regular-season game
has_page = set(season_table()["player_id"])
ROLES = [
    ("passing", "Passing", [Col("cmp_att", "Cmp/Att", phone=True, term="completions"),
                            Col("passing_yards", "Yds", ",.0f", phone=True), Col("passing_tds", "TD", ".0f", phone=True),
                            Col("interceptions", "INT", ".0f", phone=True), Col("sacks", "Sacked", ".0f")]),
    ("rushing", "Rushing", [Col("carries", "Car", ".0f", phone=True), Col("rushing_yards", "Yds", ",.0f", phone=True),
                            Col("rushing_tds", "TD", ".0f", phone=True)]),
    ("receiving", "Receiving", [Col("receptions", "Rec", ".0f", phone=True), Col("targets", "Tgt", ".0f", phone=True),
                                Col("receiving_yards", "Yds", ",.0f", phone=True), Col("receiving_tds", "TD", ".0f", phone=True)]),
]
for col, code in zip(st.columns(2), (away, home)):
    with col:
        ui.section(info["team_name"].get(code, code), "players in this game · names open the player page")
        for role, title, cols in ROLES:
            box = gp.player_box(players[players["team"] == code], role)
            if box.empty:
                continue
            if role == "passing":
                box["cmp_att"] = [f"{c:.0f}/{a:.0f}" for c, a in zip(box["completions"], box["attempts"])]
            links = pd.Series({p: ui.link("player", player=p, season=season) if p in has_page else None
                               for p in box.index}, dtype=object)
            ui.table(box, [Col("player_name", title, left=True, phone=True)] + cols, links=links)
ui.note("Rushing includes kneel-downs, which the team totals leave out.")
