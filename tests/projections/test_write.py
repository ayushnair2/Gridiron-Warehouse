from datetime import datetime

import pandas as pd

from projections import write


def test_rows_carry_the_snapshot_key_and_avoid_reserved_words():
    df = pd.DataFrame({"player_id": ["P1"], "group": ["QB"], "rank": [1], "prob": [0.5]})
    ts = datetime(2026, 12, 23, 8, 0)
    out = write._prepare(df, season=2026, as_of_week=15, model_version="v1", run_ts=ts)
    # write_pandas runs with quote_identifiers=False, so GROUP / RANK would break the DDL
    assert "GROUP" not in out.columns and "RANK" not in out.columns
    assert {"POSITION_GROUP", "RACE_RANK"} <= set(out.columns)
    assert out[["SEASON", "AS_OF_WEEK", "MODEL_VERSION", "RUN_TS"]].iloc[0].tolist() == [2026, 15, "v1", ts]
    assert df.columns.tolist() == ["player_id", "group", "rank", "prob"]  # input untouched
