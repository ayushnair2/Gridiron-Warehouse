"""Team-season offence and defence from team-game rows. Pure pandas, tested directly.

Defence is not a separate fact: it is the opponent's offensive row in the same game,
so "defensive EPA per play" is EPA per play allowed, and lower is better.
"""

import pandas as pd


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
    by = s.groupby("season")
    s["off_rank"] = by["off_epa_play"].rank(ascending=False, method="min").astype(int)
    s["def_rank"] = by["def_epa_play"].rank(ascending=True, method="min").astype(int)
    s["net_rank"] = by["net_epa_play"].rank(ascending=False, method="min").astype(int)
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


def risers(weeks: pd.DataFrame, last_week: int, window: int = 4, min_recent: int = 25,
           min_before: int = 50) -> pd.DataFrame:
    """Change in EPA per play: the last `window` weeks against the rest of the season.

    Totals over totals in each span; both spans need real volume so a two-play cameo
    can't top the list.
    """
    recent = weeks["week"] > last_week - window
    def span(mask):
        return weeks[mask].groupby("player_id").agg(plays=("plays", "sum"), epa=("epa", "sum"),
                                                     games=("week", "nunique"))
    a, b = span(recent), span(~recent)
    out = a.join(b, lsuffix="_recent", rsuffix="_before", how="inner")
    out = out[(out["plays_recent"] >= min_recent) & (out["plays_before"] >= min_before)]
    out["recent"] = out["epa_recent"] / out["plays_recent"]
    out["before"] = out["epa_before"] / out["plays_before"]
    out["change"] = out["recent"] - out["before"]
    return out.sort_values("change", ascending=False)
