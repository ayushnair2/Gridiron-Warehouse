"""Fit, backtest and score the rest-of-season models.

For each position group and target (per-game EPA, yards, TDs) the model is a ridge
regression on standardized features. Every choice that could see the test season
is made inside the training seasons instead:
  - the ridge alpha and the baseline's shrink strength are picked by grouped
    cross-validation over training seasons (folds split by season)
  - the position mean the baseline shrinks toward comes from training seasons
  - the 80% interval is built from out-of-fold training residuals
"""

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, r2_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from projections import config


def _target_col(target: str) -> str:
    return f"ros_{target}_pg"


def _pace_col(target: str) -> str:
    return f"{target}_pg"


def _bucket(remaining: pd.Series) -> pd.Series:
    out = pd.Series(len(config.REMAINING_BUCKETS) - 1, index=remaining.index)
    for i, (lo, hi) in enumerate(config.REMAINING_BUCKETS):
        out[(remaining >= lo) & (remaining <= hi)] = i
    return out


def _ridge(alpha: float):
    return make_pipeline(StandardScaler(), Ridge(alpha=alpha))


def _shrunk(pace: pd.Series, games: pd.Series, mean: float, strength: float) -> pd.Series:
    return (games * pace + strength * mean) / (games + strength)


def _folds(train: pd.DataFrame):
    seasons = train["season"]
    n = min(5, seasons.nunique())
    return list(GroupKFold(n_splits=n).split(train, groups=seasons))


def _training(data: pd.DataFrame, season: int, window: int | None) -> pd.DataFrame:
    """Rows from the `window` seasons before `season`; None = every earlier season."""
    first = -np.inf if window is None else season - window
    return data[(data["season"] < season) & (data["season"] >= first)]


def _tune(train: pd.DataFrame, target: str) -> dict:
    """Pick alpha and shrink strength by grouped CV; also return OOF residuals."""
    y = train[_target_col(target)].to_numpy()
    X = train[config.FEATURES].to_numpy()
    folds = _folds(train)

    # scaling doesn't depend on alpha, so each fold is scaled once
    scaled = []
    for tr, va in folds:
        scaler = StandardScaler().fit(X[tr])
        scaled.append((scaler.transform(X[tr]), y[tr], scaler.transform(X[va]), va))

    best_alpha, best_mae, best_oof = None, np.inf, None
    for alpha in config.RIDGE_ALPHAS:
        oof = np.empty_like(y)
        for X_tr, y_tr, X_va, va in scaled:
            oof[va] = Ridge(alpha=alpha).fit(X_tr, y_tr).predict(X_va)
        mae = mean_absolute_error(y, oof)
        if mae < best_mae:
            best_alpha, best_mae, best_oof = alpha, mae, oof

    pace = train[_pace_col(target)]
    games = train["games_to_date"]
    best_k, best_k_mae = None, np.inf
    for k in config.SHRINK_STRENGTHS:
        pred = np.empty_like(y)
        for tr, va in folds:
            mean = y[tr].mean()
            pred[va] = _shrunk(pace.iloc[va], games.iloc[va], mean, k)
        mae = mean_absolute_error(y, pred)
        if mae < best_k_mae:
            best_k, best_k_mae = k, mae

    return {"alpha": best_alpha, "shrink": best_k, "oof_resid": y - best_oof}


def _interval_quantiles(train: pd.DataFrame, resid: np.ndarray) -> dict:
    tail = (1 - config.INTERVAL_LEVEL) / 2
    buckets = _bucket(train["team_games_remaining"]).to_numpy()
    q = {}
    for b in range(len(config.REMAINING_BUCKETS)):
        r = resid[buckets == b]
        r = r if len(r) >= 30 else resid  # too few to trust; fall back to all
        q[b] = (np.quantile(r, tail), np.quantile(r, 1 - tail))
    return q


def fit_predict(train: pd.DataFrame, test: pd.DataFrame, target: str) -> pd.DataFrame:
    """Train on `train`, predict `test`. Returns model, baselines and interval."""
    tuned = _tune(train, target)
    y = train[_target_col(target)].to_numpy()
    model = _ridge(tuned["alpha"]).fit(train[config.FEATURES].to_numpy(), y)
    pred = model.predict(test[config.FEATURES].to_numpy())

    q = _interval_quantiles(train, tuned["oof_resid"])
    b = _bucket(test["team_games_remaining"]).to_numpy()
    lo = pred + np.array([q[i][0] for i in b])
    hi = pred + np.array([q[i][1] for i in b])

    out = pd.DataFrame(index=test.index)
    out["pred"] = pred
    out["lo"] = lo
    out["hi"] = hi
    out["pace"] = test[_pace_col(target)]
    out["shrunk"] = _shrunk(test[_pace_col(target)], test["games_to_date"], y.mean(), tuned["shrink"])
    out["alpha"] = tuned["alpha"]
    out["shrink"] = tuned["shrink"]
    return out


def labeled(snaps: pd.DataFrame, completed_seasons) -> pd.DataFrame:
    """Rows usable for training or evaluation: a completed season and >=1 future game."""
    keep = snaps["season"].isin(completed_seasons) & (snaps["ros_games"] >= 1)
    return snaps[keep]


def backtest(snaps: pd.DataFrame, test_seasons, completed_seasons,
             window: int | None = config.TRAIN_WINDOW) -> pd.DataFrame:
    """Train on the `window` seasons before S, test on S, for every S. One row per prediction."""
    data = labeled(snaps, completed_seasons)
    frames = []
    for group in config.POSITION_GROUPS:
        g = data[data["group"] == group]
        for season in test_seasons:
            train, test = _training(g, season, window), g[g["season"] == season]
            if train["season"].nunique() < 2 or test.empty:
                continue
            for target in config.TARGETS:
                out = fit_predict(train, test, target)
                out["actual"] = test[_target_col(target)]
                out["target"] = target
                out["group"] = group
                out["season"] = season
                out["week"] = test["week"]
                out["ros_games"] = test["ros_games"]
                out["team_games_remaining"] = test["team_games_remaining"]
                frames.append(out)
    return pd.concat(frames)


def summarize(preds: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (group, target), p in preds.groupby(["group", "target"]):
        row = {"group": group, "target": target, "n": len(p),
               "seasons": f"{p.season.min()}-{p.season.max()}"}
        for name in ["pred", "pace", "shrunk"]:
            row[f"mae_{name}"] = mean_absolute_error(p["actual"], p[name])
            row[f"r2_{name}"] = r2_score(p["actual"], p[name])
        row["coverage_80"] = ((p["actual"] >= p["lo"]) & (p["actual"] <= p["hi"])).mean()
        rows.append(row)
    return pd.DataFrame(rows)


def summarize_by_season(preds: pd.DataFrame) -> pd.DataFrame:
    """How many test seasons the model beats each baseline on MAE."""
    rows = []
    for (group, target), p in preds.groupby(["group", "target"]):
        per = p.groupby("season").apply(lambda s: pd.Series({
            "model": mean_absolute_error(s["actual"], s["pred"]),
            "pace": mean_absolute_error(s["actual"], s["pace"]),
            "shrunk": mean_absolute_error(s["actual"], s["shrunk"]),
        }), include_groups=False)
        rows.append({"group": group, "target": target, "seasons": len(per),
                     "beats_pace": int((per["model"] < per["pace"]).sum()),
                     "beats_shrunk": int((per["model"] < per["shrunk"]).sum())})
    return pd.DataFrame(rows)


def summarize_totals(preds: pd.DataFrame, snaps: pd.DataFrame) -> pd.DataFrame:
    """Season-total error, where the projection assumes every remaining game is played.

    The actual total only counts games the player really played after the snapshot,
    so injuries and benchings show up here as over-projection.
    """
    cols = [f"total_{t}" for t in config.TARGETS]
    rows = []
    for (group, target), p in preds.groupby(["group", "target"]):
        m = p.join(snaps[cols])  # preds keep the snapshot index
        done = m[f"total_{target}"]
        actual = done + m["actual"] * m["ros_games"]
        left = m["team_games_remaining"]
        row = {"group": group, "target": target, "n": len(m)}
        for name in ["pred", "pace", "shrunk"]:
            row[f"mae_{name}"] = mean_absolute_error(actual, done + m[name] * left)
        lo, hi = done + m["lo"] * left, done + m["hi"] * left
        row["coverage_80"] = ((actual >= lo) & (actual <= hi)).mean()
        row["missed_games_share"] = (m["ros_games"] < left).mean()
        rows.append(row)
    return pd.DataFrame(rows)


def fit_current(snaps: pd.DataFrame, completed_seasons, season: int, week: int,
                window: int | None = config.TRAIN_WINDOW) -> pd.DataFrame:
    """Project the in-progress season from its as-of-week snapshot."""
    data = _training(labeled(snaps, completed_seasons), season, window)
    live = snaps[(snaps["season"] == season) & (snaps["week"] == week)]
    frames = []
    for group in config.POSITION_GROUPS:
        train, test = data[data["group"] == group], live[live["group"] == group]
        if test.empty:
            continue
        cols = {}
        for target in config.TARGETS:
            out = fit_predict(train, test, target)
            cols[f"proj_{target}_pg"] = out["pred"]
            cols[f"proj_{target}_pg_lo"] = out["lo"]
            cols[f"proj_{target}_pg_hi"] = out["hi"]
        frames.append(test.join(pd.DataFrame(cols)))
    proj = pd.concat(frames)
    # season totals assume the player plays every remaining team game
    for target in config.TARGETS:
        done = proj[f"total_{target}"]
        left = proj["team_games_remaining"]
        proj[f"proj_{target}_total"] = done + proj[f"proj_{target}_pg"] * left
        proj[f"proj_{target}_total_lo"] = done + proj[f"proj_{target}_pg_lo"] * left
        proj[f"proj_{target}_total_hi"] = done + proj[f"proj_{target}_pg_hi"] * left
    return proj
