"""Season: one season at a glance (?season=2024). The champion first, or the best record while it runs,
then the playoffs, the standings, the leaders and the awards."""

import pandas as pd
import streamlit as st

import components as ui
import finder
import seasonhub as hub
from components import Col
from warehouse import (ONE_AT_A_TIME, all_games, award_winners, data_version, games, ids_by_page, team_seasons, team_then,
                       teams_in, upcoming_games)

LEAD = "How a season went, or is going: where every team stands, how far each one got and who led the league."
records = team_seasons()
if records.empty:
    ui.page("Season", LEAD)
    st.info("Season records aren't in the data loaded here yet.")
    st.stop()

years = sorted((int(y) for y in records["season"].unique()), reverse=True)
top = st.container()
with ui.controls():
    asked = {str(y): y for y in years}.get(st.query_params.get("season"), years[0])
    season = st.selectbox("Season", years, index=years.index(asked), key="sn_season")
ui.keep_address(season=season)

played, ahead = games(), upcoming_games()
info = teams_in(season)
name, nick = info["team_name"].to_dict(), info["team_nick"].to_dict()
swatches = {t: ui.team_swatch(t, info) for t in info.index}
table = hub.standings(records, played, season)
post = hub.playoffs(season, played, ahead)
won = hub.champion(post)
done = bool(table["is_complete"].all())
through = "" if done else hub.progress(season, played, ahead)
if done:
    state = "finished season"
elif len(post):
    state = "regular season finished, <b>playoffs under way</b>"
else:
    state = f"still being played: <b>through {through}</b>"
with top:
    ui.page("Season", LEAD, f'<b>{season}</b> · {state} · {len(table)} teams · <a href="{ui.link("games", season=season)}" '
            f'target="_self">every game</a> · <a href="{ui.link("teams", season=season)}" target="_self">offence and defence</a>')


def those(rows: pd.DataFrame) -> str:
    """The teams that share a mark: "Chiefs and Lions"."""
    names = [nick.get(t, t) for t in rows["team"]]
    if len(names) > 3:
        return f"{len(names)} teams"
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


# --- the focal figure ------------------------------------------------------------
best = table[table["win_pct"] == table["win_pct"].max()]
wide = table[table["diff"] == table["diff"].max()]
difference = ("Point difference", f"{wide['diff'].iloc[0]:+.0f}", f"best: {those(wide)}")
if won:
    score = won["score"].replace("–", "\u2060–\u2060")  # joined, so a narrow screen can't split it
    champ = table[table["team"] == won["team"]].iloc[0]
    ui.hero([("Champion", name.get(won["team"], won["team"]),
              f"beat the {name.get(won['loser'], won['loser'])} {score} in {won['name']}" + (", in overtime" if won["overtime"] else "")),
             ("Champion's record", champ["record"], "regular season"),
             ("Best record", best["record"].iloc[0], those(best)), difference])
else:
    most = table[table["points_for"] == table["points_for"].max()]
    ui.hero([("Best record so far" if not done else "Best record",
              name.get(best["team"].iloc[0]) if len(best) == 1 else those(best),
              best["record"].iloc[0] + ("" if done or len(post) else " so far")), difference,
             ("Most points scored", f"{most['points_for'].iloc[0]:,.0f}", those(most))])

st.markdown(hub.CSS, unsafe_allow_html=True)
studio = ui.graphic("season", season=season)
if len(post):
    ui.section("Playoffs", "winner in bold · a game opens its page", graphic=studio)
    links = set(played["game_id"])
    st.markdown(hub.bracket_html(hub.bracket(post, table.set_index("team")["conference"].to_dict()), nick, swatches,
                                 lambda g: ui.link("games", game=g["game_id"]) if g["game_id"] in links else ""),
                unsafe_allow_html=True)
    first = post[post["game_type"] == "WC"]
    rested = [t for c in ("home_team", "away_team") for t in post.loc[post["game_type"] == "DIV", c]
              if t not in set(first["home_team"]) | set(first["away_team"])]
    if rested:
        ui.note("Straight into the divisional round, without a wild card game: "
                + ", ".join(nick.get(t, t) for t in sorted(rested, key=lambda t: nick.get(t, t))) + ".")

# --- playoff picture -------------------------------------------------------------
team_links = {t: ui.link("teams", team=t, season=season) for t in table["team"]}
if not done and not len(post) and table["games"].min() >= hub.PICTURE_FROM:
    picture = hub.playoff_picture(table, played, season, nick)
    for box, (conference, rows) in zip(st.columns(2), picture.groupby("conference")):
        with box:
            ui.section(f"{conference} playoff picture", "if the season ended now")
            st.markdown(hub.standings_html(rows, name, team_links, swatches, ui.define, "spot", hub.PICTURE), unsafe_allow_html=True)
    ui.note("Seeds use the [NFL's tiebreakers](https://www.nfl.com/standings/tie-breaking-procedures) on the games played so far. "
            "This is where teams stand and not a forecast, and it doesn't say who has clinched a place or is out of the running.")

# --- standings -------------------------------------------------------------------
for box, (conference, rows) in zip(st.columns(2), table.groupby("conference")):
    with box:
        ui.section(f"{conference} standings", "regular season" if done or len(post) else f"through {through}",
                   graphic=ui.graphic("season", season=season, conf=conference))
        st.markdown(hub.standings_html(rows, name, team_links, swatches, ui.define), unsafe_allow_html=True)
ui.note("W–L is wins and losses, with ties last when there are any. PF and PA are points for and against. Home, Div and Conf are records at "
        "home, against the team's own division and against its own conference."
        + (" Playoffs is the round a team lost in." if table["exit"].notna().any() else ""))
ui.note("**Order:** [[win %|win_pct]], then the [NFL's tiebreakers](https://www.nfl.com/standings/tie-breaking-procedures): the games "
        "between the teams level on it, division record, common games, conference record, and on from there.")

# --- leaders ---------------------------------------------------------------------
known = ids_by_page()


@st.cache_resource(max_entries=60, show_spinner=False)
def leaders(version: str, who: str, stat: str, season: int):
    with ONE_AT_A_TIME:
        return hub.leaders(who, stat, season, all_games(finder.WHO[who].table))


def player_link(pid, position):
    page = hub.player_page(pid, position, known)
    return ui.link(page, player=pid, season=season) if page else None


for i in range(0, len(hub.LEADERS), 3):
    for box, (title, who, stat) in zip(st.columns(3), hub.LEADERS[i:i + 3]):
        q = hub.leader_query(who, stat, season)
        source = all_games(q.subject.table)
        with box:
            d, column, level = leaders(data_version(), who, stat, season) if len(source) else (pd.DataFrame(), None, 0)
            ui.section(title, f"{level} more on {d[stat].iloc[-1]:{column.fmt}}" if level else "",
                       graphic=ui.graphic("finder", **q.params()) if len(source) else "")
            if d.empty:
                ui.note("Not in the data loaded here yet.")
                continue
            d = d.assign(team=[team_then(t, season) for t in d["team"].astype(str)])
            position = d["position"].astype(str) if "position" in d else pd.Series("K", index=d.index)
            ui.table(d, [Col("player_name", "Player", left=True), Col("team", "Team", left=True, kind="dim"),
                         Col("games", "G", ".0f", kind="dim"), Col(stat, column.label, column.fmt)],
                     links=pd.Series([player_link(p, pos) for p, pos in zip(d["player_id"], position)], index=d.index, dtype=object),
                     bold=pd.DataFrame({stat: d["rank"] == 1}))
ui.note(f"Regular season{'' if done or len(post) else ' so far'}, top five by total. More places and any mix of filters are in the "
        f"[Stat Finder]({finder.Query(who='QB', level='season', first=season, last=season).url().lstrip('/')}).")

blank = played[(played["season"] == season) & (played["season_type"] == "REG") & ~played["has_plays"].astype(bool)]
if len(blank):
    which = " and ".join(f"week {int(g.week)}, {nick.get(g.away_team, g.away_team)} at {nick.get(g.home_team, g.home_team)}" for g in blank.itertuples())
    ui.note(f"**Missing:** the source has no player stats {'for' if done else 'yet for'} {which}. Totals of those teams' players leave that game out, "
            "so they and their places can differ from the official ones.")

# --- awards ----------------------------------------------------------------------
ui.section("Award winners", "voted by a panel for the Associated Press, except the Super Bowl MVP")
w = award_winners()
w = w[w["season"] == season] if len(w) else w
if w.empty:
    ui.note(f"The {season} awards aren't decided yet. [Award Races](awards) has a model's estimate of who is ahead."
            if not done else "This season's award winners aren't in the data loaded here yet.")
else:
    w = w.assign(order=w["award"].map(list(hub.AWARDS).index)).sort_values(["order", "player_name"]).reset_index(drop=True)
    w["title"] = [hub.AWARDS[a][0] for a in w["award"]]
    w["about"] = [hub.AWARDS[a][1] + (", shared" if s else "") for a, s in zip(w["award"], w["award"].duplicated(keep=False))]
    w["team_name"] = w["team"].map(name)
    ui.table(w[["player_name", "title", "position", "team_name", "about"]],
             [Col("player_name", "Winner", left=True, phone=True), Col("title", "Award", left=True, phone=True),
              Col("position", "Pos", left=True, kind="dim"), Col("team_name", "Team", left=True),
              Col("about", "What it is for", left=True, kind="dim")],
             links=pd.Series([player_link(p, pos) for p, pos in zip(w["player_id"], w["position"])], dtype=object))
