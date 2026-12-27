from datetime import datetime

import pandas as pd
import pytest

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


class _SqliteCursor:
    """Runs write.py's Snowflake SQL on SQLite, which has real transactions.

    `fail_on` makes the first statement containing that text raise, to test rollback.
    """

    def __init__(self, db, fail_on):
        self.db, self.fail_on, self.rowcount = db, fail_on, None

    def execute(self, sql, params=()):
        sql = sql.replace(f"{write.DATABASE}.{write.SCHEMA}.", "").replace("%s", "?")
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError("simulated failure")
        if sql.startswith("create table if not exists") and " like " in sql:
            target, source = sql.split("exists ")[1].split(" like ")
            sql = f"create table if not exists {target} as select * from {source} where 0"
        if sql.startswith("desc table "):
            sql = f"select name, type from pragma_table_info('{sql.removeprefix('desc table ')}')"
        if sql.startswith("alter table"):  # DDL would commit an open transaction in Snowflake
            assert not self.db.in_transaction, "DDL inside the transaction"
        self.result = self.db.execute(sql, params or ())
        self.rowcount = self.result.rowcount

    def fetchall(self):
        return self.result.fetchall()


class _SqliteConn:
    def __init__(self, fail_on=None):
        import sqlite3
        self.db = sqlite3.connect(":memory:", isolation_level=None)  # explicit begin/commit
        self.fail_on = fail_on

    def cursor(self):
        return _SqliteCursor(self.db, self.fail_on)


    def rows(self, table):
        return pd.read_sql(f"select * from {table} order by season, as_of_week, player_id", self.db)


def _stage_in_sqlite(conn, df, table_name, **_):
    df.to_sql(table_name, conn.db, if_exists="replace", index=False)


def _tables(n):
    return {"AWARD_PROBABILITIES": pd.DataFrame({"player_id": [f"P{i}" for i in range(n)], "prob": [0.1] * n}),
            "PLAYER_PROJECTIONS": pd.DataFrame({"player_id": [f"P{i}" for i in range(n)], "proj": [1.0] * n})}


def test_a_new_model_version_replaces_the_week_and_leaves_other_weeks(monkeypatch):
    monkeypatch.setattr(write, "write_pandas", _stage_in_sqlite)
    conn = _SqliteConn()
    write.write_all(conn, _tables(3), season=2026, as_of_week=14, model_version="v1")
    write.write_all(conn, _tables(3), season=2026, as_of_week=15, model_version="v1")
    counts = write.write_all(conn, _tables(2), season=2026, as_of_week=15, model_version="v2")
    assert counts == {"AWARD_PROBABILITIES": 2, "PLAYER_PROJECTIONS": 2}
    for table in counts:
        rows = conn.rows(table)
        week15 = rows[rows["AS_OF_WEEK"] == 15]
        assert week15["MODEL_VERSION"].unique().tolist() == ["v2"] and len(week15) == 2
        assert len(rows[rows["AS_OF_WEEK"] == 14]) == 3  # an earlier week is history, kept


def test_a_failed_write_keeps_every_table_s_old_rows(monkeypatch):
    monkeypatch.setattr(write, "write_pandas", _stage_in_sqlite)
    conn = _SqliteConn()
    write.write_all(conn, _tables(3), season=2026, as_of_week=15, model_version="v1")
    before = {t: conn.rows(t) for t in _tables(0)}
    # the second table's insert fails after the first table was already replaced
    conn.fail_on = "insert into PLAYER_PROJECTIONS"
    try:
        write.write_all(conn, _tables(2), season=2026, as_of_week=15, model_version="v2")
    except RuntimeError:
        pass
    else:
        raise AssertionError("the simulated failure should propagate")
    for table, old in before.items():
        pd.testing.assert_frame_equal(conn.rows(table), old)


def test_a_new_column_is_added_to_a_table_that_lacks_it(monkeypatch):
    """What production meets on its first run of a version that publishes a new column."""
    monkeypatch.setattr(write, "write_pandas", _stage_in_sqlite)
    conn = _SqliteConn()
    write.write_all(conn, _tables(3), season=2026, as_of_week=14, model_version="v1")
    write.write_all(conn, _tables(3), season=2026, as_of_week=15, model_version="v1")
    new = _tables(2)
    new["PLAYER_PROJECTIONS"]["expected_games"] = [2.5, 0.25]
    counts = write.write_all(conn, new, season=2026, as_of_week=15, model_version="v2")
    assert counts == {"AWARD_PROBABILITIES": 2, "PLAYER_PROJECTIONS": 2}
    rows = conn.rows("PLAYER_PROJECTIONS")
    assert rows.loc[rows["AS_OF_WEEK"] == 15, "EXPECTED_GAMES"].tolist() == [2.5, 0.25]
    assert rows.loc[rows["AS_OF_WEEK"] == 14, "EXPECTED_GAMES"].isna().all() and len(rows) == 5
    assert "EXPECTED_GAMES" not in conn.rows("AWARD_PROBABILITIES").columns
    # an older version, rolled back to, still writes: the column it doesn't know reads null
    write.write_all(conn, _tables(2), season=2026, as_of_week=15, model_version="v1")
    rows = conn.rows("PLAYER_PROJECTIONS")
    assert rows["EXPECTED_GAMES"].isna().all() and len(rows) == 5


def test_a_failure_after_adding_a_column_keeps_the_old_rows(monkeypatch):
    monkeypatch.setattr(write, "write_pandas", _stage_in_sqlite)
    conn = _SqliteConn()
    write.write_all(conn, _tables(3), season=2026, as_of_week=15, model_version="v1")
    before = conn.rows("PLAYER_PROJECTIONS")
    new = _tables(2)
    new["PLAYER_PROJECTIONS"]["expected_games"] = [2.5, 0.25]
    conn.fail_on = "insert into PLAYER_PROJECTIONS"
    with pytest.raises(RuntimeError, match="simulated"):
        write.write_all(conn, new, season=2026, as_of_week=15, model_version="v2")
    after = conn.rows("PLAYER_PROJECTIONS")
    pd.testing.assert_frame_equal(after[before.columns], before)
    conn.fail_on = None  # and the next run needs no repair
    assert write.write_all(conn, new, season=2026, as_of_week=15, model_version="v2")["PLAYER_PROJECTIONS"] == 2
