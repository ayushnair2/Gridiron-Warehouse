"""Records: who holds each single-game, season and career best since 1999.

Every record is a finder.Query, so its full list in the Stat Finder and its graphic are the same rows.
"""

import streamlit as st

import components as ui
import finder
import finderui as fu
import warehouse
from components import Col
from finder import Query

LEAD = ("Who holds the NFL's best games, seasons and careers since 1999, where this data starts. Older records aren't here, "
        "so these are the best of the last quarter century and not of the league's whole history.")
SIDES = {"offence": "Offence", "defence": "Defence", "kicking": "Kicking", "punting": "Punting", "return": "Returns"}
LEVELS = {"game": "Single game", "season": "Season", "career": "Career since 1999"}
TYPES = {"REG": "Regular season", "POST": "Playoffs"}
# (who, stat) in reading order, three to a row. Anyone can hold a rushing record, quarterbacks included
RECORDS = {
    "offence": [("QB", "passing_yards"), ("ANY", "rushing_yards"), ("ANY", "receiving_yards"),
                ("QB", "passing_tds"), ("ANY", "rushing_tds"), ("ANY", "receiving_tds"),
                ("QB", "passer_rating"), ("QB", "completion_pct"), ("ANY", "yards_per_carry"), ("ANY", "receptions"),
                ("QB", "epa"), ("ANY", "scrimmage_yards"), ("ANY", "scrimmage_tds")],
    "defence": [("DEF", k) for k in ("sacks", "interceptions", "tackles", "forced_fumbles", "passes_defended", "defensive_tds",
                                     "tackles_for_loss", "qb_hits", "pressures")],
    "kicking": [("K", k) for k in ("points", "fg_made", "fg_long", "fg_made_50", "pat_made", "fg_pct", "fg_att")],
    "punting": [("P", k) for k in ("punt_avg", "net_avg", "punt_long", "inside_20", "punt_yards", "punts")],
    "return": [("RET", k) for k in ("punt_return_yards", "kickoff_return_yards", "return_tds", "punt_return_avg", "kickoff_return_avg",
                                    "punt_return_tds", "kickoff_return_tds")],
}
SHOWN = 5  # places listed, the holder's included
HOLDERS = 3  # more than this sharing a record are counted, not all named

state = st.session_state
address = st.query_params.to_dict()
if state.get("rec_address") != address or "rec_level" not in state:  # a link, or another page
    state.update({f"rec_{k}": address.get(k) if address.get(k) in known else next(iter(known))
                  for k, known in (("side", SIDES), ("level", LEVELS), ("type", TYPES))})

top = st.container()
with ui.controls():
    c = st.columns(3)
    level = c[0].segmented_control("Best", list(LEVELS), format_func=LEVELS.get, key="rec_level", required=True)
    side = c[1].segmented_control("Side", list(SIDES), format_func=SIDES.get, key="rec_side", required=True)
    kind = c[2].segmented_control("Games", list(TYPES), format_func=TYPES.get, key="rec_type", required=True)
chosen = {"side": side, "level": level, "type": kind}
if address and address != chosen or not address and chosen != {"side": "offence", "level": "game", "type": "REG"}:
    st.query_params.from_dict(chosen)
    address = chosen
state["rec_address"] = address

games = warehouse.all_games(side)
with top:
    span = "" if games.empty else f"<b>{finder.years(int(games['season'].min()), int(games['season'].max()))}</b> · "
    ui.page("Records since 1999", LEAD, f"{span}<b>{TYPES[kind].lower()}</b> only")
if games.empty:
    st.info(f"The data loaded here has no {side} games yet. They arrive with the next weekly load.")
    st.stop()


def record(q: Query) -> None:
    """The holder's figure and name, then the next places, with ties counted."""
    s, a = q.sort_stat, fu.answer(q)
    r = a.result
    if not r.total or a.rows[s.key].iloc[0] <= 0:
        ui.section(s.label)
        ui.note(f"Nobody has the minimum of {r.minimum}." if r.minimum and not r.total else "Nobody has one in these games.")
        return
    gaps = [finder.years(x, y) for x, y in s.gaps]
    ui.section(s.label, f"minimum {r.minimum}" if r.minimum else f"not recorded {' or '.join(gaps)}" if gaps else "",
               graphic=ui.graphic("finder", **q.params()))
    d = fu.decorate(q, a.rows.head(SHOWN))
    held = int(d["tied"].iloc[0])
    first = d.head(held if held <= HOLDERS else 0)
    value = finder.value_text(s, d[s.key].iloc[0])
    st.markdown(fu.holder_html(q, first, value, f"{held:,} {'players' if level == 'career' else level + 's'} share it"), unsafe_allow_html=True)
    rest = d.iloc[len(first):]
    if len(rest):
        d["when"] = d["when"] + (" " + d["against"] if level == "game" else "")
        rest = d.iloc[len(first):]
        ui.table(rest, [Col("player_name", "Player", left=True, phone=True), Col(s.key, "", s.fmt, phone=True),
                        Col("when", "", left=True, phone=True, href="game_url" if level == "game" else None, kind="dim")],
                 rank=rest["place"], links=rest["who_url"])
    last = d.iloc[-1]
    unseen = int(last["tied"]) - int((d["rank"] == last["rank"]).sum())
    more = f"{unseen:,} more {'is' if unseen == 1 else 'are'} level at {finder.value_text(s, last[s.key])}. " if unseen > 0 else ""
    ui.note(f"{more}[Full list in the Stat Finder]({ui.link('stat-finder', **q.params())})")


listed = [Query(who, level, season_type=kind, sort="" if finder.WHO[who].sort == key else key) for who, key in RECORDS[side]]
# hundreds of kickers are perfect in some game, so there it is the attempts that are listed
listed = [q for q in listed if q.sort_stat.key != ("fg_pct" if level == "game" else "fg_att")]
for i in range(0, len(listed), 3):
    for box, q in zip(st.columns(3), listed[i:i + 3]):
        with box:
            record(q)

ui.section("How to read these")
notes = ["**=** marks a tie: everyone level on the printed figure shares the place."]
if level == "career":
    notes.append("Careers count from 1999. A player whose years start at 1999 may have begun earlier, and what they did before "
                 "then is missing.")
if side == "defence":
    notes.append("Some stats start later: [[tackles for loss]] have no records for 2003–2011, [[QB hits]] for 2003–2005, and "
                 "[[pressures]] only start in 2018. Those seasons are left out, so a career that crosses them counts only the rest. "
                 "[[Tackles]] are counted by each stadium's own crew and are not an official league stat.")
if side == "punting":
    notes.append("A rate needs the league's own minimum: 40 punts for a season, 250 for a career. The [[net average|net_avg]] counts blocked "
                 "punts, as the league does. Checked against the published tables of three long careers, 41 of 51 seasons match exactly and "
                 "the rest are up to 68 yards off.")
if side == "return":
    notes.append("An average needs the league's own minimum: 20 returns for a season, 75 for a career. Return touchdowns are punts and "
                 "kickoffs only, not blocked kicks, missed field goals or fumbles. Checked against the published tables of five "
                 "long careers, 50 of 56 seasons match exactly and the rest are up to 25 yards off.")
if level == "career" and side not in ("punting", "return"):
    # measured on drafted players since 1999 against their Pro Football Reference careers (docs/datasets.md)
    notes.append("nflverse builds its totals from the play-by-play. Most long careers match the official figure exactly; nearly "
                 "all the rest are within 15 yards or 2 sacks of it.")
ui.note(" ".join(notes))
