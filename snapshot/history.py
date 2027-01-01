"""Bring back every prediction snapshot published so far. Runs before the models do.

    python snapshot/history.py

On the runner the warehouse starts empty each week, and nflverse can give everything back but this:
what the models said in earlier weeks. So the export publishes the whole of each predictions
table under `history/`, and this loads it before the new week is added. A release from before
that has only its latest week, which then starts the history.

A release that can't be read stops the run: going on would publish a history with weeks missing.
"""

import json
import os
import sys
import tempfile
import urllib.error
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "dashboard"), str(ROOT / "ingest")]

import queries  # noqa: E402
import snapshot  # noqa: E402
from db import DATABASE, connect, write_table  # noqa: E402
from publish import STAGED  # noqa: E402

URL = os.environ.get("GRIDIRON_SNAPSHOT_URL",
                     "https://github.com/ayushnair2/Gridiron-Warehouse/releases/download/data-latest")
SCHEMA = queries.predictions_schema()


def restore(conn, url: str = URL) -> dict[str, int]:
    """{table: rows} loaded. A warehouse that already holds predictions is left as it is."""
    cur = conn.cursor()
    cur.execute(f"select count(*) from information_schema.tables where table_schema = '{SCHEMA}'")
    if cur.fetchone()[0]:
        return {}
    files = _manifest(url)["files"]
    kept = any(k.startswith("history/") for k in files)  # false only for a release from before there was one
    with tempfile.TemporaryDirectory() as tmp:
        frames = {}
        for table in queries.PREDICTION_TABLES:
            entry = files.get(f"history/{table}" if kept else table)
            if kept and table in files and not entry:
                raise ValueError(f"the release has this week's {table} but not its history")
            if entry:  # a table the release predates starts this week
                frames[table] = pd.read_parquet(snapshot.fetch(url, Path(tmp), entry))
    # all or nothing: half a history would look like a whole one next time
    try:
        return {table: write_table(conn, df, SCHEMA, table) for table, df in frames.items()}
    except Exception:
        for table in frames:
            cur.execute(f"drop table if exists {DATABASE}.{SCHEMA}.{table}")
        raise


def _manifest(url: str) -> dict:
    """The live manifest or, if a publish died between its last two steps, the one about to replace
    it, whose files are all in place (publish.py). Without this no later run could repair it."""
    base = url.rstrip("/")
    try:
        raw = snapshot._get(f"{base}/{snapshot.MANIFEST}")
    except (urllib.error.HTTPError, urllib.error.URLError) as err:
        if getattr(err, "code", None) != 404 and not isinstance(getattr(err, "reason", None), FileNotFoundError):
            raise
        raw = snapshot._get(f"{base}/{STAGED}")
    return snapshot.check_manifest(json.loads(raw))


def main() -> None:
    conn = connect()
    try:
        loaded = restore(conn)
    finally:
        conn.close()
    for table, rows in loaded.items():
        print(f"{SCHEMA}.{table}: {rows} rows of earlier snapshots")
    print("history restored" if loaded else "predictions are already here, nothing to restore")


if __name__ == "__main__":
    main()
