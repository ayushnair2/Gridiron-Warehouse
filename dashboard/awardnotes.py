"""What a reader should know about the award models, worded once for Award Races and Methods."""

import pandas as pd

POSITION_RULE = (
    "**MVP candidates are quarterbacks and running backs only.** No other position has won since 1999 "
    "(quarterbacks 24 times, running backs 4), so there is nothing to base another position's chance on. "
    "A receiver could still win in reality. The other two awards consider every position."
)
# award-logit-v2's result on the same test seasons (docs/model-spec-v4.md)
OLDER_OPOY_TOP1 = 7


def older_model(races: pd.DataFrame) -> bool:
    """A snapshot from before MVP considered running backs, whose results are the older model's."""
    mvp = races[races["AWARD"] == "MVP"] if not races.empty else races
    return not mvp.empty and (mvp["POSITION_GROUP"] == "QB").all()


def opoy_note(backtest: pd.DataFrame) -> str:
    """Says the OPOY model's first pick is right less often than the older model's, while that is so."""
    row = backtest[backtest["AWARD"] == "OPOY"]
    if row.empty or int(row["TOP1_MODEL"].iloc[0]) >= OLDER_OPOY_TOP1:
        return ""
    hits, n = int(row["TOP1_MODEL"].iloc[0]), int(row["SEASONS"].iloc[0])
    return (f"**Treat the top name with care:** for Offensive Player of the Year, the model's top pick won in {hits} of "
            f"{n} test seasons. An older version managed {OLDER_OPOY_TOP1}.")
