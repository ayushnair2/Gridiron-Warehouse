# Rolling back a release

The live site is two things: the code on `main`, which Streamlit redeploys on every push, and
the data on the `data-latest` release, which the app checks for on its own. They roll back
separately, and either can go first: the old code reads the new data, and the new code reads the
old data (its new pages say what isn't loaded).

## Before merging: keep a copy of the data

The weekly run replaces the release files, so save them first.

```bash
B=~/Desktop/gridiron-backup/data-latest-before-studio/snapshot   # must be empty
mkdir -p "$B" && cd "$B"
gh release download data-latest -R ayushnair2/Gridiron-Warehouse -p manifest.json
python3 -c "import json; [print(f['file']) for f in json.load(open('manifest.json'))['files'].values()]" \
  | while read -r f; do gh release download data-latest -R ayushnair2/Gridiron-Warehouse -p "$f" </dev/null; done
```

Take only the files the manifest names: the release also holds the previous week's, and
`publish.py` refuses a folder with files the manifest doesn't list.

## Code

```bash
git switch main && git pull
git log --merges --oneline -3          # find the merge
git revert -m 1 <merge commit>         # keeps history; -m 1 keeps main's side
git push origin main
```

Streamlit redeploys within a couple of minutes. To merge the branch again later, revert the
revert first, or git will treat its commits as already merged.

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
python3 snapshot/publish.py ~/Desktop/gridiron-backup/data-latest-before-studio/snapshot --tag data-latest
```

It checks every file against the manifest, uploads what is missing and switches the manifest
last, so a failure leaves the release as it was. Running apps look for new data once
an hour; rebooting the app from Streamlit's dashboard does it at once. When the cause
is fixed, `gh workflow enable weekly-pipeline.yml`.

## Snowflake

Nothing needs undoing for the site, which never reads Snowflake. After a code revert the next
weekly run rebuilds `ANALYTICS` with the old models. The tables the new code added (`SNAP_COUNTS`,
`PFR_DEFENSE`, `INJURIES` and `DRAFT_PICKS` in `RAW`, and the marts built on them) stay behind
unused. To undo a bad load, `RAW` tables can be read as they were with Snowflake Time Travel, for
as long as the account keeps it (one day by default):
`select * from NFL_ANALYTICS.RAW.<TABLE> at(timestamp => '<before the run>'::timestamp_tz)`.
