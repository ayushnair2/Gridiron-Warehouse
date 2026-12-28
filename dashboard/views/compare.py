"""Compare 2-4 player-seasons at one position: side by side, percentiles, and a trend by game.

The URL carries ?pos=QB&p=<player_id>:<season>,..., so a comparison can be shared. Offence is measured
by metrics.py and everyone else by defence.py; a Side gives the page both in one shape.
"""

from dataclasses import dataclass
from html import escape

import altair as alt
import pandas as pd
import streamlit as st

import charts
import components as ui
import defence
import finder
import metrics
import specialists
from components import Col
from warehouse import all_games, data_version, game_log, season_table, team_then, teams_then

MAX = 4
CLASSIC = ["00-0010346:2004", "00-0019596:2007"]  # Peyton Manning's and Tom Brady's record years
ROLLING = 4
PER_PLAY = {"QB": ("epa_per_dropback", "per dropback"), "RB": ("rush_epa_per_carry", "per carry"),
            "WR": ("rec_epa_per_target", "per target"), "TE": ("rec_epa_per_target", "per target")}
OFFENCE = {"QB": "Quarterbacks", "RB": "Running backs", "WR": "Wide receivers", "TE": "Tight ends"}
TABLES = {"DL": "defence", "LB": "defence", "DB": "defence", "K": "kicking", "P": "punting", "PR": "return", "KR": "return"}
POSITIONS = {**OFFENCE, **{g: defence.GROUP_NAMES[g].capitalize() for g in TABLES}}
HEADLINE = {"K": ("fg_pct", "fg_made_50")}  # the verdict's two stats, where they aren't the group's first two
# what the trend follows. tackles and net average happen often enough in a game for four games to
# average; a sack, a ball broken up, a kick or a return is an event or two, so those are added up
TREND = {"DL": "sacks", "LB": "tackles", "DB": "passes_defended", "K": "points", "P": "net_avg", "PR": "punt_return_yards",
         "KR": "kickoff_return_yards"}
AVERAGED = {"LB", "P"}


@dataclass
class Side:
    """One position's seasons, indexed "id:season", and how to print, rank and judge them."""
    table: pd.DataFrame
    names: str                 # "QBs"
    rule: str                  # what qualified means
    spec: list[tuple]          # (column, label, format, higher is better or None) for each row


ui.page("Compare", "Two to four player-seasons at one position, side by side: who was better, and at what. "
        "Any seasons since 1999 can meet, and the same player can meet a younger self.")

def key_by_season(d: pd.DataFrame) -> pd.DataFrame:
    return d.set_index(d["player_id"] + ":" + d["season"].astype(str), drop=False).rename_axis("key")


@st.cache_resource(ttl=3600, max_entries=3, show_spinner=False)
def _specialists(pos: str, version: str) -> pd.DataFrame:
    d = specialists.prepared(TABLES[pos])
    if d.empty:
        return d
    d = d[d["position_group"] == pos]
    return key_by_season(d.assign(group=pos, qualified=d["is_qualified"].astype(bool), last_team_then=teams_then(d["last_team"], d["season"])))


def side_of(pos: str) -> Side:
    if pos in OFFENCE:
        return Side(offence[offence["group"] == pos], metrics.GROUP_NAMES[pos], metrics.qualifier_text(pos), metrics.compare_rows(pos))
    return Side(_specialists(pos, data_version()), defence.GROUP_NAMES[pos], defence.RULES[defence.GROUP_RULES[pos]],
                defence.compare_rows(pos))


def position_of(keys: list[str]) -> str | None:
    """Where a link without ?pos= belongs: the first position that has its first known season."""
    if any(k in offence.index for k in keys):
        return next(offence.at[k, "group"] for k in keys if k in offence.index)
    return next((p for p in TABLES if len(t := side_of(p).table) and any(k in t.index for k in keys)), None)


seasons = season_table()
if seasons.empty:
    st.info("No games in the warehouse yet. The weekly pipeline loads them.")
    st.stop()
offence = key_by_season(seasons[seasons["group"].notna()])
requested = list(dict.fromkeys(k for k in (st.query_params.get("p") or "").split(",") if k))[:20]
pos_param = st.query_params.get("pos")
default_pos = pos_param if pos_param in POSITIONS else position_of(requested) or "QB"
with ui.controls():
    pos_box, sel_box = st.columns([1, 3])
with pos_box:
    pos = st.selectbox("Position", list(POSITIONS), index=list(POSITIONS).index(default_pos), format_func=POSITIONS.get, key="cmp_pos")
if pos != default_pos:  # the visitor moved on from the players in the address, so none of them is missing
    requested = []
side = side_of(pos)
if side.table.empty:
    st.query_params.from_dict({"pos": pos})
    st.info(f"{POSITIONS[pos]} aren't in the data loaded here yet. They arrive with the next weekly update.")
    st.stop()
special = pos not in OFFENCE
STATS = {s.key: s for s in defence.group_metrics(pos)} if special else {}
pool = side.table.sort_values(["season", "qualified", next(iter(STATS))] if special else ["season", "plays"], ascending=False, kind="stable")
label = pool["player_name"] + " · " + pool["last_team_then"] + " " + pool["season"].astype(str)
dup = label.duplicated(keep=False)
label[dup] = label[dup] + " · " + pool.loc[dup, "player_id"]
labels = label.to_dict()

valid = [k for k in requested if k in pool.index]
if len(valid) > MAX:
    st.warning(f"A comparison holds {MAX} player-seasons, so the first {MAX} in the link are shown.")
if len(valid) < len(requested):
    st.warning(f"Some players in the link aren't {side.names} with games that season, "
               "so they were left out. A comparison stays within one position.")
with sel_box:
    sel = st.multiselect("Player-seasons", pool.index.tolist(), default=valid[:MAX], max_selections=MAX, select_all=False,
                         format_func=labels.get, key=f"cmp_sel_{pos}", wrap=True,
                         placeholder="Add 2 to 4: type a name, then pick the season")


def judged(rows: pd.DataFrame, column: str) -> pd.Series:
    """The values that can win a row or hold a rank: a specialist's rate needs its minimum volume."""
    return defence.judged(rows, STATS[column]) if column in STATS else rows[column].astype("float64")


def starts() -> tuple[list[list[str]], str]:
    """This season's two best on the position's first stat, and its best against the best since 1999."""
    stat = next(iter(STATS.values()))
    v = judged(pool[pool["qualified"]], stat.key).dropna().sort_values(ascending=False, kind="stable")
    now = [k for k in v.index if pool.at[k, "season"] == pool["season"].max()][:2]
    record = [k for k in v.index if k not in now][:1]
    return [p for p in (now, now[:1] + record) if len(p) == 2], f"The best {side.names} in {defence.lower(stat)}, this season and since 1999."


st.query_params.update({"pos": pos, "p": ",".join(sel)})
if len(sel) < 2:
    st.info(f"Pick 2 to {MAX} {side.names} to compare. The same player in two seasons works too.")
    if not sel:
        ui.section("Or start with one of these", "a link opens the comparison")
        if special:
            pairs, note = starts()
        else:
            now = offence[(offence["season"] == offence["season"].max()) & offence["qualified"]].sort_values("total_epa", ascending=False)
            pairs = [CLASSIC] if all(k in offence.index for k in CLASSIC) else []
            pairs += [best for g in ("QB", "RB", "WR") if len(best := now[now["group"] == g].index.tolist()[:2]) == 2]
            note = "Players from the latest season are the top two in [[total EPA|epa]] at their position."
        known = pool if special else offence
        items = "".join(
            f'<li><a href="{escape(ui.link("compare", pos=known.at[pair[0], "group"], p=",".join(pair)))}" target="_self">'
            + escape(" vs ".join(f"{known.at[k, 'player_name']} {known.at[k, 'season']}" for k in pair)) + "</a></li>" for pair in pairs)
        st.markdown(f'<ul class="gw-options">{items}</ul>', unsafe_allow_html=True)
        ui.note(note)
    st.stop()

rows = pool.loc[sel]
names = {k: labels[k].split(" · ")[0] + f" {rows.at[k, 'season']}" for k in sel}
if len(set(names.values())) < len(names):
    names = {k: labels[k] for k in sel}
colors = dict(zip(sel, charts.SERIES))
refs = {k: pool[(pool["season"] == rows.at[k, "season"]) & pool["qualified"]] for k in sel}


def verdict() -> str:
    """Who leads on the total and on the rate, as a fact and nothing more."""
    def leaders(c):
        v = judged(rows, c)
        return [names[k] for k in sel if pd.notna(v[k]) and v[k] == v.max()]
    if special:
        # only stats recorded in every season: a missing number can't lose
        asked = [STATS[c] for c in HEADLINE.get(pos, list(STATS)[:2])]
        both = [s for s in asked if all(finder.recorded(s, int(y)) for y in rows["season"])]
        if not both:
            return f"No single leader: {' and '.join(defence.lower(s) for s in asked)} aren't recorded in every one of these seasons."
        fair = pd.DataFrame({s.key: judged(rows, s.key) for s in both}).notna()
        thin = [names[k] for k in sel if not fair.loc[k].all()]
        both = [s for s in both if fair[s.key].any()]
        if not both:
            return f"No leader: nobody here reaches the minimum ({side.rule})."
        told = []
        for s in both:
            who, top = leaders(s.key), defence.text(s, judged(rows, s.key).max())
            told.append((who, f"in {defence.lower(s)} ({top})" if len(who) == 1 else f"level in {defence.lower(s)} ({top})"))
        text = f"{told[0][0][0]} leads {told[0][1]}" if len(told[0][0]) == 1 else told[0][1].capitalize()
        for who, words in told[1:]:
            text += f"; {words}" if len(who) > 1 else f" and {words}" if who == told[0][0] else f", {who[0]} {'leads ' if len(told[0][0]) > 1 else ''}{words}"
        return text + "." + (f" {' and '.join(thin)} had too little to judge." if thin else "")
    column, words = PER_PLAY[pos]
    total, rate = leaders("total_epa"), leaders(column)
    top = f"{rows['total_epa'].max():.1f}"
    if len(total) != 1:
        return f"Level in total EPA at {top}."
    head = f"{total[0]} leads in total EPA ({top})"
    if not rate:
        return head + "."
    best = f"{rows[column].max():+.3f}"
    if len(rate) > 1:
        return f"{head}; level {words} ({best})."
    return f"{head} and {words} ({best})." if rate == total else f"{head}, {rate[0]} {words} ({best})."


def side_by_side():
    """Each stat as a row, the best of it marked: with an arrow, not only by weight."""
    ui.section("Side by side", "▸ = best in the row",
               graphic="" if special else ui.graphic("compare", p=",".join(sel), t="versus" if len(sel) == 2 else "leaderboard"))
    # the season and team are rows of their own, so a phone fits four short headings
    cells = {"Season": rows["season"].astype(str).to_dict(), "Team": rows["teams_then"].to_dict()}
    best = pd.DataFrame(False, index=["Season", "Team", *(lab for _, lab, _, _ in side.spec)], columns=sel)
    for col, lab, fmt, up in side.spec:
        vals, fair = rows[col], judged(rows, col)
        if up is not None and fair.nunique() > 1:  # a row where everyone is level has no best
            best.loc[lab] = (fair == (fair.max() if up else fair.min())).reindex(sel).to_numpy()
        cells[lab] = {k: "–" if pd.isna(vals[k]) else ("▸" if best.at[lab, k] else "") + format(vals[k], fmt)
                      for k in sel}
    table = pd.DataFrame.from_dict(cells, orient="index", columns=sel)
    table.insert(0, "stat", table.index)
    short = rows["player_name"].str.split(n=1).str[-1]
    # two people who share a last name need their first; one person twice is told apart by the season row
    people = rows.groupby(short)["player_id"].transform("nunique")
    short = short.where(people == 1, rows["player_name"])
    ui.table(table, [Col("stat", "", left=True, define=True)] + [Col(k, short[k], phone=True) for k in sel], bold=best)
    lower = [lab for _, lab, _, up in side.spec if up is False]
    ui.note((f"For {' and '.join([', '.join(lower[:-1]), lower[-1]] if len(lower) > 1 else lower)}, lower is better. "
             if lower else "") + "Rates are season totals over season totals; counting stats depend on games played.")
    if special:
        shown, years = list(STATS.values()), sorted(set(rows["season"].astype(int)))
        gone = defence.unrecorded_text([*shown, *(finder.DEFENCE[c] for c in defence.COUNTS[pos] if c in finder.DEFENCE)], years)
        thin = [s for s in shown if s.is_rate and (rows[s.key].notna() & judged(rows, s.key).isna()).any()]
        text = [f"– = not recorded: {gone}. A missing number never decides a row."] * bool(gone)
        text += [f"Too little to be marked best or ranked in every column: it takes {defence.minimums_text(thin)}."] * bool(thin)
        text += ["Before 2012 a defender's games are the ones with a recorded stat."] * (TABLES[pos] == "defence" and min(years) < 2012)
        if text:
            ui.note(" ".join(text))


def against_peers(k: str):
    r, ref = rows.loc[k], refs[k]
    word = "qualified" if special else "[[qualified]]"  # the glossary's entry is the offence's minimums
    ui.section(names[k], f"among the {len(ref)} {word} {side.names} of {r['season']}")
    if special:
        lines = [(s, defence.percentile(r, s, ref)) for s in STATS.values()]
        brief = any(len(s.label) > 16 for s in STATS.values())  # one long name shortens the whole list
        ui.peers([(defence.short(s) if brief else s.label, defence.text(s, r[s.key]), float("nan") if pd.isna(p) else float(r[s.key]), p,
                   judged(ref, s.key), s.better > 0) for s, p in lines])
    else:
        ms = [metrics.METRICS[m] for m in metrics.POSITION_METRICS[pos]]
        ui.peers([(m.label, m.fmt_value(r[m.key]), r[m.key], metrics.percentile(r[m.key], ref[m.key], m.higher_is_better), ref[m.key],
                   m.higher_is_better) for m in ms])
    if not r["qualified"]:
        ui.note(f"**Below the qualifier** in {r['season']} ({side.rule}), so this compares "
                "against a group the player isn't in.")


def by_game(k: str) -> pd.DataFrame:
    """A season's games in order with `value`, the game's own figure, and `line`, what the trend draws."""
    pid, season = rows.at[k, "player_id"], int(rows.at[k, "season"])
    if not special:
        g = game_log(pid, season)
        g = g[g["season_type"] == "REG"] if len(g) else g
        return g if g.empty else g.assign(value=g["epa"], line=g["epa"].rolling(ROLLING, min_periods=1).mean())
    g = all_games(TABLES[pos])
    if len(g):
        g = g[(g["player_id"] == pid) & (g["season"] == season) & (g["season_type"] == "REG")].sort_values("week")
    if g.empty:
        return g
    g, s = defence.prepare(g), STATS[TREND[pos]]
    if s.is_rate:  # totals over totals, so a two-punt game counts for less than a six-punt one, and
        # against that season's league: punters net six yards more now than in 1999
        over = [g[c].astype("float64").rolling(ROLLING, min_periods=1).sum() for c in s.over[:2]]
        everyone = pool[pool["season"] == season]
        league = float(everyone[s.over[0]].sum()) / float(everyone[s.over[1]].sum())
        return g.assign(value=g[s.key], line=over[0] / over[1].where(over[1] > 0) - league)
    v = g[s.key].astype("float64")
    return g.assign(value=v, line=v.rolling(ROLLING, min_periods=1).mean() if pos in AVERAGED else v.cumsum())


def trend(height: int):
    word = defence.lower(STATS[TREND[pos]]).removeprefix("kicking ") if special else "EPA"
    averaged = not special or pos in AVERAGED
    rate = special and STATS[TREND[pos]].is_rate
    axis = "EPA per game" if not special else f"{word[0].upper() + word[1:]}{' vs league' if rate else ' per game' if averaged else ''}"
    if averaged:
        ui.section(f"{word[0].upper() + word[1:]} trend",
                   f"last {ROLLING} games together, above or below that season's league average" if rate else
                   f"average {word if special else '[[EPA]]'} of the last {ROLLING} games, regular season",
                   graphic="" if special else ui.graphic("compare", p=",".join(sel), t="trend"))
    else:
        ui.section("Game by game", f"{word} added up, regular season")
    frames = []
    for k in sel:
        g = by_game(k)
        if g.empty:
            continue
        season = int(rows.at[k, "season"])
        frames.append(pd.DataFrame({
            "game_no": range(1, len(g) + 1), "week": g["week"].to_numpy(), "value": g["value"].to_numpy(), "line": g["line"].to_numpy(),
            "opp": [f"{v} {team_then(str(o), season)}" for v, o in zip(g["venue"], g["opponent"])], "series": names[k]}))
    if not frames:
        ui.note("No regular-season games found for these player-seasons.")
    else:
        d = pd.concat(frames)
        order = [names[k] for k in sel]
        tip = [alt.Tooltip("series:N", title="Player"), alt.Tooltip("week:Q", title="Week"),
               alt.Tooltip("opp:N", title="Opponent"), alt.Tooltip("value:Q", title=f"Game {word}", format=".1f"),
               alt.Tooltip("line:Q", title=f"{ROLLING} games vs league" if rate else f"{ROLLING}-game avg" if averaged else "So far", format=".1f")]
        st.altair_chart(charts.trend(d, "game_no", "line", "series", order, "Game number",
                                     axis, tip, height), theme=None, width="stretch")
        st.markdown(charts.legend_html([(colors[k], escape(names[k])) for k in sel]), unsafe_allow_html=True)


READING = ("**One tick = one player that season, block = the player named**, blue at or above the middle, orange below. "
           "Right is always better, so stats where lower is better are flipped. The number is the [[percentile]].")
st.markdown(f'<div class="gw-kicker">{side.names[0].upper() + side.names[1:]} · regular season</div>'
            f'<div class="gw-answer">{escape(verdict())}</div>', unsafe_allow_html=True)
if len(sel) == 2:  # two columns of figures would sit far apart across the page
    left, right = st.columns([44, 56])
    with left:
        side_by_side()
    with right:
        for k in sel:
            against_peers(k)
        ui.note(READING)
    trend(280)
else:  # the chart takes the width the table doesn't need, so labels stay near their numbers
    left, right = st.columns([54, 46])
    with left:
        side_by_side()
    with right:
        trend(360)
    per_row = 3 if len(sel) == 3 else 2
    for i in range(0, len(sel), per_row):
        for k, box in zip(sel[i:i + per_row], st.columns(per_row)):
            with box:
                against_peers(k)
    ui.note(READING)
