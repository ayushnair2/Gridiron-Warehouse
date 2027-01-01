"""Pregame home-win probabilities. The full specification is docs/model-spec-games-v1.md.

Each team gets an offence, a defence and a points rating from the games before the week in
question, and a logistic regression turns two teams' ratings, home field and rest into a
probability. The betting line is only ever a baseline here, never an input to the model.
"""

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

from projections.load import TEAM_CODE_MAP

MODEL_VERSION = "game-logit-v1"
FEATURES = ["offence", "defence", "points", "home_field", "rest"]
SETTINGS = [(k, carry) for k in (2, 4, 8, 16, 32) for carry in (0.25, 0.5, 0.75, 1.0)]
FIRST_TRAIN_SEASON, FIRST_TEST_SEASON = 2000, 2016
MAX_REST = 7
RESAMPLES, SEED = 10_000, 2026
FAVOURITE_BINS = [0.5, 0.6, 0.7, 0.8, 1.0]


# --- ratings and features ----------------------------------------------------------------

def prepare(schedules: pd.DataFrame, team_games: pd.DataFrame) -> pd.DataFrame:
    """One row per game with current team codes, the result, and each offence's EPA per play."""
    g = schedules.sort_values(["season", "week", "game_id"]).reset_index(drop=True)
    g[["home_team", "away_team"]] = g[["home_team", "away_team"]].replace(TEAM_CODE_MAP)
    epa = (team_games["total_epa"] / team_games["plays"]).set_axis(
        pd.MultiIndex.from_frame(team_games[["game_id", "team"]]))
    for side in ("home", "away"):
        g[f"{side}_epa"] = epa.reindex(pd.MultiIndex.from_frame(g[["game_id", f"{side}_team"]])).to_numpy()
    margin = g["home_score"] - g["away_score"]
    g["played"] = margin.notna()
    g["home_won"] = np.sign(margin) / 2 + 0.5  # a tie is 0.5, an unplayed game missing
    g["home_field"] = (g["location"] != "Neutral").astype(float)
    g["rest"] = (g["home_rest"].astype(float) - g["away_rest"].astype(float)).clip(-MAX_REST, MAX_REST)
    return g


def solve(team, opponent, value, start: np.ndarray, k: float) -> np.ndarray:
    """Offence ratings then defence ratings from value = average + offence - defence, pulled
    toward `start` as if it were k games of evidence."""
    known = ~np.isnan(value)
    if not known.any():
        return start
    n, rows = len(start) // 2, np.arange(known.sum())
    x = np.zeros((known.sum(), 2 * n))
    x[rows, team[known]] = 1
    x[rows, n + opponent[known]] = -1
    y = value[known] - value[known].mean()
    return np.linalg.solve(x.T @ x + k * np.eye(2 * n), x.T @ y + k * start)


def features(g: pd.DataFrame, k: float, carry: float) -> pd.DataFrame:
    """The five features of every game, from that season's earlier weeks and last season's ratings."""
    teams = pd.Index(sorted(set(g["home_team"]) | set(g["away_team"])))
    n = len(teams)
    home, away = teams.get_indexer(g["home_team"]), teams.get_indexer(g["away_team"])
    out = g[["home_field", "rest"]].copy()
    ratings = np.zeros((len(g), 3))
    start = {"epa": np.zeros(2 * n), "score": np.zeros(2 * n)}
    for _, s in g.groupby("season"):
        def rate(rows):
            h, a = home[rows.index], away[rows.index]
            return {m: solve(np.r_[h, a], np.r_[a, h], np.r_[rows[f"home_{m}"], rows[f"away_{m}"]].astype(float), start[m], k)
                    for m in start}
        done = s[s["played"]]
        for week, games in s.groupby("week"):
            r = rate(done[done["week"] < week])
            h, a = home[games.index], away[games.index]
            net = r["score"][:n] + r["score"][n:]
            ratings[games.index] = np.c_[r["epa"][h] - r["epa"][a], r["epa"][n + h] - r["epa"][n + a], net[h] - net[a]]
        start = {m: carry * v for m, v in rate(done).items()}
    out[["offence", "defence", "points"]] = ratings
    return out[FEATURES]


# --- the model ---------------------------------------------------------------------------

class GameModel:
    """No intercept and no centring, so equal teams at a neutral site get exactly 50%."""

    def fit(self, x: pd.DataFrame, home_won: pd.Series) -> "GameModel":
        self.scale = x.std(ddof=0).replace(0, 1.0)
        self.coef = LogisticRegression(alpha=1.0, fit_intercept=False).fit(
            (x / self.scale).to_numpy(), home_won.astype(int)).coef_[0]
        return self

    def pushes(self, x: pd.DataFrame) -> pd.DataFrame:
        """Each feature's part of the log-odds; they add up to the estimate."""
        return x / self.scale * self.coef

    def predict(self, x: pd.DataFrame) -> np.ndarray:
        return _sigmoid(self.pushes(x).sum(axis=1).to_numpy())


def _sigmoid(z):
    return 1 / (1 + np.exp(-z))


def log_loss(p, won) -> np.ndarray:
    p = np.clip(p, 1e-12, 1 - 1e-12)
    return -(won * np.log(p) + (1 - won) * np.log(1 - p))


def build(schedules: pd.DataFrame, team_games: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """The games, and their features under every candidate setting."""
    g = prepare(schedules, team_games)
    return g, {s: features(g, *s) for s in SETTINGS}


def completed_seasons(g: pd.DataFrame) -> list[int]:
    return sorted(int(s) for s in g.loc[(g["game_type"] == "SB") & g["played"], "season"].unique())


def fit(g: pd.DataFrame, sets: dict, seasons: list[int]) -> tuple[GameModel, tuple]:
    """The setting with the lowest leave-one-season-out log loss in `seasons`, refitted on all of them."""
    use = g["season"].isin(seasons) & g["home_won"].isin([0, 1])
    won, season = g.loc[use, "home_won"], g.loc[use, "season"]

    def loss(setting):
        x = sets[setting][use]
        return np.mean([log_loss(GameModel().fit(x[season != s], won[season != s]).predict(x[season == s]),
                                 won[season == s]).mean() for s in seasons])
    best = min(sets, key=loss)
    return GameModel().fit(sets[best][use], won), best


# --- the games to come -------------------------------------------------------------------

def snapshot_key(schedules: pd.DataFrame) -> tuple[int, int]:
    """(newest season, its last fully played week, playoffs included; 0 before the first)."""
    season = int(schedules["season"].max())
    s = schedules[schedules["season"] == season]
    played = s["home_score"].notna().groupby(s["week"]).all()
    return season, int(max(played[played].index, default=0))


def predict(g: pd.DataFrame, sets: dict) -> pd.DataFrame:
    """Every unplayed game of the first unfinished week, and of the week after once that one has started."""
    now = g[g["season"] == g["season"].max()]
    ahead = now[~now["played"]]
    if ahead.empty:
        return pd.DataFrame()
    first = ahead["week"].min()
    later = sorted(ahead.loc[ahead["week"] > first, "week"].unique())
    started = now.loc[now["week"] == first, "played"].any()
    ahead = ahead[ahead["week"].isin([first, *(later[:1] if started else [])])]
    model, setting = fit(g, sets, [s for s in completed_seasons(g) if s >= FIRST_TRAIN_SEASON])
    x = sets[setting].loc[ahead.index]
    return pd.concat([
        ahead[["game_id", "week", "home_team", "away_team"]],
        pd.Series(model.predict(x), index=x.index, name="home_win_prob"),
        x.add_prefix("diff_"), model.pushes(x).add_prefix("push_"),
        ahead["week"].map(lambda w: int((~now.loc[now["week"] < w, "played"]).sum())).rename("earlier_unplayed"),
    ], axis=1).reset_index(drop=True)


# --- the test ----------------------------------------------------------------------------

def line_probability(g: pd.DataFrame, train: pd.Series) -> pd.Series:
    """The closing line as a home win probability: moneylines without the bookmaker's margin,
    or the spread through a logistic fit on `train` where they are missing."""
    def implied(m):
        return np.where(m > 0, 100 / (m + 100), -m / (100 - m))
    home, away = implied(g["home_moneyline"].astype(float)), implied(g["away_moneyline"].astype(float))
    use = train & g["home_won"].isin([0, 1]) & g["spread_line"].notna()
    # spread_line is positive when the home team is favoured
    slope = LogisticRegression(alpha=1e-6, fit_intercept=False).fit(
        g.loc[use, ["spread_line"]].to_numpy(dtype=float), g.loc[use, "home_won"].astype(int)).coef_[0, 0]
    has_money = (g["home_moneyline"].notna() & g["away_moneyline"].notna()).to_numpy()
    return pd.Series(np.where(has_money, home / (home + away), _sigmoid(slope * g["spread_line"].astype(float))), index=g.index)


def record_edge(g: pd.DataFrame) -> pd.Series:
    """Home minus away share of wins before the week, a tie counting half; 0 if either hasn't played."""
    out = pd.Series(0.0, index=g.index)
    for _, s in g.groupby("season"):
        done = s[s["played"]]
        long = pd.DataFrame({"team": np.r_[done["home_team"], done["away_team"]], "week": np.r_[done["week"], done["week"]],
                             "won": np.r_[done["home_won"], 1 - done["home_won"]].astype(float)})
        for week, games in s.groupby("week"):
            share = long[long["week"] < week].groupby("team")["won"].mean()
            out[games.index] = (games["home_team"].map(share) - games["away_team"].map(share)).fillna(0.0).round(9)
    return out


def backtest_games(g: pd.DataFrame, sets: dict, first_test: int = FIRST_TEST_SEASON) -> pd.DataFrame:
    """Every played game of the test seasons with each method's probability, trained on earlier seasons only."""
    edge, out, done = record_edge(g), [], completed_seasons(g)
    for season in (s for s in done if s >= first_test):
        earlier = [s for s in done if FIRST_TRAIN_SEASON <= s < season]
        model, (k, carry) = fit(g, sets, earlier)
        train, test = g["season"].isin(earlier), g[(g["season"] == season) & g["played"]]
        won = g.loc[train, "home_won"]
        out.append(test[["game_id", "season", "week", "game_type", "home_won"]].assign(
            k=k, carry=carry, model=model.predict(sets[k, carry].loc[test.index]), home=won[won != 0.5].mean(),
            line=line_probability(g, train)[test.index], record=np.where(edge[test.index] >= 0, 1.0, 0.0)))
    return pd.concat(out, ignore_index=True)


def summarize(games: pd.DataFrame) -> pd.DataFrame:
    """One row per group of games and method. `seasons_*` count the seasons in which the model did
    better than that method; `diff` is the model's log loss minus the method's, with its 95% interval."""
    decided = games[games["home_won"] != 0.5]
    playoffs = decided["game_type"] != "REG"
    groups = {"all": decided, "regular": decided[~playoffs], "playoffs": decided[playoffs]}
    groups |= {str(s): d for s, d in decided.groupby("season")}
    rows = []
    for name, d in groups.items():
        won = d["home_won"].to_numpy()
        losses = {m: log_loss(d[m].to_numpy(), won) for m in ("model", "home", "line")}
        right = {m: ((d[m] >= 0.5) == (won == 1)).astype(float) for m in ("model", "home", "line", "record")}
        for method in right:
            row = {"games_in": name, "method": method, "games": len(d), "seasons": d["season"].nunique(),
                   "picked_right": right[method].mean(),
                   "seasons_more_right": int((right["model"].groupby(d["season"]).sum()
                                              > right[method].groupby(d["season"]).sum()).sum())}
            if method in losses:  # better record is a pick without a probability
                gap = losses["model"] - losses[method]
                row |= {"log_loss": losses[method].mean(), "brier": ((d[method] - won) ** 2).mean(),
                        "seasons_lower_log_loss": int((pd.Series(gap, index=d.index).groupby(d["season"]).mean() < 0).sum())}
                if method != "model":
                    rng = np.random.default_rng(SEED)
                    means = [gap[rng.integers(0, len(gap), len(gap))].mean() for _ in range(RESAMPLES)]
                    row |= {"diff": gap.mean(), "diff_lo": np.quantile(means, 0.025), "diff_hi": np.quantile(means, 0.975)}
            rows.append(row)
    return pd.DataFrame(rows)


def calibration(games: pd.DataFrame) -> pd.DataFrame:
    """How often it happened, by what the model said: tenths of the home probability, and the favoured team's."""
    d = games[games["home_won"] != 0.5]
    home_favoured = d["model"] >= 0.5
    fav = pd.DataFrame({"p": d["model"].where(home_favoured, 1 - d["model"]),
                        "won": d["home_won"].where(home_favoured, 1 - d["home_won"])})
    home = pd.DataFrame({"p": d["model"], "won": d["home_won"]})
    rows = []
    for kind, f, by in (("home", home, pd.qcut(home["p"], 10, labels=False)),
                        ("favourite", fav, pd.cut(fav["p"], FAVOURITE_BINS, labels=False, right=False))):
        for i, b in f.groupby(by):
            low, high = (FAVOURITE_BINS[int(i)], FAVOURITE_BINS[int(i) + 1]) if kind == "favourite" else (b["p"].min(), b["p"].max())
            rows.append({"kind": kind, "low": low, "high": high, "games": len(b), "mean_estimate": b["p"].mean(),
                         "won_share": b["won"].mean()})
    return pd.DataFrame(rows)


def tables(schedules: pd.DataFrame, team_games: pd.DataFrame, with_backtest: bool = True) -> dict[str, pd.DataFrame]:
    """The tables the dashboard reads."""
    g, sets = build(schedules, team_games)
    out = {"GAME_PREDICTIONS": predict(g, sets)}
    if with_backtest:
        tested = backtest_games(g, sets)
        out |= {"GAME_BACKTEST": summarize(tested), "GAME_CALIBRATION": calibration(tested)}
    return out
