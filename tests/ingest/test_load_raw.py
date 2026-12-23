"""The publish step of the ingest: verify staging counts, then swap into RAW.

A fake cursor records the SQL, so no Snowflake is needed.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ingest"))
import load_raw  # noqa: E402


class FakeCursor:
    def __init__(self, counts=None, existing=(), cols=None):
        self.counts, self.existing, self.cols = counts or {}, set(existing), cols or {}
        self.sql, self._last = [], None

    def execute(self, sql):
        self.sql.append(sql)
        self._last = sql
        return self

    def fetchone(self):
        table = self._last.split(".")[-1].strip()
        return (self.counts.get(table, 0),)

    def fetchall(self):
        if "INFORMATION_SCHEMA.COLUMNS" in self._last:
            table = self._last.split("table_name = '")[1].split("'")[0]
            return list(self.cols.get(table, {}).items())
        return [(None, name) for name in self.existing]


def test_count_mismatch_stops_before_anything_is_published():
    cur = FakeCursor(counts={"PBP__LOADING": 100})
    with pytest.raises(RuntimeError, match="RAW left unchanged"):
        load_raw.verify(cur, {"PBP": 120})
    assert not any("swap" in s or "rename" in s for s in cur.sql)


def test_empty_staging_table_is_rejected():
    cur = FakeCursor(counts={"PBP__LOADING": 0})
    with pytest.raises(RuntimeError):
        load_raw.verify(cur, {"PBP": 0})


def test_matching_counts_pass():
    cur = FakeCursor(counts={"PBP__LOADING": 5, "ROSTERS__LOADING": 7})
    load_raw.verify(cur, {"PBP": 5, "ROSTERS": 7})


def test_existing_tables_are_swapped_then_old_data_dropped():
    cur = FakeCursor(existing=["PBP", "PBP__LOADING"])
    load_raw.publish(cur, ["PBP"])
    swap = next(i for i, s in enumerate(cur.sql) if "swap with" in s)
    drop = next(i for i, s in enumerate(cur.sql) if s.startswith("drop table"))
    assert "NFL_ANALYTICS.RAW.PBP swap with NFL_ANALYTICS.RAW.PBP__LOADING" in cur.sql[swap]
    assert drop > swap and cur.sql[drop].endswith("PBP__LOADING")
    # the published name itself is never dropped
    assert not any(s == "drop table NFL_ANALYTICS.RAW.PBP" for s in cur.sql)


def test_first_ever_run_renames_instead_of_swapping():
    cur = FakeCursor(existing=["PBP__LOADING"])
    load_raw.publish(cur, ["PBP"])
    assert any("PBP__LOADING rename to NFL_ANALYTICS.RAW.PBP" in s for s in cur.sql)
    assert not any("swap with" in s or s.startswith("drop table") for s in cur.sql)


LIVE = {"GAME_ID": "TEXT", "EPA": "FLOAT", "WEEK": "NUMBER"}


def test_dropped_column_blocks_publish():
    cur = FakeCursor(cols={"PBP": LIVE, "PBP__LOADING": {"GAME_ID": "TEXT", "EPA": "FLOAT"}})
    with pytest.raises(RuntimeError, match="missing \\['WEEK'\\]"):
        load_raw.check_columns(cur, ["PBP"])


def test_retyped_column_blocks_publish():
    # the failure mode seen before: a sparse string column landing as NUMBER
    cur = FakeCursor(cols={"PBP": LIVE, "PBP__LOADING": {**LIVE, "GAME_ID": "NUMBER"}})
    with pytest.raises(RuntimeError, match="GAME_ID: TEXT -> NUMBER"):
        load_raw.check_columns(cur, ["PBP"])


def test_new_columns_are_allowed():
    cur = FakeCursor(cols={"PBP": LIVE, "PBP__LOADING": {**LIVE, "NEW_COL": "TEXT"}})
    load_raw.check_columns(cur, ["PBP"])


def test_first_load_has_nothing_to_compare():
    cur = FakeCursor(cols={"PBP__LOADING": LIVE})
    load_raw.check_columns(cur, ["PBP"])
