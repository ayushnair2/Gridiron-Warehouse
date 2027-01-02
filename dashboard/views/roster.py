"""All Players: anyone on a roster since 1999, and with ?player=<id> one player's career.

The other player pages start from a stat, so they have no blockers, long snappers or backups who never
touched the ball. This one starts from the rosters. rosters.py has the words and the name search.
"""

import re

import pandas as pd
import streamlit as st

import components as ui
import rosters
import seasonhub as hub
import specialists
import warehouse
from components import Col
from warehouse import ids_by_page, roster_players, roster_seasons, team_then, teams, teams_in, teams_then

LEAD = ("Everyone on an NFL roster since 1999, including the players no stat counts: blockers, long snappers, backups and "
        "practice squads.")
GAP = (f"Games and snaps (the plays a player was on the field for) are recorded from {rosters.SNAPS_FROM} on. For earlier seasons "
       "the data says who was on the team, not who played.")
MOST = 150  # rows in a list
STATS = {"player": "Player", "defenders": "Defenders", "kickers": "Kickers", "punters": "Punters", "returners": "Returners"}

players = roster_players()
if players.empty:
    ui.page("All Players", LEAD)
    st.info("The rosters aren't in the data loaded here yet. They arrive with the next weekly update.")
    st.stop()


@st.cache_resource(ttl=warehouse.TTL, max_entries=2, show_spinner=False)
def name_keys(version: str) -> pd.Series:
    return players["player_name"].astype(object).map(rosters.key)


def profile(r) -> None:
    mine = roster_seasons()
    mine = mine[mine["player_id"] == r.player_id].sort_values("season", ascending=False).set_index("season", drop=False)
    latest, info = mine.iloc[0], teams_in(int(r.last_season))
    played_for = list(dict.fromkeys(t for ts, y in zip(mine["teams"][::-1], mine.index[::-1]) for t in team_then(ts, y).split("/")))
    position = rosters.POSITIONS.get(r.position, "position " + rosters.MISSING)
    ui.player_header(r.player_name, pd.to_numeric(latest["jersey_number"]), r.last_team,
                     info.loc[r.last_team] if r.last_team in info.index else None,
                     f"{position.capitalize()} · on a roster {rosters.years(r.first_season, r.last_season)}"
                     + (f" · {' → '.join(played_for)}" if len(played_for) > 1 else ""),
                     ui.link("teams", team=r.last_team, season=int(r.last_season)))

    drafted = r.draft_status == "Drafted"
    by = teams_in(int(r.draft_year))["team_name"].get(r.draft_team, r.draft_team) if drafted else ""
    known = pd.notna(r.seasons_started)
    games, which = rosters.games_tile(r, mine)
    ui.stat_tiles([
        ("Draft", "–" if pd.isna(r.draft_status) else "Undrafted" if not drafted
         else f"Pick {r.draft_pick:.0f}" if pd.notna(r.draft_pick) else f"{r.draft_year:.0f}",
         rosters.MISSING if pd.isna(r.draft_status) else "" if not drafted
         else f"{r.draft_year:.0f}, " * pd.notna(r.draft_pick) + (f"round {r.draft_round:.0f}, " if pd.notna(r.draft_round) else "") + by),
        ("Games", games, which),
        ("Seasons as main starter", f"{r.seasons_started:.0f}" if known else "–", "whole career" if known else rosters.MISSING),
        ("Size", rosters.height_text(r.height), "weight " + (rosters.MISSING if pd.isna(r.weight) else f"{r.weight:.0f} lb")),
    ])
    born = rosters.MISSING if pd.isna(r.birth_date) else f"{pd.Timestamp(r.birth_date):%-d %B %Y}"
    college = rosters.MISSING if pd.isna(r.college) else r.college.replace("; ", ", ")
    ui.note(f"**Born** {born} · **College** {college}")
    page = hub.player_page(r.player_id, r.position, {p: ids for p, ids in ids_by_page().items() if p != "roster"})
    if page:
        ui.note(f"[Recorded stats]({page}?player={r.player_id}) are on the {STATS[page]} page.")

    ui.section("Season by season", "snaps in regular-season games · – = " + rosters.MISSING)
    mine["team"] = teams_then(mine["teams"], mine["season"])
    mine["snaps"] = mine[["offense_snaps", "defense_snaps", "special_teams_snaps"]].sum(axis=1, min_count=1)
    mine["said"] = mine["status"].astype(object).map(rosters.STATUS)
    ui.table(mine, [Col("season", "Season", "d", left=True, phone=True), Col("team", "Team", left=True, phone=True),
                    Col("position", "Pos", left=True, kind="dim"), Col("jersey_number", "No.", kind="dim"),
                    Col("said", "Last status", left=True), Col("games", "Games", ".0f", phone=True), Col("snaps", "All snaps", ",.0f", phone=True),
                    Col("offense_snaps", "Offence", ",.0f"), Col("defense_snaps", "Defence", ",.0f"),
                    Col("special_teams_snaps", "Special teams", ",.0f")])
    ui.note(GAP + " Last status is the one on that season's latest roster.")
    ui.note("**Starts** aren't recorded game by game in any source here. Seasons as main starter at the position comes from "
            "Pro Football Reference, for drafted players only. [Find another player](roster).")


asked, unknown = st.query_params.get("player") or "", ""
if asked:
    found = players[players["player_id"] == asked]
    if len(found):
        profile(next(found.itertuples()))
        st.stop()
    # only show the id back if it looks like one; never echo arbitrary URL text
    shown = f"id {asked}" if re.fullmatch(r"[\w-]{1,20}", asked, re.ASCII) else "the id in the link"
    unknown = f"No player with {shown} has been on a roster since 1999. Find one by name below."

# --- finding someone ------------------------------------------------------------------
top, want = st.container(), st.query_params
seasons = list(range(int(players["last_season"].max()), int(players["first_season"].min()) - 1, -1))
names = teams()["team_name"].sort_values()
year = specialists.number("season")
with ui.controls():
    a, b, c, d = st.columns([3, 1.7, 1.9, 1])
name = a.text_input("Name", value=want.get("name", ""), max_chars=40, placeholder="jason kelce", key="roster_name")
group = b.selectbox("Position", list(rosters.GROUPS), index=list(rosters.GROUPS).index(want["pos"]) if want.get("pos") in rosters.GROUPS else None,
                    format_func=rosters.GROUPS.get, placeholder="Any", key="roster_pos")
team = c.selectbox("Team", list(names.index), index=list(names.index).index(want["team"]) if want.get("team") in names.index else None,
                   format_func=names.get, placeholder="Any", key="roster_team")
season = d.selectbox("Season", seasons, index=seasons.index(year) if year in seasons else None, placeholder="Any", key="roster_season")
ui.keep_address(name=name, pos=group, team=team, season=season)
with top:
    ui.page("All Players", LEAD, f"<b>{len(players):,}</b> players, {seasons[-1]}–{seasons[0]} · {rosters.SNAPS_FROM} on with games and snaps")
    if unknown:
        st.warning(unknown)

if not (rosters.key(name) or group or team or season):
    ui.section("Who is here", "by latest position · a position lists its players")
    d = players.groupby("group", observed=True).agg(players=("player_id", "size"), now=("last_season", lambda y: (y == seasons[0]).sum()))
    d = d.reindex([g for g in rosters.GROUPS if g in d.index])
    d["name"] = d.index.map(rosters.GROUPS)
    ui.table(d, [Col("name", "Position", left=True), Col("players", "Since 1999", ",.0f"), Col("now", f"In {seasons[0]}", ",.0f")],
             links=pd.Series({g: ui.link("roster", pos=g) for g in d.index}))
    ui.note("Rosters include practice squads and players released during the season, fully from 2016 on and only in part before.")
    st.stop()

found = players.assign(key=name_keys(warehouse.data_version()))
if team or season:
    then = roster_seasons()
    if season:
        then = then[then["season"] == season]
    if team:
        then = then[then["teams"].astype(str).str.split("/").map(lambda ts: team in ts)]
    if season:  # that season's position, team and games, not the latest
        found = found.drop(columns=["position", "group"]).merge(then[["player_id", "position", "group", "teams", "games", "status"]], on="player_id")
    else:
        found = found[found["player_id"].isin(then["player_id"])]
found = rosters.find(found, name, group)
if season:
    found = found.sort_values(["exact", "group", "games"], ascending=[False, True, False], kind="stable",
                              key=lambda c: c.map(list(rosters.GROUPS).index).astype(int) if c.name == "group" else c)
ui.section(f"{len(found):,} player{'s' * (len(found) != 1)}" + (f" in {season}" if season else ""),
           ("by position" if season else "most recent first") + (f", the first {MOST} · add letters or a filter to see the rest"
                                                                 if len(found) > MOST else " · a name opens the career"))
if found.empty:
    ui.note("Nobody matches. Try fewer letters, or only the last name: capitals, spaces and punctuation don't matter.")
    st.stop()
found = found.head(MOST).set_index("player_id", drop=False)
found["career"] = [rosters.years(a, b) for a, b in zip(found["first_season"], found["last_season"])]
found["draft"] = [rosters.draft_text(r) for r in found.itertuples()]
cols = [Col("player_name", "Player", left=True, phone=True), Col("position", "Pos", left=True, kind="dim", phone=True)]
if season:
    found["team"] = teams_then(found["teams"], [season] * len(found))
    found["said"] = found["status"].astype(object).map(rosters.STATUS)
    cols += [Col("team", "Team", left=True, phone=True), Col("games", "Games", ".0f", phone=True), Col("said", "Last status", left=True),
             Col("career", "On a roster")]
else:
    found["team"] = teams_then(found["last_team"], found["last_season"])
    cols += [Col("team", "Last team", left=True, phone=True), Col("career", "On a roster", phone=True)]
cols += [Col("draft", "Draft", left=True), Col("college", "College", left=True, kind="dim")]
ui.table(found, cols, links=pd.Series({p: ui.link("roster", player=p) for p in found.index}), phone_rows=25)
if season:
    ui.note((f"Games are regular season{' so far' if season == seasons[0] else ''}, and count any game with at least one snap. " if season >= rosters.SNAPS_FROM else GAP + " ")
            + "Last status is the one on that season's latest roster.")
