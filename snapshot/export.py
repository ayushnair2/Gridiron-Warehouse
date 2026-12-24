"""Export the dashboard's datasets to parquet, with a manifest. The pipeline's last task.

    python snapshot/export.py --out <dir>

Runs each query in dashboard/queries.py (the app's own SQL, not a copy) and writes
its result to <name>.<export time>.parquet. Versioned names mean a new export never
overwrites a file the published manifest still points at. manifest.json is written
last, listing each file's rows, bytes and sha256, the season and week the data runs
through, and the model versions in the PREDICTIONS tables.
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "dashboard"), str(ROOT / "ingest")]

import queries  # noqa: E402
import snapshot  # noqa: E402
import teamstats  # noqa: E402

ATTRIBUTION = ("NFL data from nflverse (https://github.com/nflverse), licensed CC BY 4.0. "
               "Projections and award probabilities are model estimates.")


def export(conn, out: Path, now: datetime | None = None) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    for old in [*out.glob("*.parquet"), out / snapshot.MANIFEST]:
        old.unlink(missing_ok=True)
    now = now or datetime.now(timezone.utc).replace(microsecond=0)
    token = now.strftime("%Y%m%dT%H%M%SZ")
    cur = conn.cursor()
    files, frames = {}, {}
    for name, sql in queries.DATASETS.items():
        try:
            df = cur.execute(sql).fetch_pandas_all()
        except Exception as e:
            # a predictions table never written is "no data" in the app too
            if name in queries.PREDICTION_TABLES and "does not exist" in str(e):
                continue
            raise
        path = out / f"{name}.{token}.parquet"
        df.to_parquet(path, index=False)
        files[name] = {"file": path.name, "rows": len(df), "bytes": path.stat().st_size,
                       "sha256": snapshot.sha256(path)}
        frames[name] = df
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
    print(f"exported {len(m['files'])} datasets through week {m['week']} of {m['season']}")
    for name, f in m["files"].items():
        print(f"  {name}: {f['rows']} rows, {f['bytes']:,} bytes -> {f['file']}")
    print(f"model versions: {m['model_versions']}")


if __name__ == "__main__":
    main()
