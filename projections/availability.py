"""How many of the team's remaining games a player will play, and what that does to season totals.

A logistic regression per position group gives the expected share of remaining games, with
each game left counted as one trial, played or missed. Ranges need more than an expected
value, so they replay past players in the same position: see `totals`. The candidates this
was chosen from, and its test, are in docs/model-spec-games-played-v1.md.
"""

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from projections import config


def games_left_bucket(remaining: pd.Series) -> pd.Series:
    out = pd.Series(len(config.REMAINING_BUCKETS) - 1, index=remaining.index)
    for i, (lo, hi) in enumerate(config.REMAINING_BUCKETS):
        out[(remaining >= lo) & (remaining <= hi)] = i
    return out


def share_played(rows: pd.DataFrame) -> pd.Series:
    """Capped at 1: a traded player can fit in one more game than the new team has left."""
    return (rows["ros_games"] / rows["team_games_remaining"]).clip(upper=1.0)


def fit_share(train: pd.DataFrame, cols: list[str]):
    """Returns a function from snapshots to the expected share of remaining games."""
    left = train["team_games_remaining"].to_numpy()
    played = share_played(train).to_numpy() * left
    if (played == left).all() or (played == 0).all():  # one outcome only: nothing to fit
        return lambda rows: np.full(len(rows), played.sum() / left.sum())
    X = np.vstack([train[cols], train[cols]])
    y = np.repeat([1, 0], len(train))
    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
    model.fit(X, y, logisticregression__sample_weight=np.concatenate([played, left - played]))
    return lambda rows: model.predict_proba(rows[cols].to_numpy())[:, 1]


def season_folds(train: pd.DataFrame) -> list:
    n = min(5, train["season"].nunique())
    return list(GroupKFold(n_splits=n).split(train, groups=train["season"]))


def expect_share(train: pd.DataFrame, test: pd.DataFrame, cols: list[str] | None = None,
                 fit=fit_share) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Both frames with `expected_share`. A training row's comes from the other folds' seasons,
    so past players are matched on an estimate made the way the test row's was."""
    cols = cols or config.GAMES_FEATURES
    oof = np.empty(len(train))
    for tr, va in season_folds(train):
        oof[va] = fit(train.iloc[tr], cols)(train.iloc[va])
    return (train.assign(expected_share=oof),
            test.assign(expected_share=fit(train, cols)(test)))


def _share_bucket(share: pd.Series) -> np.ndarray:
    return np.digitize(share, config.SHARE_CUTS)


def cells(train: pd.DataFrame, test: pd.DataFrame):
    """Pairs of positions: test rows, and the past players each is compared with."""
    left_tr, left_te = (games_left_bucket(d["team_games_remaining"]).to_numpy() for d in (train, test))
    share_tr, share_te = _share_bucket(train["expected_share"]), _share_bucket(test["expected_share"])
    for b, s in sorted(set(zip(left_te, share_te))):
        donors = np.flatnonzero((left_tr == b) & (share_tr == s))
        if len(donors) < config.MIN_DONORS:
            donors = np.flatnonzero(left_tr == b)
        if len(donors) == 0:  # only in tiny samples, such as the tests'
            donors = np.arange(len(train))
        yield np.flatnonzero((left_te == b) & (share_te == s)), donors


def narrowest(values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The narrowest range holding 80% of each row. Percentiles hold too many when a large part
    of the row is one value, as it is when many past players never played again."""
    v = np.sort(values, axis=1)
    k = int(np.ceil(config.INTERVAL_LEVEL * v.shape[1])) - 1
    width = v[:, k:] - v[:, :v.shape[1] - k]
    i, rows = width.argmin(axis=1), np.arange(len(v))
    return v[rows, i], v[rows, i + k]


def replay(train: pd.DataFrame, miss: pd.Series, test: pd.DataFrame, rate: np.ndarray,
           pick=narrowest) -> tuple[np.ndarray, np.ndarray]:
    """80% range for what a player adds from here on.

    Each past player in the same position supplies a share of games played and a per-game
    miss (`miss`, out-of-fold; absent for one who never played again, when it can't matter).
    Replaying both on this player gives one possible finish; the range covers 80% of them.
    """
    share = share_played(train).to_numpy()
    miss = miss.reindex(train.index).fillna(0.0).to_numpy()
    left = test["team_games_remaining"].to_numpy()
    lo, hi = np.empty(len(test)), np.empty(len(test))
    for rows, donors in cells(train, test):
        added = left[rows, None] * share[donors] * (rate[rows, None] + miss[donors])
        lo[rows], hi[rows] = pick(added)
    return lo, hi
