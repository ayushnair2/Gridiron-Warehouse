"""Export the dashboard's datasets to parquet, with a manifest. The pipeline's last task.

    python snapshot/export.py --out <dir>

Runs each query in dashboard/queries.py (the app's own SQL, not a copy) and writes
its result to <name>[.<season>].<hash>.parquet. The hash is of the content, so a new
export never overwrites a file the published manifest still points at, and a season
that hasn't changed keeps its name and isn't uploaded again. manifest.json is written
last, listing each file's rows, bytes and sha256, the season and week the data runs
through, and the model versions in the PREDICTIONS tables.
"""

import argparse
import json
import sys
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


def export(conn, out: Path, now: datetime | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in [*out.glob("*.parquet"), out / snapshot.MANIFEST]:
        old.unlink(missing_ok=True)
    now = now or datetime.now(timezone.utc).replace(microsecond=0)
    cur = conn.cursor()
    files, frames = {}, {}

    def write(key: str, df, **extra) -> None:
        # each whole-number column as narrow as its values allow: the site keeps these in memory
        ints = df.select_dtypes("int64")
        df = df.assign(**ints.apply(pd.to_numeric, downcast="integer"))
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
            write(f"history/{name}", cur.execute(queries.history_sql(name)).fetch_pandas_all(), lazy=True)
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
    (out / snapshot.MANIFEST).write_text(json.dumps(manifest, indent=2))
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
