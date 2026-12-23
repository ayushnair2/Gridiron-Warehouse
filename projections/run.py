"""Entry point: backtest the projections and award models, then score the live season.

    uv run python -m projections.run --out data/projections/out

Reads from Snowflake unless PROJECTIONS_DATA_DIR points at a parquet cache.
"""

import argparse
from pathlib import Path

import pandas as pd

from projections import awards, features, load, train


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
    # first test season needs two earlier seasons to tune on
    preds = train.backtest(snaps, test_seasons=completed[2:], completed_seasons=completed)
    return {
        "backtest_preds": preds,
        "backtest_summary": train.summarize(preds),
        "backtest_by_season": train.summarize_by_season(preds),
        "backtest_totals": train.summarize_totals(preds, snaps),
    }


def award_races(data: dict, result: dict, backtest_preds: pd.DataFrame | None) -> dict[str, pd.DataFrame]:
    winners = data["award_winners"]
    labeled = sorted(set(winners["season"]) & set(result["completed"]))
    records = awards.team_records(data["schedules"])
    players = awards.attach_context(awards.season_stats(data["player_games"]), data["rosters"], records)
    players = players[players["season"].isin(labeled)]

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
    return out


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="data/projections/out")
    p.add_argument("--skip-backtest", action="store_true")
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

    preds = None
    if not args.skip_backtest:
        bt = backtest(result["snapshots"], result["completed"])
        for name, df in bt.items():
            df.to_parquet(out / f"{name}.parquet")
        preds = bt["backtest_preds"]
        print(bt["backtest_summary"].round(3).to_string(index=False))

    for name, df in award_races(data, result, preds).items():
        df.to_parquet(out / f"{name}.parquet")
    print(pd.read_parquet(out / "award_summary.parquet").round(3).to_string(index=False))


if __name__ == "__main__":
    main()
