"""The ingest: which seasons to load, the checks on staging, and the atomic publish.

A fake cursor records the SQL for the rules; the last tests run them on a real DuckDB file.
"""

import sys
from pathlib import Path

import polars as pl
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ingest"))
import load_raw  # noqa: E402


NOW = load_raw.CURRENT_SEASON


class FakeCursor:
    def __init__(self, counts=None, existing=(), cols=None, seasons=None, fail_on=None):
        self.counts, self.existing, self.cols = counts or {}, set(existing), cols or {}
        self.seasons, self.fail_on = seasons or {}, fail_on
        self.sql, self._last = [], None

    def execute(self, sql):
        self.sql.append(sql)
        self._last = sql
        if self.fail_on and self.fail_on in sql:
            raise RuntimeError("simulated failure")
        return self

    def fetchone(self):
        table = self._last.split(".")[-1].strip()
        return (self.counts.get(table, 0),)

    def fetchall(self):
        if "information_schema.columns" in self._last:
            table = self._last.split("table_name = '")[1].split("'")[0]
            return list(self.cols.get(table, {}).items())
        if self._last.startswith("select distinct season"):
            return [(y,) for y in self.seasons.get(self._last.split(".")[-1].strip(), [])]
        return [(name,) for name in self.existing]


# --- which seasons --------------------------------------------------------------------

def all_held():
    return {t: list(range(first, NOW + 1)) for t, first in load_raw.SEASON_TABLES.items()}


def test_a_weekly_run_loads_only_this_season_and_last():
    batch = load_raw.seasons_to_load(all_held(), full_refresh=False)
    assert set(batch) == set(load_raw.SEASON_TABLES)
    assert all(seasons == [NOW - 1, NOW] for seasons in batch.values())


def test_missing_history_is_backfilled_only_in_the_table_that_lacks_it():
    held = all_held()
    held["ROSTERS"].remove(2003)
    held["SNAP_COUNTS"] = []
    batch = load_raw.seasons_to_load(held, full_refresh=False)
    assert batch["ROSTERS"] == [2003, NOW - 1, NOW]
    assert batch["PBP"] == [NOW - 1, NOW]  # a new small table must not reload 28 seasons of plays
    assert batch["SNAP_COUNTS"] == list(range(2012, NOW + 1))
    held["PBP"] = []
    assert load_raw.seasons_to_load(held, full_refresh=False)["PBP"] == load_raw.ALL_SEASONS


def test_full_refresh_loads_every_season_each_table_has():
    batch = load_raw.seasons_to_load(all_held(), full_refresh=True)
    assert batch["PBP"][0] == 1999 and batch["PBP"][-1] == NOW and len(batch["PBP"]) == NOW - 1998
    assert batch["INJURIES"][0] == 2009 and batch["PFR_DEFENSE"][0] == 2018


def test_a_table_that_does_not_exist_holds_no_seasons():
    cur = FakeCursor(existing=["PBP"], seasons={"PBP": [2024, 2025]})
    held = load_raw.live_seasons(cur)
    assert held["PBP"] == [2024, 2025] and held["ROSTERS"] == []


def test_roster_types_do_not_depend_on_the_season():
    old = pl.DataFrame({"jersey_number": ["12"], "draft_number": ["7"], "height": [76.0]})
    new = pl.DataFrame({"jersey_number": [12], "draft_number": [7], "height": [76]})
    a, b = load_raw.roster_types(old), load_raw.roster_types(new)
    assert a.schema == b.schema and a.equals(b)


# --- checks before publishing -----------------------------------------------------------

def test_count_mismatch_stops_before_anything_is_published():
    cur = FakeCursor(counts={"PBP__LOADING": 100}, seasons={"PBP__LOADING": [NOW]})
    with pytest.raises(RuntimeError, match="RAW left unchanged"):
        load_raw.verify(cur, {"PBP": 120}, {"PBP": [NOW]})
    assert not any("delete" in s or "insert" in s for s in cur.sql)


def test_empty_staging_table_is_rejected():
    cur = FakeCursor(counts={"PBP__LOADING": 0})
    with pytest.raises(RuntimeError):
        load_raw.verify(cur, {"PBP": 0}, {"PBP": [NOW]})


def test_a_finished_season_the_source_dropped_is_rejected():
    # publishing deletes the batch's seasons first, so a season with no new rows would vanish
    cur = FakeCursor(counts={"PBP__LOADING": 5}, seasons={"PBP__LOADING": [NOW]})
    with pytest.raises(RuntimeError, match=str(NOW - 1)):
        load_raw.verify(cur, {"PBP": 5}, {"PBP": [NOW - 1, NOW]})


def test_a_missing_current_season_is_rejected_too():
    cur = FakeCursor(counts={"SCHEDULES__LOADING": 5}, seasons={"SCHEDULES__LOADING": [NOW - 1]})
    with pytest.raises(RuntimeError, match=str(NOW)):
        load_raw.verify(cur, {"SCHEDULES": 5}, {"SCHEDULES": [NOW - 1, NOW]})


def test_a_late_table_may_miss_the_current_season_and_then_keeps_its_rows():
    # published days after the games. only the seasons that arrived may be deleted from RAW
    cur = FakeCursor(counts={"INJURIES__LOADING": 5}, seasons={"INJURIES__LOADING": [NOW - 1]})
    assert load_raw.verify(cur, {"INJURIES": 5}, {"INJURIES": [NOW - 1, NOW]}) == {"INJURIES": [NOW - 1]}
    with pytest.raises(RuntimeError, match=str(NOW - 2)):  # an older season is still required
        load_raw.verify(cur, {"INJURIES": 5}, {"INJURIES": [NOW - 2, NOW - 1, NOW]})


def test_a_late_file_is_skipped_only_when_it_is_the_current_season_and_does_not_exist(monkeypatch):
    written = []
    monkeypatch.setattr(load_raw, "write", lambda conn, df, t, **k: written.append(df["season"].to_list()) or 1)

    def read(missing, message="404 Client Error"):
        def f(season):
            if season == missing:
                raise ConnectionError(message)
            return pl.DataFrame({"season": [float(season)], "week": [1.0]})
        return f
    load_raw.load_late(None, "INJURIES", [NOW - 1, NOW], read(NOW))
    assert written == [[NOW - 1]]
    with pytest.raises(ConnectionError):
        load_raw.load_late(None, "INJURIES", [NOW - 1, NOW], read(NOW - 1))
    with pytest.raises(ConnectionError):  # an outage is a failure, not a missing file
        load_raw.load_late(None, "INJURIES", [NOW - 1, NOW], read(NOW, "timed out"))


def test_play_by_play_is_staged_newest_season_first(monkeypatch):
    calls = []
    monkeypatch.setattr(load_raw.nfl, "load_pbp", lambda s: s[0])
    monkeypatch.setattr(load_raw, "write", lambda conn, df, t, overwrite: calls.append((df, overwrite)) or 1)
    load_raw.load_pbp(None, [2024, 2025, 2026])
    assert calls == [(2026, True), (2025, False), (2024, False)]


def test_injury_columns_do_not_depend_on_the_season(monkeypatch):
    # nflverse dropped date_modified and added season_type in 2025. without this, the weekly
    # batch lacks a column the backfill created and every run after the first is refused
    import datetime as dt
    files = {2024: pl.DataFrame({"season": [2024.0], "week": [1.0], "gsis_id": ["a"],
                                 "date_modified": [dt.datetime(2024, 9, 1, tzinfo=dt.timezone.utc)]}),
             2025: pl.DataFrame({"season": [2025], "week": [1], "gsis_id": ["b"], "season_type": ["REG"]})}
    monkeypatch.setattr(load_raw.nfl, "load_injuries", lambda s: files[s[0]])
    written = []
    monkeypatch.setattr(load_raw, "write", lambda conn, df, t, **k: written.append(df) or 1)
    load_raw.load_late(None, "INJURIES", [2024], load_raw.read_injuries)
    load_raw.load_late(None, "INJURIES", [2025], load_raw.read_injuries)
    load_raw.load_late(None, "INJURIES", [2024, 2025], load_raw.read_injuries)
    old, new, both = (dict(d.schema) for d in written)
    assert old == new == both
    assert written[0]["date_modified"][0] is not None and written[1]["season_type"][0] == "REG"


def test_matching_counts_pass():
    both = [NOW - 1, NOW]
    cur = FakeCursor(counts={"PBP__LOADING": 5, "ROSTERS__LOADING": 7},
                     seasons={"PBP__LOADING": both, "ROSTERS__LOADING": both})
    assert load_raw.verify(cur, {"PBP": 5, "ROSTERS": 7}, {"PBP": both, "ROSTERS": both}) == {
        "PBP": both, "ROSTERS": both}


# --- publishing -------------------------------------------------------------------------

COLS = {"PBP__LOADING": {"SEASON": "NUMBER"}, "ROSTERS__LOADING": {"SEASON": "NUMBER"}}


def test_all_tables_are_replaced_in_one_transaction_then_staging_dropped():
    cur = FakeCursor(existing=["PBP", "ROSTERS"], cols=COLS)
    load_raw.publish(cur, ["PBP", "ROSTERS"], {"PBP": [2025, 2026], "ROSTERS": [2003, 2026]})
    begin, commit = cur.sql.index("begin"), cur.sql.index("commit")
    inside = cur.sql[begin + 1:commit]
    assert [s.split()[0] for s in inside] == ["delete", "insert", "delete", "insert"]
    assert [s.split(" where ")[1] for s in inside if s.startswith("delete")] == [
        "season in (2025, 2026)", "season in (2003, 2026)"]  # each table its own seasons
    assert [s for s in cur.sql if s.startswith("drop")] == [
        "drop table NFL_ANALYTICS.RAW.PBP__LOADING", "drop table NFL_ANALYTICS.RAW.ROSTERS__LOADING"]
    assert cur.sql.index("drop table NFL_ANALYTICS.RAW.PBP__LOADING") > commit


def test_a_failure_part_way_rolls_back_and_keeps_staging():
    cur = FakeCursor(existing=["PBP", "ROSTERS"], cols=COLS,
                     fail_on="insert into NFL_ANALYTICS.RAW.ROSTERS")
    with pytest.raises(RuntimeError, match="simulated"):
        load_raw.publish(cur, ["PBP", "ROSTERS"], {"PBP": [2026], "ROSTERS": [2026]})
    assert cur.sql[-1] == "rollback" and "commit" not in cur.sql


def test_ddl_happens_before_the_transaction():
    # DDL inside it would commit the deletes on their own
    cur = FakeCursor(existing=["PBP"], cols=COLS)
    load_raw.publish(cur, ["PBP", "ROSTERS"], {"PBP": [2026], "ROSTERS": [2026]}, {"PBP": {"NEW_COL": "FLOAT"}})
    begin, commit = cur.sql.index("begin"), cur.sql.index("commit")
    create = next(i for i, s in enumerate(cur.sql) if s.startswith("create table"))
    alter = next(i for i, s in enumerate(cur.sql) if s.startswith("alter table"))
    assert create < begin and alter < begin
    assert not any(s.split()[0] in ("create", "alter", "drop") for s in cur.sql[begin:commit])


def test_the_players_table_is_replaced_whole():
    cur = FakeCursor(existing=["PLAYERS"], cols={"PLAYERS__LOADING": {"GSIS_ID": "TEXT"}},
                     counts={"PLAYERS__LOADING": 9})
    load_raw.verify(cur, {"PLAYERS": 9}, {})  # no season column to check
    load_raw.publish(cur, ["PLAYERS"], {})
    assert "delete from NFL_ANALYTICS.RAW.PLAYERS" in cur.sql


# --- column drift -----------------------------------------------------------------------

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


def test_whole_numbers_fit_a_float_column_but_not_the_reverse():
    cur = FakeCursor(cols={"PBP": LIVE, "PBP__LOADING": {**LIVE, "EPA": "NUMBER"}})
    load_raw.check_columns(cur, ["PBP"])
    cur = FakeCursor(cols={"PBP": LIVE, "PBP__LOADING": {**LIVE, "WEEK": "FLOAT"}})
    with pytest.raises(RuntimeError, match="WEEK: NUMBER -> FLOAT"):
        load_raw.check_columns(cur, ["PBP"])


def test_new_columns_are_allowed():
    cur = FakeCursor(cols={"PBP": LIVE, "PBP__LOADING": {**LIVE, "NEW_COL": "TEXT"}})
    assert load_raw.check_columns(cur, ["PBP"]) == {"PBP": {"NEW_COL": "TEXT"}}


def test_an_empty_warehouse_is_held_against_the_columns_staging_reads(monkeypatch):
    # the weekly runner's warehouse starts empty, so there is no live table to compare with
    monkeypatch.setenv("WAREHOUSE", "duckdb")
    monkeypatch.setattr(load_raw, "EXPECTED", {"PBP": {"game_id": "VARCHAR", "epa": "DOUBLE"}})
    def staged(**cols):
        return load_raw.check_columns(FakeCursor(cols={"PBP__LOADING": cols}), ["PBP"])
    staged(game_id="VARCHAR", epa="DOUBLE", brand_new="VARCHAR")
    staged(game_id="VARCHAR", epa="BIGINT")  # a season of whole numbers
    with pytest.raises(RuntimeError, match="missing \\['epa'\\]"):
        staged(game_id="VARCHAR")
    with pytest.raises(RuntimeError, match="game_id: VARCHAR -> BIGINT"):
        staged(game_id="BIGINT", epa="DOUBLE")


def test_the_expected_columns_cover_every_column_staging_selects():
    import re
    root = Path(__file__).resolve().parents[2] / "dbt/gridiron/models/staging"
    assert set(load_raw.EXPECTED) == set(load_raw.TABLES)
    pbp = re.sub(r"--.*", "", (root / "stg_pbp.sql").read_text())
    plain = re.findall(r"^    (\w+),$", pbp, re.M)
    assert len(plain) > 30 and not set(plain) - set(load_raw.EXPECTED["PBP"])


# --- the same rules on a real database ----------------------------------------------------


@pytest.fixture
def conn(tmp_path, monkeypatch):
    import db
    monkeypatch.setenv("WAREHOUSE", "duckdb")
    monkeypatch.setenv("DUCKDB_PATH", str(tmp_path / "nfl_analytics.duckdb"))
    monkeypatch.setattr(load_raw, "EXPECTED", {"PBP": {"season": "BIGINT"}})
    c = db.connect()
    yield c
    c.close()


def plays(season, n, **extra):
    return pl.DataFrame({"season": [season] * n, "play_id": list(range(n)), "desc": [f"play {i}" for i in range(n)],
                         "epa": [0.5] * n, **extra})


def rows(conn, sql):
    return conn.cursor().execute(sql).fetchall()


def load(conn, frame, seasons):
    n = load_raw.write(conn, frame, "PBP__LOADING")
    cur = conn.cursor()
    replace = load_raw.verify(cur, {"PBP": n}, {"PBP": seasons})
    load_raw.publish(cur, ["PBP"], replace, load_raw.check_columns(cur, ["PBP"]))


def test_a_weekly_load_replaces_its_seasons_and_keeps_the_rest(conn):
    load(conn, pl.concat([plays(2024, 3), plays(2025, 3)]), [2024, 2025])
    load(conn, plays(2025, 5, new_stat=[1] * 5), [2025])  # two more plays, and a column nflverse has just added
    assert rows(conn, "select season, count(*), count(new_stat) from NFL_ANALYTICS.RAW.PBP group by 1 order by 1") == [(2024, 3, 0), (2025, 5, 5)]
    assert load_raw.existing_tables(conn.cursor()) == {"PBP"}  # staging is gone


def test_a_failed_publish_leaves_the_table_as_it_was(conn):
    load(conn, plays(2025, 3), [2025])
    load_raw.write(conn, plays(2025, 5), "PBP__LOADING")
    cur = conn.cursor()
    real = cur.execute

    def execute(sql, params=()):
        if sql.startswith("insert"):
            raise RuntimeError("simulated failure")
        return real(sql, params)
    cur.execute = execute
    with pytest.raises(RuntimeError, match="simulated"):
        load_raw.publish(cur, ["PBP"], {"PBP": [2025]})
    assert rows(conn, "select count(*) from NFL_ANALYTICS.RAW.PBP") == [(3,)]


def test_a_column_s_type_does_not_depend_on_the_season_s_file(conn):
    def types(**col):
        load_raw.write(conn, pl.DataFrame({"season": [2025, 2025], **col}), "T__LOADING")
        return load_raw.columns(conn.cursor(), "T__LOADING")
    assert types(week=pl.Series([1, 2], dtype=pl.Int32)) == types(week=pl.Series([1, None], dtype=pl.Int64))
    assert types(x=pl.Series([1.0, 2.0], dtype=pl.Float32)) == types(x=pl.Series([1.0, None], dtype=pl.Float64))
    assert types(name=pl.Series([None, None], dtype=pl.String))["name"] == "VARCHAR"  # all empty, still text


def test_results_come_back_as_snowflake_returned_them(conn):
    conn.write(pl.DataFrame({"a": [1, 2], "x": [0.5, 1.5]}), "RAW", "T", True)
    df = conn.cursor().execute("select sum(a) as total, sum(x) as part, %s as word from NFL_ANALYTICS.RAW.T", ("hi",)).fetch_pandas_all()
    assert df.columns.tolist() == ["TOTAL", "PART", "WORD"] and df["TOTAL"].dtype == "int32"
    assert df.iloc[0].tolist() == [3, 2.0, "hi"]
    big = conn.cursor().execute("select sum(a) * 3000000000 as total from NFL_ANALYTICS.RAW.T").fetch_pandas_all()
    assert big["TOTAL"].tolist() == [9_000_000_000]  # too big for 32 bits, so it keeps 64


def test_a_late_file_missing_in_mid_season_stops_the_run(conn):
    # on the weekly runner RAW starts empty, so carrying on would publish a season without injuries
    def staged(weeks):
        load_raw.write(conn, pl.DataFrame({"season": [NOW] * 4, "week": [1, 2, 3, 4],
                                           "home_score": [20.0 if w <= weeks else None for w in (1, 2, 3, 4)]}), "SCHEDULES__LOADING")
        load_raw.write(conn, pl.DataFrame({"season": [NOW - 1]}), "INJURIES__LOADING")
        return load_raw.verify(conn.cursor(), {"INJURIES": 1}, {"INJURIES": [NOW - 1, NOW]})
    assert staged(weeks=2) == {"INJURIES": [NOW - 1]}
    with pytest.raises(RuntimeError, match=str(NOW)):
        staged(weeks=3)


def test_an_unknown_warehouse_is_an_error(monkeypatch):
    import db
    monkeypatch.setenv("WAREHOUSE", "postgres")
    with pytest.raises(ValueError, match="WAREHOUSE"):
        db.connect()
