"""The before/after comparisons in docs/model-spec-v3.md and -v4.md, each run once for its report.

    uv run python -m projections.compare --old <inputs dir> --new <inputs dir> --out <dir> [--only awards]

--old and --new are parquet caches written by load.cache(): the inputs v2 was published
from (2014 on) and the ones going back to 1999. Three parts, each written as CSVs:
  awards       every award model so far (v2, v3, v4), on the same twelve test seasons
  projections  the published v1, and the same model trained from 2014 and from 1999
  window       which training window to use, chosen on seasons before the test seasons
"""

import argparse
from pathlib import Path

import pandas as pd
from sklearn.metrics import mean_absolute_error

from projections import awards, config, features, load, run, train

AWARD_TEST_SEASONS = range(2014, 2026)
PROJECTION_TEST_SEASONS = range(2016, 2026)
OLD_FIRST_SEASON = 2014

WINDOW_VALIDATION_SEASONS = range(2009, 2016)
WINDOWS = [5, 10, None]  # shortest to longest; None = every season
WINDOW_TIE = 0.002

# earlier models, frozen here so awards.py only describes the current one
ALL = {"QB", "RB", "WRTE"}
OLD_GRID = [0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0]
V2_FEATURES = {
    "MVP": ["epa_z", "yards_z", "tds_z", "win_pct", "is_rookie"],
    "OPOY": ["epa_z", "yards_z", "tds_z", "win_pct", "is_qb", "is_rb", "is_rookie"],
    "OROY": ["epa_z", "yards_z", "tds_z", "win_pct", "is_qb", "is_rb"],
}
# v3 has the current features; it differs in its MVP field and penalty range
V2_FIELDS = {"MVP": {"QB"}, "OPOY": ALL, "OROY": ALL}
V3_FIELDS = {"MVP": ALL, "OPOY": ALL, "OROY": ALL}

AWARD_KEY = ["award", "season"]
PRED_KEY = ["group", "target", "season", "week", "player_id"]


def validate_frozen(players: pd.DataFrame, winners: pd.DataFrame, fields: dict[str, set[str]],
                    features_by_award: dict[str, list[str]] | None = None) -> pd.DataFrame:
    """An earlier model's validation, from its own field, features and penalty range."""
    frames = []
    for award in awards.AWARDS:
        # z-scores are within position, so leaving a position out changes no one else's
        field = awards.label(awards.candidates(players, award, fields[award]), winners, award)
        cols = features_by_award[award] if features_by_award else None
        frames.append(awards.validate_field(field, award, AWARD_TEST_SEASONS, cols, OLD_GRID)[0])
    return pd.concat(frames, ignore_index=True)


def compare_awards(old: dict, new: dict) -> dict[str, pd.DataFrame]:
    """Per-season and per-award results of every award model, and how much one race matters."""
    old_players, new_players = (run.labeled_players(d, run.season_state(d["schedules"])[0]) for d in (old, new))
    results = {
        "v2": validate_frozen(old_players[old_players["season"].isin(AWARD_TEST_SEASONS)], old["award_winners"],
                              V2_FIELDS, V2_FEATURES),
        "v3": validate_frozen(new_players, new["award_winners"], V3_FIELDS),
        "v4": awards.validate(new_players, new["award_winners"], AWARD_TEST_SEASONS)[0],
    }
    by_season = pd.concat([r.set_index(AWARD_KEY)[["field_size", "C", "logloss_model", "rank_model", "p_winner"]]
                           .add_suffix(f"_{name}") for name, r in results.items()], axis=1).reset_index()
    summary = pd.concat([summarize_awards(name, r) for name, r in results.items()])
    return {"award_by_season": by_season, "award_summary": summary.sort_values(["award", "model"]).reset_index(drop=True),
            "award_one_race": one_race(by_season)}


def summarize_awards(name: str, r: pd.DataFrame) -> pd.DataFrame:
    """awards.summarize plus the penalties chosen, and how many folds chose the edge of the range."""
    grid = awards.C_GRID if name == "v4" else OLD_GRID
    g = r.assign(edge=r["C"].isin([grid[0], grid[-1]])).groupby("award")
    chosen = pd.DataFrame({"C_min": g["C"].min(), "C_max": g["C"].max(), "folds_at_edge": g["edge"].sum()})
    return awards.summarize(r).assign(model=name).join(chosen, on="award")


def one_race(by_season: pd.DataFrame) -> pd.DataFrame:
    """For v4 against each earlier model: the season that helped most, and the means without it."""
    rows = []
    for award, d in by_season.groupby("award"):
        for other in ("v2", "v3"):
            gain = d[f"logloss_model_{other}"] - d["logloss_model_v4"]  # positive = v4 better
            best = gain.idxmax()
            rest = d.drop(index=best)
            rows.append({"award": award, "against": other, "seasons_v4_better": int((gain > 1e-9).sum()),
                         "total_gain": gain.sum(), "best_season": int(d.at[best, "season"]), "its_gain": gain[best],
                         "mean_other": d[f"logloss_model_{other}"].mean(), "mean_v4": d["logloss_model_v4"].mean(),
                         "mean_other_without": rest[f"logloss_model_{other}"].mean(),
                         "mean_v4_without": rest["logloss_model_v4"].mean()})
    return pd.DataFrame(rows)


def _snapshots(data: dict) -> tuple[pd.DataFrame, list[int]]:
    completed, season, week = run.season_state(data["schedules"])
    snaps = features.build_snapshots(data["player_games"], data["rosters"], data["schedules"],
                                     current_week={season: week} if season and week else {})
    return snaps, completed


def _keyed(preds: pd.DataFrame, snaps: pd.DataFrame) -> pd.DataFrame:
    """Predictions indexed by what they predict; snapshot row numbers differ between inputs."""
    return preds.assign(player_id=snaps["player_id"].reindex(preds.index)).set_index(
        PRED_KEY, verify_integrity=True)


def compare_projections(old: dict, new_snaps: pd.DataFrame, new_completed: list[int]) -> dict[str, pd.DataFrame]:
    old_snaps, old_completed = _snapshots(old)
    since_2014 = [s for s in new_completed if s >= OLD_FIRST_SEASON]
    # window=None throughout: the config's choice must not leak into the reported runs
    runs = {
        "v1 published": _keyed(train.backtest(old_snaps, PROJECTION_TEST_SEASONS, old_completed, None), old_snaps),
        "from 2014": _keyed(train.backtest(new_snaps, PROJECTION_TEST_SEASONS, since_2014, None), new_snaps),
        "from 1999": _keyed(train.backtest(new_snaps, PROJECTION_TEST_SEASONS, new_completed, None), new_snaps),
    }
    if not runs["from 2014"].index.sort_values().equals(runs["from 1999"].index.sort_values()):
        raise AssertionError("two runs on the same inputs scored different test rows")

    common = runs["v1 published"].index.intersection(runs["from 1999"].index).sort_values()
    actual = {name: r.loc[common, "actual"] for name, r in runs.items()}
    gap = (actual["v1 published"] - actual["from 1999"]).abs()
    rows = pd.DataFrame([{
        "rows_old": len(runs["v1 published"]), "rows_new": len(runs["from 1999"]), "rows_common": len(common),
        "only_old": len(runs["v1 published"]) - len(common), "only_new": len(runs["from 1999"]) - len(common),
        "actuals_changed": int((gap > 1e-6).sum()), "largest_actual_change": gap.max(),
    }])

    runs = {name: r.loc[common].reset_index() for name, r in runs.items()}
    summary = pd.concat([train.summarize(r).merge(
        train.summarize_by_season(r), on=["group", "target"], suffixes=("", "_by_season")).assign(run=name)
        for name, r in runs.items()])
    by_season = pd.DataFrame({name: r.groupby(["group", "target", "season"]).apply(
        lambda s: mean_absolute_error(s["actual"], s["pred"]), include_groups=False)
        for name, r in runs.items()}).add_prefix("mae ").reset_index()
    won = (by_season["mae from 1999"] < by_season["mae from 2014"]).groupby(
        [by_season["group"], by_season["target"]]).sum().rename("seasons_1999_beats_2014")
    summary = summary.join(won, on=["group", "target"]).sort_values(["group", "target"], kind="stable")
    return {"projection_rows": rows, "projection_summary": summary, "projection_by_season": by_season}


def pick_window(scores: dict) -> int | None:
    """Lowest score wins; anything within WINDOW_TIE of it is a tie, which the longest window takes."""
    best = min(scores.values())
    return [w for w in WINDOWS if scores[w] <= best + WINDOW_TIE][-1]


def compare_windows(snaps: pd.DataFrame, completed: list[int]) -> tuple[pd.DataFrame, pd.DataFrame, int | None]:
    """MAE of each candidate window over the all-seasons MAE, on the validation seasons."""
    names = {w: "all" if w is None else f"last {w}" for w in WINDOWS}
    mae = pd.DataFrame({
        names[w]: train.summarize(train.backtest(snaps, WINDOW_VALIDATION_SEASONS, completed, w))
        .set_index(["group", "target"])["mae_pred"] for w in WINDOWS})
    ratios = mae.div(mae["all"], axis=0)
    scores = {w: float(ratios[names[w]].mean()) for w in WINDOWS}
    pick = pick_window(scores)

    detail = mae.add_prefix("mae ").join(ratios.add_prefix("ratio ")).reset_index()
    table = pd.DataFrame([{"window": names[w], "score": scores[w], "picked": w == pick} for w in WINDOWS])
    return detail, table, pick


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--old", required=True, help="parquet inputs v2 was published from")
    p.add_argument("--new", required=True, help="parquet inputs from 1999")
    p.add_argument("--out", required=True)
    p.add_argument("--only", choices=["awards"], help="skip the projection and window comparisons")
    args = p.parse_args()
    old, new = load.load_all(args.old), load.load_all(args.new)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    def report(title: str, name: str, df: pd.DataFrame, cols: list[str] | None = None) -> None:
        df.to_csv(out / f"{name}.csv", index=False)
        print(f"\n{title}\n{(df[cols] if cols else df).round(4).to_string(index=False)}", flush=True)

    print(f"award models v2, v3 and {config.AWARD_MODEL_VERSION}")
    tables = compare_awards(old, new)
    report("Awards, per award", "award_summary", tables["award_summary"],
           ["award", "model", "winner_in_field", "logloss_model", "logloss_epa", "logloss_uniform", "top1_model",
            "top3_model", "top1_epa", "mean_field", "C_min", "C_max", "folds_at_edge"])
    report("Awards, per season", "award_by_season", tables["award_by_season"])
    report("How much one race matters", "award_one_race", tables["award_one_race"])
    if args.only == "awards":
        return

    snaps, completed = _snapshots(new)
    tables = compare_projections(old, snaps, completed)
    report("Projection test rows", "projection_rows", tables["projection_rows"])
    report("Projections, per position and target", "projection_summary", tables["projection_summary"],
           ["group", "target", "run", "n", "mae_pred", "mae_pace", "mae_shrunk", "r2_pred", "r2_pace", "r2_shrunk",
            "coverage_80", "beats_pace", "beats_shrunk", "seasons_1999_beats_2014"])
    report("Projections, MAE per season", "projection_by_season", tables["projection_by_season"])

    detail, table, pick = compare_windows(snaps, completed)
    report("Training window, per position and target", "window_detail", detail)
    report("Training window, score (lower is better)", "window_scores", table)
    print(f"\nRule's pick: TRAIN_WINDOW = {pick}")


if __name__ == "__main__":
    main()
