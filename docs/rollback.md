# Rolling back a release

The live site is two things: the code on `main`, which Streamlit redeploys on every push, and
the data on the `data-latest` release, which the app checks for on its own. They roll back
separately, and either can go first: the old code reads the new data, and the new code reads the
old data (its new pages say what isn't loaded).

## Before merging: keep a copy of the data

The weekly run replaces the release files, so save them first.

```bash
B=~/Desktop/gridiron-backup/release-2027-01-01/snapshot   # must be empty
mkdir -p "$B" && cd "$B"
gh release download data-latest -R ayushnair2/Gridiron-Warehouse -p manifest.json
python3 -c "import json; [print(f['file']) for f in json.load(open('manifest.json'))['files'].values()]" \
  | while read -r f; do gh release download data-latest -R ayushnair2/Gridiron-Warehouse -p "$f" </dev/null; done
```

Take only the files the manifest names: the release also holds the previous week's, and
`publish.py` refuses a folder with files the manifest doesn't list.

## Code

First save the current release as above, or run `gh workflow disable weekly-pipeline.yml`. Code from before
January 2027 doesn't know the game forecasts, so its weekly runs would drop their history from the release, which
holds the only copy.

```bash
git switch main && git pull
git log --merges --oneline -3          # find the merge
git revert -m 1 <merge commit>         # keeps history; -m 1 keeps main's side
git push origin main
```

Streamlit redeploys within a couple of minutes. To merge the branch again later, revert the
revert first, or git will treat its commits as already merged.

**A merge that changes shared dashboard modules** (`dashboard/*.py`, not only `views/`) **can break the live site until it
is rebooted.** Streamlit pulls the new files but keeps the old process, so new pages call old modules still in memory: on
2 January 2027, 17 of 22 pages failed that way for about an hour. Reboot straight after the push, from **Manage app**. Then
confirm both a new "Uvicorn server started" line in the log and a new export time in the site's footer, if the data has
changed since the last start. "Updated app!" in the log does not mean it restarted.

## Data

First make sure no weekly run is active, and stop the next one from publishing over the
restored files:

```bash
gh run list --workflow weekly-pipeline.yml --limit 3
gh workflow disable weekly-pipeline.yml
```

Then, from the repo root:

```bash
export GH_REPO=ayushnair2/Gridiron-Warehouse
python3 snapshot/publish.py ~/Desktop/gridiron-backup/release-2027-01-01/snapshot --tag data-latest
```

It checks every file against the manifest, uploads what is missing and switches the manifest
last, so a failure leaves the release as it was. Running apps look for new data once
an hour; rebooting the app from Streamlit's dashboard does it at once. When the cause
is fixed, `gh workflow enable weekly-pipeline.yml`.

## The warehouse

Nothing needs undoing. The weekly run builds it from nflverse in a DuckDB file on the runner and
throws it away. The one thing carried over is the history of predictions, the `history/` files in the
release. **Restoring an older release takes that history back to its date**, and the next runs then
delete the newer files. So download the current release first, as above: its `history/` files can be
published again with the older data. A copy from before 28 December 2026 has no history files, and
its newest week then starts the history.

If a publish dies halfway, the release may hold `manifest.next.json` and no `manifest.json`. The site
keeps its last good copy, and the next weekly run repairs it. To repair it at once, run the failed job again.
