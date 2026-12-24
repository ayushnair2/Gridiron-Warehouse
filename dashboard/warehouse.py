"""Data for every page, from Snowflake or from the weekly snapshot.

GRIDIRON_DATA_SOURCE picks the source: `snowflake` (the default, for local use) runs
the queries in queries.py; `snapshot` reads the same queries' results from the parquet
files the pipeline publishes, and never imports the connector or reads a secret.
Either way a page gets the same frames, sliced the same way.
"""

import os
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

import metrics
import queries
import snapshot

REPO_ROOT = Path(__file__).resolve().parents[1]
SOURCES = ("snowflake", "snapshot")


def _source() -> str:
    s = os.environ.get("GRIDIRON_DATA_SOURCE", "snowflake").strip().lower()
    if s not in SOURCES:
        raise ValueError(f"GRIDIRON_DATA_SOURCE must be one of {SOURCES}, got {s!r}")
    return s


SOURCE = _source()
SCHEMA = queries.SCHEMA
# the warehouse changes once a week; six hours keeps a long-running app reasonably fresh
TTL = timedelta(hours=6)
SNAPSHOT_URL = os.environ.get(
    "GRIDIRON_SNAPSHOT_URL",
    "https://github.com/ayushnair2/Gridiron-Warehouse/releases/download/data-latest")
SNAPSHOT_DIR = Path(os.environ.get("GRIDIRON_SNAPSHOT_DIR",
                                   Path(tempfile.gettempdir()) / "gridiron-snapshot"))
# how often a running app looks for a new snapshot, and retries after a failed download
SNAPSHOT_CHECK = timedelta(hours=1)
RETRY_AFTER_FAILURE = 300  # seconds
# session or token expiry, and a connection that dropped: worth one reconnect.
# anything else (a missing table, no privileges) is a real error and surfaces as-is
RECONNECT_ERRNOS = {390111, 390112, 390114, 250001, 250002}


# --- snowflake ---------------------------------------------------------------------

@st.cache_resource(show_spinner=False)
def _connection():
    """One key-pair connection per server process, shared by every session's queries."""
    # imported here, not at module level, so snapshot mode never loads the connector
    # or reads .env. ingest/ is a plain directory: reuse its key-pair connect()
    sys.path.append(str(REPO_ROOT / "ingest"))
    from dotenv import load_dotenv
    # db.py's own load_dotenv() resolves against the working directory; load the repo .env
    load_dotenv(REPO_ROOT / ".env")
    from db import connect
    return connect()


def _should_reconnect(conn, err: Exception) -> bool:
    return getattr(err, "errno", None) in RECONNECT_ERRNOS or conn.is_closed()


def _run(sql: str) -> pd.DataFrame:
    for attempt in (1, 2):
        conn = _connection()
        if conn.is_closed():
            _connection.clear()
            conn = _connection()
        cur = conn.cursor()
        try:
            return cur.execute(sql).fetch_pandas_all()
        except Exception as err:
            if attempt == 2 or not _should_reconnect(conn, err):
                raise
            _connection.clear()
        finally:
            cur.close()


@st.cache_data(ttl=TTL, show_spinner=False)
def query(sql: str) -> pd.DataFrame:
    return _run(sql)


# --- snapshot ----------------------------------------------------------------------

@dataclass
class SnapshotStatus:
    manifest: dict | None  # the snapshot being served, or None if there is none
    error: str | None  # why the latest refresh failed; the manifest is then the last good copy
    checked: float


@st.cache_resource(ttl=SNAPSHOT_CHECK, show_spinner="Loading this week's data…")
def _snapshot_status() -> SnapshotStatus:
    try:
        return SnapshotStatus(snapshot.refresh(SNAPSHOT_URL, SNAPSHOT_DIR), None, time.time())
    except Exception as err:  # any download, hash or format failure: fall back
        return SnapshotStatus(snapshot.current(SNAPSHOT_DIR), f"{type(err).__name__}: {err}", time.time())


def snapshot_status() -> SnapshotStatus:
    status = _snapshot_status()
    if status.error and time.time() - status.checked > RETRY_AFTER_FAILURE:
        _snapshot_status.clear()
        status = _snapshot_status()
    return status


@st.cache_data(show_spinner=False, max_entries=64)
def _read_file(name: str) -> pd.DataFrame:
    # keyed by the versioned file name, so a new snapshot is a new cache entry
    return pd.read_parquet(SNAPSHOT_DIR / name)


# --- both --------------------------------------------------------------------------

def _version() -> str:
    """Changes when the data does: the cache key for frames derived from a dataset."""
    if SOURCE == "snowflake":
        return ""
    m = snapshot_status().manifest
    return m["exported_at"] if m else ""


def dataset(name: str) -> pd.DataFrame | None:
    """One dataset from queries.DATASETS; None for a predictions table never written."""
    if SOURCE == "snowflake":
        try:
            return query(queries.DATASETS[name])
        except Exception as e:
            # a fresh warehouse has no PREDICTIONS tables yet; only that reads as no data,
            # so a permissions or network failure still surfaces
            if name in queries.PREDICTION_TABLES and "does not exist" in str(e):
                return None
            raise
    m = snapshot_status().manifest
    if m is None:
        raise RuntimeError("No data snapshot is available.")
    f = m["files"].get(name)
    return None if f is None else _read_file(f["file"])


def _lower(df: pd.DataFrame) -> pd.DataFrame:
    return df.rename(columns=str.lower)


def latest_snapshot(table: str) -> pd.DataFrame:
    """The newest published snapshot of a PREDICTIONS table, or empty if none exists."""
    df = dataset(table)
    return pd.DataFrame() if df is None else df


def snapshot_caption(df: pd.DataFrame) -> str:
    r = df.iloc[0]
    return (f"{int(r['SEASON'])} season as of week {int(r['AS_OF_WEEK'])} · "
            f"model {r['MODEL_VERSION']} · published {pd.Timestamp(r['RUN_TS']):%Y-%m-%d %H:%M} UTC")


@st.cache_data(ttl=TTL, show_spinner=False)
def _season_table(version: str) -> pd.DataFrame:
    return metrics.prepare(_lower(dataset("season_totals")))


def season_table() -> pd.DataFrame:
    return _season_table(_version())


@st.cache_data(ttl=TTL, show_spinner=False)
def _teams(version: str) -> pd.DataFrame:
    return _lower(dataset("teams")).set_index("team")


def teams() -> pd.DataFrame:
    return _teams(_version())


@st.cache_data(ttl=TTL, show_spinner=False)
def _player_games(version: str) -> pd.DataFrame:
    return _lower(dataset("player_games"))


def game_log(player_id: str) -> pd.DataFrame:
    g = _player_games(_version())
    return (g[g["player_id"] == player_id].drop(columns="player_id")
            .sort_values(["season", "week"]).reset_index(drop=True))


def player_weeks(season: int) -> pd.DataFrame:
    """Regular-season weeks of one season: plays (dropbacks + carries + targets) and EPA."""
    g = _player_games(_version())
    g = g[(g["season"] == int(season)) & (g["season_type"] == "REG")]
    return pd.DataFrame({"player_id": g["player_id"], "week": g["week"], "team": g["team"],
                         "plays": g["dropbacks"] + g["carries"] + g["targets"],
                         "epa": g["epa"]}).reset_index(drop=True)


@st.cache_data(ttl=TTL, show_spinner=False)
def _team_games(version: str) -> pd.DataFrame:
    g = _lower(dataset("team_games"))
    opp = g[["game_id", "team", "plays", "total_epa", "success_rate"]].rename(columns={
        "team": "opponent", "plays": "def_plays", "total_epa": "def_epa",
        "success_rate": "def_success_rate"})
    return g.merge(opp, on=["game_id", "opponent"], how="left")


def team_games() -> pd.DataFrame:
    """Every team-game with its defensive side attached (the opponent's offence that game)."""
    return _team_games(_version())


def qb_seasons() -> pd.DataFrame:
    return dataset("qb_seasons")


def team_splits() -> pd.DataFrame:
    return _lower(dataset("team_splits"))


def last_updated() -> pd.Timestamp | None:
    d = _lower(dataset("last_updated"))
    if d.empty:
        return None
    ts = pd.Timestamp(d["last_altered"].max())
    # LAST_ALTERED arrives in the Snowflake session's time zone; the pages print UTC
    return ts.tz_convert("UTC") if ts.tzinfo else ts


def data_date() -> str:
    """When the data on screen was produced, for the footer of every page."""
    if SOURCE == "snapshot":
        m = snapshot_status().manifest
        if m is None:
            return "No data loaded"
        return (f"Data through week {m['week']} of {m['season']}, exported "
                f"{pd.Timestamp(m['exported_at']):%Y-%m-%d %H:%M} UTC")
    updated = last_updated()
    return "No data loaded" if updated is None else f"Data updated {updated:%Y-%m-%d %H:%M} UTC"
