"""Published rest-of-season projections: the leaders' ranges on one scale, then everyone.

Backtests are on the Methods page.
"""

from html import escape

import pandas as pd
import streamlit as st

import components as ui
from components import Col
from warehouse import latest_snapshot, snapshot_caption, teams

GROUP_LABELS = {"QB": "QB", "RB": "RB", "WRTE": "WR/TE"}
GROUP_NAMES = {"QB": "quarterbacks", "RB": "running backs", "WRTE": "receivers and tight ends"}
STATS = {"YARDS": ("Yards", ",.0f"), "TDS": ("TDs", ".1f"), "EPA": ("EPA", ".1f")}
LEADERS = 10
MIN_GAMES = 4  # the default floor; two or three games say little about a season

LEAD = ("Where each player's season is heading: what they have so far, the total the model expects by the end, and the "
        "[[80% range]] around it. Yards and TDs combine passing, rushing and receiving, and so does [[EPA]].")
proj = latest_snapshot("PLAYER_PROJECTIONS")
if proj.empty:
    ui.page("Projections", LEAD)
    st.info("No projections published yet. The weekly pipeline's project task writes them.")
    st.stop()

# snapshots published before proj-ridge-v3 assume every game is played, and say so
expects_games = "EXPECTED_GAMES" in proj and proj["EXPECTED_GAMES"].notna().all()
ui.page("Projections", LEAD, f"{snapshot_caption(proj)} · <b>model estimates</b>")


def asked(name: str, allowed: dict, default: str) -> str:
    return st.query_params.get(name) if st.query_params.get(name) in allowed else default


with ui.controls():
    pick, by, least = st.columns(3)
    with pick:
        group = st.segmented_control("Position", list(GROUP_LABELS), format_func=GROUP_LABELS.get,
                                     default=asked("pos", GROUP_LABELS, "QB"), key="proj_group") or "QB"
    with by:
        stat = st.segmented_control("Rank by projected", list(STATS), format_func=lambda s: STATS[s][0],
                                    default=asked("by", STATS, "YARDS"), key="proj_stat") or "YARDS"
    most = int(proj["GAMES_TO_DATE"].max())
    with least:  # a slider needs two different ends
        floor = st.slider("Min. games played", 1, most, min(MIN_GAMES, most), key="proj_games") if most > 1 else 1
word, fmt = STATS[stat]
unit = "yards" if stat == "YARDS" else word
season = int(proj["SEASON"].iloc[0])
everyone = proj[proj["POSITION_GROUP"] == group]
g = ui.full_names(everyone[everyone["GAMES_TO_DATE"] >= floor], season)
g = g.sort_values(f"PROJ_{stat}_TOTAL", ascending=False).set_index("PLAYER_ID", drop=False)
if g.empty and len(everyone):
    st.info(f"No {GROUP_NAMES[group]} have played {floor} games yet. Lower the minimum.")
    st.stop()
if g.empty:
    st.info(f"No projections published for {GROUP_NAMES[group]}.")
    st.stop()
info = teams()
links = pd.Series({pid: ui.link("player", player=pid, season=season) for pid in g.index})
swatches = pd.Series({pid: ui.team_swatch(t, info) for pid, t in g["MAIN_TEAM"].items()})

# --- focal point: the leaders on one scale ---------------------------------------------------
top = g.head(LEADERS)
left_to_play = sorted(top["TEAM_GAMES_REMAINING"].astype(int).unique())
games_left = " or ".join(map(str, left_to_play)) + (" game" if left_to_play == [1] else " games") + " left"
ui.section(f"Projected {word}", f"top {len(top)} {GROUP_NAMES[group]} · {games_left} · bar = so far, box = 80% range, block = projected",
           graphic=ui.graphic("projections", pos=group, by=stat, min=None if floor == min(MIN_GAMES, most) else floor))
ui.range_strip([(swatches[pid] + escape(r["PLAYER_NAME"]), r["TEAM"], links[pid], r[f"TOTAL_{stat}"], r[f"PROJ_{stat}_TOTAL"],
              *ui.season_range(r, stat)) for pid, r in top.iterrows()], fmt)
if expects_games:
    first = top.iloc[0]
    ui.note(f"**Missed games are allowed for:** {escape(first['PLAYER_NAME'])} is expected to play {first['EXPECTED_GAMES']:.1f} of the "
            f"team's {int(first['TEAM_GAMES_REMAINING'])} remaining games, judged from games missed so far, last season and the "
            "player's role; the model doesn't read injury news.")
held = ui.range_coverage(group).get(stat.lower())
if stat == "TDS":
    ui.note(ui.TD_FLOOR_NOTE)
elif stat == "YARDS":
    ui.note("Yards can fall as well as rise: runs and catches for a loss count against the total.")
if held is not None:
    ui.note(f"**How good are the ranges?** They aim to contain the real total 80% of the time. For {unit} by "
            f"{GROUP_NAMES[group]}, across all weeks of past seasons, they did so {held:.0%} of the time"
            + (", so treat them as narrower than they should be." if held < 0.77 else
               ", so they are wider than they need to be." if held > 0.83 else "."))

# --- everyone ----------------------------------------------------------------------------------
ui.section("Every projection", f"{len(g)} of {len(everyone)} {GROUP_NAMES[group]}: those with {floor} or more games · highest projected {unit} first")
for key, (_, f) in STATS.items():
    g[f"{key}_RANGE"] = [ui.span(*ui.season_range(r, key), f) for _, r in g.iterrows()]


def stat_cols(key, name, f, so_far_fmt):
    on = key == stat
    return [Col(f"TOTAL_{key}", f"{name[0].upper()}{name[1:]} so far", so_far_fmt, kind="dim"), Col(f"PROJ_{key}_TOTAL", f"Proj. {name}", f, phone=on),
            Col(f"{key}_RANGE", "80% range", kind="dim", phone=on)]


ui.table(g, [Col("PLAYER_NAME", "Player", left=True, phone=True), Col("TEAM", "Team", left=True, kind="dim"),
             Col("GAMES_TO_DATE", "G", ".0f", kind="dim"), Col("TEAM_GAMES_REMAINING", "Left", ".0f", kind="dim"),
             *([Col("EXPECTED_GAMES", "Exp. games", ".1f")] if expects_games else []),
             *stat_cols("YARDS", "yds", ",.0f", ",.0f"), *stat_cols("TDS", "TD", ".1f", ".0f"),
             *stat_cols("EPA", "EPA", ".1f", ".1f")],
         rank=True, links=links, swatches=swatches, phone_rows=20)
if expects_games:
    how = ("Projected total = so far + projected per-game rate × **Exp. games**, the number of the team's remaining games the "
           "player is expected to play. The 80% range allows for playing more or fewer. For a player who has been out for "
           "weeks, playing no more is often the likeliest outcome, so the range can end at the projection itself.")
else:
    how = ui.coverage_note()
ui.note(how + " G = games played, Left = games the team still has. The rate comes from a ridge regression; "
        "[how it was tested](methods) is on the Methods page. " + ("" if stat == "TDS" else ui.TD_FLOOR_NOTE))
