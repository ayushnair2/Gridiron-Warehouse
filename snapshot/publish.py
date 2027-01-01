"""Publish an export to the one GitHub Release the public app reads, replacing last week's.

    python snapshot/publish.py <export dir> [--tag data-latest]

Order matters, because the app may download at any moment:
  1. the data files go up under their content-hashed names; the live manifest doesn't
     name them yet, so nothing reads them. a file already there is unchanged data
  2. the new manifest goes up as manifest.next.json, the old manifest is deleted and
     the new one renamed into its place: the switch, two API calls
  3. files named by neither the new manifest nor the one it replaced are deleted
A failure in 1 or in the upload of 2 leaves the old manifest and every file it names
in place. The app checks each file's hash against the manifest, so it can never
combine files from two exports. Needs `gh` with a token that can write releases.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MANIFEST, STAGED = "manifest.json", "manifest.next.json"
NOTES = ("Weekly export of the tables the Gridiron Warehouse dashboard reads, replaced by the "
         "pipeline each week. NFL data from nflverse (https://github.com/nflverse), licensed "
         "CC BY 4.0. Draft careers, snap counts and coverage stats reach nflverse from Pro Football "
         "Reference, whose Approximate Value is the career_value column. Projections and "
         "award probabilities are model estimates.")


class GhRelease:
    def __init__(self, tag: str):
        self.tag = tag

    def _gh(self, *args: str, capture: bool = True) -> str:
        return subprocess.run(["gh", *args], check=True, text=True,
                              capture_output=capture).stdout

    def exists(self) -> bool:
        return subprocess.run(["gh", "release", "view", self.tag], capture_output=True).returncode == 0

    def create(self) -> None:
        self._gh("release", "create", self.tag, "--title", "Weekly data snapshot", "--notes", NOTES,
                 "--latest=false")

    def describe(self) -> None:
        self._gh("release", "edit", self.tag, "--notes", NOTES)

    def assets(self) -> dict[str, int]:
        # the assets endpoint, paginated: a release listing isn't guaranteed to hold them all
        rid = self._gh("api", f"repos/{{owner}}/{{repo}}/releases/tags/{self.tag}", "--jq", ".id").strip()
        out = self._gh("api", "--paginate", f"repos/{{owner}}/{{repo}}/releases/{rid}/assets?per_page=100",
                       "--jq", ".[] | [.name, .id, .state] | @tsv")
        rows = [line.split("\t") for line in out.splitlines() if line]
        # an upload cut off part-way leaves an asset that never reached "uploaded"
        for name, _, state in rows:
            if state != "uploaded":
                self.delete(name)
        return {name: int(i) for name, i, state in rows if state == "uploaded"}

    def upload_many(self, paths: list[Path]) -> None:
        for i in range(0, len(paths), 20):
            self._gh("release", "upload", self.tag, *map(str, paths[i:i + 20]))

    def upload(self, path: Path, name: str | None = None) -> None:
        if name and name != path.name:  # gh names an asset after its file
            tmp = Path(tempfile.mkdtemp()) / name
            shutil.copyfile(path, tmp)
            path = tmp
        self._gh("release", "upload", self.tag, str(path))

    def download(self, name: str) -> bytes:
        return subprocess.run(["gh", "release", "download", self.tag, "--pattern", name, "--output", "-"],
                              check=True, capture_output=True).stdout

    def delete(self, name: str) -> None:
        self._gh("release", "delete-asset", self.tag, name, "--yes")

    def rename(self, asset_id: int, name: str) -> None:
        self._gh("api", "--method", "PATCH", f"repos/{{owner}}/{{repo}}/releases/assets/{asset_id}",
                 "-f", f"name={name}")


def load_export(export_dir: Path) -> dict:
    """The export's manifest, after checking every file it names is there and intact."""
    m = json.loads((export_dir / MANIFEST).read_text())
    for name, f in m["files"].items():
        data = (export_dir / f["file"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != f["sha256"]:
            raise ValueError(f"{f['file']} does not match its manifest entry")
    extra = {p.name for p in export_dir.glob("*.parquet")} - {f["file"] for f in m["files"].values()}
    if extra:
        raise ValueError(f"files not in the manifest: {sorted(extra)}")
    return m


def publish(export_dir: Path, release) -> dict:
    m = load_export(export_dir)
    if not release.exists():
        release.create()
    release.describe()  # the credit must match the files, on a release made long ago too
    assets = release.assets()
    previous = json.loads(release.download(MANIFEST)) if MANIFEST in assets else None
    lost = [k for k, f in previous["files"].items() if k.startswith("history/") and f.get("weeks", 1) > m["files"].get(k, {}).get("weeks", 0)] if previous else []
    if lost:  # the release is the only copy
        raise ValueError(f"this export has fewer weeks of past predictions than the release: {lost}")

    new = sorted({f["file"] for f in m["files"].values()} - set(assets))
    release.upload_many([export_dir / name for name in new])  # 1. data
    print(f"uploaded {len(new)} new file(s); {len(m['files']) - len(new)} unchanged")

    if STAGED in assets:  # left by a run that failed between upload and rename
        release.delete(STAGED)
    release.upload(export_dir / MANIFEST, name=STAGED)  # 2. the switch
    if MANIFEST in assets:
        release.delete(MANIFEST)
    release.rename(release.assets()[STAGED], MANIFEST)

    if previous is None and len(assets) > 1:
        # a run that failed mid-switch left no live manifest, so which files running apps
        # still read isn't known: leave everything for next week's prune
        return m
    keep = {MANIFEST} | {f["file"] for snap in (m, previous) if snap for f in snap["files"].values()}
    for name in release.assets():  # 3. prune
        if name not in keep:
            release.delete(name)
    return m


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("export_dir", type=Path)
    parser.add_argument("--tag", default="data-latest")
    args = parser.parse_args()
    m = publish(args.export_dir, GhRelease(args.tag))
    print(f"published {len(m['files'])} files exported {m['exported_at']} "
          f"(week {m['week']} of {m['season']}) to release {args.tag}")


if __name__ == "__main__":
    sys.exit(main())
