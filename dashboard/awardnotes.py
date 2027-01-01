"""What a reader should know about the award models, worded once for Award Races and Methods."""

import pandas as pd

POSITION_RULE = (
    "**MVP candidates are quarterbacks and running backs only.** No other position has won since 1999 "
    "(quarterbacks 24 times, running backs 4), so there is nothing to base another position's chance on. "
    "A receiver could still win in reality. The other offensive awards consider every position."
)
# why the in-season test covers fewer races than the full-season one
FEWER_SEASONS = ("These cover 10 seasons, not 12: they need projections for the season being scored, and those are tested on "
                 "2016–2025 only. Full-season scores need no projection and cover 2014–2025.")
# award-logit-v2's result on the same test seasons (docs/model-spec-v4.md)
OLDER_OPOY_TOP1 = 7


def older_model(races: pd.DataFrame) -> bool:
    """A snapshot from before MVP considered running backs, whose results are the older model's."""
    mvp = races[races["AWARD"] == "MVP"] if not races.empty else races
    return not mvp.empty and (mvp["POSITION_GROUP"] == "QB").all()


def why_model(full: pd.Series, live: pd.Series | None) -> str:
    """Why the model is shown although ranking by EPA alone beats it on some counts: the counts themselves.

    `full` is the award's full-season backtest row, `live` the row for the latest tested week.
    """
    rows = [("full seasons", full)] + ([(f"week {int(live['WEEK'])}", live)] if live is not None else [])
    lost = [f"from {when} it had the winner {place} more often ({int(r[f'{k}_EPA'])} of {int(r['SEASONS'])} against {int(r[f'{k}_MODEL'])})"
            for when, r in rows for k, place in (("TOP1", "first"), ("TOP3", "in its top 3")) if r[f"{k}_EPA"] > r[f"{k}_MODEL"]]
    won = [f"from {when} the winner was {place} more often ({int(r[f'{k}_MODEL'])} of {int(r['SEASONS'])} against {int(r[f'{k}_EPA'])})"
           for when, r in rows[::-1] for k, place in (("TOP3", "in its top 3"), ("TOP1", "its first pick")) if r[f"{k}_MODEL"] > r[f"{k}_EPA"]]
    m, e = full["LOGLOSS_MODEL"], full["LOGLOSS_EPA"]
    if m < e:
        won.insert(0, f"on full seasons its [[log loss]] is lower ({m:.2f} against {e:.2f})")
    text = "**Why not just rank by EPA?** "
    if not won:
        return text + "On these counts the simple rule did at least as well as the model."
    if lost:
        return text + f"The simple rule does win on some counts: {'; '.join(lost)}. The model is used because {' and '.join(won[:2])}."
    return text + f"The model did at least as well on every count here, and {won[0]}."


def opoy_note(backtest: pd.DataFrame) -> str:
    """Says the OPOY model's first pick is right less often than the older model's, while that is so."""
    row = backtest[backtest["AWARD"] == "OPOY"]
    if row.empty or int(row["TOP1_MODEL"].iloc[0]) >= OLDER_OPOY_TOP1:
        return ""
    hits, n = int(row["TOP1_MODEL"].iloc[0]), int(row["SEASONS"].iloc[0])
    return (f"**Treat the top name with care:** for Offensive Player of the Year, the model's top pick won in {hits} of "
            f"{n} test seasons. An older version managed {OLDER_OPOY_TOP1}.")


# --- the defensive awards (docs/model-spec-defence-v1.md) ----------------------------------------------
DEFENCE_MISSES = {
    "DPOY": "**Patrick Surtain II, 2024.** With that season held out the model gave Surtain under 0.1% (155th of 479 "
            "candidates). Surtain is a cornerback who won with 4 interceptions and no sacks.",
    "DROY": "**Sauce Gardner, 2022.** With that season held out the model gave Gardner under 0.1% (35th of 62 candidates). "
            "Gardner is a cornerback who won with 2 interceptions, 20 passes defended and no sacks.",
}
CORNERBACKS = ("**It misses cornerbacks.** They won 5 of the 24 defensive races it was tested on, and none of those five winners was in its top 10. "
               "Good coverage shows up mostly as passes not thrown, which the stats recorded since 1999 can't show.")
DEFENCE_NAMES = {"DPOY": "Defensive Player of the Year", "DROY": "Defensive Rookie of the Year"}
DEFENCE_RULES = {"SACKS": "ranking by sacks", "STAT_SUM": "adding up the six stats"}


def sack_note(backtest: pd.DataFrame, award: str) -> str:
    """Says that ranking by sacks picked more past winners than the defensive model, while that is so."""
    row = backtest[backtest["AWARD"] == award] if not backtest.empty else backtest
    if row.empty or row["TOP1_SACKS"].iloc[0] <= row["TOP1_MODEL"].iloc[0]:
        return ""
    r = row.iloc[0]
    return (f"**Ranking by sacks picked more past winners than this model:** {int(r['TOP1_SACKS'])} of {int(r['SEASONS'])} "
            f"against {int(r['TOP1_MODEL'])}.")


def why_defence_model(full: pd.Series, live: pd.Series | None) -> str:
    """Where a simple rule beats the defensive model, first and with its counts, then why it is shown."""
    rows = [("on full seasons", full)] + ([(f"from week {int(live['WEEK'])}", live)] if live is not None else [])
    lost = []
    for rule, words in DEFENCE_RULES.items():
        better = [f"{place} {when} ({int(r[f'{k}_{rule}'])} of {int(r['SEASONS'])} against {int(r[f'{k}_MODEL'])})"
                  for when, r in rows for k, place in (("TOP1", "first"), ("TOP3", "in the top 3")) if r[f"{k}_{rule}"] > r[f"{k}_MODEL"]]
        if better:
            lost.append(f"{words} had the winner more often {', '.join(better)}")
    m, s, u = full["LOGLOSS_MODEL"], full["LOGLOSS_STAT_SUM"], full["LOGLOSS_UNIFORM"]
    if s < m:
        lost.append(f"adding up the six stats also gave the better percentages, by [[log loss]] ({s:.2f} against {m:.2f}, lower is better)")
    opening = f"**A simple ranking does better here:** {'; '.join(lost)}. " if lost else "**Why not a simple ranking?** The model did at least as well on every count here. "
    reason = (f"its percentages were closer than those from adding up the six stats, by [[log loss]] ({m:.2f} against {s:.2f}, lower is better)"
              if m < s else f"it gives every candidate a chance and a reason, and beats guessing ({m:.2f} against {u:.2f})")
    return f"{opening}The model is shown because {reason}. Use it to see who is in the race, not to pick the winner."
