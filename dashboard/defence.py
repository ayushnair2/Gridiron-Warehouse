"""Season metrics for defenders, kickers, punters and returners: what is measured, who is compared, ranks and percentiles.

Stats are finder.Stat, so labels, formats, the seasons a stat was recorded and the least volume a
rate needs are the Stat Finder's own. Pure pandas: these players' pages, Compare and the Graphics
Studio all read it.

    d = prepare(defender_seasons())
    ref = pool(d, 2025, "DL")
    row = d[(d["player_id"] == pid) & (d["season"] == 2025)].iloc[0]
    for s in group_metrics("DL"):
        s.label, text(s, row[s.key]), rank_text(row, s, ref, "DL"), percentile(row, s, ref)

The same calls work with prepare(kicker_seasons()) and the group "K", prepare(punter_seasons()) and
"P", and prepare(by_kind(returner_seasons())) and "PR" or "KR", punt or kickoff returners.
"""

import pandas as pd

import finder
import metrics

GROUPS = {"DL": "DL", "LB": "LB", "DB": "DB", "ALL": "All"}
GROUP_NAMES = {"ALL": "defenders", "DL": "defensive linemen", "LB": "linebackers", "DB": "defensive backs", "K": "kickers",
               "P": "punters", "PR": "punt returners", "KR": "kickoff returners"}
SHORT_NAMES = {"ALL": "defenders", "DL": "linemen", "LB": "LBs", "DB": "DBs", "K": "kickers", "P": "punters",
               "PR": "punt returners", "KR": "kickoff returners"}
FINDER_WHO = {"ALL": "DEF", "DL": "DL", "LB": "LB", "DB": "DB", "K": "K", "P": "P", "PR": "RET", "KR": "RET"}
RULES = {"defence": "a recorded stat in at least 60% of the team's games",
         "kicking": "one field goal attempt per team game", "punting": "2.5 punts per team game",
         "return": "three returns of that kind for every four team games"}
GROUP_RULES = {"DL": "defence", "LB": "defence", "DB": "defence", "ALL": "defence", "K": "kicking", "P": "punting",
               "PR": "return", "KR": "return"}
AWARDS = {"DPOY": "Defensive Player of the Year", "DROY": "Defensive Rookie of the Year", "MVP": "MVP",
          "SBMVP": "Super Bowl MVP", "CPOY": "Comeback Player of the Year", "OPOY": "Offensive Player of the Year",
          "OROY": "Offensive Rookie of the Year"}

_COVERAGE = finder.DEFENCE["targets"].gaps
STATS = {**finder.DEFENCE, **finder.KICKING, **finder.PUNTING, **finder.RETURNS, **{s.key: s for s in [
    finder.Stat("completion_pct_allowed", "Completion % allowed", ".1f", over=("completions_allowed", "targets", 100),
                floor=finder.DEFENCE["yards_per_target"].floor, better=-1, gaps=_COVERAGE),
    finder.Stat("fg_pct", "Field goal %", ".1f", over=("fg_made", "fg_att", 100)),
    finder.Stat("fg_pct_under_40", "Under 40 yard %", ".1f", over=("fg_made_under_40", "fg_att_under_40", 100),
                floor=finder.KICKING["fg_pct_40_49"].floor),
]}}
# rates whose minimum is the season's qualifier itself, which grows with the games played: see judged()
QUALIFIED_RATES = {"fg_pct": "kicking", "punt_avg": "punting", "net_avg": "punting", "inside_20_pct": "punting",
                   "touchback_pct": "punting", "punt_return_avg": "return", "kickoff_return_avg": "return"}

# most telling first: the first is what a leaderboard opens on and the season chart adds up
GROUP_METRICS = {
    "DL": ["sacks", "pressures", "qb_hits", "tackles_for_loss", "tackles", "forced_fumbles", "passes_defended"],
    "LB": ["tackles", "sacks", "tackles_for_loss", "pressures", "qb_hits", "interceptions", "passes_defended",
           "forced_fumbles", "missed_tackle_pct"],
    "DB": ["interceptions", "passes_defended", "yards_per_target", "completion_pct_allowed", "tackles",
           "missed_tackle_pct", "interception_yards", "forced_fumbles", "defensive_tds"],
    "ALL": ["sacks", "tackles", "interceptions", "tackles_for_loss", "passes_defended", "forced_fumbles",
            "fumble_recoveries", "defensive_tds"],
    "K": ["fg_pct", "fg_pct_under_40", "fg_pct_40_49", "fg_pct_50", "fg_made_50", "fg_long", "pat_pct",
          "winning_fg_made", "points"],
    "P": ["net_avg", "punt_avg", "inside_20", "inside_20_pct", "touchback_pct", "punt_long"],
    "PR": ["punt_return_avg", "punt_return_yards", "punt_return_tds"],
    "KR": ["kickoff_return_avg", "kickoff_return_yards", "kickoff_return_tds"],
}
# volumes a comparison prints above the rates they belong to, which nobody wins
COUNTS = {"DL": ["snaps"], "LB": ["snaps"], "DB": ["snaps", "targets"], "K": ["fg_made", "fg_att"], "P": ["punts", "punt_yards", "punts_blocked"],
          "PR": ["punt_returns"], "KR": ["kickoff_returns"]}
# what a specialist's season chart adds up; a defender's depends on the player, see main_stat()
RUNNING = {"K": "points", "P": "inside_20", "PR": "punt_return_yards", "KR": "kickoff_return_yards"}
# column heads and tile labels where the full name is too wide; the glossary knows all of them
SHORT = {"tackles_for_loss": "TFL", "passes_defended": "PD", "forced_fumbles": "FF", "fumble_recoveries": "FR",
         "interceptions": "INT", "yards_per_target": "Yds/tgt allowed", "missed_tackle_pct": "Miss %",
         "completion_pct_allowed": "Cmp % allowed", "defensive_tds": "TD", "interception_yards": "INT yds", "fg_pct": "FG %", "fg_long": "Long",
         "pat_pct": "XP %", "winning_fg_made": "Game-winners", "fg_made_50": "50+ made", "fg_pct_under_40": "Under 40 %",
         "fg_pct_40_49": "40–49 %", "fg_pct_50": "50+ %", "punt_avg": "Avg", "net_avg": "Net avg", "inside_20": "In 20",
         "inside_20_pct": "In 20 %", "touchback_pct": "TB %",
         "punt_long": "Longest", "punt_return_avg": "PR avg", "punt_return_yards": "PR yds",
         "punt_return_tds": "PR TD", "kickoff_return_avg": "KR avg", "kickoff_return_yards": "KR yds",
         "kickoff_return_tds": "KR TD"}
VOLUME = {"targets": "targets", "tackle_tries": "tackle attempts", "fg_att_under_40": "attempts",
           "fg_att_40_49": "attempts", "fg_att_50": "attempts", "pat_att": "extra point attempts", "punts": "punts", "punt_tries": "punts",
           "punt_returns": "punt returns", "kickoff_returns": "kickoff returns"}


def short(stat: finder.Stat) -> str:
    return SHORT.get(stat.key, stat.label)


def lower(stat: finder.Stat) -> str:
    """The label inside a sentence: "tackles for loss", but "QB hits"."""
    return stat.label if stat.label.startswith("QB") else stat.label[0].lower() + stat.label[1:]


def group_metrics(group: str, season: int | None = None) -> list[finder.Stat]:
    """The stats that suit a group, most telling first; with a season, only those recorded in it."""
    stats = [STATS[k] for k in GROUP_METRICS[group]]
    return stats if season is None else [s for s in stats if finder.recorded(s, season)]


def by_kind(returners: pd.DataFrame) -> pd.DataFrame:
    """returner_seasons() with a row per player, season and kind of return: someone can qualify on
    punts and not on kickoffs, and is ranked among those who do the same job. `games` are the ones
    with that kind of return, `all_games` with either."""
    if returners.empty:
        return returners
    parts = []
    for group, kind in (("PR", "punt"), ("KR", "kickoff")):
        did = returners[[f"{kind}_returns", f"{kind}_return_yards", f"{kind}_return_tds"]].ne(0).any(axis=1)
        parts.append(returners[did].assign(position_group=group, is_qualified=returners[f"is_qualified_{kind}s"],
                                           games=returners[f"{kind}_return_games"], all_games=returners["games"]))
    return pd.concat(parts, ignore_index=True)


def prepare(seasons: pd.DataFrame, teams_then=None) -> pd.DataFrame:
    """Season rows from defender_seasons(), kicker_seasons(), punter_seasons() or by_kind() with every rate added, under the
    stat's own key. A rate is rounded as it prints, so two players shown level are ranked level.
    `teams_then` holds the team codes of the time, given warehouse.teams_then."""
    if seasons.empty:
        return seasons
    d = seasons.copy()
    if teams_then:
        d["teams_then"] = teams_then(d["teams"], d["season"])
    if "missed_tackles" in d:
        d["tackle_tries"] = d["tackles"] + d["missed_tackles"]
    if "punts_blocked" in d:
        d["punt_tries"] = d["punts"].astype("int32") + d["punts_blocked"]
    if "position_group" not in d:
        d["position_group"] = "P" if "punts" in d else "K"
    for s in STATS.values():
        if s.is_rate and s.over[0] in d and s.over[1] in d:
            top, bottom, scale = s.over
            # floats first: the counts are 8-bit integers, and 100 x 38 field goals doesn't fit in one
            top, bottom = d[top].astype("float64"), d[bottom].astype("float64")
            d[s.key] = (scale * top / bottom.where(bottom > 0)).round(int(s.fmt[1]))
    return d


def everyone(seasons: pd.DataFrame, season: int, group: str) -> pd.DataFrame:
    """Everyone of a season and group, qualified or not."""
    if seasons.empty:
        return seasons
    d = seasons[seasons["season"] == season]
    return d[d["position_group"].notna() if group == "ALL" else d["position_group"] == group]


def pool(seasons: pd.DataFrame, season: int, group: str) -> pd.DataFrame:
    """The qualified players a season's ranks and percentiles are measured against."""
    d = everyone(seasons, season, group)
    return d if d.empty else d[d["is_qualified"].astype(bool)]


def least(stat: finder.Stat) -> int:
    """The season volume a rate needs before it is ranked; 0 for a count."""
    return stat.floor["season"] if stat.is_rate and stat.floor else 0


def judged(rows: pd.DataFrame, stat: finder.Stat) -> pd.Series:
    """The stat's values, blank where a rate rests on too little to be ranked."""
    v = rows[stat.key].astype("float64")
    if stat.key in QUALIFIED_RATES:
        return v.where(rows["is_qualified"].astype(bool))
    return v.where(rows[stat.over[1]] >= least(stat)) if least(stat) else v


def percentile(row: pd.Series, stat: finder.Stat, reference: pd.DataFrame) -> float:
    """0-100, higher always better. Blank when unrecorded, under the minimum or with nobody to compare."""
    if reference.empty or stat.better == 0:
        return float("nan")
    return metrics.percentile(judged(row.to_frame().T, stat).iloc[0], judged(reference, stat), stat.better > 0)


def percentiles(rows: pd.DataFrame, seasons: pd.DataFrame, season: int, stats: list[finder.Stat]) -> pd.DataFrame:
    """Percentiles for many rows of one season, each against the qualified players of its own group."""
    out = pd.DataFrame(index=rows.index, columns=[s.key for s in stats], dtype="float64")
    for group, mine in rows.groupby("position_group"):
        ref = pool(seasons, season, group)
        for s in stats:
            if s.better == 0 or ref.empty:
                continue
            against, values = judged(ref, s), judged(mine, s)
            at = {v: metrics.percentile(v, against, s.better > 0) for v in values.dropna().unique()}
            out.loc[mine.index, s.key] = values.map(at)
    return out


def ordinal(n: int) -> str:
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def rank_text(row: pd.Series, stat: finder.Stat, reference: pd.DataFrame, group: str) -> str:
    """ "3rd of 175 LBs"; empty for a player who isn't qualified or is under the stat's minimum."""
    if reference.empty or not row["is_qualified"]:
        return ""
    against = judged(reference, stat)
    r = metrics.rank_in(judged(row.to_frame().T, stat).iloc[0], against, stat.better >= 0)
    return "" if r is None else f"{ordinal(r)} of {against.notna().sum()} {SHORT_NAMES[group]}"


def ranked(rows: pd.DataFrame, stat: finder.Stat) -> pd.DataFrame:
    """Rows best first, with `rank` (ties share one). Players under a rate's minimum are left out."""
    v = judged(rows, stat).dropna()
    d = rows.loc[v.index].assign(rank=v.rank(method="min", ascending=stat.better < 0))
    d["rank"] = d["rank"].astype("int64")
    return d.sort_values(["rank", "player_name"], kind="stable")


def text(stat: finder.Stat, v) -> str:
    return finder.value_text(stat, v)


def minimum_text(stat: finder.Stat) -> str:
    """ "40 targets", or empty when the stat has no minimum of its own."""
    if stat.key in QUALIFIED_RATES:
        return RULES[QUALIFIED_RATES[stat.key]]
    return f"{least(stat)} {VOLUME[stat.over[1]]}" if least(stat) else ""


def minimums_text(stats: list[finder.Stat]) -> str:
    """ "40 targets for Yds/tgt allowed and Cmp % allowed; 40 tackle attempts for Miss %"."""
    by = {}
    for s in stats:
        if minimum_text(s):
            by.setdefault(minimum_text(s), []).append(short(s))
    return "; ".join(f"{least} for {' and '.join(names)}" for least, names in by.items())


def missing_text(stat: finder.Stat) -> str:
    """ "recorded since 2018" or "not recorded 2003–2011"; empty for a stat with no gaps."""
    if not stat.gaps:
        return ""
    a, b = stat.gaps[0]
    return f"recorded since {b + 1}" if a == finder.FIRST_SEASON else f"not recorded {finder.years(a, b)}"


def unrecorded_text(stats: list[finder.Stat], years: list[int]) -> str:
    """The stats missing in any of these seasons, grouped by when: "Pressures, Missed tackle % (recorded since 2018)"."""
    gone = {}
    for s in stats:
        if not all(finder.recorded(s, y) for y in years):
            gone.setdefault(missing_text(s), []).append(s.label)
    return "; ".join(f"{', '.join(names)} ({why})" for why, names in gone.items())


def compare_rows(group: str) -> list[tuple[str, str, str, bool | None]]:
    """(column, label, format, higher is better) for each line of a comparison, as metrics.compare_rows.
    None: a volume, where neither end is better. That includes games, which before 2012 are only the
    ones a defender has a recorded stat in."""
    lines = [("games", "Games", ".0f", None)] + [(k, STATS[k].label, STATS[k].fmt, None) for k in COUNTS[group]]
    return lines + [(s.key, s.label, s.fmt, s.better > 0) for s in group_metrics(group)]


def main_stat(row: pd.Series, reference: pd.DataFrame, group: str) -> finder.Stat:
    """The stat a player's season chart adds up: the group's first, except that a linebacker who
    rushes the passer is followed by sacks, whichever of the two stands out more."""
    if group == "LB" and percentile(row, STATS["sacks"], reference) > percentile(row, STATS["tackles"], reference):
        return STATS["sacks"]
    return STATS["tackles"] if group == "ALL" else STATS[GROUP_METRICS[group][0]]


def made(rows: pd.DataFrame, band: str) -> pd.Series:
    """ "9/12" for a column ending: "" for all field goals, "_under_40", "_40_49", "_50"; "pat" for extra points."""
    a, b = ("pat_made", "pat_att") if band == "pat" else (f"fg_made{band}", f"fg_att{band}")
    return rows[a].astype(int).astype(str) + "/" + rows[b].astype(int).astype(str)


def with_kicks(rows: pd.DataFrame) -> pd.DataFrame:
    """Kickers' rows with each made() text as a column: fg, fg_under_40, fg_40_49, fg_50 and pat."""
    bands = {f"fg{b}": made(rows, b) for b in ("", "_under_40", "_40_49", "_50")}
    return rows.assign(**bands, pat=made(rows, "pat"))


def aligned(kicks: str) -> str:
    """Made and tried padded so the slashes line up in a column."""
    a, b = kicks.split("/")
    return f"{a:>2}/{b:<2}".replace(" ", "\u00a0")


def position_text(position, group=None) -> str:
    """Kickers and punters are listed as "SPEC" in some seasons, which a reader wouldn't know."""
    if group in ("K", "P") and (pd.isna(position) or position in ("SPEC", "KR")):
        return group
    return "?" if pd.isna(position) else str(position)


def labels(rows: pd.DataFrame, group: str | None = None) -> dict[str, str]:
    """player_id -> "Myles Garrett · DL · CLE" for a picker; namesakes on one team get their id too."""
    d = rows.drop_duplicates("player_id").sort_values(["player_name", "player_id"])
    text = (d["player_name"].fillna("?") + " · " + [position_text(p, group) for p in d["position"]] + " · " + d["teams"])
    text = text.where(~text.duplicated(keep=False), text + " · " + d["player_id"])
    return dict(zip(d["player_id"], text))


def awards_text(winners: pd.DataFrame, player_id: str) -> str:
    """ "Defensive Player of the Year 2023, 2025 · MVP 1999"; empty for none."""
    if winners.empty:
        return ""
    mine = winners[winners["player_id"] == player_id].sort_values("season")
    order = [a for a in AWARDS if a in set(mine["award"])]
    return " · ".join(f"{AWARDS[a]} {', '.join(str(y) for y in mine.loc[mine['award'] == a, 'season'])}" for a in order)


def running(games: pd.DataFrame, season: int, ids: list[str], column: str, names: dict[str, str]) -> pd.DataFrame:
    """Running regular-season totals by week for charts.cumulative: id, week, cum, name."""
    g = games[(games["season"] == season) & (games["season_type"] == "REG")]
    if g.empty:
        return pd.DataFrame(columns=["id", "week", "cum", "name"])
    last = int(g["week"].max())
    g = g[g["player_id"].isin(ids)]
    wide = pd.DataFrame({"id": g["player_id"].astype(str), "week": g["week"].astype(int),
                         "v": g[column].astype("float64")}).pivot_table(index="id", columns="week", values="v", aggfunc="sum")
    d = (wide.reindex(columns=range(1, last + 1)).fillna(0).cumsum(axis=1).rename_axis("id").reset_index()
         .melt("id", var_name="week", value_name="cum"))
    d["week"], d["name"] = d["week"].astype(int), d["id"].map(names)
    return d


def game_log(games: pd.DataFrame, player_id: str, season: int, team_then=None) -> pd.DataFrame:
    """One player's games of a season, playoffs last, with the opponent as the page prints it."""
    g = games[(games["player_id"] == player_id) & (games["season"] == season)].sort_values("week").reset_index(drop=True)
    post = (g["season_type"] == "POST").cumsum()
    week = ["W" + str(w) if t == "REG" else "P" + str(k) for w, t, k in zip(g["week"], g["season_type"], post)]
    opponent = [team_then(str(o), season) if team_then else str(o) for o in g["opponent"]]
    # padded with no-break spaces so the opponents line up
    return g.assign(game=[f"{w:<3} ".replace(" ", " ") + "@" * (v == "@") + o
                          for w, v, o in zip(week, g["venue"], opponent)])
