"""The shared Snowflake connection: reused across queries, replaced once when it expires."""

import importlib
import sys
import types
from pathlib import Path

import pandas as pd
import pytest
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "dashboard"))


class Expired(Exception):
    errno = 390114  # "Authentication token has expired"


class NoTable(Exception):
    errno = 2003  # "Object does not exist or not authorized"


def _fake_db(script: list):
    """connect() returns a new connection each call; each query pops the next outcome."""
    opened = []

    class Cursor:
        def execute(self, sql, params=None):
            outcome = script.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            self.result = outcome
            return self

        def fetch_pandas_all(self):
            return self.result

        def close(self):
            pass

    class Conn:
        def __init__(self):
            self.closed = False

        def cursor(self):
            return Cursor()

        def is_closed(self):
            return self.closed

    def connect(read_only=False):
        opened.append(Conn())
        return opened[-1]

    mod = types.ModuleType("db")
    mod.connect = connect
    return mod, opened


@pytest.fixture
def warehouse(monkeypatch):
    def _load(script):
        mod, opened = _fake_db(script)
        monkeypatch.setitem(sys.modules, "db", mod)
        for name in ["warehouse", "metrics", "queries", "snapshot"]:
            monkeypatch.delitem(sys.modules, name, raising=False)
        st.cache_data.clear()
        st.cache_resource.clear()
        return importlib.import_module("warehouse"), opened
    return _load


def test_queries_share_one_connection(warehouse):
    wh, opened = warehouse([pd.DataFrame({"A": [1]}), pd.DataFrame({"A": [2]})])
    wh.query("select 1")
    wh.query("select 2")
    assert len(opened) == 1


def test_expired_session_reconnects_once_and_retries(warehouse):
    wh, opened = warehouse([Expired("token expired"), pd.DataFrame({"A": [1]})])
    assert wh.query("select 1")["A"].tolist() == [1]
    assert len(opened) == 2


def test_closed_connection_is_replaced_before_use(warehouse):
    wh, opened = warehouse([pd.DataFrame({"A": [1]}), pd.DataFrame({"A": [2]})])
    wh.query("select 1")
    opened[0].closed = True
    assert wh.query("select 2")["A"].tolist() == [2]
    assert len(opened) == 2


def test_other_errors_surface_without_reconnecting(warehouse):
    wh, opened = warehouse([NoTable("does not exist")])
    with pytest.raises(NoTable):
        wh.query("select * from missing")
    assert len(opened) == 1


def test_a_second_expiry_is_not_retried_forever(warehouse):
    wh, opened = warehouse([Expired("expired"), Expired("expired again")])
    with pytest.raises(Expired):
        wh.query("select 1")
    assert len(opened) == 2


def test_schema_must_be_a_plain_identifier(warehouse, monkeypatch):
    monkeypatch.setenv("DBT_SCHEMA", "ANALYTICS; drop table x")
    with pytest.raises(ValueError):
        warehouse([])


def test_a_page_cannot_change_the_shared_copy(warehouse):
    wh, opened = warehouse([pd.DataFrame({"A": [1, 2], "B": ["x", "y"]})])
    first = wh.query("select 1")
    first["A"] = 0
    first.loc[0, "B"] = "changed"
    first["C"] = 1
    again = wh.query("select 1")
    assert again["A"].tolist() == [1, 2] and again["B"].tolist() == ["x", "y"] and "C" not in again
    assert len(opened) == 1  # served from the cache
