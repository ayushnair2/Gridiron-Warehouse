"""Build one snapshot row per player, season and as-of week.

A snapshot "as of week k" may use only:
  - the player's games in weeks <= k of that season
  - the player's full previous season
  - the schedule (which teams play in which future weeks is known in advance)
Targets come only from weeks > k. `test_leakage` checks this by deleting every
game after week k and confirming the features don't change.
"""

import numpy as np
import pandas as pd

from projections import config

STAT_COLS = ["epa", "yards", "tds", "dropbacks", "carries", "targets"]


def add_totals(player_games: pd.DataFrame) -> pd.DataFrame:
    """Per-game totals across passing, rushing and receiving.

    One definition for every position: a QB's yards are passing + rushing (+ the
    rare reception), an RB's are rushing + receiving, and so on. `dropbacks` is
    the mart's pass_attempts, which counts sacks.
    """
    g = player_games.copy()
    g["epa"] = g["passing_epa"] + g["rushing_epa"] + g["receiving_epa"]
    g["yards"] = g["passing_yards"] + g["rushing_yards"] + g["receiving_yards"]
    g["tds"] = g["passing_tds"] + g["rushing_tds"] + g["receiving_tds"]
    return g


def position_groups(rosters: pd.DataFrame) -> pd.DataFrame:
    lookup = {pos: grp for grp, poss in config.POSITION_GROUPS.items() for pos in poss}
    r = rosters[["player_id", "season", "position"]].copy()
    r["group"] = r["position"].map(lookup)
    return r.dropna(subset=["group"])


def last_regular_week(schedules: pd.DataFrame) -> pd.Series:
    return schedules[schedules.game_type == "REG"].groupby("season")["week"].max()


def team_games_after(schedules: pd.DataFrame) -> pd.DataFrame:
    """For each team, season and week k: regular-season games the team plays after k."""
    reg = schedules[schedules.game_type == "REG"]
    sides = pd.concat([
        reg[["season", "week", "home_team"]].rename(columns={"home_team": "team"}),
        reg[["season", "week", "away_team"]].rename(columns={"away_team": "team"}),
    ])
    rows = []
    for (season, team), weeks in sides.groupby(["season", "team"])["week"]:
        w = np.sort(weeks.to_numpy())
        for k in range(1, int(w.max()) + 1):
            rows.append((season, team, k, int((w > k).sum())))
    return pd.DataFrame(rows, columns=["season", "team", "week", "team_games_remaining"])


def _per_game(totals: pd.DataFrame, games: pd.Series, prefix: str = "") -> pd.DataFrame:
    out = pd.DataFrame(index=totals.index)
    for c in ["epa", "yards", "tds", "dropbacks", "carries", "targets"]:
        out[f"{prefix}{c}_pg"] = totals[c] / games
    return out


def prior_season(games: pd.DataFrame) -> pd.DataFrame:
    """Each player's full previous regular season, keyed to the season it informs."""
    s = games.groupby(["player_id", "season"])[["epa", "yards", "tds"]].sum()
    s["prior_games"] = games.groupby(["player_id", "season"]).size()
    for c in ["epa", "yards", "tds"]:
        s[f"prior_{c}_pg"] = s[c] / s["prior_games"]
    s = s.reset_index()
    s["season"] = s["season"] + 1
    return s[["player_id", "season", "prior_games", "prior_epa_pg", "prior_yards_pg", "prior_tds_pg"]]


def build_snapshots(player_games: pd.DataFrame, rosters: pd.DataFrame,
                    schedules: pd.DataFrame, current_week: dict | None = None) -> pd.DataFrame:
    """One row per (player_id, season, week) for eligible skill players.

    `current_week` maps a season still in progress to its last completed week, so
    no snapshot is taken past what has actually been played. Completed seasons
    snapshot every week from FIRST_SNAPSHOT_WEEK to one before their final week.
    """
    games = add_totals(player_games)
    groups = position_groups(rosters)
    last_week = last_regular_week(schedules)
    remaining = team_games_after(schedules)
    prior = prior_season(games)
    current_week = current_week or {}

    frames = []
    for season, final_week in last_week.items():
        final_week = int(final_week)
        top_k = current_week.get(season, final_week - 1)
        sg = games[games.season == season]
        for k in range(config.FIRST_SNAPSHOT_WEEK, top_k + 1):
            past = sg[sg.week <= k]
            if past.empty:
                continue
            to_date = past.groupby("player_id")[STAT_COLS].sum()
            gp = past.groupby("player_id").size().rename("games_to_date")
            snap = _per_game(to_date, gp).join(gp)
            snap = snap.join(to_date.add_prefix("total_"))
            # team as of week k = the team in the player's most recent game so far
            snap = snap.join(
                past.sort_values("week").groupby("player_id")["team"].last()
            )
            plays = to_date["dropbacks"] + to_date["carries"] + to_date["targets"]
            snap["epa_per_play"] = np.where(plays > 0, to_date["epa"] / plays.where(plays > 0, 1), 0.0)
            snap["touches_pg"] = snap["carries_pg"] + snap["targets_pg"]

            future = sg[sg.week > k]
            if not future.empty:
                ros = future.groupby("player_id")[["epa", "yards", "tds"]].sum()
                ros_gp = future.groupby("player_id").size().rename("ros_games")
                ros = ros.div(ros_gp, axis=0).add_prefix("ros_").add_suffix("_pg")
                snap = snap.join(ros).join(ros_gp)
            else:
                snap["ros_games"] = 0

            snap = snap.reset_index()
            snap["season"] = season
            snap["week"] = k
            snap["final_week"] = final_week
            frames.append(snap)

    snaps = pd.concat(frames, ignore_index=True)
    snaps = snaps.merge(groups[["player_id", "season", "group", "position"]],
                        on=["player_id", "season"], how="inner")
    snaps = snaps.merge(remaining, on=["season", "team", "week"], how="left")
    snaps["team_games_remaining"] = snaps["team_games_remaining"].fillna(0).astype(int)
    snaps = snaps.merge(prior, on=["player_id", "season"], how="left")
    snaps["has_prior"] = snaps["prior_games"].notna().astype(int)
    for c in ["prior_games", "prior_epa_pg", "prior_yards_pg", "prior_tds_pg"]:
        snaps[c] = snaps[c].fillna(0.0)
    snaps["ros_games"] = snaps["ros_games"].fillna(0).astype(int)

    eligible = snaps["games_to_date"] >= config.MIN_GAMES_TO_DATE
    for grp, (col, floor) in config.MIN_VOLUME_PER_GAME.items():
        eligible &= ~((snaps["group"] == grp) & (snaps[col] < floor))
    snaps = snaps[eligible].reset_index(drop=True)

    # most recent name on record; sorted so the pick doesn't depend on row order
    names = player_games.sort_values(["season", "week"]).groupby("player_id")["player_name"].last()
    snaps["player_name"] = snaps["player_id"].map(names)
    return snaps
