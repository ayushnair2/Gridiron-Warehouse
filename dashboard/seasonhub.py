"""What the Season, Matchups and Draft pages (and their graphics) work out and draw.

Pure pandas and markup: frames come in, nothing is loaded here. CSS is only for the bracket
and the standings, from theme tokens.
"""

from dataclasses import dataclass
from html import escape

import numpy as np
import pandas as pd

import finder
import gamepage as gp
import seeding
import theme

# --- season: standings -----------------------------------------------------------------

EXIT = {"Won Super Bowl": "Champion", "Lost Super Bowl": "Super Bowl", "Lost conference championship": "Conference",
        "Lost divisional round": "Divisional", "Lost wild card round": "Wild card", "Missed playoffs": "Missed"}


def record(won, lost, tied) -> str:
    return f"{int(won)}–{int(lost)}" + (f"–{int(tied)}" if tied else "")


def standings(team_seasons: pd.DataFrame, games: pd.DataFrame, season: int) -> pd.DataFrame:
    """One season's teams, by conference and division, in the order the NFL's tiebreakers put them."""
    s = team_seasons[team_seasons["season"] == season].copy()
    if s.empty:
        return s
    order = [t for winners, others in seeding.seeds(s, games, season).values() for t in winners + others]
    s["diff"] = s["points_for"] - s["points_against"]
    s["record"] = [record(*r) for r in s[["wins", "losses", "ties"]].to_numpy()]
    for name in ("home", "division", "conference"):
        s[f"{name}_record"] = [record(*r) for r in s[[f"{name}_wins", f"{name}_losses", f"{name}_ties"]].to_numpy()]
    s["exit"] = s["playoff_result"].map(EXIT)
    s = s.sort_values(["conference", "division", "team"], key=lambda c: c.map(order.index) if c.name == "team" else c)
    s["place"] = s.groupby("division").cumcount() + 1
    return s.reset_index(drop=True)


def progress(season: int, games: pd.DataFrame, upcoming: pd.DataFrame) -> str:
    """How far a running regular season has got: "week 15, and 1 of 16 games of week 16"."""
    reg = games[(games["season"] == season) & (games["season_type"] == "REG")]
    if reg.empty:
        return "week 0"
    week = int(reg["week"].max())
    left = 0
    if len(upcoming):
        left = int(((upcoming["season"] == season) & (upcoming["week"] == week)).sum())
    done = int((reg["week"] == week).sum())
    if not left:
        return f"week {week}"
    part = f"{done} of {done + left} games of week {week}"
    return f"week {week - 1}, and {part}" if week > 1 else part


_STANDING = [("record", "W–L", "", True), ("win_pct", "Win %", ".3f", True), ("points_for", "PF", ".0f", False),
             ("points_against", "PA", ".0f", False), ("diff", "Diff", "+.0f", True), ("home_record", "Home", "", False),
             ("division_record", "Div", "", False), ("conference_record", "Conf", "", False), ("exit", "Playoffs", "", False)]


PICTURE_FROM = 8  # games each; before that most places hang on tiebreakers
PICTURE = [("seed", "Seed", "", True), ("record", "W–L", "", True), ("first", "First round", "", True)]


def playoff_picture(table: pd.DataFrame, games: pd.DataFrame, season: int, nicks: dict[str, str], extra: int = 3) -> pd.DataFrame:
    """Each conference's seeds if the season ended now, who they would meet first, and the `extra` teams next in line."""
    rows = []
    records = table.set_index("team")["record"]
    for conference, (winners, others) in seeding.seeds(table, games, season).items():
        teams = winners + others
        n = min(seeding.places(season), len(teams))
        for seed, team in enumerate(teams[:n + extra], 1):
            other = 9 - seed  # 2 plays 7, 3 plays 6, 4 plays 5; with six places nobody is left for 2
            if seed > n:
                spot, first = "Next in line", "–"
            else:
                spot = "Division winners" if seed <= len(winners) else "Wild cards"
                first = "bye" if other > n else f"{'v' if seed < other else 'at'} {nicks.get(teams[other - 1], teams[other - 1])}"
            rows.append({"conference": conference, "spot": spot, "seed": str(seed) if seed <= n else "–", "team": team,
                         "record": records[team], "first": first})
    return pd.DataFrame(rows)


def standings_html(rows: pd.DataFrame, names: dict[str, str], links: dict[str, str], swatches: dict[str, str],
                   define=escape, group: str = "division", columns: list = _STANDING) -> str:
    """One conference: a table with a ruled heading per group, so the columns line up across groups.
    Swatches and `define`'s output are trusted markup. The page adds CSS once."""
    cols = [c for c in columns if c[0] != "exit" or rows["exit"].notna().any()]
    hidden = sum(not c[3] for c in cols)

    def cls(key, phone):
        return " ".join(x for x in ("" if phone else "wide", "l" if key in ("exit", "first") else "") if x)
    head = '<th class="l stick">Team</th>' + "".join(f'<th class="{cls(k, p)}">{define(label)}</th>' for k, label, _, p in cols)
    body = []
    for heading, d in rows.groupby(group, sort=False):
        body.append(f'<tr class="gs-div"><th class="l" colspan="{len(cols) + 1}">{escape(heading)}</th></tr>')
        for r in d.to_dict("records"):
            cells = [f'<td class="l stick">{swatches.get(r["team"], "")}<a href="{escape(links[r["team"]])}" target="_self">'
                     f'{escape(names.get(r["team"], r["team"]))}</a></td>']
            for key, _, fmt, phone in cols:
                v = r[key]
                text = "–" if v is None or v != v else format(v, fmt) if fmt else str(v)
                extra = (" pos" if v > 0 else " neg" if v < 0 else "") if key == "diff" else ""
                if key == "diff" and v == 0:
                    text = "0"
                if key == "exit":
                    text = f"<b>{escape(text)}</b>" if text == "Champion" else escape(text)
                    extra = " dim" if v == "Missed" else ""
                cells.append(f'<td class="{(cls(key, phone) + extra).strip()}">{text}</td>')
            body.append(f"<tr>{''.join(cells)}</tr>")
    more = (f'<details class="gw-more"><summary><span class="more">+ {hidden} columns</span><span class="less">− fewer columns'
            '</span></summary><i>slide the table sideways</i></details>') if hidden else ""
    return (f'<div class="gw-table-wrap gs-stand gw-bleed"><div class="gw-scroll"><table class="gw-table"><thead><tr>{head}</tr>'
            f'</thead><tbody>{"".join(body)}</tbody></table></div>{more}</div>')


# --- season: playoffs ------------------------------------------------------------------

ROUNDS = ["WC", "DIV", "CON", "SB"]


def super_bowl_name(season: int) -> str:
    n = season - 1965
    if n == 50:  # the one the NFL numbered in figures
        return "Super Bowl 50"
    out = ""
    for value, letters in ((50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")):
        while n >= value:
            out, n = out + letters, n - value
    return f"Super Bowl {out}"


def winner(g) -> str | None:
    if pd.isna(g["home_score"]) or g["home_score"] == g["away_score"]:
        return None
    return g["home_team"] if g["home_score"] > g["away_score"] else g["away_team"]


def playoffs(season: int, games: pd.DataFrame, upcoming: pd.DataFrame) -> pd.DataFrame:
    """The season's playoff games, played or scheduled (without a score)."""
    cols = ["game_id", "season", "week", "game_type", "gameday", "home_team", "away_team", "home_score", "away_score", "overtime"]
    parts = [games.loc[(games["season"] == season) & games["game_type"].isin(ROUNDS), cols]]
    if len(upcoming):
        ahead = upcoming[(upcoming["season"] == season) & upcoming["game_type"].isin(ROUNDS)]
        if len(ahead):
            parts.append(ahead.assign(home_score=np.nan, away_score=np.nan, overtime=False)[cols])
    p = pd.concat(parts, ignore_index=True) if len(parts) > 1 else parts[0].reset_index(drop=True)
    p["gameday"] = pd.to_datetime(p["gameday"])
    return p.sort_values(["gameday", "game_id"]).reset_index(drop=True)


def champion(p: pd.DataFrame) -> dict | None:
    """Who won the Super Bowl and how, or None before it is played."""
    final = p[p["game_type"] == "SB"]
    if final.empty or winner(final.iloc[-1]) is None:
        return None
    g = final.iloc[-1]
    won = winner(g)
    at_home = won == g["home_team"]
    return {"team": won, "loser": g["away_team"] if at_home else g["home_team"], "game_id": g["game_id"],
            "score": f"{max(g['home_score'], g['away_score']):.0f}–{min(g['home_score'], g['away_score']):.0f}",
            "overtime": bool(g["overtime"]), "name": super_bowl_name(int(g["season"]))}


def bracket(p: pd.DataFrame, conference: dict[str, str]) -> dict[str, dict[str, list[dict]]]:
    """{round: {conference: games}} with every round's games in the order of the games they led to,
    so the winners read across. The Super Bowl is under ""."""
    out = {}
    later: list[str] = []  # the teams of the round after, top to bottom
    for r in reversed(ROUNDS):
        rows = p[p["game_type"] == r].to_dict("records")

        def at(g, order=tuple(later)):
            spots = [order.index(t) for t in (g["away_team"], g["home_team"]) if t in order]
            return min(spots) if spots else len(order)
        rows.sort(key=at)
        sides = {"": rows} if r == "SB" else {
            c: [g for g in rows if conference.get(g["home_team"]) == c] for c in ("AFC", "NFC")}
        out[r] = sides
        if rows:
            later = [t for c in sides.values() for g in c for t in (g["away_team"], g["home_team"])]
    return {r: out[r] for r in ROUNDS}


def bracket_html(rounds: dict, names: dict[str, str], swatches: dict[str, str], link) -> str:
    """The bracket: a column per round on a wide screen, stacked rounds on a phone with the final first.
    `link` turns a game into its address, or "" for one still to be played. Swatches are trusted markup."""
    def cell(g):
        won = winner(g)
        lines = "".join(
            f'<span class="{"won" if t == won else ""}">{swatches.get(t, "")}{escape(names.get(t, t))}</span>'
            f'<span class="p {"won" if t == won else ""}">{"" if pd.isna(s) else int(s)}</span>'
            for t, s in ((g["away_team"], g["away_score"]), (g["home_team"], g["home_score"])))
        when = f"{g['gameday']:%-d %b %Y}" + (" · overtime" if g["overtime"] else "")
        href = link(g)
        body = f'{lines}<span class="m">{when}</span>'
        return f'<a href="{escape(href)}" target="_self">{body}</a>' if href else f'<div class="g">{body}</div>'
    cols = []
    for r, sides in rounds.items():
        if not any(sides.values()):
            continue
        inner = "".join(f'<div class="side">{f"<small>{c}</small>" if c else ""}{"".join(map(cell, gs))}</div>'
                        for c, gs in sides.items() if gs)
        cols.append(f'<div class="rd {r.lower()}"><div class="h">{gp.ROUNDS[r]}</div>{inner}</div>')
    return f'<div class="gs-bracket gw-bleed">{"".join(cols)}</div>'


CSS = f"""<style>
/* standings: a division's name is a ruled row, and nine columns fit half a laptop's screen */
.gs-stand .gw-table th, .gs-stand .gw-table td {{ padding-left: 1.5ch !important; }}
.gs-stand .gw-table th:first-child, .gs-stand .gw-table td:first-child {{ padding-left: 0 !important; }}
.gw-table .gs-div th {{ color: {theme.TEXT}; font-weight: 700; border-top: 1px solid {theme.BORDER} !important; padding-top: 6px !important; }}
.gw-table .gs-div:first-child th {{ border-top: 0 !important; padding-top: 0 !important; }}
/* the bracket: a column per round, each game a link, the final large */
.gs-bracket {{ display: grid; grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr); }}
.gs-bracket .rd {{ display: flex; flex-direction: column; border-left: 1px solid {theme.BORDER}; padding: 8px var(--pad) 14px; }}
.gs-bracket .rd:first-child {{ border-left: 0; }}
.gs-bracket .h {{ font-size: {theme.FS['xs']}px; line-height: 1.5; color: {theme.TEXT_2}; }}
.gs-bracket .side {{ flex: 1; display: flex; flex-direction: column; justify-content: space-around; gap: 4px; position: relative;
  padding-top: 24px; }}
.gs-bracket .side + .side {{ border-top: 1px solid {theme.LINE}; }}
.gs-bracket small {{ position: absolute; top: 6px; left: 0; font-size: {theme.FS['xs']}px; line-height: 1.4; color: {theme.TEXT_2}; }}
.gs-bracket .sb .side {{ padding-top: 0; }}
.gs-bracket a, .gs-bracket .g {{ display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 0 12px; padding: 5px 0;
  color: {theme.TEXT_2} !important; line-height: 1.5; text-decoration: none !important; }}
.gs-bracket span {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.gs-bracket .p {{ text-align: right; }}
.gs-bracket .won {{ color: {theme.TEXT}; font-weight: 700; }}
.gs-bracket .m {{ grid-column: 1 / -1; font-size: {theme.FS['xs']}px; }}
[data-testid="stMarkdownContainer"] .gs-bracket a .m {{ text-decoration: underline solid {theme.FIELD} 1px; text-underline-offset: 3px; }}
.gs-bracket .sb a, .gs-bracket .sb .g {{ font-size: {theme.FS['xl']}px; }}
.gs-bracket a:hover *, .gs-bracket a:focus-visible * {{ color: {theme.BG}; }}
@media (max-width: 860px) {{
  .gs-bracket {{ grid-auto-flow: row; grid-auto-columns: auto; }}
  .gs-bracket .rd {{ border-left: 0; border-top: 1px solid {theme.BORDER}; padding-bottom: 8px; }}
  .gs-bracket .sb {{ order: -1; border-top: 0; }}
  .gs-bracket .con {{ order: 1; }} .gs-bracket .div {{ order: 2; }} .gs-bracket .wc {{ order: 3; }}
  .gs-bracket .side {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0 24px; }}
  .gs-bracket .sb .side {{ display: block; }}
}}
</style>"""


# --- season: leaders and awards --------------------------------------------------------

LEADERS = [("Passing yards", "ANY", "passing_yards"), ("Rushing yards", "ANY", "rushing_yards"),
           ("Receiving yards", "ANY", "receiving_yards"), ("Sacks", "DEF", "sacks"),
           ("Interceptions", "DEF", "interceptions"), ("Field goals made", "K", "fg_made")]


def leader_query(who: str, stat: str, season: int) -> finder.Query:
    return finder.Query(who=who, level="season", first=season, last=season, sort=stat)


def leaders(who: str, stat: str, season: int, table: pd.DataFrame, n: int = 5) -> tuple[pd.DataFrame, finder.Stat, int]:
    """(the first n rows, the stat, how many more players are level with the last of them)."""
    r = finder.run(leader_query(who, stat, season), table)
    level = int((r.rows[stat].iloc[n:] == r.rows[stat].iloc[n - 1]).sum()) if r.total > n else 0
    return r.rows.head(n).copy(), r.stats[0], level


AWARDS = {
    "MVP": ("Most Valuable Player", "the best season by anyone, in the voters' view"),
    "OPOY": ("Offensive Player of the Year", "the best season on offence"),
    "DPOY": ("Defensive Player of the Year", "the best season on defence"),
    "OROY": ("Offensive Rookie of the Year", "the best first season on offence"),
    "DROY": ("Defensive Rookie of the Year", "the best first season on defence"),
    "CPOY": ("Comeback Player of the Year", "the best return, usually from injury"),
    "SBMVP": ("Super Bowl MVP", "the best player in the final"),
}


# --- matchups --------------------------------------------------------------------------

@dataclass(frozen=True)
class Measure:
    key: str
    label: str
    fmt: str
    up: bool = True  # more is better for the offence


MEASURES = [Measure("pass_epa", "Passing EPA/play", "+.3f"), Measure("rush_epa", "Rushing EPA/play", "+.3f"),
            Measure("success", "Success rate", ".1%"), Measure("yards", "Yards per play", ".2f"),
            Measure("sack", "Sack %", ".1%", up=False), Measure("turnovers", "Turnovers a game", ".2f", up=False),
            Measure("points", "Points a game", ".1f")]
# what an edge is read from: (measure, what the offence does, what the defence does). points, yards and success
# are left out because passing and rushing already make them up, turnovers because they swing on luck
EDGES = [("pass_epa", "passing", "pass defence"), ("rush_epa", "rushing", "run defence"),
         ("sack", "pass protection", "pass rush")]
CLEAR = 10  # places between two ranks before a page calls it an edge


def team_profile(team_games: pd.DataFrame, player_games: pd.DataFrame, games: pd.DataFrame, season: int) -> pd.DataFrame:
    """Every team's season averages, for and against, with ranks (1 = best for that side).

    Columns off_<key>, def_<key> and their _rank; a defence's figure is what it allowed, and
    for sacks and turnovers what it forced. Regular season only.
    """
    g = team_games[(team_games["season"] == season) & (team_games["season_type"] == "REG")]
    if g.empty:
        return pd.DataFrame()
    g = g.assign(successes=g["success_rate"] * g["plays"])
    sums = ["pass_epa", "rush_epa", "pass_attempts", "rush_attempts", "successes", "plays", "total_yards", "turnovers",
            "total_epa"]
    if len(player_games):  # sacks come with the passers
        p = player_games[player_games["season_type"] == "REG"]
        passers = p.groupby(["game_id", "team"], observed=True)[["sacks", "dropbacks"]].sum()
        g = g.join(passers, on=["game_id", "team"])
    else:
        g = g.assign(sacks=np.nan, dropbacks=np.nan)
    played = games[(games["season"] == season) & (games["season_type"] == "REG")]
    scored = pd.concat([
        played.rename(columns={"home_team": "team", "home_score": "for", "away_score": "against"})[["team", "for", "against"]],
        played.rename(columns={"away_team": "team", "away_score": "for", "home_score": "against"})[["team", "for", "against"]],
    ]).groupby("team")[["for", "against"]].mean()
    out = {}
    for side, by in (("off", "team"), ("def", "opponent")):
        s = g.groupby(by)[[*sums, "sacks", "dropbacks"]].sum(min_count=1)
        n = g.groupby(by)["game_id"].nunique()
        out |= {f"{side}_pass_epa": s["pass_epa"] / s["pass_attempts"], f"{side}_rush_epa": s["rush_epa"] / s["rush_attempts"],
                f"{side}_success": s["successes"] / s["plays"], f"{side}_yards": s["total_yards"] / s["plays"],
                f"{side}_sack": s["sacks"] / s["dropbacks"], f"{side}_turnovers": s["turnovers"] / n,
                f"{side}_points": scored["for" if side == "off" else "against"].reindex(s.index),
                f"{side}_epa": s["total_epa"] / s["plays"], f"{side}_games": n}
    t = pd.DataFrame(out)
    for m in MEASURES:
        # ranked as printed: two teams shown level share a place
        places = int(m.fmt[-2]) + 2 * m.fmt.endswith("%")
        t[f"off_{m.key}_rank"] = t[f"off_{m.key}"].round(places).rank(ascending=not m.up, method="min")
        t[f"def_{m.key}_rank"] = t[f"def_{m.key}"].round(places).rank(ascending=m.up, method="min")
    t["net"] = t["off_epa"] - t["def_epa"]
    t["net_rank"] = t["net"].round(3).rank(ascending=False, method="min")
    return t


def facing(profile: pd.DataFrame, offence: str, defence: str) -> pd.DataFrame:
    """One team's offence beside the other's defence. `edge` is the places between their ranks:
    above zero the offence is ranked better."""
    rows = []
    for m in MEASURES:
        o, d = profile.loc[offence], profile.loc[defence]
        rows.append({"key": m.key, "measure": m.label, "off": format(o[f"off_{m.key}"], m.fmt) if pd.notna(o[f"off_{m.key}"]) else "–",
                     "def": format(d[f"def_{m.key}"], m.fmt) if pd.notna(d[f"def_{m.key}"]) else "–",
                     "off_rank": o[f"off_{m.key}_rank"], "def_rank": d[f"def_{m.key}_rank"],
                     "edge": d[f"def_{m.key}_rank"] - o[f"off_{m.key}_rank"]})
    return pd.DataFrame(rows)


def edges(profile: pd.DataFrame, away: str, home: str) -> list[dict]:
    """Where a strength meets a weakness, widest first: one side in the better half of the league
    and at least CLEAR places above the other. A comparison of averages, not a forecast."""
    out, half = [], len(profile) / 2
    for offence, defence in ((away, home), (home, away)):
        f = facing(profile, offence, defence).set_index("key")
        for key, does, stops in EDGES:
            r = f.loc[key]
            if pd.isna(r["edge"]) or abs(r["edge"]) < CLEAR:
                continue
            attack = {"team": offence, "what": does, "rank": int(r["off_rank"])}
            stop = {"team": defence, "what": stops, "rank": int(r["def_rank"])}
            best, worst = (attack, stop) if r["edge"] > 0 else (stop, attack)
            if best["rank"] <= half < worst["rank"]:
                out.append({"best": best, "worst": worst, "gap": int(abs(r["edge"])), "key": key})
    return sorted(out, key=lambda e: (-e["gap"], e["best"]["rank"], e["best"]["team"], e["key"]))


def team_results(games: pd.DataFrame, team: str) -> pd.DataFrame:
    """A team's played games, newest first, scored from its side."""
    g = games[(games["home_team"] == team) | (games["away_team"] == team)].sort_values(["gameday", "game_id"], ascending=False)
    home = g["home_team"] == team
    g = g.assign(us=g["home_score"].where(home, g["away_score"]), them=g["away_score"].where(home, g["home_score"]),
                 opponent=g["away_team"].where(home, g["home_team"]), at_home=home)
    g["result"] = np.select([g["us"] > g["them"], g["us"] < g["them"]], ["W", "L"], "T")
    g["score"] = [f"{a:.0f}–{b:.0f}{' OT' if ot else ''}" for a, b, ot in zip(g["us"], g["them"], g["overtime"])]
    return g


def tally(results: pd.Series) -> str:
    return record(*((results == r).sum() for r in "WLT"))


def meetings(games: pd.DataFrame, a: str, b: str) -> pd.DataFrame:
    """Every game between two teams since 1999, newest first, scored from a's side."""
    g = team_results(games, a)
    return g[g["opponent"] == b]


STATUS = ["Out", "Doubtful", "Questionable"]
RESTING = "Not injury related"


def injury_list(injuries: pd.DataFrame, season: int, week: int, team: str) -> tuple[str, pd.DataFrame]:
    """(state, players). States:

    "none"      the report loaded isn't for this week, or has nothing for this team
    "statuses"  the team's game statuses are out: players Out, Doubtful or Questionable
    "practice"  only the practice report is: players who missed practice, rest days left out
    """
    if injuries.empty:
        return "none", injuries
    d = injuries[(injuries["season"] == season) & (injuries["week"] == week) & (injuries["team"] == team)]
    if d.empty:
        return "none", d
    listed = d[d["status"].isin(STATUS)]
    if len(listed):
        return "statuses", listed.assign(order=listed["status"].map(STATUS.index)).sort_values(["order", "player_name"])
    missed = d["practice_status"].fillna("").str.startswith("Did Not") & ~d["injury"].fillna("").str.startswith(RESTING)
    return "practice", d[missed].sort_values("player_name")


def kickoff(value) -> str:
    """The schedule's kick-off (US Eastern, a time or "13:00:00") as "1:00 pm ET"."""
    text = "" if value is None or value != value else str(value)[:5]
    if len(text) != 5 or not text.replace(":", "").isdigit():
        return "time to be set"
    hour, minute = int(text[:2]), text[3:]
    return f"{(hour - 1) % 12 + 1}:{minute} {'am' if hour < 12 else 'pm'} ET"


def placeholder_times(week: pd.DataFrame) -> bool:
    """A whole week at one day and time is a schedule the NFL hasn't timed yet."""
    return len(week) > 9 and week["gameday"].nunique() == 1 and week["gametime"].astype(str).nunique() == 1


def slate_html(rows: list[dict], names: dict[str, str], swatches: dict[str, str], records: dict[str, str]) -> str:
    """Games to come, one ruled cell each, in the style of the Games page. Each row has away_team,
    home_team, href and meta. Swatches are trusted markup, and the page adds gamepage.CSS once."""
    cells = "".join(
        f'<a href="{escape(g["href"])}" target="_self">' + "".join(
            f'<span class="tied">{swatches.get(t, "")}{escape(names.get(t, t))}</span><span class="p">{escape(records.get(t, ""))}</span>'
            for t in (g["away_team"], g["home_team"])) + f'<span class="m">{escape(g["meta"])}</span></a>' for g in rows)
    return f'<div class="gw-slate gw-bleed">{cells}</div>'


# --- matchups: the model's estimate (projections/games.py, docs/model-spec-games-v1.md) --

def percent(home_prob: float) -> tuple[int, int]:
    """(away, home) in whole per cent that add up to 100, never a certain 0 or 100."""
    home = min(max(round(100 * home_prob), 1), 99)
    return 100 - home, home


def estimate_words(home_prob: float, away: str, home: str) -> str:
    """The estimate in a few words, for a list of games: "Bills 62%"."""
    a, h = percent(home_prob)
    return "even" if a == h else f"{home if h > a else away} {max(a, h)}%"


def chance_html(away: str, home: str, home_prob: float, swatches: tuple[str, str] = ("", "")) -> str:
    """Both teams' chance as one bar, away on the left as everywhere here. Swatches are trusted markup."""
    a, h = percent(home_prob)
    sides = "".join(f'<span class="{"up" if p >= 50 else ""}">{sw}{escape(t)} <b>{p}%</b></span>'
                    for t, p, sw in ((away, a, swatches[0]), (home, h, swatches[1])))
    bar = "".join(f'<i class="{"up" if p >= 50 else ""}" style="width:{p}%"></i>' for p in (a, h))
    return f'{CHANCE_CSS}<div class="gs-chance gw-bleed">{sides}<div class="b" aria-hidden="true">{bar}</div></div>'


CHANCE_CSS = f"""<style>
.gs-chance {{ display: flex; flex-wrap: wrap; justify-content: space-between; gap: 8px 16px; padding: 14px var(--pad) 16px;
  font-size: {theme.FS['xl']}px; line-height: 1.25; color: {theme.TEXT_2}; }}
.gs-chance .up {{ color: {theme.TEXT}; }}
.gs-chance .b {{ flex: 0 0 100%; display: flex; gap: 2px; height: 24px; }}
.gs-chance .b i {{ background: #9A9A9A; }}
.gs-chance .b i.up {{ background: {theme.TEXT}; }}
</style>"""

DRIVERS = {"offence": "Better offence", "defence": "Better defence", "points": "Better points difference",
           "home_field": "Playing at home"}


def drivers(e: pd.Series, away: str, home: str) -> pd.DataFrame:
    """What moves one estimate, largest first: why, the team it favours, and how many points of
    probability lower that team would be without it. Under one point is left out."""
    logit = sum(e[f"PUSH_{k.upper()}"] for k in (*DRIVERS, "rest"))

    def chance(z):
        return 100 / (1 + np.exp(-z))
    rows = []
    for key in (*DRIVERS, "rest"):
        push, diff = e[f"PUSH_{key.upper()}"], e[f"DIFF_{key.upper()}"]
        worth = abs(chance(logit) - chance(logit - push))
        # a fitted weight can come out below zero; then the words would name the wrong team
        if worth < 1 or push * diff <= 0:
            continue
        days = abs(int(diff))
        rows.append({"why": DRIVERS.get(key, f"{days} more day{'' if days == 1 else 's'} of rest"), "team": home if push > 0 else away,
                     "worth": worth})
    return pd.DataFrame(rows, columns=["why", "team", "worth"]).sort_values("worth", ascending=False).head(4).reset_index(drop=True)


def track_record(calibration: pd.DataFrame, home_prob: float) -> str:
    """How often a team given about this chance won, in the tests on past seasons."""
    if calibration.empty:
        return ""
    p = max(home_prob, 1 - home_prob)
    c = calibration[(calibration["KIND"] == "favourite") & (calibration["LOW"] <= p) & (p < calibration["HIGH"])]
    if c.empty:
        return ""
    r = c.iloc[0]
    given = f"{r['LOW']:.0%} or more" if r["HIGH"] >= 1 else f"{100 * r['LOW']:.0f}–{r['HIGH']:.0%}"
    return (f"**How often is it right?** In tests on past seasons, teams given {given} won {r['WON_SHARE']:.0%} of the time "
            f"({int(r['GAMES']):,} games).")


def against_the_line(backtest: pd.DataFrame) -> str:
    """The plain comparison with the betting line. Better or worse only when the 95% interval leaves out zero."""
    if backtest.empty:
        return ""
    b = backtest[backtest["GAMES_IN"] == "all"].set_index("METHOD")
    line = b.loc["line"]
    said = ("The betting line was better" if line["DIFF_LO"] > 0 else "This model was better than the betting line"
            if line["DIFF_HI"] < 0 else "There was no clear difference from the betting line")
    right = b["PICKED_RIGHT"]
    return (f"**{said}** in those tests ({int(line['GAMES']):,} games over {int(line['SEASONS'])} seasons). The line just before "
            f"kick-off picked {right['line']:.1%} of winners, this model {right['model']:.1%}, taking the team with the better record "
            f"{right['record']:.1%} and always taking the home team {right['home']:.1%}.")


# --- draft -----------------------------------------------------------------------------

def draft_table(picks: pd.DataFrame) -> pd.DataFrame:
    """draft_picks() with what the pages show: `over` (value minus expected, a player who never played
    counting as 0) and `value_text`. A class whose values are all still zero has none yet: they are worked out after
    a season ends."""
    d = picks.copy()
    d["valued"] = d.groupby("season")["career_value"].transform(lambda v: v.fillna(0).abs().sum()) > 0
    d["never"] = d["games"].isna()
    d["over"] = d["career_value"].fillna(0) - d["slot_value"]
    d["judged"] = d["slot_value"].notna()
    d["value_text"] = [("never played" if judged else "no games yet") if never else f"{v:.0f}" if valued and v == v else "–"
                       for never, judged, valued, v in zip(d["never"], d["judged"], d["valued"], d["career_value"])]
    return d


def default_class(d: pd.DataFrame) -> int:
    """The newest class with about five seasons behind it, or the newest there is."""
    judged = sorted(d.loc[d["judged"], "season"].unique())
    return int(judged[-4] if len(judged) >= 4 else judged[-1] if judged else d["season"].max())


def franchises(d: pd.DataFrame, first: int, last: int) -> pd.DataFrame:
    """How each franchise drafted over a span of classes, best value over expected per pick first.
    Classes too new to judge count in `picks` and nowhere else."""
    s = d[d["season"].between(first, last)]
    j = s[s["judged"]]
    by = j.groupby("team")
    out = pd.DataFrame({
        "picks": s.groupby("team").size(), "judged": by.size(), "classes": by["season"].nunique(),
        "value": by["career_value"].sum(), "expected": by["slot_value"].sum(), "over": by["over"].sum(),
        "never": by["never"].sum()})
    out["over_pick"] = out["over"] / out["judged"]
    if len(j):
        best = j.loc[by["over"].idxmax()].set_index("team")
        out["best"] = best["player_name"] + " " + best["season"].astype(str)
    else:
        out["best"] = None
    out = out[out["judged"].notna()] if len(j) else out
    out["rank"] = out["over_pick"].rank(ascending=False, method="min")
    return out.sort_values(["over_pick", "value"], ascending=False)


def classes(d: pd.DataFrame, team: str, first: int, last: int) -> pd.DataFrame:
    """One franchise's classes, newest first."""
    s = d[(d["team"] == team) & d["season"].between(first, last)]
    rows = []
    for season, c in s.groupby("season"):
        judged = bool(c["judged"].any())
        best = c.sort_values(["over" if judged else "career_value", "pick"], ascending=[False, True]).iloc[0]
        rows.append({"season": int(season), "picks": len(c), "value": c["career_value"].sum() if c["valued"].any() else np.nan,
                     "expected": c["slot_value"].sum() if judged else np.nan, "over": c["over"].sum() if judged else np.nan,
                     "over_pick": c["over"].mean() if judged else np.nan,
                     "best": f"{best['player_name']} ({int(best['pick'])})" if judged else "too early"})
    return pd.DataFrame(rows).sort_values("season", ascending=False) if rows else pd.DataFrame()


# --- links -----------------------------------------------------------------------------

def player_page(player_id, position: str, known: dict[str, set]) -> str | None:
    """The page a player has here, or None. `known` is warehouse.ids_by_page(). A player with rows in
    two places (a lineman who caught a pass, a punter who made a kick) opens at the page for the position,
    and one without any stats at the roster page."""
    side = "defenders" if position in finder.WHO["DEF"].positions else {
        "K": "kickers", "PK": "kickers", "P": "punters", "KR": "returners", "PR": "returners"}.get(position, "player")
    if not isinstance(player_id, str):
        return None
    return next((p for p in dict.fromkeys((side, "player", "defenders", "kickers", "punters", "returners", "roster")) if player_id in known.get(p, ())), None)
