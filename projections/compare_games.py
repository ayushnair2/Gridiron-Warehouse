"""The comparisons in docs/model-spec-games-played-v1.md, each run once for its report.

    PROJECTIONS_DATA_DIR=<inputs> uv run python -m projections.compare_games --stage choose --out <dir>
    PROJECTIONS_DATA_DIR=<inputs> uv run python -m projections.compare_games --stage test --out <dir>

  choose  the games model and the range design, on 2009-2015
  test    expected games and season totals, before and after, on 2016-2025
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

from projections import availability as av
from projections import config, load, run, train

VALIDATION_SEASONS = range(2009, 2016)
ROLE = ["dropbacks_pg", "carries_pg", "targets_pg", "epa_per_play"]
SMALL = ["missed_1", "missed_2", "missed_3plus", "share_to_date", "prior_share", "has_prior",
         "week", "team_games_remaining"]
GAMES_TIE = 0.002
COVERAGE_TIE = 0.005
RANGES = ["residual", "replay middle", "replay narrowest"]


def table_share(rows: pd.DataFrame, _cols=None):
    def key(d):
        missed = (d["missed_1"] + 2 * d["missed_2"] + 3 * d["missed_3plus"]).rename("missed")
        return pd.MultiIndex.from_arrays([missed, av.games_left_bucket(d["team_games_remaining"])])
    share = av.share_played(rows)
    means = share.groupby(key(rows)).mean()
    return lambda d: means.reindex(key(d)).fillna(share.mean()).to_numpy()


GAMES_MODELS = {"table": (SMALL, table_share), "logistic small": (SMALL, av.fit_share),
                "logistic role": (SMALL + ROLE, av.fit_share)}


def middle(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    tail = (1 - config.INTERVAL_LEVEL) / 2
    lo, hi = np.quantile(values, [tail, 1 - tail], axis=1)
    return lo, hi


def games_errors(preds: pd.DataFrame, names: list[str]) -> pd.DataFrame:
    """Error of each column of expected games, per position group."""
    rows = []
    for group, p in preds.groupby("group"):
        for name in names:
            miss = p[name] - p["actual"]
            rows.append({"group": group, "model": name, "n": len(p), "mae": miss.abs().mean(),
                         "rmse": np.sqrt((miss ** 2).mean()), "bias": miss.mean()})
    return pd.DataFrame(rows)


def pick_games(errors: pd.DataFrame) -> tuple[str, dict]:
    """Lowest RMSE relative to every game being played; the simplest of those tied with it."""
    rmse = errors.pivot(index="group", columns="model", values="rmse")
    scores = rmse.div(rmse["every game"], axis=0).mean()[list(GAMES_MODELS)].to_dict()
    best = min(scores.values())
    return next(m for m in GAMES_MODELS if scores[m] <= best + GAMES_TIE), scores


def pick_range(table: pd.DataFrame) -> tuple[str, pd.DataFrame]:
    """Coverage nearest 80% over the cells; the narrowest of those tied with it."""
    scores = table.assign(gap=(table["coverage"] - config.INTERVAL_LEVEL).abs()).groupby("design")[["gap", "width_ratio"]].mean()
    tied = scores[scores["gap"] <= scores["gap"].min() + COVERAGE_TIE]
    return tied["width_ratio"].idxmin(), scores


def total_misses(rows: pd.DataFrame, target: str, alpha: float) -> np.ndarray:
    """Out-of-fold miss in total per remaining team game, players who never played again included."""
    X, played = rows[config.FEATURES].to_numpy(), (rows["ros_games"] >= 1).to_numpy()
    y, rate = rows[f"ros_{target}_pg"].to_numpy(), np.empty(len(rows))
    for tr, va in av.season_folds(rows):
        tr = tr[played[tr]]
        scaler = StandardScaler().fit(X[tr])
        rate[va] = Ridge(alpha=alpha).fit(scaler.transform(X[tr]), y[tr]).predict(scaler.transform(X[va]))
    added = np.nan_to_num(y) * rows["ros_games"] / rows["team_games_remaining"]
    return (added - rate * rows["expected_share"]).to_numpy()


def _splits(snaps: pd.DataFrame, completed: list[int], seasons):
    data = train.finished(snaps, completed)
    for group in config.POSITION_GROUPS:
        g = data[data["group"] == group]
        for season in seasons:
            yield group, season, g[g["season"] < season], g[g["season"] == season]


def choose_games(snaps: pd.DataFrame, completed: list[int]) -> tuple[pd.DataFrame, str, dict]:
    frames = []
    for group, season, tr, te in _splits(snaps, completed, VALIDATION_SEASONS):
        left = te["team_games_remaining"]
        out = pd.DataFrame({"group": group, "season": season, "actual": te["ros_games"], "every game": left})
        for name, (cols, fit) in GAMES_MODELS.items():
            out[name] = left * fit(tr, cols)(te)
        frames.append(out)
    errors = games_errors(pd.concat(frames), ["every game", *GAMES_MODELS])
    return errors, *pick_games(errors)


def choose_range(snaps: pd.DataFrame, completed: list[int], games_model: str) -> tuple[pd.DataFrame, str, pd.DataFrame]:
    cols, fit = GAMES_MODELS[games_model]
    frames = []
    for group, season, tr, te in _splits(snaps, completed, VALIDATION_SEASONS):
        tr, te = av.expect_share(tr, te, cols, fit)
        again, left = tr[tr["ros_games"] >= 1], te["team_games_remaining"].to_numpy()
        for target in config.TARGETS:
            tuned = train._tune(again, target)
            y = again[f"ros_{target}_pg"].to_numpy()
            rate = train._ridge(tuned["alpha"]).fit(again[config.FEATURES].to_numpy(), y).predict(te[config.FEATURES].to_numpy())
            point = rate * left * te["expected_share"].to_numpy()
            miss = pd.Series(tuned["oof_resid"], index=again.index)
            q = train._interval_quantiles(again, tuned["oof_resid"])
            before = np.array([q[b][1] - q[b][0] for b in av.games_left_bucket(te["team_games_remaining"])]) * left
            per_game = total_misses(tr, target, tuned["alpha"])
            residual = np.empty(len(te)), np.empty(len(te))
            for rows, donors in av.cells(tr, te):
                a, b = middle(per_game[None, donors])
                residual[0][rows], residual[1][rows] = point[rows] + left[rows] * a, point[rows] + left[rows] * b
            actual = (te[f"ros_{target}_pg"].fillna(0) * te["ros_games"]).to_numpy()
            for name, (lo, hi) in zip(RANGES, [residual, av.replay(tr, miss, te, rate, middle),
                                                  av.replay(tr, miss, te, rate, av.narrowest)]):
                lo, hi = np.minimum(lo, point), np.maximum(hi, point)
                frames.append(pd.DataFrame({
                    "group": group, "target": target, "left": av.games_left_bucket(te["team_games_remaining"]).to_numpy(),
                    "design": name, "held": (actual >= lo - 1e-9) & (actual <= hi + 1e-9), "width": hi - lo, "before": before}))
        print(f"  {group} {season} done", flush=True)
    d = pd.concat(frames).groupby(["group", "target", "left", "design"]).agg(
        coverage=("held", "mean"), width=("width", "mean"), before=("before", "mean"), n=("held", "size")).reset_index()
    d["width_ratio"] = d["width"] / d["before"]
    return d, *pick_range(d)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--stage", choices=["choose", "test"], required=True)
    p.add_argument("--out", required=True)
    args = p.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    result = run.build(load.load_all())
    snaps, completed = result["snapshots"], result["completed"]
    if args.stage == "choose":
        errors, games_model, scores = choose_games(snaps, completed)
        print(errors.round(4).to_string(index=False), "\n", scores, "\npicked:", games_model, flush=True)
        table, design, scores = choose_range(snaps, completed, games_model)
        print(table.round(4).to_string(index=False), "\n", scores.round(4).to_string(), "\npicked:", design)
        errors.to_csv(out / "choose_games.csv", index=False)
        table.to_csv(out / "choose_range.csv", index=False)
        return
    for name, df in run.backtest(snaps, completed).items():
        df.to_parquet(out / f"{name}.parquet")
        if name != "backtest_preds":
            print(f"\n{name}\n{df.round(4).T.to_string()}", flush=True)


if __name__ == "__main__":
    main()
