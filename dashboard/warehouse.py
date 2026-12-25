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
import teamstats

# Loaded tables are cached once per server and shared by every visitor. st.cache_data would
# give each page run its own copy, which with a few visitors at once is most of a small
# host's memory. With copy-on-write, _shared() hands out a view that costs nothing and
# copies a column only if a page changes it, so no page can alter the cached table.
pd.options.mode.copy_on_write = True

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


def _shared(df: pd.DataFrame) -> pd.DataFrame:
    return df.copy(deep=False)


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


@st.cache_resource(ttl=TTL, max_entries=32, show_spinner=False)
def _query(sql: str) -> pd.DataFrame:
    return _run(sql)


def query(sql: str) -> pd.DataFrame:
    return _shared(_query(sql))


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


@st.cache_resource(show_spinner=False, max_entries=16)
def _cached_file(name: str, _entry: dict) -> pd.DataFrame:
    # keyed by the content-hashed file name, so new data is a new cache entry. few
    # entries: parquet re-reads from disk in milliseconds
    return pd.read_parquet(snapshot.fetch(SNAPSHOT_URL, SNAPSHOT_DIR, _entry))


def _read_file(name: str, entry: dict) -> pd.DataFrame:
    return _shared(_cached_file(name, entry))


class DataUnavailable(Exception):
    """A file the page needs couldn't be downloaded; app.py shows a message for it."""


def _read_entry(key: str, whole: str) -> tuple[pd.DataFrame | None, bool]:
    """(frame, came from a whole-dataset file) for a manifest key, or its fallback."""
    m = snapshot_status().manifest
    if m is None:
        raise DataUnavailable("No data snapshot is available.")
    for k in dict.fromkeys((key, whole)):
        if k in m["files"]:
            return _read_file(m["files"][k]["file"], m["files"][k]), k != key
    return None, False


def _from_snapshot(key: str, whole: str) -> tuple[pd.DataFrame | None, bool]:
    try:
        return _read_entry(key, whole)
    except (OSError, ValueError):
        # the release may have moved on since this server last looked, and dropped the file:
        # look again now, and give up only if the fresh manifest's file fails too
        _snapshot_status.clear()
        try:
            return _read_entry(key, whole)
        except (OSError, ValueError) as err:
            raise DataUnavailable(key) from err


# --- both --------------------------------------------------------------------------

def data_version() -> str:
    """Changes when the data does: the cache key for frames derived from a dataset."""
    if SOURCE == "snowflake":
        return ""
    m = snapshot_status().manifest
    return m["exported_at"] if m else ""


def dataset(name: str, season: int | None = None) -> pd.DataFrame | None:
    """One dataset from queries.py (one season of it, for SEASON_DATASETS).

    None means "not published": a predictions table never written, or a dataset newer
    than the snapshot being served. Pages say so rather than failing.
    """
    if SOURCE == "snowflake":
        sql = queries.DATASETS[name] if season is None else queries.season_sql(name, season)
        try:
            return query(sql)
        except Exception as e:
            # a fresh warehouse has no PREDICTIONS tables yet; only that reads as no data,
            # so a permissions or network failure still surfaces
            if name in queries.PREDICTION_TABLES and "does not exist" in str(e):
                return None
            raise
    if season is None:
        return _from_snapshot(name, name)[0]
    # snapshots published before the season split hold the dataset in one file
    df, whole = _from_snapshot(f"{name}/{int(season)}", name)
    return df[df["SEASON"] == int(season)].reset_index(drop=True) if whole else df


def _lower(df: pd.DataFrame) -> pd.DataFrame:
    return df.rename(columns=str.lower)


def latest_snapshot(table: str) -> pd.DataFrame:
    """The newest published snapshot of a PREDICTIONS table, or empty if none exists."""
    df = dataset(table)
    return pd.DataFrame() if df is None else df


def stamp(ts) -> str:
    """The one way a time of day is printed on this site."""
    return f"{pd.Timestamp(ts):%-d %b %Y, %H:%M} UTC"


def snapshot_caption(df: pd.DataFrame) -> str:
    """The model run behind a page. A date only: the footer has the page's one time of day."""
    r = df.iloc[0]
    return (f"{int(r['SEASON'])} season as of week {int(r['AS_OF_WEEK'])} · "
            f"model {r['MODEL_VERSION']} · published {pd.Timestamp(r['RUN_TS']):%-d %b %Y}")


@st.cache_resource(ttl=TTL, max_entries=2, show_spinner=False)
def _season_table(version: str) -> pd.DataFrame:
    s = metrics.prepare(_lower(dataset("season_totals")))
    # links and joins use the franchise's current code; what a page prints is that season's
    for col in ("teams", "last_team"):
        s[f"{col}_then"] = [team_then(t, y) for t, y in zip(s[col], s["season"])]
    return s


def season_table() -> pd.DataFrame:
    return _shared(_season_table(data_version()))


@st.cache_resource(ttl=TTL, max_entries=2, show_spinner=False)
def _teams(version: str) -> pd.DataFrame:
    return _lower(dataset("teams")).set_index("team")


def teams() -> pd.DataFrame:
    return _shared(_teams(data_version()))


def _optional(name: str, season: int | None = None) -> pd.DataFrame:
    df = dataset(name, season)
    return pd.DataFrame() if df is None else _lower(df)


def player_games(season: int) -> pd.DataFrame:
    """Every player-game of one season, playoffs included."""
    return _optional("player_games", season)


def game_log(player_id: str, season: int) -> pd.DataFrame:
    g = player_games(season)
    return g[g["player_id"] == player_id].drop(columns="player_id").sort_values("week").reset_index(drop=True)


def player_weeks(season: int) -> pd.DataFrame:
    """Regular-season weeks of one season: plays (dropbacks + carries + targets) and EPA."""
    g = player_games(season)
    g = g[g["season_type"] == "REG"]
    return pd.DataFrame({"player_id": g["player_id"], "week": g["week"], "team": g["team"],
                         "plays": g["dropbacks"] + g["carries"] + g["targets"],
                         "epa": g["epa"]}).reset_index(drop=True)


def games() -> pd.DataFrame:
    """Every played game since 1999. Empty if the snapshot predates game pages."""
    return _optional("games")


def game_plays(season: int, game_id: str) -> pd.DataFrame:
    """Win probability by play for one game, in order."""
    p = _optional("game_plays", season)
    return p if p.empty else p[p["game_id"] == game_id].sort_values("play_number").reset_index(drop=True)


def passing_zones(season: int) -> pd.DataFrame:
    """Throws by depth and direction (2006 on), for every passer, receiver and 'LEAGUE'."""
    return _optional("passing_zones", season)


def splits(season: int) -> pd.DataFrame:
    """Plays by situation for players and teams."""
    return _optional("splits", season)


def receiver_usage() -> pd.DataFrame:
    return _optional("receiver_usage")


def similar_seasons() -> pd.DataFrame:
    return _optional("similar_seasons")


def teams_in(season: int) -> pd.DataFrame:
    """teams() with each franchise's name in that season: the 2000 Rams were in St. Louis."""
    info, old = teams().copy(), _optional("team_names")
    if not old.empty:
        old = old[(old["first_season"] <= season) & (season <= old["last_season"])]
        info.loc[old["team"], ["team_name", "team_nick"]] = old[["team_name", "team_nick"]].to_numpy()
    return info


@st.cache_resource(ttl=TTL, max_entries=2, show_spinner=False)
def _codes_then(version: str) -> dict[tuple[str, int], str]:
    """(team, season) -> the code the team used then, where it wasn't today's. Game ids keep it."""
    g = team_games().drop_duplicates(["team", "season"])
    then = [i.split("_")[3 if h == t else 2] for t, h, i in zip(g["team"], g["home_team"], g["game_id"])]
    return {(t, int(y)): c for t, y, c in zip(g["team"], g["season"], then) if c != t}


def team_then(codes: str, season: int) -> str:
    """Team codes as they were in that season, for display: "LA/SF" in 1999 is "STL/SF"."""
    old = _codes_then(data_version())
    return "/".join(old.get((t, int(season)), t) for t in codes.split("/"))


@st.cache_resource(ttl=TTL, max_entries=2, show_spinner=False)
def _team_games(version: str) -> pd.DataFrame:
    g = _lower(dataset("team_games"))
    opp = g[["game_id", "team", "plays", "total_epa", "success_rate"]].rename(columns={
        "team": "opponent", "plays": "def_plays", "total_epa": "def_epa",
        "success_rate": "def_success_rate"})
    return g.merge(opp, on=["game_id", "opponent"], how="left")


def team_games() -> pd.DataFrame:
    """Every team-game with its defensive side attached (the opponent's offence that game)."""
    return _shared(_team_games(data_version()))


def qb_seasons() -> pd.DataFrame:
    df = dataset("qb_seasons")
    return pd.DataFrame(columns=["SEASON", "TEAM_GAMES"]) if df is None else df


def team_splits() -> pd.DataFrame:
    return _lower(dataset("team_splits"))


def last_updated() -> pd.Timestamp | None:
    d = _lower(dataset("last_updated"))
    if d.empty:
        return None
    ts = pd.Timestamp(d["last_altered"].max())
    # LAST_ALTERED arrives in the Snowflake session's time zone; the pages print UTC
    return ts.tz_convert("UTC") if ts.tzinfo else ts


def data_state() -> str:
    """The season and week on screen, for the top bar."""
    g = team_games()
    if g.empty:
        return ""
    season, week = teamstats.current_week(g)
    return f"{season} · week {week}"


def data_date() -> str:
    """When the data on screen was produced, for the footer of every page."""
    if SOURCE == "snapshot":
        m = snapshot_status().manifest
        if m is None:
            return "No data loaded"
        return f"Data through week {m['week']} of {m['season']}, exported {stamp(m['exported_at'])}"
    updated = last_updated()
    return "No data loaded" if updated is None else f"Data updated {stamp(updated)}"
