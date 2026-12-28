from datetime import datetime

import pandas as pd
import pytest

from projections import write  # first: it puts ingest/ on the path
import db


def test_rows_carry_the_snapshot_key_and_avoid_reserved_words():
    df = pd.DataFrame({"player_id": ["P1"], "group": ["QB"], "rank": [1], "prob": [0.5]})
    ts = datetime(2026, 12, 23, 8, 0)
    out = write._prepare(df, season=2026, as_of_week=15, model_version="v1", run_ts=ts)
    # Snowflake's loader runs with quote_identifiers=False, so GROUP / RANK would break the DDL
    assert "GROUP" not in out.columns and "RANK" not in out.columns
    assert {"POSITION_GROUP", "RACE_RANK"} <= set(out.columns)
    assert out[["SEASON", "AS_OF_WEEK", "MODEL_VERSION", "RUN_TS"]].iloc[0].tolist() == [2026, 15, "v1", ts]
    assert df.columns.tolist() == ["player_id", "group", "rank", "prob"]  # input untouched


class Conn:
    """A real DuckDB file. `fail_on` makes the first statement containing that text raise, to test rollback."""

    def __init__(self, path):
        self.real, self.fail_on = db.DuckConnection(path), None

    def cursor(self):
        cur = self.real.cursor()
        execute = cur.execute

        def checked(sql, params=()):
            if self.fail_on and self.fail_on in sql:
                raise RuntimeError("simulated failure")
            return execute(sql, params)
        cur.execute = checked
        return cur

    def rows(self, table):
        return self.real.cursor().execute(f"select * from {db.DATABASE}.{write.SCHEMA}.{table} order by season, as_of_week, player_id").fetch_pandas_all()


@pytest.fixture
def conn(tmp_path, monkeypatch):
    c = Conn(tmp_path / "nfl_analytics.duckdb")
    monkeypatch.setattr(write, "write_table", lambda conn, *a, **k: db.write_table(conn.real, *a, **k))
    return c


def _tables(n):
    return {"AWARD_PROBABILITIES": pd.DataFrame({"player_id": [f"P{i}" for i in range(n)], "prob": [0.1] * n}),
            "PLAYER_PROJECTIONS": pd.DataFrame({"player_id": [f"P{i}" for i in range(n)], "proj": [1.0] * n})}


def test_a_new_model_version_replaces_the_week_and_leaves_other_weeks(conn):
    write.write_all(conn, _tables(3), season=2026, as_of_week=14, model_version="v1")
    write.write_all(conn, _tables(3), season=2026, as_of_week=15, model_version="v1")
    counts = write.write_all(conn, _tables(2), season=2026, as_of_week=15, model_version="v2")
    assert counts == {"AWARD_PROBABILITIES": 2, "PLAYER_PROJECTIONS": 2}
    for table in counts:
        rows = conn.rows(table)
        week15 = rows[rows["AS_OF_WEEK"] == 15]
        assert week15["MODEL_VERSION"].unique().tolist() == ["v2"] and len(week15) == 2
        assert len(rows[rows["AS_OF_WEEK"] == 14]) == 3  # an earlier week is history, kept


def test_a_failed_write_keeps_every_table_s_old_rows(conn):
    write.write_all(conn, _tables(3), season=2026, as_of_week=15, model_version="v1")
    before = {t: conn.rows(t) for t in _tables(0)}
    # the second table's insert fails after the first table was already replaced
    conn.fail_on = f"insert into {db.DATABASE}.{write.SCHEMA}.PLAYER_PROJECTIONS"
    try:
        write.write_all(conn, _tables(2), season=2026, as_of_week=15, model_version="v2")
    except RuntimeError:
        pass
    else:
        raise AssertionError("the simulated failure should propagate")
    for table, old in before.items():
        pd.testing.assert_frame_equal(conn.rows(table), old)


def test_history_gains_the_columns_and_the_fractions_a_new_model_brings(conn):
    write.write_all(conn, {"T": pd.DataFrame({"player_id": ["P"], "games": [10]})}, season=2026, as_of_week=14, model_version="v1")
    write.write_all(conn, {"T": pd.DataFrame({"player_id": ["P"], "games": [10.5], "new_feature": [0.25]})}, season=2026, as_of_week=15, model_version="v2")
    rows = conn.rows("T")
    assert rows["GAMES"].tolist() == [10.0, 10.5] and pd.isna(rows["NEW_FEATURE"][0]) and rows["NEW_FEATURE"][1] == 0.25
    write.write_all(conn, {"T": pd.DataFrame({"player_id": ["P"], "games": [11]})}, season=2026, as_of_week=16, model_version="v1")
    assert conn.rows("T")["GAMES"].tolist() == [10.0, 10.5, 11.0]  # and code from before still writes


def test_a_failure_after_adding_a_column_keeps_the_old_rows(conn):
    write.write_all(conn, _tables(3), season=2026, as_of_week=15, model_version="v1")
    before = conn.rows("PLAYER_PROJECTIONS")
    new = _tables(2)
    new["PLAYER_PROJECTIONS"]["expected_games"] = [2.5, 0.25]
    conn.fail_on = f"insert into {db.DATABASE}.{write.SCHEMA}.PLAYER_PROJECTIONS"
    with pytest.raises(RuntimeError, match="simulated"):
        write.write_all(conn, new, season=2026, as_of_week=15, model_version="v2")
    pd.testing.assert_frame_equal(conn.rows("PLAYER_PROJECTIONS")[before.columns], before)
    conn.fail_on = None  # and the next run needs no repair
    assert write.write_all(conn, new, season=2026, as_of_week=15, model_version="v2")["PLAYER_PROJECTIONS"] == 2


def test_a_forecast_outlives_the_game_it_was_for(conn):
    def games(*rows):
        return {"GAME_PREDICTIONS": pd.DataFrame({"player_id": "", "game_id": [g for g, _ in rows], "home_win_prob": [p for _, p in rows]})}
    write.write_all(conn, games(("thu", 0.6), ("sun", 0.5)), season=2026, as_of_week=15, model_version="v1")
    write.write_all(conn, games(("sun", 0.55)), season=2026, as_of_week=15, model_version="v1")  # rerun once Thursday is played
    kept = conn.rows("GAME_PREDICTIONS").set_index("GAME_ID")["HOME_WIN_PROB"]
    assert kept.to_dict() == {"thu": 0.6, "sun": 0.55}  # each game once, the unplayed one updated
