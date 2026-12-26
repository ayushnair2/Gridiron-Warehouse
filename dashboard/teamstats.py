"""Team-season offence and defence from team-game rows. Pure pandas, tested directly.

Defence is not a separate fact: it is the opponent's offensive row in the same game,
so "defensive EPA per play" is EPA per play allowed, and lower is better.
"""

import pandas as pd

import metrics


def team_seasons(games: pd.DataFrame, season_type: str = "REG") -> pd.DataFrame:
    g = games[games["season_type"] == season_type].copy()
    # success_rate is stored per game; weight it by plays to recover the season rate
    g["successes"] = g["success_rate"] * g["plays"]
    g["def_successes"] = g["def_success_rate"] * g["def_plays"]
    s = g.groupby(["season", "team"]).agg(
        games=("game_id", "nunique"), plays=("plays", "sum"), epa=("total_epa", "sum"),
        successes=("successes", "sum"), def_plays=("def_plays", "sum"), def_epa=("def_epa", "sum"),
        def_successes=("def_successes", "sum")).reset_index()
    s["off_epa_play"] = s["epa"] / s["plays"]
    s["off_success"] = s["successes"] / s["plays"]
    s["def_epa_play"] = s["def_epa"] / s["def_plays"]
    s["def_success"] = s["def_successes"] / s["def_plays"]
    s["net_epa_play"] = s["off_epa_play"] - s["def_epa_play"]
    # ranked as printed, to three decimals: two teams shown level share a place
    level = s[["off_epa_play", "def_epa_play", "net_epa_play"]].round(3).groupby(s["season"])
    s["off_rank"] = level["off_epa_play"].rank(ascending=False, method="min").astype(int)
    s["def_rank"] = level["def_epa_play"].rank(ascending=True, method="min").astype(int)
    s["net_rank"] = level["net_epa_play"].rank(ascending=False, method="min").astype(int)
    return s


def team_weeks(games: pd.DataFrame, team: str, season: int) -> pd.DataFrame:
    """One row per game for a team-season: offence and defence EPA per play."""
    g = games[(games["team"] == team) & (games["season"] == season)].sort_values("week").copy()
    g["off_epa_play"] = g["total_epa"] / g["plays"]
    g["def_epa_play"] = g["def_epa"] / g["def_plays"]
    return g


def current_week(games: pd.DataFrame) -> tuple[int, int]:
    """The latest season and the last regular-season week with games in it."""
    reg = games[games["season_type"] == "REG"]
    season = int(reg["season"].max())
    return season, int(reg.loc[reg["season"] == season, "week"].max())


def week_words(games: pd.DataFrame, upcoming: pd.DataFrame) -> str:
    """How far the running season has got: "week 15", or "week 15 and part of week 16" when some of
    the latest week's games (`upcoming`) are still to be played."""
    season, week = current_week(games)
    if upcoming.empty or not ((upcoming["season"] == season) & (upcoming["week"] == week)).any():
        return f"week {week}"
    return f"week {week - 1} and part of week {week}" if week > 1 else "part of week 1"


def running_epa(weeks: pd.DataFrame, ids: list[str], last: int) -> pd.DataFrame:
    """Each player's EPA added up week by week: id, week and cum. A week not played adds nothing."""
    return (weeks[weeks["player_id"].isin(ids)]
            .pivot_table(index="player_id", columns="week", values="epa", aggfunc="sum")
            .reindex(index=list(dict.fromkeys(ids)), columns=range(1, last + 1)).fillna(0).cumsum(axis=1)
            .rename_axis("id").reset_index().melt("id", var_name="week", value_name="cum").astype({"week": int}))


# plays (dropbacks + carries + targets) per week a player needs in a span to be
# compared in it: a starter-level role at each position
RISER_MIN_PER_WEEK = {"QB": 25, "RB": 10, "WR": 6, "TE": 5}


def risers(weeks: pd.DataFrame, groups: pd.Series, last_week: int, window: int = 4) -> pd.DataFrame:
    """Change in EPA-per-play percentile: the last `window` weeks against the weeks before.

    Each player is ranked only against players at the same position who cleared that
    position's volume floor in the same span, so a receiver's target and a quarterback's
    dropback are never on one scale. Totals over totals in each span.
    """
    w = weeks.assign(group=weeks["player_id"].map(groups)).dropna(subset=["group"])
    recent = w["week"] > last_week - window
    spans = {"before": (~recent, max(last_week - window, 0)), "recent": (recent, min(window, last_week))}
    parts = {}
    for name, (mask, n_weeks) in spans.items():
        a = w[mask].groupby(["player_id", "group"]).agg(plays=("plays", "sum"), epa=("epa", "sum"),
                                                        games=("week", "nunique")).reset_index()
        a["floor"] = a["group"].map(RISER_MIN_PER_WEEK) * n_weeks
        a = a[(a["plays"] >= a["floor"]) & (a["plays"] > 0)].copy()
        a["epa_play"] = a["epa"] / a["plays"]
        a["pct"] = [metrics.percentile(v, a.loc[a["group"] == g, "epa_play"]) for v, g in zip(a["epa_play"], a["group"])]
        a["group_n"] = a["group"].map(a["group"].value_counts())
        parts[name] = a.set_index("player_id")
    if parts["before"].empty or parts["recent"].empty:
        return pd.DataFrame()
    b, r = parts["before"], parts["recent"]
    out = r.join(b.drop(columns="group"), lsuffix="_recent", rsuffix="_before", how="inner")
    out["change"] = out["pct_recent"] - out["pct_before"]
    return out.sort_values(["change", "epa_play_recent"], ascending=False)
