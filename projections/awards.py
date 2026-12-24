"""Award-race models: AP MVP, Offensive Player of the Year, Offensive Rookie of the Year.

One candidate row per player, season and award. A regularized logistic regression
per award scores each candidate; scores are then normalized to sum to 1 within the
award and season, so every race is a probability distribution over its field.

Only 12 seasons and 12 winners per award exist, so the feature set is kept small:
  epa_z, yards_z, tds_z   season production, standardized within season and
                          position group (raw yards aren't comparable QB vs RB)
  win_pct                 team regular-season record
  is_qb, is_rb            position (WR/TE is the reference); OPOY and OROY only
  is_rookie               MVP and OPOY only; constant inside the rookie award

The MVP field is quarterbacks only. Every 2014-2025 MVP was a QB, so the data can't
estimate a non-QB's chance: with position as a feature, that chance was set by the
penalty strength and by extrapolating within-position z-scores (a receiver far ahead
of other receivers scored like a QB far ahead of other QBs). Excluding non-QBs states
the assumption instead of hiding it in a coefficient.
"""

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.preprocessing import StandardScaler

from projections import features

AWARDS = ["MVP", "OPOY", "OROY"]

# season volume a candidate needs; every 2014-2025 winner clears these comfortably
POOL_FLOORS = {
    "veteran": {"QB": ("dropbacks", 200), "RB": ("touches", 150), "WRTE": ("targets", 70)},
    "rookie": {"QB": ("dropbacks", 150), "RB": ("touches", 100), "WRTE": ("targets", 50)},
}

C_GRID = [0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0]
EPS = 1e-12


# positions eligible for each award's field; see the module docstring for MVP
FIELD_GROUPS = {"MVP": {"QB"}, "OPOY": {"QB", "RB", "WRTE"}, "OROY": {"QB", "RB", "WRTE"}}


def features_for(award: str) -> list[str]:
    cols = ["epa_z", "yards_z", "tds_z", "win_pct"]
    if award != "MVP":
        cols += ["is_qb", "is_rb"]
    if award != "OROY":
        cols += ["is_rookie"]
    return cols


def team_records(schedules: pd.DataFrame, through_week: dict | None = None) -> pd.DataFrame:
    """Regular-season win percentage per team and season (ties count half).

    `through_week` limits a season to games up to that week, for races in progress.
    """
    reg = schedules[(schedules["game_type"] == "REG") & schedules["home_score"].notna()].copy()
    if through_week:
        cap = reg["season"].map(through_week)
        reg = reg[cap.isna() | (reg["week"] <= cap)]
    home = reg[["season", "home_team", "home_score", "away_score"]].set_axis(["season", "team", "pf", "pa"], axis=1)
    away = reg[["season", "away_team", "away_score", "home_score"]].set_axis(["season", "team", "pf", "pa"], axis=1)
    g = pd.concat([home, away])
    g["w"] = (g["pf"] > g["pa"]) + 0.5 * (g["pf"] == g["pa"])
    rec = g.groupby(["season", "team"]).agg(wins=("w", "sum"), games=("w", "size")).reset_index()
    rec["win_pct"] = rec["wins"] / rec["games"]
    return rec[["season", "team", "win_pct"]]


def season_stats(player_games: pd.DataFrame) -> pd.DataFrame:
    """Full regular-season totals per player-season, with the player's main team."""
    g = features.add_totals(player_games)
    s = g.groupby(["player_id", "season"]).agg(
        epa=("epa", "sum"), yards=("yards", "sum"), tds=("tds", "sum"),
        dropbacks=("dropbacks", "sum"), carries=("carries", "sum"),
        targets=("targets", "sum"), games=("week", "nunique"),
    ).reset_index()
    # main team = most games; a traded player with equal games for two teams goes to
    # the one the player finished with. A plain mode broke that tie by input row order, which
    # changed 22 players' win percentage depending on how Snowflake returned rows.
    per_team = g.groupby(["player_id", "season", "team"]).agg(n=("week", "size"), last=("week", "max")).reset_index()
    team = per_team.sort_values(["player_id", "season", "n", "last", "team"],
                                ascending=[True, True, False, False, True])
    team = team.drop_duplicates(["player_id", "season"])[["player_id", "season", "team"]]
    s = s.merge(team, on=["player_id", "season"])
    s["touches"] = s["carries"] + s["targets"]
    return s


def attach_context(stats: pd.DataFrame, rosters: pd.DataFrame, records: pd.DataFrame) -> pd.DataFrame:
    grp = features.position_groups(rosters)
    rook = rosters[["player_id", "season", "rookie_year", "full_name"]].rename(columns={"full_name": "player_name"})
    out = stats.merge(grp[["player_id", "season", "group", "position"]], on=["player_id", "season"])
    out = out.merge(rook, on=["player_id", "season"], how="left")
    out["is_rookie"] = (out["rookie_year"] == out["season"]).astype(int)
    out = out.merge(records, on=["season", "team"], how="left")
    out["win_pct"] = out["win_pct"].fillna(0.5)
    return out


def candidates(players: pd.DataFrame, award: str) -> pd.DataFrame:
    """Filter to the award's field and build its features."""
    p = players.copy()
    if award == "OROY":
        p = p[p["is_rookie"] == 1]
    floors = POOL_FLOORS["rookie" if award == "OROY" else "veteran"]
    keep = pd.Series(False, index=p.index)
    for grp, (col, floor) in floors.items():
        if grp in FIELD_GROUPS[award]:
            keep |= (p["group"] == grp) & (p[col] >= floor)
    p = p[keep].copy()
    for c in ["epa", "yards", "tds"]:
        grouped = p.groupby(["season", "group"])[c]
        sd = grouped.transform("std").replace(0, np.nan)
        p[f"{c}_z"] = ((p[c] - grouped.transform("mean")) / sd).fillna(0.0)
    p["is_qb"] = (p["group"] == "QB").astype(int)
    p["is_rb"] = (p["group"] == "RB").astype(int)
    p["award"] = award
    # fixed row order: the solver's result shouldn't depend on how inputs arrived
    return p.sort_values(["season", "player_id"]).reset_index(drop=True)


def _normalize(df: pd.DataFrame, raw: np.ndarray) -> np.ndarray:
    s = pd.Series(raw, index=df.index)
    return (s / s.groupby(df["season"]).transform("sum")).to_numpy()


class AwardModel:
    def __init__(self, award: str, C: float):
        self.award, self.C = award, C
        self.cols = features_for(award)
        self.scaler = StandardScaler()
        # sklearn 1.10 renamed C to alpha = 1/C; C stays the tuning knob in this module
        self.clf = LogisticRegression(alpha=1.0 / C, max_iter=2000)

    def fit(self, df: pd.DataFrame):
        X = self.scaler.fit_transform(df[self.cols].to_numpy(dtype=float))
        self.clf.fit(X, df["won"].to_numpy())
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        X = self.scaler.transform(df[self.cols].to_numpy(dtype=float))
        return _normalize(df, self.clf.predict_proba(X)[:, 1])

    def contributions(self, df: pd.DataFrame) -> pd.DataFrame:
        """Each feature's push on a candidate's log-odds, relative to an average candidate."""
        X = self.scaler.transform(df[self.cols].to_numpy(dtype=float))
        return pd.DataFrame(X * self.clf.coef_[0], columns=self.cols, index=df.index)


def winner_logloss(df: pd.DataFrame, prob: np.ndarray) -> pd.Series:
    """-log p(winner), one value per season."""
    p = pd.Series(prob, index=df.index)
    return -np.log(p[df["won"] == 1].clip(lower=EPS)).groupby(df.loc[df["won"] == 1, "season"]).sum()


def choose_C(df: pd.DataFrame, award: str) -> float:
    """Leave-one-season-out inside the given seasons; lowest mean winner log loss."""
    seasons = sorted(df["season"].unique())
    best, best_loss = C_GRID[0], np.inf
    for C in C_GRID:
        losses = []
        for s in seasons:
            tr, va = df[df["season"] != s], df[df["season"] == s]
            if tr["won"].sum() == 0 or va["won"].sum() == 0:
                continue
            prob = AwardModel(award, C).fit(tr).predict(va)
            losses.append(winner_logloss(va, prob).mean())
        if losses and np.mean(losses) < best_loss:
            best, best_loss = C, np.mean(losses)
    return best


def epa_baseline(train: pd.DataFrame, test: pd.DataFrame) -> np.ndarray:
    """Softmax over raw-EPA z-scores within the field, temperature fit on `train`."""
    def z(d):
        g = d.groupby("season")["epa"]
        return ((d["epa"] - g.transform("mean")) / g.transform("std")).fillna(0.0)

    def probs(d, beta):
        e = np.exp(beta * z(d))
        return (e / e.groupby(d["season"]).transform("sum")).to_numpy()

    betas = np.linspace(0.0, 6.0, 61)
    losses = [winner_logloss(train, probs(train, b)).mean() for b in betas]
    return probs(test, betas[int(np.argmin(losses))])


def _rank_of_winner(df: pd.DataFrame, score: np.ndarray) -> pd.Series:
    s = pd.Series(score, index=df.index)
    rank = s.groupby(df["season"]).rank(ascending=False, method="min")
    return rank[df["won"] == 1].groupby(df.loc[df["won"] == 1, "season"]).min()


def label(field: pd.DataFrame, winners: pd.DataFrame, award: str) -> pd.DataFrame:
    w = winners[winners["award"] == award][["season", "player_id"]].assign(won=1)
    out = field.merge(w, on=["season", "player_id"], how="left")
    out["won"] = out["won"].fillna(0).astype(int)
    return out


def validate(players: pd.DataFrame, winners: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Leave one season out; C is chosen inside the remaining seasons each time."""
    rows, models = [], {}
    for award in AWARDS:
        field = label(candidates(players, award), winners, award)
        for season in sorted(winners["season"].unique()):
            train, test = field[field["season"] != season], field[field["season"] == season]
            C = choose_C(train, award)
            model = AwardModel(award, C).fit(train)
            models[(award, season)] = model
            prob = model.predict(test)
            base = epa_baseline(train, test)
            in_field = bool(test["won"].sum())
            rows.append({
                "award": award, "season": season, "C": C, "field_size": len(test),
                "winner_in_field": in_field,
                "p_winner": float(prob[test["won"].to_numpy() == 1].sum()) if in_field else 0.0,
                "rank_model": float(_rank_of_winner(test, prob).iloc[0]) if in_field else np.nan,
                "rank_epa": float(_rank_of_winner(test, test["epa"].to_numpy()).iloc[0]) if in_field else np.nan,
                "logloss_model": float(winner_logloss(test, prob).iloc[0]) if in_field else np.nan,
                "logloss_epa": float(winner_logloss(test, base).iloc[0]) if in_field else np.nan,
                "logloss_uniform": float(np.log(len(test))),
            })
    return pd.DataFrame(rows), models


def summarize(results: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for award, r in results.groupby("award"):
        rows.append({
            "award": award, "seasons": len(r),
            "winner_in_field": int(r["winner_in_field"].sum()),
            "top1_model": int((r["rank_model"] == 1).sum()),
            "top3_model": int((r["rank_model"] <= 3).sum()),
            "top1_epa": int((r["rank_epa"] == 1).sum()),
            "top3_epa": int((r["rank_epa"] <= 3).sum()),
            "logloss_model": r["logloss_model"].mean(),
            "logloss_epa": r["logloss_epa"].mean(),
            "logloss_uniform": r["logloss_uniform"].mean(),
            "mean_field": r["field_size"].mean(),
        })
    return pd.DataFrame(rows)


def fit_full(players: pd.DataFrame, winners: pd.DataFrame) -> dict:
    """One model per award on every labeled season, for scoring a race in progress."""
    out = {}
    for award in AWARDS:
        field = label(candidates(players, award), winners, award)
        out[award] = AwardModel(award, choose_C(field, award)).fit(field)
    return out


def score(models: dict, players: pd.DataFrame) -> pd.DataFrame:
    frames = []
    for award, model in models.items():
        field = candidates(players, award)
        if field.empty:
            continue
        field["prob"] = model.predict(field)
        contrib = model.contributions(field).add_prefix("contrib_")
        frames.append(pd.concat([field, contrib], axis=1))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def in_progress_backtest(snaps: pd.DataFrame, proj_preds: pd.DataFrame, data: dict,
                         winners: pd.DataFrame, models: dict, weeks=(6, 9, 12, 15)) -> pd.DataFrame:
    """Score each past race from its week-k snapshot.

    Projections come from the Phase 1 backtest, whose models were trained only on
    seasons before the one being scored. The award model is the leave-one-season-out
    model that never saw that season's winner.
    """
    wide = proj_preds.pivot_table(index=proj_preds.index, columns="target", values="pred")
    wide.columns = [f"proj_{t}_pg" for t in wide.columns]
    rows = []
    for season in sorted(proj_preds["season"].unique()):
        for week in weeks:
            idx = snaps.index[(snaps["season"] == season) & (snaps["week"] == week)]
            idx = idx.intersection(wide.index)
            if idx.empty:
                continue
            recs = team_records(data["schedules"], through_week={season: week})
            players = projected_players(snaps, wide.loc[idx], data["rosters"], recs)
            for award in AWARDS:
                field = label(candidates(players, award), winners, award)
                if field.empty:
                    continue
                prob = models[(award, season)].predict(field)
                in_field = bool(field["won"].sum())
                rows.append({
                    "award": award, "season": season, "week": week, "field_size": len(field),
                    "winner_in_field": in_field,
                    "rank_model": float(_rank_of_winner(field, prob).iloc[0]) if in_field else np.nan,
                    "rank_epa": float(_rank_of_winner(field, field["epa"].to_numpy()).iloc[0]) if in_field else np.nan,
                    "logloss_model": float(winner_logloss(field, prob).iloc[0]) if in_field else np.nan,
                })
    return pd.DataFrame(rows)


def summarize_in_progress(results: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (award, week), r in results.groupby(["award", "week"]):
        present = r[r["winner_in_field"]]
        rows.append({
            "award": award, "week": week, "seasons": len(r),
            "winner_in_field": int(r["winner_in_field"].sum()),
            # a winner missing from the field counts as a miss for top-k
            "top1_model": int((present["rank_model"] == 1).sum()),
            "top3_model": int((present["rank_model"] <= 3).sum()),
            "top1_epa": int((present["rank_epa"] == 1).sum()),
            "top3_epa": int((present["rank_epa"] <= 3).sum()),
            "logloss_model_when_in_field": present["logloss_model"].mean(),
        })
    return pd.DataFrame(rows)


def projected_players(snaps: pd.DataFrame, preds: pd.DataFrame, rosters: pd.DataFrame,
                      records: pd.DataFrame) -> pd.DataFrame:
    """Season-level rows built from week-k snapshots and projected rest-of-season stats.

    `preds` holds per-game projections (columns proj_{epa,yards,tds}_pg) indexed like
    `snaps`. Totals assume every remaining team game is played. Volume is projected
    at the player's pace to date, only to decide who is in the field.
    """
    s = snaps.loc[preds.index].copy()
    left = s["team_games_remaining"]
    for t in ["epa", "yards", "tds"]:
        s[t] = s[f"total_{t}"] + preds[f"proj_{t}_pg"] * left
    span = s["games_to_date"] + left
    for col, pg in [("dropbacks", "dropbacks_pg"), ("carries", "carries_pg"), ("targets", "targets_pg")]:
        s[col] = s[pg] * span
    s["touches"] = s["carries"] + s["targets"]
    s["games"] = span
    cols = ["player_id", "season", "week", "team", "epa", "yards", "tds", "dropbacks",
            "carries", "targets", "touches", "games"]
    return attach_context(s[cols], rosters, records)
