"""Data for every page, from the warehouse or from the weekly snapshot.

GRIDIRON_DATA_SOURCE picks the source: `warehouse` (the default, for local use) runs
the queries in queries.py; `snapshot` reads the same queries' results from the parquet
files the pipeline publishes, and never imports the connector or reads a secret.
Either way a page gets the same frames, sliced the same way.
"""

import ctypes
import gc
import os
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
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
SOURCES = ("warehouse", "snapshot")


def _source() -> str:
    s = os.environ.get("GRIDIRON_DATA_SOURCE", "warehouse").strip().lower()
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


# --- warehouse ---------------------------------------------------------------------

@st.cache_resource(show_spinner=False)
def _connection():
    """One connection per server process, shared by every session's queries."""
    # imported here, not at module level, so snapshot mode never loads the connector
    # or reads .env. ingest/ is a plain directory: reuse its connect()
    sys.path.append(str(REPO_ROOT / "ingest"))
    from dotenv import load_dotenv
    # db.py's own load_dotenv() resolves against the working directory; load the repo .env
    load_dotenv(REPO_ROOT / ".env")
    from db import connect
    return connect(read_only=True)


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


_LIBC = ctypes.CDLL("libc.so.6") if sys.platform == "linux" else None
if _LIBC is not None:
    # M_ARENA_MAX: each visitor's page runs in its own thread, and by default every thread gets a
    # pool of memory that is never handed back. two shared ones are enough here
    _LIBC.mallopt(-8, 2)
    # M_MMAP_THRESHOLD: blocks over 256 KB (tables, images) get their own mapping and leave with it.
    # by default the limit creeps up to 32 MB as such blocks are freed, they land in the shared heap,
    # and 325 MB of a 480 MB process was found to be holes between them
    _LIBC.mallopt(-3, 256 * 1024)
_tidied = 0.0


def give_back_memory(every: float = 0) -> None:
    """Return freed memory to the system; with `every`, collect garbage too, at most once in that
    many seconds. Arrow and the C
    allocator both keep what a large load used, several times the size of the table left
    behind, and the host's limit counts it."""
    global _tidied
    if every:
        if time.time() - _tidied < every:
            return
        _tidied = time.time()
        gc.collect()  # in place of Streamlit's after every page run (.streamlit/config.toml)
        if not gc.get_freeze_count():
            gc.freeze()  # the libraries' own objects never go away, so later rounds skip them
    pa.default_memory_pool().release_unused()
    if _LIBC is not None:
        _LIBC.malloc_trim(0)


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


@st.cache_resource(show_spinner=False, max_entries=6)
def _cached_file(name: str, _entry: dict) -> pd.DataFrame:
    # keyed by the content-hashed file name, so new data is a new cache entry. few
    # entries: parquet re-reads from disk in milliseconds
    df = pd.read_parquet(snapshot.fetch(SNAPSHOT_URL, SNAPSHOT_DIR, _entry))
    give_back_memory()
    return df


def _load_file(entry: dict, coded: bool = False) -> pd.DataFrame:
    try:
        path = snapshot.fetch(SNAPSHOT_URL, SNAPSHOT_DIR, entry)
        if not coded:
            return pd.read_parquet(path)
        # repeated text stays as codes from the file on, so loading never holds it all as strings
        text = [f.name for f in pq.read_schema(path) if pa.types.is_string(f.type)]
        return pq.read_table(path, read_dictionary=text).to_pandas(self_destruct=True, split_blocks=True)
    except (OSError, ValueError) as err:
        # the release may have moved on: the next run looks again
        _snapshot_status.clear()
        raise DataUnavailable(entry["file"]) from err


def _read_file(name: str, entry: dict) -> pd.DataFrame:
    return _shared(_cached_file(name, entry))


class DataUnavailable(Exception):
    """A file the page needs couldn't be downloaded; app.py shows a message for it."""


def _read_entry(key: str, whole: str, only: tuple[str, str] | None = None) -> tuple[pd.DataFrame | None, bool]:
    """(frame, came from a whole-dataset file) for a manifest key, or its fallback. `only`, a
    column and a value, reads just those rows and caches nothing."""
    m = snapshot_status().manifest
    if m is None:
        raise DataUnavailable("No data snapshot is available.")
    for k in dict.fromkeys((key, whole)):
        if k in m["files"]:
            entry = m["files"][k]
            if only:
                path = snapshot.fetch(SNAPSHOT_URL, SNAPSHOT_DIR, entry)
                return pd.read_parquet(path, filters=[(only[0], "==", only[1])]), k != key
            return _read_file(entry["file"], entry), k != key
    return None, False


def _from_snapshot(key: str, whole: str, only: tuple[str, str] | None = None) -> tuple[pd.DataFrame | None, bool]:
    try:
        return _read_entry(key, whole, only)
    except (OSError, ValueError):
        # the release may have moved on since this server last looked, and dropped the file:
        # look again now, and give up only if the fresh manifest's file fails too
        _snapshot_status.clear()
        try:
            return _read_entry(key, whole, only)
        except (OSError, ValueError) as err:
            raise DataUnavailable(key) from err


# --- both --------------------------------------------------------------------------

def data_version() -> str:
    """Changes when the data does: the cache key for frames derived from a dataset."""
    if SOURCE == "warehouse":
        return ""
    m = snapshot_status().manifest
    return m["exported_at"] if m else ""


def dataset(name: str, season: int | None = None) -> pd.DataFrame | None:
    """One dataset from queries.py (one season of it, for SEASON_DATASETS).

    None means "not published": a predictions table never written, or a dataset newer
    than the snapshot being served. Pages say so rather than failing.
    """
    if SOURCE == "warehouse":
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
        s[f"{col}_then"] = teams_then(s[col], s["season"])
    return s


def season_table() -> pd.DataFrame:
    return _shared(_season_table(data_version()))


@st.cache_resource(ttl=TTL, max_entries=2, show_spinner=False)
def _player_index(version: str) -> pd.DataFrame:
    return metrics.player_index(season_table())


def player_index() -> pd.DataFrame:
    """One row per player with the label a name box shows, built once per data version."""
    return _shared(_player_index(data_version()))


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
    if SOURCE == "snapshot":
        # a season of plays is 45,000 rows with their descriptions; a page needs about 180
        p = _from_snapshot(f"game_plays/{int(season)}", "game_plays", ("GAME_ID", game_id))[0]
        p = pd.DataFrame() if p is None else _lower(p)
    else:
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


def _compact(df: pd.DataFrame) -> pd.DataFrame:
    """The same values in a fraction of the memory: codes for repeated text, small integers.

    The all-seasons tables have hundreds of thousands of rows and stay loaded for every
    visitor, so this is what keeps them affordable on a small host. EPA stays float64."""
    out = {}
    for c, col in df.items():
        if col.dtype == object or isinstance(col.dtype, pd.StringDtype):
            first = col.dropna()
            if len(first) and isinstance(first.iloc[0], str):
                col = col.astype("category")
        if c not in ("epa", "snap_share") and pd.api.types.is_numeric_dtype(col) and not pd.api.types.is_bool_dtype(col):
            # a column with gaps can't be an integer, but whole numbers and half sacks fit float32
            col = (col.astype("float32") if col.isna().any() or (col % 1 != 0).any()
                   else pd.to_numeric(col, downcast="integer"))
        out[c] = col
    return pd.DataFrame(out, copy=False)


# pages run at once, whoever asks. Python runs one thread at a time anyway: with sixteen going,
# two fifths of the CPU went on handing turns round, and everyone finished last
PAGES_AT_ONCE = threading.BoundedSemaphore(3)

# held while a question runs over an all-seasons table. each needs up to 60 MB for a moment, so
# eight visitors asking at once must take turns
ONE_AT_A_TIME = threading.Lock()


@st.cache_resource(ttl=TTL, max_entries=8, show_spinner=False)
def _all_seasons(name: str, version: str) -> pd.DataFrame:
    df = _load_all_seasons(name)
    give_back_memory()
    return df


def _load_all_seasons(name: str) -> pd.DataFrame:
    if SOURCE == "snapshot":
        # not through _read_file: its cache would hold the uncompacted copy as well
        entry = snapshot_status().manifest["files"].get(name)
        if entry is None:
            return pd.DataFrame()
        return _compact(_lower(_load_file(entry, coded=True)))
    return _compact(_optional(name))


def all_games(table: str) -> pd.DataFrame:
    """Every player-game since 1999, all season types. table: offence, defence, kicking, punting or return.

    Empty if the snapshot being served predates it."""
    return _shared(_all_seasons({"offence": "all_player_games", "defence": "defender_games",
                                 "kicking": "kicker_games", "punting": "punter_games",
                                 "return": "returner_games"}[table], data_version()))


def defender_seasons() -> pd.DataFrame:
    return _optional("defender_seasons")


@st.cache_resource(ttl=TTL, max_entries=2, show_spinner=False)
def _defenders_of(season: int, version: str) -> pd.DataFrame:
    if SOURCE == "snapshot":
        d = _from_snapshot("defender_seasons", "defender_seasons", ("SEASON", season))[0]
        return pd.DataFrame() if d is None else _lower(d)
    d = defender_seasons()
    return d if d.empty else d[d["season"] == season]


def defenders_of(season: int) -> pd.DataFrame:
    """One season of defender_seasons(). Home needs two short lists from it, not every season in memory."""
    return _shared(_defenders_of(season, data_version()))


def plays_defence(player_id: str) -> bool:
    """Whether a player has ten tackles in some season, read from that player's rows alone: everybody's are 23 MB."""
    if SOURCE == "snapshot":
        d = _from_snapshot("defender_seasons", "defender_seasons", ("PLAYER_ID", player_id))[0]
        d = pd.DataFrame() if d is None else _lower(d)
    else:
        d = defender_seasons()
        d = d if d.empty else d[d["player_id"] == player_id]
    return not d.empty and bool((d["tackles"] >= 10).any())


def kicker_seasons() -> pd.DataFrame:
    return _optional("kicker_seasons")


def punter_seasons() -> pd.DataFrame:
    return _optional("punter_seasons")


def returner_seasons() -> pd.DataFrame:
    return _optional("returner_seasons")


def roster_players() -> pd.DataFrame:
    """Everyone on a roster since 1999, a row each: who they are and where they were drafted. Empty if
    the snapshot being served predates it. position_group is called group, as in season_table()."""
    return _shared(_all_seasons("roster_players", data_version())).rename(columns={"position_group": "group"})


def roster_seasons() -> pd.DataFrame:
    """A row per player and season on a roster: teams, status, games and snaps. Empty if the snapshot
    being served predates it."""
    return _shared(_all_seasons("roster_seasons", data_version())).rename(columns={"position_group": "group"})


def ids_by_page() -> dict[str, set]:
    """Each player page's address -> the ids it has, for seasonhub.player_page()."""
    frames = {"player": season_table(), "defenders": defender_seasons(), "kickers": kicker_seasons(),
              "punters": punter_seasons(), "returners": returner_seasons(), "roster": roster_players()}
    return {page: set(d["player_id"]) if len(d) else set() for page, d in frames.items()}


def team_seasons() -> pd.DataFrame:
    """Records and playoff results per team and season. Win % to three places with halves up, as the NFL
    prints it: Python's own formatting makes 9-7 (.5625) .562."""
    t = _optional("team_seasons")
    return t if t.empty else t.assign(win_pct=np.floor(t["win_pct"].astype(float) * 1000 + 0.5) / 1000)


def award_winners() -> pd.DataFrame:
    return _optional("award_winners")


def draft_picks() -> pd.DataFrame:
    return _optional("draft_picks")


def upcoming_games() -> pd.DataFrame:
    return _optional("upcoming_games")


def injuries() -> pd.DataFrame:
    """The latest week's injury report."""
    return _optional("injuries")


def teams_in(season: int) -> pd.DataFrame:
    """teams() with each franchise's name in that season: the 2000 Rams were in St. Louis."""
    info, old = teams().copy(), _optional("team_names")
    if not old.empty:
        old = old[(old["first_season"] <= season) & (season <= old["last_season"])]
        info.loc[old["team"], ["team_name", "team_nick"]] = old[["team_name", "team_nick"]].to_numpy()
    return info


@st.cache_resource(ttl=TTL, max_entries=2, show_spinner=False)
def _codes_by_season(version: str) -> dict[tuple[str, int], str]:
    """(team, season) -> the code the team used then, where it wasn't today's. Game ids keep it."""
    g = team_games().drop_duplicates(["team", "season"])
    then = [i.split("_")[3 if h == t else 2] for t, h, i in zip(g["team"], g["home_team"], g["game_id"])]
    return {(t, int(y)): c for t, y, c in zip(g["team"], g["season"], then) if c != t}


def codes_then() -> dict[tuple[str, int], str]:
    """(today's code, season) -> the code of the time, for the teams that have moved since."""
    return _codes_by_season(data_version())


def teams_then(codes, seasons) -> list[str]:
    """team_then() for a whole column: one cache lookup, not one per row."""
    old = codes_then()
    return ["/".join(old.get((t, y), t) for t in str(c).split("/")) for c, y in zip(codes, map(int, seasons))]


def team_then(codes: str, season: int) -> str:
    """Team codes as they were in that season, for display: "LA/SF" in 1999 is "STL/SF"."""
    old = codes_then()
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
    # LAST_ALTERED arrives in the session's time zone; the pages print UTC
    return ts.tz_convert("UTC") if ts.tzinfo else ts


def data_state() -> str:
    """The season and week on screen, for the top bar."""
    g = team_games()
    if g.empty:
        return ""
    return f"{teamstats.current_week(g)[0]} · {week_words()}"


def week_words() -> str:
    """ "week 15", or "week 15 and part of week 16": what every page and graphic says the data covers."""
    return teamstats.week_words(team_games(), upcoming_games())


def data_date() -> str:
    """When the data on screen was produced, for the footer of every page."""
    if SOURCE == "snapshot":
        m = snapshot_status().manifest
        if m is None:
            return "No data loaded"
        through = f"week {m['week']}" if team_games().empty else week_words()
        return f"Data through {through} of {m['season']}, exported {stamp(m['exported_at'])}"
    updated = last_updated()
    return "No data loaded" if updated is None else f"Data updated {stamp(updated)}"
