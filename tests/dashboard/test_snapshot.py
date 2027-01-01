"""The public snapshot: export, publish order, and the app's download and fallback."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "dashboard"), str(ROOT / "snapshot")]

sys.path.insert(0, str(ROOT / "tests" / "dashboard"))

import publish  # noqa: E402
import snapshot  # noqa: E402


def _release(dirpath: Path, token: str, values: dict[str, list]) -> dict:
    """A directory laid out like the published release: versioned files + manifest."""
    dirpath.mkdir(parents=True, exist_ok=True)
    files = {}
    for name, v in values.items():
        path = dirpath / f"{name.replace('/', '.')}.{token}.parquet"
        pd.DataFrame({"X": v}).to_parquet(path, index=False)
        files[name] = {"file": path.name, "rows": len(v), "bytes": path.stat().st_size,
                       "sha256": snapshot.sha256(path)}
    m = {"format": 1, "exported_at": f"2026-12-{token}T03:00:00+00:00", "season": 2026, "week": 15,
         "model_versions": {}, "files": files}
    (dirpath / "manifest.json").write_text(json.dumps(m))
    return m


def _values(cache: Path, m: dict) -> dict:
    return {n: pd.read_parquet(cache / f["file"])["X"].tolist() for n, f in m["files"].items()}


# --- the app's download --------------------------------------------------------------

def test_refresh_downloads_verifies_and_makes_current(tmp_path):
    _release(tmp_path / "rel", "22", {"a": [1], "b": [2]})
    m = snapshot.refresh((tmp_path / "rel").as_uri(), tmp_path / "cache")
    assert snapshot.current(tmp_path / "cache") == m
    assert _values(tmp_path / "cache", m) == {"a": [1], "b": [2]}


def test_a_file_that_does_not_match_its_hash_keeps_the_old_set(tmp_path):
    rel, cache = tmp_path / "rel", tmp_path / "cache"
    _release(rel, "22", {"a": [1], "b": [2]})
    old = snapshot.refresh(rel.as_uri(), cache)
    # a new manifest is up, but one of its files is still last week's bytes: a mix
    new = _release(rel, "23", {"a": [10], "b": [20]})
    (rel / new["files"]["b"]["file"]).write_bytes((rel / old["files"]["b"]["file"]).read_bytes())
    with pytest.raises(ValueError, match="does not match"):
        snapshot.refresh(rel.as_uri(), cache)
    assert snapshot.current(cache) == old
    assert _values(cache, snapshot.current(cache)) == {"a": [1], "b": [2]}  # never a: 10 with b: 2


def test_a_missing_file_keeps_the_old_set(tmp_path):
    rel, cache = tmp_path / "rel", tmp_path / "cache"
    old = _release(rel, "22", {"a": [1], "b": [2]})
    snapshot.refresh(rel.as_uri(), cache)
    new = _release(rel, "23", {"a": [10], "b": [20]})
    (rel / new["files"]["b"]["file"]).unlink()  # the manifest names a file not uploaded
    with pytest.raises(OSError):
        snapshot.refresh(rel.as_uri(), cache)
    assert snapshot.current(cache) == old


def test_old_files_are_pruned_but_the_previous_set_is_kept(tmp_path):
    rel, cache = tmp_path / "rel", tmp_path / "cache"
    first = _release(rel, "21", {"a": [1]})
    snapshot.refresh(rel.as_uri(), cache)
    second = _release(rel, "22", {"a": [2]})
    snapshot.refresh(rel.as_uri(), cache)
    third = _release(rel, "23", {"a": [3]})
    snapshot.refresh(rel.as_uri(), cache)
    on_disk = {p.name for p in cache.glob("*.parquet")}
    assert on_disk == {second["files"]["a"]["file"], third["files"]["a"]["file"]}
    assert first["files"]["a"]["file"] not in on_disk


def test_no_copy_at_all_is_none(tmp_path):
    assert snapshot.current(tmp_path / "empty") is None


@pytest.mark.parametrize("bad", ["../escape.parquet", "/etc/x.parquet", "a.csv"])
def test_manifest_file_names_cannot_leave_the_cache(bad):
    with pytest.raises(ValueError):
        snapshot.check_manifest({"format": 1, "files": {"a": {"file": bad, "sha256": "0"}}})


def test_snapshot_mode_never_imports_the_connector_or_reads_secrets(tmp_path):
    """Load every dataset in a fresh interpreter and list what got imported."""
    rel = tmp_path / "rel"
    names = ["season_totals", "player_games/2024", "teams", "team_games", "qb_seasons", "team_splits",
             "last_updated", "games", "game_plays/2024"]
    _release(rel, "22", {n: [1] for n in names})
    code = f"""
import sys, warnings
warnings.simplefilter("ignore")
sys.path.insert(0, {str(ROOT / 'dashboard')!r})
import warehouse
assert warehouse.SOURCE == "snapshot"
for n in {names!r}:
    name, _, season = n.partition("/")
    assert len(warehouse.dataset(name, int(season) if season else None)) == 1
warehouse.latest_snapshot("PLAYER_PROJECTIONS")
bad = sorted(m for m in sys.modules if m.split(".")[0] in ("snowflake", "db", "dotenv"))
print("IMPORTED:", bad)
"""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("SNOWFLAKE_", "DBT_"))}
    env.update(GRIDIRON_DATA_SOURCE="snapshot", GRIDIRON_SNAPSHOT_URL=rel.as_uri(),
               GRIDIRON_SNAPSHOT_DIR=str(tmp_path / "cache"))
    out = subprocess.run([sys.executable, "-c", code], env=env, cwd=tmp_path, capture_output=True,
                         text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert "IMPORTED: []" in out.stdout


def test_an_unknown_source_is_an_error(monkeypatch):
    monkeypatch.setenv("GRIDIRON_DATA_SOURCE", "parquet")
    monkeypatch.delitem(sys.modules, "warehouse", raising=False)
    with pytest.raises(ValueError, match="GRIDIRON_DATA_SOURCE"):
        import warehouse  # noqa: F401


# --- the export ----------------------------------------------------------------------

def test_export_manifest_lists_rows_hashes_week_and_model_versions(tmp_path):
    from test_app import _fake_db
    import export
    m = export.export(_fake_db(predictions_exist=True).connect(), tmp_path)
    written = json.loads((tmp_path / "manifest.json").read_text())
    assert written == m
    assert (m["season"], m["week"]) == (2026, 14)
    assert m["model_versions"]["AWARD_PROBABILITIES"] == ["test-v1"]
    assert all(s in m["attribution"] for s in ("nflverse", "CC BY 4.0", "Pro Football Reference", "Approximate Value"))
    for name, f in m["files"].items():
        path = tmp_path / f["file"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == f["sha256"]
        assert len(pd.read_parquet(path)) == f["rows"]
        assert f["file"].startswith(name.replace('/', '.') + '.')
    whole = {k for k in m["files"] if "/" not in k}
    assert whole == set(export.queries.DATASETS)
    assert {k.split("/")[0] for k in m["files"]} - whole == {*export.queries.SEASON_DATASETS, "history"}
    kept = [k for k in m["files"] if k.startswith("history/")]
    assert kept == [f"history/{t}" for t in export.queries.PREDICTION_TABLES] and all(m["files"][k]["lazy"] for k in kept)
    assert m["files"]["game_plays/2026"]["lazy"] and "lazy" not in m["files"]["season_totals"]


def test_an_unchanged_export_keeps_its_file_names(tmp_path):
    from test_app import _fake_db
    import export
    a = export.export(_fake_db(predictions_exist=True).connect(), tmp_path / "a")
    b = export.export(_fake_db(predictions_exist=True).connect(), tmp_path / "b")
    assert a["files"] == b["files"]  # content-hashed: nothing to upload again


def test_lazy_files_download_on_first_use_and_are_verified(tmp_path):
    rel, cache = tmp_path / "rel", tmp_path / "cache"
    m = _release(rel, "22", {"a": [1], "plays/2024": [5]})
    m["files"]["plays/2024"]["lazy"] = True
    (rel / "manifest.json").write_text(json.dumps(m))
    got = snapshot.refresh(rel.as_uri(), cache)
    entry = got["files"]["plays/2024"]
    assert not (cache / entry["file"]).exists() and snapshot.current(cache) == got
    assert pd.read_parquet(snapshot.fetch(rel.as_uri(), cache, entry))["X"].tolist() == [5]
    (rel / entry["file"]).unlink()
    snapshot.fetch(rel.as_uri(), cache, entry)  # now local: no download needed
    (cache / entry["file"]).write_bytes(b"damaged")
    with pytest.raises(OSError):
        snapshot.fetch(rel.as_uri(), cache, entry)  # damaged and gone upstream: not served


def test_export_skips_prediction_tables_that_were_never_written(tmp_path):
    from test_app import _fake_db
    import export
    m = export.export(_fake_db(predictions_exist=False).connect(), tmp_path)
    assert not set(m["files"]) & set(export.queries.PREDICTION_TABLES)
    assert m["model_versions"] == {}


def _picks() -> pd.DataFrame:
    return pd.DataFrame({"rank": [1], "title": ["x"], "png": [b"p"]})


def _conn():
    """The fake warehouse, which also has the official player stats."""
    from test_app import _fake_db
    conn = _fake_db(predictions_exist=True).connect()

    class Cursor:
        def execute(self, sql):
            self.result = (type("R", (), {"fetch_pandas_all": lambda _: pd.DataFrame({"PLAYER_ID": ["00-0000001"]})})()
                           if "STG_PLAYER_STATS" in sql else conn.cursor().execute(sql))
            return self.result
    return type("Conn", (), {"cursor": lambda _: Cursor()})()


def test_the_weeks_graphics_join_the_manifest_as_a_lazy_file(tmp_path, monkeypatch):
    import export
    seen = []

    def draw(out, conn, season):  # it reads a finished export: the manifest and every file it names
        seen.append((publish.load_export(out)["files"].keys(), season))
        return _picks()
    monkeypatch.setattr(export, "weekly_graphics", draw)
    m = export.export(_conn(), tmp_path)
    assert set(export.queries.DATASETS) <= set(seen[0][0]) and "weekly_graphics" not in seen[0][0] and seen[0][1] == 2026
    assert publish.load_export(tmp_path) == m
    f = m["files"]["weekly_graphics"]
    assert f["lazy"] and f["rows"] == 1 and pd.read_parquet(tmp_path / f["file"])["png"].tolist() == [b"p"]


def _still_whole(out: Path, m: dict, err: str) -> None:
    import export
    assert "WARNING: no graphics of the week" in err
    assert publish.load_export(out) == m  # no stray file, every hash right
    assert {k for k in m["files"] if "/" not in k} == set(export.queries.DATASETS)
    assert {p.name for p in out.iterdir()} == {"manifest.json"} | {f["file"] for f in m["files"].values()}


@pytest.mark.parametrize("python", ["missing", "fails", "hangs"])
def test_graphics_that_fail_leave_the_export_whole(tmp_path, monkeypatch, capfd, python):
    import export
    script = tmp_path / "python"
    if python != "missing":
        script.write_text("#!/bin/sh\n" + {"fails": "echo half > $3; exit 3", "hangs": "exec sleep 30"}[python])
        script.chmod(0o755)
    monkeypatch.setenv("GRIDIRON_DASHBOARD_PYTHON", str(script))
    monkeypatch.setattr(export, "WEEKLY_TIMEOUT", 1)
    m = export.export(_conn(), tmp_path / "out")
    err = capfd.readouterr().err
    _still_whole(tmp_path / "out", m, err)
    assert {"missing": "FileNotFoundError", "fails": "exit status 3", "hangs": "TimeoutExpired"}[python] in err


def test_no_official_stats_means_no_graphics(tmp_path, capfd):
    import export
    from test_app import _fake_db
    m = export.export(_fake_db(predictions_exist=True).connect(), tmp_path)  # it has no such table
    _still_whole(tmp_path, m, capfd.readouterr().err)


@pytest.mark.parametrize("step", ["the file", "the manifest"])
def test_graphics_that_cannot_be_saved_leave_no_trace(tmp_path, monkeypatch, capfd, step):
    import export
    picks = _picks()
    if step == "the file":
        picks["png"] = [object()]
    else:
        real = Path.replace

        def full_disk(self, target):
            if "weekly_graphics" in self.read_text():
                raise OSError("No space left on device")
            return real(self, target)
        monkeypatch.setattr(Path, "replace", full_disk)
    monkeypatch.setattr(export, "weekly_graphics", lambda *a: picks)
    m = export.export(_conn(), tmp_path)
    _still_whole(tmp_path, m, capfd.readouterr().err)


# --- the publish order ---------------------------------------------------------------

class FakeRelease:
    """An in-memory release. `fail_on` makes the first matching operation raise."""

    def __init__(self, fail_on: tuple[str, str] | None = None):
        self.assets_: dict[str, bytes] = {}
        self.ids: dict[str, int] = {}
        self.ops: list[tuple[str, str]] = []
        self.created = False
        self.next_id = 1000
        self.fail_on = fail_on

    def _op(self, kind, name):
        if self.fail_on == (kind, name) or self.fail_on == (kind, "*"):
            raise RuntimeError(f"simulated {kind} failure on {name}")
        self.ops.append((kind, name))

    def exists(self):
        return self.created

    def create(self):
        self.created = True

    def describe(self):
        self.described = True

    def assets(self):
        return dict(self.ids)

    def upload(self, path, name=None):
        name = name or path.name
        self._op("upload", name)
        self.assets_[name] = path.read_bytes()
        self.next_id += 1  # GitHub never reuses an asset id
        self.ids[name] = self.next_id

    def upload_many(self, paths):
        for p in paths:
            self.upload(p)

    def download(self, name):
        return self.assets_[name]

    def delete(self, name):
        self._op("delete", name)
        del self.assets_[name], self.ids[name]

    def rename(self, asset_id, name):
        old = next(n for n, i in self.ids.items() if i == asset_id)
        self._op("rename", f"{old}->{name}")
        self.assets_[name] = self.assets_.pop(old)
        self.ids[name] = self.ids.pop(old)


def _live(rel: FakeRelease) -> dict:
    """What an app downloading right now would see: the manifest and its files, verified."""
    m = json.loads(rel.assets_["manifest.json"])
    return {n: pd.read_parquet(__import__("io").BytesIO(rel.assets_[f["file"]]))["X"].tolist()
            for n, f in m["files"].items()
            if hashlib.sha256(rel.assets_[f["file"]]).hexdigest() == f["sha256"]}


def test_publish_uploads_data_then_switches_the_manifest_then_prunes(tmp_path):
    rel = FakeRelease()
    first = _release(tmp_path / "w1", "21", {"a": [1], "b": [2]})
    publish.publish(tmp_path / "w1", rel)
    _release(tmp_path / "w2", "22", {"a": [10], "b": [20]})
    rel.ops.clear()
    publish.publish(tmp_path / "w2", rel)
    kinds = [k for k, _ in rel.ops]
    switch = rel.ops.index(("rename", "manifest.next.json->manifest.json"))
    assert all(k == "upload" and n.endswith(".parquet") for k, n in rel.ops[:2])
    assert rel.ops[2] == ("upload", "manifest.next.json") and rel.ops[3] == ("delete", "manifest.json")
    assert switch == 4 and "delete" not in kinds[:3]
    assert rel.described  # an old release gets the current credit
    assert _live(rel) == {"a": [10], "b": [20]}
    # the set just replaced stays for apps mid-download; a third week prunes it
    assert first["files"]["a"]["file"] in rel.assets_
    _release(tmp_path / "w3", "23", {"a": [100], "b": [200]})
    publish.publish(tmp_path / "w3", rel)
    assert first["files"]["a"]["file"] not in rel.assets_
    assert sorted(rel.assets_) == sorted(["manifest.json"] + [f"{n}.{t}.parquet" for n in "ab" for t in ("22", "23")])


def test_a_release_never_trades_its_history_for_a_shorter_one(tmp_path):
    def export(folder, weeks):
        m = _release(tmp_path / folder, "21", {"a": [weeks], "history/T": list(range(weeks))})
        m["files"]["history/T"]["weeks"] = weeks
        (tmp_path / folder / "manifest.json").write_text(json.dumps(m))
        return tmp_path / folder
    rel = FakeRelease()
    publish.publish(export("two", 2), rel)
    with pytest.raises(ValueError, match="fewer weeks"):
        publish.publish(export("one", 1), rel)
    assert _live(rel)["history/T"] == [0, 1]
    publish.publish(export("again", 2), rel)  # the same week once more is fine


@pytest.mark.parametrize("fail_on", [("upload", "b.22.parquet"), ("upload", "manifest.next.json"),
                                     ("delete", "manifest.json")])
def test_a_failed_publish_leaves_last_week_whole(tmp_path, fail_on):
    rel = FakeRelease()
    _release(tmp_path / "w1", "21", {"a": [1], "b": [2]})
    publish.publish(tmp_path / "w1", rel)
    _release(tmp_path / "w2", "22", {"a": [10], "b": [20]})
    rel.fail_on = fail_on
    with pytest.raises(RuntimeError, match="simulated"):
        publish.publish(tmp_path / "w2", rel)
    assert _live(rel) == {"a": [1], "b": [2]}
    rel.fail_on = None  # next week's run recovers, including a leftover manifest.next.json
    publish.publish(tmp_path / "w2", rel)
    assert _live(rel) == {"a": [10], "b": [20]} and "manifest.next.json" not in rel.assets_


def test_a_rerun_after_a_failed_switch_prunes_nothing(tmp_path):
    rel = FakeRelease()
    first = _release(tmp_path / "w1", "21", {"a": [1]})
    publish.publish(tmp_path / "w1", rel)
    _release(tmp_path / "w2", "22", {"a": [10]})
    rel.fail_on = ("rename", "manifest.next.json->manifest.json")  # the old manifest is already deleted
    with pytest.raises(RuntimeError):
        publish.publish(tmp_path / "w2", rel)
    rel.fail_on = None
    publish.publish(tmp_path / "w2", rel)
    assert _live(rel) == {"a": [10]}
    assert first["files"]["a"]["file"] in rel.assets_  # running apps may still be reading it


def test_both_manifest_formats_are_read_and_an_unknown_one_is_not():
    files = {"a": {"file": "a.parquet", "sha256": "0"}}
    for n in (1, 2):
        snapshot.check_manifest({"format": n, "files": files})
    with pytest.raises(ValueError):
        snapshot.check_manifest({"format": 3, "files": files})


def test_publish_refuses_an_export_that_does_not_match_its_manifest(tmp_path):
    m = _release(tmp_path / "w1", "21", {"a": [1]})
    (tmp_path / "w1" / m["files"]["a"]["file"]).write_bytes(b"truncated")
    rel = FakeRelease()
    with pytest.raises(ValueError, match="does not match"):
        publish.publish(tmp_path / "w1", rel)
    assert rel.ops == []
    (tmp_path / "w2").mkdir()
    with pytest.raises(FileNotFoundError):
        publish.publish(tmp_path / "w2", rel)  # no manifest: nothing to publish
