"""What the models said in past weeks survives a warehouse that starts empty every run."""

import hashlib
import json
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "snapshot"), str(ROOT / "dashboard"), str(ROOT / "ingest")]
import db  # noqa: E402
import history  # noqa: E402
import queries  # noqa: E402

P = f"{db.DATABASE}.{history.SCHEMA}"


def release(folder: Path, files: dict[str, pd.DataFrame]) -> str:
    folder.mkdir()
    m = {"format": 2, "files": {}}
    for key, df in files.items():
        path = folder / f"{key.replace('/', '.')}.parquet"
        df.to_parquet(path, index=False)
        m["files"][key] = {"file": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
    (folder / "manifest.json").write_text(json.dumps(m))
    return folder.as_uri()


def week(n, prob=0.5):
    return pd.DataFrame({"PLAYER_ID": ["a", "b"], "PROB": [prob, 1 - prob], "SEASON": 2026, "AS_OF_WEEK": n,
                         "MODEL_VERSION": "v1", "RUN_TS": pd.Timestamp(f"2026-12-{n:02d}")})


@pytest.fixture
def conn(tmp_path):
    c = db.DuckConnection(tmp_path / "nfl_analytics.duckdb")
    yield c
    c.close()


def read(conn, sql):
    return conn.cursor().execute(sql).fetch_pandas_all()


def test_weeks_add_up_from_run_to_run(tmp_path, conn, monkeypatch):
    from projections import write
    # the last release before this existed: only its newest week, which starts the history
    url = release(tmp_path / "r1", {"AWARD_PROBABILITIES": week(14)})
    assert history.restore(conn, url) == {"AWARD_PROBABILITIES": 2}
    write.write_all(conn, {"AWARD_PROBABILITIES": week(1)[["PLAYER_ID", "PROB"]]}, 2026, 15, "v1")
    kept = read(conn, queries.history_sql("AWARD_PROBABILITIES"))
    assert kept.groupby("AS_OF_WEEK").size().to_dict() == {14: 2, 15: 2}
    # next week's empty warehouse gets both weeks, and the site still reads only the newest
    other = db.DuckConnection(tmp_path / "next" / "nfl_analytics.duckdb")
    newest = read(conn, queries.latest_snapshot_sql("AWARD_PROBABILITIES"))
    url = release(tmp_path / "r2", {"AWARD_PROBABILITIES": newest, "history/AWARD_PROBABILITIES": kept})
    assert history.restore(other, url) == {"AWARD_PROBABILITIES": 4}
    pd.testing.assert_frame_equal(read(other, queries.history_sql("AWARD_PROBABILITIES")), kept)
    assert set(read(other, queries.latest_snapshot_sql("AWARD_PROBABILITIES"))["AS_OF_WEEK"]) == {15}
    other.close()


def test_a_warehouse_with_predictions_is_left_alone(tmp_path, conn):
    db.write_table(conn, week(15), history.SCHEMA, "AWARD_PROBABILITIES")
    assert history.restore(conn, "file:///nowhere") == {}
    assert len(read(conn, f"select * from {P}.AWARD_PROBABILITIES")) == 2


def test_a_publish_that_died_before_its_last_step_doesn_t_block_the_next_run(tmp_path, conn):
    url = release(tmp_path / "r", {"history/AWARD_PROBABILITIES": week(14)})
    (tmp_path / "r" / "manifest.json").rename(tmp_path / "r" / "manifest.next.json")
    assert history.restore(conn, url) == {"AWARD_PROBABILITIES": 2}


def test_a_missing_history_stops_the_run_instead_of_starting_over(tmp_path, conn):
    url = release(tmp_path / "r", {"AWARD_PROBABILITIES": week(15), "PLAYER_PROJECTIONS": week(15), "history/PLAYER_PROJECTIONS": week(15)})
    with pytest.raises(ValueError, match="AWARD_PROBABILITIES but not its history"):
        history.restore(conn, url)


def test_a_restore_that_fails_part_way_leaves_nothing(tmp_path, conn, monkeypatch):
    url = release(tmp_path / "r", {"history/PLAYER_PROJECTIONS": week(14), "history/AWARD_PROBABILITIES": week(14)})
    real = history.write_table

    def write_table(conn, df, schema, table):
        if table == "AWARD_PROBABILITIES":
            raise RuntimeError("disk full")
        return real(conn, df, schema, table)
    monkeypatch.setattr(history, "write_table", write_table)
    with pytest.raises(RuntimeError, match="disk full"):
        history.restore(conn, url)
    monkeypatch.undo()
    assert len(history.restore(conn, url)) == 2  # the next try starts clean


def test_nothing_is_written_until_every_file_has_arrived(tmp_path, conn):
    url = release(tmp_path / "r", {"history/PLAYER_PROJECTIONS": week(14), "history/AWARD_PROBABILITIES": week(14)})
    (tmp_path / "r" / "history.AWARD_PROBABILITIES.parquet").unlink()
    with pytest.raises(OSError):
        history.restore(conn, url)
    assert read(conn, f"select count(*) as n from information_schema.tables where table_schema = '{history.SCHEMA}'")["N"][0] == 0


def test_an_unreadable_or_damaged_release_stops_the_run(tmp_path, conn):
    with pytest.raises(OSError):
        history.restore(conn, (tmp_path / "gone").as_uri())
    url = release(tmp_path / "r", {"history/AWARD_PROBABILITIES": week(14)})
    (tmp_path / "r" / "history.AWARD_PROBABILITIES.parquet").write_bytes(b"damaged")
    with pytest.raises(ValueError, match="hash"):
        history.restore(conn, url)
