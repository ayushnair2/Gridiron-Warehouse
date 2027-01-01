"""Export the dashboard's datasets to parquet, with a manifest. The pipeline's last task.

    python snapshot/export.py --out <dir>

Runs each query in dashboard/queries.py (the app's own SQL, not a copy) and writes
its result to <name>[.<season>].<hash>.parquet. The hash is of the content, so a new
export never overwrites a file the published manifest still points at, and a season
that hasn't changed keeps its name and isn't uploaded again. manifest.json is written
last, listing each file's rows, bytes and sha256, the season and week the data runs
through, and the model versions in the PREDICTIONS tables.

weekly.py then draws the week's graphics from those files, and the manifest is written again
with them in it. That step may fail: the export is already complete without it.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import traceback
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "dashboard"), str(ROOT / "ingest")]

import queries  # noqa: E402
import snapshot  # noqa: E402
import teamstats  # noqa: E402

ATTRIBUTION = ("NFL data from nflverse (https://github.com/nflverse), licensed CC BY 4.0. "
               "Draft careers, snap counts and coverage stats reach nflverse from Pro Football "
               "Reference, whose Approximate Value is the career_value column. Projections and award probabilities are model estimates.")
WEEKLY = "weekly_graphics"
WEEKLY_TIMEOUT = 900  # seconds; it takes under one minute
# nflverse's own player stats. the offence on this site is added up from the play-by-play instead,
# so these are what the week's picks are checked against. never published
OFFICIAL = f"""
-- q:official_player_stats
select player_id, game_id, season, week, season_type, team, passing_yards, attempts, passing_tds, rushing_yards, carries,
       rushing_tds, receiving_yards, receptions, receiving_tds, def_sacks, def_interceptions, fg_made, fg_long
from {queries.A}.STG_PLAYER_STATS
where season = {{season}}
"""


def weekly_graphics(out: Path, conn, season: int) -> pd.DataFrame:
    """The week's graphics, from the finished export in `out`. Raises if they can't be made.

    In a process of its own: it runs the dashboard's code, whose packages the Airflow image keeps
    apart (GRIDIRON_DASHBOARD_PYTHON), and a crash, a hang or no memory left there ends only there."""
    with tempfile.TemporaryDirectory() as tmp:
        cache, official, result = (Path(tmp) / x for x in ("cache", "official.parquet", "weekly.parquet"))
        cache.mkdir()
        for f in out.glob("*.parquet"):  # the app's cache already holds every file, so nothing is copied
            (cache / f.name).symlink_to(f.resolve())
        conn.cursor().execute(OFFICIAL.format(season=int(season))).fetch_pandas_all().to_parquet(official, index=False)
        subprocess.run([os.environ.get("GRIDIRON_DASHBOARD_PYTHON", sys.executable), str(ROOT / "snapshot" / "weekly.py"), str(official), str(result)],
                       check=True, timeout=WEEKLY_TIMEOUT,
                       env={**os.environ, "GRIDIRON_DATA_SOURCE": "snapshot", "GRIDIRON_SNAPSHOT_URL": out.resolve().as_uri(),
                            "GRIDIRON_SNAPSHOT_DIR": str(cache), "STREAMLIT_LOGGER_LEVEL": "error"})
        return pd.read_parquet(result)


def export(conn, out: Path, now: datetime | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in [*out.glob("*.parquet"), out / snapshot.MANIFEST]:
        old.unlink(missing_ok=True)
    now = now or datetime.now(timezone.utc).replace(microsecond=0)
    cur = conn.cursor()
    files, frames = {}, {}

    def write(key: str, df, **extra) -> None:
        tmp = out / "writing.parquet"
        df.to_parquet(tmp, index=False)
        digest = snapshot.sha256(tmp)
        path = tmp.rename(out / f"{key.replace('/', '.')}.{digest[:16]}.parquet")
        files[key] = {"file": path.name, "rows": len(df), "bytes": path.stat().st_size,
                      "sha256": digest, **extra}

    for name, sql in queries.DATASETS.items():
        try:
            df = cur.execute(sql).fetch_pandas_all()
        except Exception as e:
            # a predictions table never written is "no data" in the app too
            if name in queries.PREDICTION_TABLES and "does not exist" in str(e):
                continue
            raise
        write(name, df, **({"lazy": True} if name in queries.LAZY else {}))
        frames[name] = df
        if name in queries.PREDICTION_TABLES:  # every week so far: history.py loads it back next week
            past = cur.execute(queries.history_sql(name)).fetch_pandas_all()
            write(f"history/{name}", past, lazy=True, weeks=len(past[["SEASON", "AS_OF_WEEK"]].drop_duplicates()))
    for season in sorted(frames["team_games"]["SEASON"].unique()):
        for name in queries.SEASON_DATASETS:
            df = cur.execute(queries.season_sql(name, season)).fetch_pandas_all()
            if len(df):  # passing zones start in 2006
                write(f"{name}/{int(season)}", df, lazy=True)
    season, week = teamstats.current_week(frames["team_games"].rename(columns=str.lower))
    manifest = {
        "format": snapshot.FORMAT,
        "exported_at": now.isoformat(),
        "season": season,
        "week": week,
        "schema": queries.SCHEMA,
        "model_versions": {t: sorted(frames[t]["MODEL_VERSION"].unique().tolist())
                           for t in queries.PREDICTION_TABLES if t in frames},
        "files": files,
        "attribution": ATTRIBUTION,
    }
    def save() -> None:  # under another name first, so there is never half a manifest
        tmp = out / f"{snapshot.MANIFEST}.tmp"
        tmp.write_text(json.dumps(manifest, indent=2))
        tmp.replace(out / snapshot.MANIFEST)
    save()
    try:
        weekly = weekly_graphics(out, conn, frames["games"]["SEASON"].max())
        if len(weekly):
            write(WEEKLY, weekly, lazy=True)
            save()
    except Exception:
        traceback.print_exc()
        print("WARNING: no graphics of the week. The rest of the export is complete and unaffected.", file=sys.stderr, flush=True)
        files.pop(WEEKLY, None)  # the manifest on disk never got it
        named = {f["file"] for f in files.values()}
        for stray in [*(p for p in out.glob("*.parquet") if p.name not in named), out / f"{snapshot.MANIFEST}.tmp"]:
            stray.unlink(missing_ok=True)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    from db import connect
    conn = connect()
    try:
        m = export(conn, args.out)
    finally:
        conn.close()
    print(f"exported {len(m['files'])} files through week {m['week']} of {m['season']}")
    groups = {}
    for key, f in m["files"].items():
        g = groups.setdefault(key.split("/")[0], [0, 0, 0])
        g[0], g[1], g[2] = g[0] + 1, g[1] + f["rows"], g[2] + f["bytes"]
    for name, (n, rows, size) in groups.items():
        print(f"  {name}: {n} file(s), {rows} rows, {size:,} bytes")
    startup = sum(f["bytes"] for f in m["files"].values() if not f.get("lazy"))
    print(f"total {sum(f['bytes'] for f in m['files'].values()):,} bytes, {startup:,} at app startup")
    print(f"model versions: {m['model_versions']}")


if __name__ == "__main__":
    main()
