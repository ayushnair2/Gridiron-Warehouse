"""Entry point: backtest the projections and award models, then score the live season.

    uv run python -m projections.run --out data/projections/out

Reads from the warehouse (ingest/db.py) unless PROJECTIONS_DATA_DIR points at a parquet cache.
"""

import argparse
from pathlib import Path

import pandas as pd

from projections import awards, config, defence_awards, features, games, load, train, write


def season_state(schedules: pd.DataFrame) -> tuple[list[int], int | None, int | None]:
    """Completed seasons, plus the in-progress season and its last fully played week."""
    reg = schedules[schedules["game_type"] == "REG"]
    unplayed = reg[reg["home_score"].isna()]
    in_progress = sorted(unplayed["season"].unique())
    completed = sorted(set(reg["season"]) - set(in_progress))
    if not in_progress:
        return completed, None, None
    season = int(in_progress[-1])
    weeks = reg[reg["season"] == season].groupby("week")["home_score"].apply(lambda s: s.notna().all())
    played = weeks[weeks]
    return completed, season, (int(played.index.max()) if not played.empty else None)


def build(data: dict[str, pd.DataFrame]) -> dict:
    completed, season, week = season_state(data["schedules"])
    current = {season: week} if season and week else {}
    snaps = features.build_snapshots(data["player_games"], data["rosters"],
                                     data["schedules"], current_week=current)
    out = {"snapshots": snaps, "completed": completed, "season": season, "week": week}
    if season and week and week >= 3:
        out["current"] = train.fit_current(snaps, completed, season, week)
    return out


def backtest(snaps: pd.DataFrame, completed: list[int]) -> dict[str, pd.DataFrame]:
    test_seasons = [s for s in completed if s >= config.FIRST_TEST_SEASON]
    everyone = train.backtest(snaps, test_seasons=test_seasons, completed_seasons=completed, never_played_again=True)
    # per-game results and the award backtest only ever covered players who played again
    preds = everyone[everyone["ros_games"] >= 1]
    return {
        "backtest_preds": preds,
        "backtest_summary": train.summarize(preds),
        "backtest_by_season": train.summarize_by_season(preds),
        "backtest_totals": train.summarize_totals(everyone, snaps),
        "backtest_games": train.summarize_games(everyone),
    }


def labeled_players(data: dict, completed: list[int]) -> pd.DataFrame:
    """Season totals for every completed season whose award winners are known."""
    records = awards.team_records(data["schedules"])
    players = awards.attach_context(awards.season_stats(data["player_games"]), data["rosters"], records)
    return players[players["season"].isin(set(data["award_winners"]["season"]) & set(completed))]


def award_races(data: dict, result: dict, backtest_preds: pd.DataFrame | None) -> dict[str, pd.DataFrame]:
    winners = data["award_winners"]
    players = labeled_players(data, result["completed"])
    validation, loso = awards.validate(players, winners)
    out = {"award_validation": validation, "award_summary": awards.summarize(validation)}
    if backtest_preds is not None:
        ip = awards.in_progress_backtest(result["snapshots"], backtest_preds, data, winners, loso)
        out["award_in_progress"] = ip
        out["award_in_progress_summary"] = awards.summarize_in_progress(ip)

    if "current" in result:
        cur = result["current"]
        recs_now = awards.team_records(data["schedules"], through_week={result["season"]: result["week"]})
        proj = awards.projected_players(result["snapshots"], cur[[f"proj_{t}_pg" for t in ["epa", "yards", "tds"]]],
                                        data["rosters"], recs_now)
        out["award_current"] = awards.score(awards.fit_full(players, winners), proj)
    # beside the offensive rows, in the same tables: a write replaces a table's whole week
    defence = defence_awards.races(data, result["completed"], result["season"], result["week"])
    return {name: pd.concat([df, defence[name]], ignore_index=True) if name in defence else df for name, df in out.items()}


PROJECTION_COLS = [
    "player_id", "player_name", "group", "position", "team", "games_to_date",
    "total_epa", "total_yards", "total_tds", "epa_pg", "yards_pg", "tds_pg",
    "team_games_remaining", "expected_games",
] + [f"proj_{t}_{kind}{sfx}" for t in config.TARGETS for kind in ["pg", "total"] for sfx in ["", "_lo", "_hi"]]

AWARD_COLS = ["award", "player_id", "player_name", "position", "group", "team", "games",
              "epa", "yards", "tds", "win_pct", "is_rookie", "prob", "rank"]


def publishable(result: dict, evaluation: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    """The tables the dashboard reads, trimmed to stable columns."""
    tables = {}
    if "current" in result:
        tables["PLAYER_PROJECTIONS"] = result["current"][PROJECTION_COLS]
    award = evaluation.get("award_current")
    if award is not None and not award.empty:
        award = award.copy()
        award["rank"] = award.groupby("award")["prob"].rank(ascending=False, method="first").astype(int)
        contrib = [c for c in award.columns if c.startswith("contrib_")]
        tables["AWARD_PROBABILITIES"] = award[AWARD_COLS + defence_awards.STATS + contrib]
    if "backtest_summary" in evaluation:
        tables["PROJECTION_BACKTEST"] = evaluation["backtest_summary"].merge(
            evaluation["backtest_by_season"], on=["group", "target"], suffixes=("", "_by_season"))
        tables["PROJECTION_BACKTEST_TOTALS"] = evaluation["backtest_totals"]
    if "award_summary" in evaluation:
        tables["AWARD_BACKTEST"] = evaluation["award_summary"]
    if "award_in_progress_summary" in evaluation:
        tables["AWARD_IN_PROGRESS_BACKTEST"] = evaluation["award_in_progress_summary"]
    return tables


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="data/projections/out")
    p.add_argument("--skip-backtest", action="store_true")
    p.add_argument("--write", action="store_true", help="publish to NFL_ANALYTICS.PREDICTIONS")
    args = p.parse_args()

    data = load.load_all()
    result = build(data)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    print(f"completed seasons {result['completed'][0]}-{result['completed'][-1]}; "
          f"in progress: {result['season']} through week {result['week']}")
    if "current" in result:
        result["current"].to_parquet(out / "current.parquet")
        print(f"projected {len(result['current'])} players")

    evaluation, preds = {}, None
    if not args.skip_backtest:
        evaluation = backtest(result["snapshots"], result["completed"])
        preds = evaluation["backtest_preds"]
        print(evaluation["backtest_summary"].round(3).to_string(index=False))

    evaluation.update(award_races(data, result, preds))
    for name, df in evaluation.items():
        df.to_parquet(out / f"{name}.parquet")
    print(evaluation["award_summary"].round(3).to_string(index=False))

    game_tables = games.tables(data["schedules"], data["team_games"], with_backtest=not args.skip_backtest)
    for name, df in game_tables.items():
        df.to_parquet(out / f"{name.lower()}.parquet")

    if args.write:
        # offseason: no race in progress, so key evaluation to the last finished season
        season = result["season"] or result["completed"][-1]
        week = result["week"] or 0
        conn = load._connect()
        try:
            counts = write.write_all(conn, publishable(result, evaluation), season, week,
                                     config.SNAPSHOT_VERSION)
            # its own key: it carries on through the playoffs, when `week` above is 0
            counts |= write.write_all(conn, game_tables, *games.snapshot_key(data["schedules"]), games.MODEL_VERSION)
        finally:
            conn.close()
        for table, n in counts.items():
            print(f"wrote {n} rows to {write.DATABASE}.{write.SCHEMA}.{table}")


if __name__ == "__main__":
    main()
