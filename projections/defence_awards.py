"""Defensive award models: AP Defensive Player and Defensive Rookie of the Year.

The offensive award model (awards.py) with a defender's stats; docs/model-spec-defence-v1.md
is the specification. Two things differ. The stats are ones recorded in every season since
1999, and a race in progress uses each player's own pace, as nothing projects defenders.
"""

import numpy as np
import pandas as pd

from projections import awards, config, features

AWARDS = ["DPOY", "DROY"]
GROUPS = {"DL": {"DE", "DT", "NT", "DL"}, "LB": {"LB", "ILB", "OLB", "MLB"},
          "DB": {"CB", "S", "SS", "FS", "SAF", "DB"}}
STATS = ["sacks", "interceptions", "forced_fumbles", "tackles", "passes_defended", "defensive_tds"]
FEATURES = [f"{s}_z" for s in STATS] + ["win_pct", "is_dl", "is_lb"]
# a recorded stat in this share of the team's games: fct_defender_season's is_qualified
MIN_GAME_SHARE = 0.6
BACKTEST_WEEKS = (6, 9, 12, 15)


def _team_games(schedules: pd.DataFrame, season: int, week: int) -> pd.DataFrame:
    """Regular-season games each team has played through `week` and has left after it."""
    reg = schedules[(schedules["game_type"] == "REG") & (schedules["season"] == season)]
    teams = pd.concat([reg[["week", "home_team"]].set_axis(["week", "team"], axis=1),
                       reg[["week", "away_team"]].set_axis(["week", "team"], axis=1)])
    return teams.assign(team_games=teams["week"] <= week, left=teams["week"] > week).groupby("team")[["team_games", "left"]].sum()


def season_lines(data: dict, season: int, week: int | None = None) -> pd.DataFrame:
    """One row per defender: season totals, or from `week` the total so far plus pace for the games left."""
    g, sched = data["defender_games"], data["schedules"]
    week = week or int(features.last_regular_week(sched)[season])
    g = g[(g["season"] == season) & (g["week"] <= week)].sort_values(["player_id", "week"])
    s = g.groupby("player_id").agg(**{c: (c, "sum") for c in STATS}, played=("week", "size"),
                                   stat_games=("has_stat", "sum"), last_team=("team", "last")).astype({c: float for c in STATS})
    # main team = most games, a tie goes to the later one, as in awards.season_stats
    stints = g.groupby(["player_id", "team"])["week"].agg(["size", "max"]).reset_index()
    s["team"] = stints.sort_values(["size", "max"]).groupby("player_id")["team"].last()

    team_games = _team_games(sched, season, week)
    s["team_games"] = s["team"].map(team_games["team_games"])
    left = s["last_team"].map(team_games["left"])
    s["sacks_so_far"] = s["sacks"]
    s[STATS] = s[STATS].mul(1 + left / s["played"], axis=0)
    s["games"] = s["played"] + left

    r = data["rosters"]
    r = r[r["season"] == season].set_index("player_id")
    s["position"] = r["position"]
    s["group"] = s["position"].map({p: grp for grp, positions in GROUPS.items() for p in positions})
    s["player_name"] = r["full_name"]
    s["is_rookie"] = (r["rookie_year"] == season).reindex(s.index, fill_value=False).astype(int)
    records = awards.team_records(sched[sched["season"] == season], through_week={season: week})
    s["win_pct"] = s["team"].map(records.set_index("team")["win_pct"]).fillna(0.5)
    return s.dropna(subset=["group"]).reset_index().assign(season=season)


def candidates(players: pd.DataFrame, award: str) -> pd.DataFrame:
    """Filter to the award's field and build its features."""
    p = players[players["stat_games"] >= MIN_GAME_SHARE * players["team_games"]]
    if award == "DROY":
        p = p[p["is_rookie"] == 1]
    p = p.copy()
    grouped = p.groupby(["season", "group"])[STATS]
    z = (p[STATS] - grouped.transform("mean")) / grouped.transform("std").replace(0, np.nan)
    p[[f"{s}_z" for s in STATS]] = z.fillna(0.0).to_numpy()
    p["stat_sum"] = p[[f"{s}_z" for s in STATS]].sum(axis=1)
    p["is_dl"] = (p["group"] == "DL").astype(int)
    p["is_lb"] = (p["group"] == "LB").astype(int)
    p["award"] = award
    return p.sort_values(["season", "player_id"]).reset_index(drop=True)


def _rank(race: pd.DataFrame, score) -> float:
    return float(awards._rank_of_winner(race, np.asarray(score)).iloc[0]) if race["won"].any() else np.nan


def validate(players: pd.DataFrame, winners: pd.DataFrame, test_seasons=None) -> tuple[pd.DataFrame, dict]:
    """awards.validate for the defensive awards, against most sacks and the stat sum."""
    if test_seasons is None:
        test_seasons = [s for s in sorted(players["season"].unique()) if s >= config.AWARD_FIRST_TEST_SEASON]
    frames, models = [], {}
    for award in AWARDS:
        field = awards.label(candidates(players, award), winners, award)
        # validate_field's softmax baseline reads a column called epa; here it is the stat sum
        rows, fitted = awards.validate_field(field.assign(epa=field["stat_sum"]), award, test_seasons, FEATURES)
        rows = rows.rename(columns={"rank_epa": "rank_stat_sum", "logloss_epa": "logloss_stat_sum"})
        races = [field[field["season"] == s] for s in test_seasons]
        frames.append(rows.assign(rank_sacks=[_rank(race, race["sacks"]) for race in races]))
        models.update(fitted)
    return pd.concat(frames, ignore_index=True), models


def in_progress_backtest(data: dict, winners: pd.DataFrame, models: dict) -> pd.DataFrame:
    """Score each past race from its week-k totals, with the model that never saw that season."""
    rows = []
    for season in sorted({s for _, s in models if s >= config.FIRST_TEST_SEASON}):
        for week in BACKTEST_WEEKS:
            players = season_lines(data, season, week)
            for award in AWARDS:
                race = awards.label(candidates(players, award), winners, award)
                prob = models[(award, season)].predict(race)
                rows.append({
                    "award": award, "season": season, "week": week, "field_size": len(race),
                    "winner_in_field": bool(race["won"].any()), "rank_model": _rank(race, prob),
                    "rank_sacks": _rank(race, race["sacks_so_far"]), "rank_stat_sum": _rank(race, race["stat_sum"]),
                    "logloss_model": float(awards.winner_logloss(race, prob).iloc[0]) if race["won"].any() else np.nan,
                })
    return pd.DataFrame(rows)


def summarize(results: pd.DataFrame) -> pd.DataFrame:
    """One row per award, or per award and week for races in progress. A winner outside the field is a miss."""
    rows, live = [], "week" in results
    for key, r in results.groupby(["award", "week"] if live else ["award"]):
        row = dict(zip(["award", "week"], key)) | {"seasons": len(r), "winner_in_field": int(r["winner_in_field"].sum())}
        row |= {f"top{k}_{m}": int((r[f"rank_{m}"] <= k).sum()) for m in ("model", "sacks", "stat_sum") for k in (1, 3)}
        if live:
            row["logloss_model_when_in_field"] = r["logloss_model"].mean()
        else:
            row |= {c: r[c].mean() for c in ("logloss_model", "logloss_stat_sum", "logloss_uniform")} | {"mean_field": r["field_size"].mean()}
        rows.append(row)
    return pd.DataFrame(rows)


def score(players: pd.DataFrame, winners: pd.DataFrame, now: pd.DataFrame) -> pd.DataFrame:
    """The race in progress, from one model per award fitted on every decided season."""
    frames = []
    for award in AWARDS:
        past = awards.label(candidates(players, award), winners, award)
        model = awards.AwardModel(award, awards.choose_C(past, award, FEATURES), FEATURES).fit(past)
        race = candidates(now, award)
        if not race.empty:
            frames.append(pd.concat([race.assign(prob=model.predict(race)), model.contributions(race).add_prefix("contrib_")], axis=1))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def races(data: dict, completed: list[int], season: int | None, week: int | None) -> dict[str, pd.DataFrame]:
    """The defensive rows of run.award_races' tables, under the same names."""
    winners = data["award_winners"][data["award_winners"]["award"].isin(AWARDS)]
    known = sorted(set(winners["season"]) & set(completed))
    players = pd.concat([season_lines(data, s) for s in known], ignore_index=True)
    validation, models = validate(players, winners)
    in_progress = in_progress_backtest(data, winners, models)
    out = {"award_validation": validation, "award_summary": summarize(validation),
           "award_in_progress": in_progress, "award_in_progress_summary": summarize(in_progress)}
    if season and week and week >= config.FIRST_SNAPSHOT_WEEK:
        out["award_current"] = score(players, winners, season_lines(data, season, week))
    return out
