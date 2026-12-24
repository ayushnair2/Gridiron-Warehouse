"""Download and verify the weekly data snapshot published to a GitHub Release.

The release holds versioned parquet files and a manifest naming each file with its
row count and sha256. A refresh downloads the manifest, then every file a page always needs,
and checks each hash. Only when all of them verify does `current.json` (a copy of
that manifest) get replaced, in one rename. So the app reads either the old set or
the new set, never a mix, and a failed download leaves the last good copy in place.

Files marked `lazy` (one season of plays, say) are downloaded by fetch() when a page
first needs them, checked against the same manifest, so they can't mix sets either.

Standard library only: no Snowflake, no secrets.
"""

import hashlib
import json
import os
import tempfile
import urllib.request
from pathlib import Path

MANIFEST = "manifest.json"
CURRENT = "current.json"
# 2 split the large tables by season. this app reads both; an app that only knows 1 refuses
# a 2 and keeps its last good copy
FORMAT = 2
READABLE = {1, 2}
TIMEOUT = 30


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "gridiron-warehouse-dashboard"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return r.read()


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_atomic(path: Path, data: bytes) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def check_manifest(m: dict) -> dict:
    if m.get("format") not in READABLE or not isinstance(m.get("files"), dict) or not m["files"]:
        raise ValueError("not a snapshot manifest this app can read")
    for name, f in m["files"].items():
        # file names come from the release; never let one point outside the cache dir
        if Path(f["file"]).name != f["file"] or not f["file"].endswith(".parquet"):
            raise ValueError(f"bad file name in manifest for {name}: {f['file']!r}")
    return m


def fetch(base_url: str, cache_dir: Path, entry: dict) -> Path:
    """The local path of one manifest entry, downloading and verifying it if needed."""
    path = cache_dir / entry["file"]
    if path.exists() and sha256(path) == entry["sha256"]:
        return path
    data = _get(f"{base_url.rstrip('/')}/{entry['file']}")
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise ValueError(f"{entry['file']} does not match the manifest's hash")
    _write_atomic(path, data)
    return path


def refresh(base_url: str, cache_dir: Path) -> dict:
    """Download the published snapshot into cache_dir and make it current. Raises on any failure."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    m = check_manifest(json.loads(_get(f"{base_url.rstrip('/')}/{MANIFEST}")))
    for f in m["files"].values():
        if not f.get("lazy"):
            fetch(base_url, cache_dir, f)
    previous = current(cache_dir)
    _write_atomic(cache_dir / CURRENT, json.dumps(m).encode())
    # keep the previous set too, for a session still reading it; anything older goes
    keep = {f["file"] for snap in (m, previous) if snap for f in snap["files"].values()}
    for old in cache_dir.glob("*.parquet"):
        if old.name not in keep:
            old.unlink(missing_ok=True)
    return m


def current(cache_dir: Path) -> dict | None:
    """The last snapshot that downloaded and verified completely, or None."""
    try:
        m = check_manifest(json.loads((cache_dir / CURRENT).read_text()))
    except (OSError, ValueError):
        return None
    if all((cache_dir / f["file"]).exists() for f in m["files"].values() if not f.get("lazy")):
        return m
    return None
