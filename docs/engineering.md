# Engineering notes

The detail behind the [README](../README.md): how the data is loaded and published, the move from
Snowflake to DuckDB, every test, the problems met on the way, the limits in full, and how to operate it.
Measurements are from December 2026.

1. [Loading 28 seasons](#loading-28-seasons)
2. [Two databases](#two-databases)
3. [Publishing the snapshot](#publishing-the-snapshot)
4. [Tests](#tests)
5. [What went wrong, and the fixes](#what-went-wrong-and-the-fixes)
6. [Early against late season](#early-against-late-season)
7. [Known limitations in full](#known-limitations-in-full)
8. [Operating it](#operating-it)

## Loading 28 seasons

On the weekly runner the warehouse starts empty, so a run downloads all 28 seasons, builds everything
and throws it away. That is quick because DuckDB sits next to the data, and it means a correction
nflverse makes to an old season arrives the next Tuesday.

A warehouse that is kept, such as the local one, follows a rule that covers both cases: a run loads this
season and last, plus any season a raw table is missing. The rule works per table, so adding
snap counts backfilled snap counts, not 28 seasons of play-by-play. `--full-refresh` reloads everything.

Every source loads into a `__LOADING` table first. Once all nine have loaded, the run
checks that row counts match what was written, that no finished season in the batch came
back empty, and that no column the live table has was dropped or retyped. Then one
transaction deletes the loaded seasons from the seven season tables, empties `PLAYERS` and
`DRAFT_PICKS` (which have none), and inserts the new rows. A failure at any point rolls back and leaves
the rows in `RAW` as they were. Creating a table or adding a new source column happens before the
transaction starts, because in Snowflake DDL commits whatever transaction is open.

Snap counts, coverage stats and injury reports come out some days after the games. In a season's first
two weeks they may be missing; after that a missing file stops the run, because publishing without it
would drop the season so far.

| Load | Time |
|---|---|
| All 28 seasons into DuckDB, on GitHub's runner | 1 min 56 s |
| All 28 seasons into Snowflake, from a laptop | 11 min 33 s to 12 min 39 s |
| Two seasons into Snowflake, from a laptop | 82 s |

On Snowflake, a full refresh and an incremental load gave identical tables, comparing the five original
raw tables and their marts and seeds value by value (floats to 9 decimals), except betting odds on unplayed
games that moved between the downloads.

## Two databases

The warehouse was built and run on Snowflake until December 2026. The account was then closed, and
since December 28 the scheduled pipeline runs on DuckDB: a library that keeps a whole analytical
database in one file. For 2.5 million rows once a week, that removes the bill, the account and the
secrets. `WAREHOUSE` picks the database for every step, `duckdb` (the default) or `snowflake`.

**One connection.** [ingest/db.py](../ingest/db.py) opens either. A small class around DuckDB answers the
few parts of Snowflake's cursor the project uses, so nothing else knows which it got.

**One set of SQL.** Both hold the same schemas and tables under the name `NFL_ANALYTICS`. What
differs is in [macros](../dbt/gridiron/macros):

| Difference | How it is handled |
|---|---|
| `iff`, `square`, `regexp_like` and `boolor_agg` don't exist in DuckDB | defined in DuckDB itself when dbt starts ([duckdb.sql](../dbt/gridiron/macros/duckdb.sql)) |
| Turning named values into rows | [key_values.sql](../dbt/gridiron/macros/key_values.sql) |
| Joining text in order | [list_in_order.sql](../dbt/gridiron/macros/list_in_order.sql) |
| Reading a list held as text | [kicks_blocked.sql](../dbt/gridiron/macros/kicks_blocked.sql) |
| Where nulls sort | one DuckDB setting in [profiles.yml](../dbt/gridiron/profiles.yml) |
| DuckDB doesn't record when a table changed | dbt writes the build time to a small table |

**How the move was checked.** The DuckDB build was compared with the last files Snowflake produced, table
by table on the same games:

- Every row, key, whole number, text and date matched, except where nflverse itself had changed: an
  updated injury report and two stadium roofs.
- Decimals differ by rounding only. Snowflake divides whole numbers to six places, DuckDB to about
  fifteen. For 123 defenders sitting exactly on a half, a snap percentage prints one point apart.
- After the first live run, all 101 files of finished seasons were identical to Snowflake's.
- The newer tables (punters, returners, awards, projections, games) matched the last Snowflake
  development run in the same way.

**What broke, and what each taught:**

- **Integers that were too small.** To save memory, exported whole numbers were first kept as narrow as
  their values allowed. Team games fit in 8 bits, which hold up to 127. The QB page multiplies them by
  14, the minimum attempts per game, and 14 × 17 is 238. They are 32 bits now, the page widens them
  before multiplying, and a test covers it.
- **`::float` isn't the same type.** It is 64 bits in Snowflake and 32 in DuckDB, so decimals lost half
  their digits without an error. The SQL says `::double`, which means 64 bits in both.
- **A reserved word.** nflverse's play text is in a column called `desc`, which SQL reads as "descending"
  unless it is quoted. The ingest's insert now quotes every column name.
- **Averages that depended on row order.** Adding decimals in another order changes the last digits, so two builds
  of the same data could print a share of exactly 91.5% as 91 or 92. It is now rounded to six
  places, and ties in sorts name where nulls go.

**What was given up:** many people querying at once, computing power that can be raised without moving the
data, going back to yesterday's table (time travel), and roles that limit who sees what. DuckDB lets one
program write at a time. None of these mattered for one weekly job.

**The Snowflake target can no longer be tested.** CI still checks that dbt can parse the project for it, which
says nothing about whether the SQL runs, and nothing has run on it since. To use it, set `WAREHOUSE=snowflake`, with `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`,
`SNOWFLAKE_PRIVATE_KEY_PATH`, `SNOWFLAKE_ROLE`, `SNOWFLAKE_WAREHOUSE`, `SNOWFLAKE_DATABASE` and
`SNOWFLAKE_SCHEMA` (`RAW`) in `.env`, and `DBT_SCHEMA` for where dbt builds.

## Publishing the snapshot

`export` runs only if `ingest`, `dbt_build` and `project` all succeeded. It runs each of the
dashboard's queries ([dashboard/queries.py](../dashboard/queries.py), the only copy of
them) and writes the results to parquet, plus a manifest with the export time, the
season and week the data runs through, row counts, sha256 hashes and the model versions
in PREDICTIONS. It also writes the whole of each predictions table under `history/`. A separate `publish` job, the only one in the workflow allowed to write,
uploads them to one GitHub Release, `data-latest`.

The four large datasets (player games, plays, situational splits and passing zones) are
written one file per season. Every file is named by a hash of its content, so a season
that hasn't changed keeps its name and isn't uploaded again. The export is about 150 files
and 44 MB. The app downloads the manifest and the 18 files every visit needs (about 1.8 MB) at
startup, and fetches the rest when a page first asks for them.

New data files go up first; the manifest goes up last and is renamed into place, and only
then are files deleted that neither it nor the previous manifest names. The app checks
every file against the hash in its manifest, at startup or on first use, and switches to
a new manifest only once all its startup files verify. An interrupted upload or download
leaves the app on the previous set, never a mix of two exports.

**Prediction history.** Everything in the warehouse can be rebuilt from nflverse except what the models
said in earlier weeks. So before the models run, [snapshot/history.py](../snapshot/history.py) loads every
past snapshot from the release, this week's is added, and the export publishes them all again. If the release
can't be read the run stops, rather than publish a history with weeks missing. History started again on DuckDB
with the latest Snowflake week, because older releases held only their newest one.

Last, the same task draws the **graphics of the week** for Home
([snapshot/weekly.py](../snapshot/weekly.py)). Fourteen fixed rules each name the week's best at one
thing, such as passing yards, sacks or a comeback. They are ordered by how rarely a week since 1999
had one at least that good, and up to five of the rarest are drawn, at most two of a kind. A
best that more than half of weeks matched is left out, so an ordinary week has fewer. A player's number
must equal the one in nflverse's official player stats, its rank is counted a second time by other
code from the exported file, and the drawn image must show it. A pick that fails any check is
dropped. If the step itself fails, the rest of the export is published without graphics and the
workflow warns.

## Tests

### dbt: 153 tests, on every pipeline run

| Category | Count | What it covers |
|---|---|---|
| Grain uniqueness | 28 | the composite key of every mart whose grain is more than one column, such as `(player_id, game_id)` and `(game_id, play_number)`, of six staging views, and `(season, award, player_id)` in the award seed |
| `unique` | 6 | `dim_player.player_id`, `dim_roster_player.player_id`, `dim_team.team`, `dim_game.game_id`, `teams.team`, `stg_players.gsis_id` |
| `not_null` | 43 | fact and dim keys; the award seed's season, award, player and source URLs; team colours |
| `relationships` | 30 | players, teams and games in the facts, dims and seeds resolve to their dims; every `dim_team` code has a row in `teams` |
| `accepted_values` | 11 | season and game types, roster position groups and draft status, the seed's award names, injury statuses, and the roles, depths, directions and situations of the zone and split marts |
| Value ranges | 16 | rates, shares and win probabilities in 0–1; seed seasons in 1999–2025; passing zones from 2006 only; similarity ranks 1 to 10 |
| Singular | 19 | see below |

The singular tests check that:
- season passing yards and TDs, rushing yards and TDs, receptions and receiving TDs equal
  nflverse's player stats for every player, season and season type, apart from one named play.
  Receiving yards are left out, because plays with several laterals can't match; they are measured
  season by season in [coverage.md](coverage.md)
- `completions <= pass_attempts` and `receptions <= targets`
- air yards and CPOE are null before 2006, and no season's league catch rate is above 75%,
  which is what losing the targets on incompletions looks like
- a player's passing zones add up to the season's attempts and completions
- a team's splits add up to its plays, defence mirrors the opponents' offence, and the
  league row is the sum of the teams
- receivers' targets in the usage mart add up to the league's
- each game's win probability runs in clock order, joins up from play to play and ends at
  the result
- defensive totals reach the marts whole, agree with Pro Football Reference since 2018 (sacks
  and interceptions may differ in at most 0.5% of a season's player-games, tackles in 3.5% of a
  finished season's, 2019 excepted) and within 1% of its career totals for players drafted since
  1999, and are null, never zero, for seasons a source doesn't cover
- distance bands account for every field goal, and kicks agree with official final scores: what is
  left of a team's points after field goals and extra points must be even and not negative, in every
  game since 1999 that has player stats
- net punting yards follow the official formula, a game's punts never end more ways than there
  were punts, and a punt returned for a touchdown is charged to a punter in the same game, with one
  named exception
- punting and return stats add up to something in every season, so a gap can't pass as zero
- roster games and snaps are null before 2012 and recorded after
- league-wide wins equal losses, divisions match the schedule's flag, and every finished
  season has one champion

The DAG runs `dbt build`, which tests each model before building its dependents. A
failed test skips everything downstream of it. The task then exits non-zero, which fails
the DAG run and the workflow: `project` never starts, nothing is published, and the site keeps last
week's files.

This was checked on Snowflake, before the newer marts existed, with a deliberately failing test
attached to `stg_pbp`. `fct_player_game`, `fct_team_game` and `dim_team` — everything
then downstream of `stg_pbp` — were skipped, and their `last_altered` timestamps were
unchanged to the millisecond. `dim_player`, which at the time depended only on
`stg_rosters`, still built.

### pytest: 2,399 tests, on every push

They cover the modelling code, the ingest, the dashboard and the public snapshot, with no account
needed:
- **Leakage:** features unchanged after deleting every game past the snapshot week;
  checked to fail when a one-week leak is injected. Backtests never train on the test
  season; award validation holds the scored season out. The betting line can't reach the game model.
- **Keys and edge cases:** unique player/season/week keys, players with no prior
  season, partly played weeks, relocated team codes.
- **Awards:** probabilities sum to 1 per race; the rookie field is rookies only; a shared
  award labels both winners; seasons that aren't scored still train.
- **Season totals:** a bye isn't a missed game, a player out for weeks is expected to play less, and
  the award models still see every remaining game as played.
- **Ingest:** a weekly run picks this season and last, and a season missing from any one
  table is backfilled. A row-count mismatch, an empty table, a finished season with no
  rows, a dropped column or a retyped column all stop the run before anything is
  published. All tables are replaced in one transaction with no DDL inside it, and a
  failure part-way rolls back.
- **Predictions write:** on a SQLite-backed fake with real transactions, a new model
  version replaces the week's rows in every table and leaves other weeks alone, and a
  failure on the second table's insert leaves all old rows in place. A new column is added to
  an older table first.
- **Search:** leaders, per-game stats, player seasons, compares, team
  rankings, passing maps, splits, usage, similar seasons, games, stat typos, misspelled
  and ambiguous names (including the real 2023 and 2025 Allens), former team names,
  out-of-scope questions and injection attempts. Page tests check that answers are
  escaped and that no executed SQL contains the user's text.
- **Dashboard:** Streamlit's AppTest renders all twenty-three pages against a fake database
  (the only one it can reach). Cases: no predictions yet, any other database error
  surfacing instead of reading as "no data", an empty explorer result, a player with one
  game, a traded player, two players with the same name, an unknown id in the URL, a
  season before 2006, a game without play-by-play, and a snapshot older than a page.
- **Graphics Studio:** every template renders at every size with no text outside the image or
  overlapping; rows, ranks and ties equal values recomputed from the source rows; edited and
  hostile titles change no number; and page buttons draw the rows their page shows.
- **Graphics of the week:** the planted best games are found with the right rank and
  denominator, and every kind of pick is dropped when its second source disagrees.
- **Snapshot:** the fake warehouse is exported with the pipeline's own export code, and
  page views and search questions must render identically from the warehouse and from
  the export, with no query run in snapshot mode. A fresh interpreter loads every
  dataset in snapshot mode and imports neither the connector, `db` nor `dotenv`. A file
  that fails its hash or is missing keeps the old set, lazy files are verified on first
  use, and an unchanged export keeps its file names. Publishing uploads data, then the
  manifest, then prunes, and a failure at any of three points leaves last week's set
  whole. An unreachable release shows a message, or the last good copy with its date; a page
  whose data was never downloaded says so instead of failing.
- **Passer rating:** equals the published figure for two perfect games, a 0.0 game, three seasons and a career, and a season
  is rated on its totals, not on the average of its games.
- **AI reader:** no test calls Google. 210 questions, written without sight of the parser, each have their expected reading. The
  144 that are searches are fed in as the model's reply and have to come through unchanged (one is refused on purpose), then bent (another season,
  team, number, player, direction) and have to be refused. So do the wrong readings a reviewer got past an earlier version. Also: malformed replies, prompt injection, timeouts, limits, and that the key never appears in a page, a log or an error.
- **Phone width:** every page in the menu opens in Chromium at 360 and 390 px, and none may be wider than the
  screen.
- **Design rules:** every team's jersey number clears 4.5:1 on its badge and every team's
  identity colour clears 3:1 on the page; percentile fills clear 4.5:1 under white text;
  season rates are totals over totals (a two-game case where the average of game rates
  would give a different answer).

`.github/workflows/ci.yml` runs these tests and `dbt parse` on every push, with no secrets
and no database connection. It parses the project for both databases.

## Where They Rank

[dashboard/standout.py](../dashboard/standout.py) holds every rule, and the page, its graphics and Search all read it. The stats, formulas,
season gaps and the way a career's position is settled are the Stat Finder's own code ([finder.py](../dashboard/finder.py)).

| Question | Rule | Why |
|---|---|---|
| Who is ranked on a total? | Players with half the window's games (8 a season, 50 at most), **plus anyone with as much as this player** | A percentage of everybody who ever caught a pass would flatter. Leaving out someone with more would make the rank false |
| Who is ranked on a rate? | The Stat Finder's season minimum times the window's length in seasons, never above its career minimum and never under 3. Playoffs need a quarter of a season | The same rule at every length, and the same answer as the Stat Finder for a whole season or a career |
| What is a top 10%? | A tenth of the players ranked, rounded down: the first 6 of 61. None with fewer than 20 ranked | Under 20, a tenth is one player, which is only "the leader" |
| What does a top 10 need? | Twice as many players as places | A top 10 of 12 says little |
| Ties? | They share the better place, and count if no more share it than the standing has places (three, for the lead and the top 3) | 30 players level in 8th aren't in a top 10 |
| Last N games? | Each player's own last N with a recorded stat, for players with a game this season | Otherwise somebody's last games of 2009 are set against this year's |
| Which position? | The one most of the window's games were at, in broad groups | The source's rosters say CB or SS in some seasons and only DB in others (2000, and 2016 on) |
| Weaknesses? | Rates, total EPA, and things to avoid such as interceptions thrown | A low total can just mean a smaller part |
| Interceptions thrown, sacks taken? | Fewest is ranked among players with the volume, and only within one season | Over a career a count of them measures its length: it called Tom Brady weak |
| Two jobs? | Returns, kicks and punts count for somebody with the games for it. A receiver who plays defence is told so, and offered "everyone" | One punt doesn't make a punter |
| What isn't checked? | How often a player was used (snaps, attempts, carries, punts), and another position's job | Neither good nor bad; and a receiver's one rushing touchdown can be "2nd of 125" |

Stats that say nearly the same (yards, receptions, targets) are one row, the rarest, with the others beside it. Rows are in order of the
last place of the tie as a share of everyone ranked. "Last N games", dates and the wider group of backs and receivers have no list in
the Stat Finder, so those rows don't link to one.

**Checked** by a calculation written from these rules by an agent that hadn't seen the code (tests/dashboard/test_standout_oracle.py in CI, and
tests/dashboard/rank_check.py by hand on the real data: 1,128 combinations, no mismatch). It found that the Stat Finder itself ranked on
a rounding that differs from the one it prints (12.35 prints as 12.3 and was ranked as 12.4). Fixed in `finder.printed()`; 1,157 of its
150,388 places moved, one of them in a first 25. A second agent then looked for misleading claims and found sixteen; each is fixed, and the
serious ones have a test.

## The AI reader

**Switched off on the live site**, by choice: no key is set, so Search there is the rules alone. It has not been tried with the
real model. This is how it works when a key is set. Search's rules come first. [dashboard/ai.py](../dashboard/ai.py) is asked only when they refuse a question or leave words of it
unused, and only if a key is set.

- **The model** is `gemini-3.5-flash-lite`, free of charge and stable in Google's price list on 1 January 2027. One setting changes it:
  the `GRIDIRON_AI_MODEL` environment variable, or the default in `ai.py`. It is called over plain HTTPS (the Interactions API with a JSON
  schema), so there is no new package. Requests are sent with `store: false`.
- **The check** is [aicheck.py](../dashboard/aicheck.py), plain code with one rule: every word of the question has to be accounted for by the
  form, and the form may hold nothing more. A reply that breaks it is refused, and the page shows the rules' answer.
- **The limits:** 6 seconds for the whole call, no redirects, one try, 10 questions a visit, 200 a day, a minute's pause for everybody after a "too many requests". The
  day's count is in memory, so a restart sets it to zero; Google's own limit still holds. With no card on the Google account there is nothing to bill.
- **Who it is for.** Google's terms let the free service be offered only to adults, and not to visitors in the EEA, Switzerland or the
  UK. The browser's time zone stands in for the country: in a European one, or an unknown one, the reader stays off.
- **Privacy.** On the free service Google may use questions to improve its products, so the page asks people not to type personal
  information. Nothing else is sent: no address, no session, no earlier question.
- **How good is it?** Run `GEMINI_API_KEY=... uv run python tests/dashboard/ai_live.py`. It asks the questions the rules can't read, sorts the
  replies into right, refused and wrong, and carries on the next day if it meets the daily limit.

## What went wrong, and the fixes

The problems of the move to DuckDB are under [Two databases](#two-databases). These came before it; the
ones about types, schemas and credentials belong to Snowflake.

**Ingest OOM in the container.** Loading nine seasons of play-by-play at once held
the Polars frame, its pandas copy and the parquet chunks in memory simultaneously,
peaking near 4.4 GB and getting SIGKILLed inside Airflow's 7.65 GB Docker
allocation. The loader now pulls one season at a time, overwriting the staging table on
the first write and appending the rest. Peak memory dropped to about 1.8 GB, and it
doesn't grow with the history: a load of all 28 seasons peaked at 1.7 GB on a laptop.

**A two-season batch must land with the same types as a full load.** Some roster columns
are text in some seasons and integers in others, and an integer column turns to float
when its batch holds a null, so a column's type depended on which seasons were loaded.
The mixed roster columns now have fixed types and every integer is written as nullable.

**A backfill worked and every weekly load after it would have failed.** nflverse dropped a
column from its injury files in 2025 and added another. Loading all seasons together filled the
gaps, so the table had both columns; a batch of the last two seasons had one, and the check for
dropped columns refused it. Every season now gets the same columns, and a test compares an old
file with a new one.

**Most of the server's memory was holes.** With every page visited the app's live data came to
about 140 MB, but the process held 480 MB, and eight people making graphics at once pushed it past
a 600 MB limit. glibc gives large blocks their own mapping, but raises the size that counts as
large whenever one is freed, up to 32 MB. Image buffers and tables then land in the shared heap,
and small live objects between them pin it open: 325 MB was freed and unreturnable. Fixing the
threshold at 256 KB keeps the same load flat. Repeated text also loads as codes, big questions run
one at a time, and a game page reads its own 180 plays instead of the season's 45,000.

**Every receiver from 2003 to 2008 had a 100% catch rate.** Play-by-play for those
seasons leaves `receiver_player_id` empty on incompletions, and nflverse's own player
stats show 0 targets. Another column, `receiver_id`, still names the target, and agrees
with the official one on 99.98%+ of the plays that have both, so `stg_pbp` uses it for
those seasons only.

**Sparse string columns mistyped as numeric.** Loading season by season broke
Snowflake's type inference: 14 columns are entirely null in 2016 but hold strings
later, so `write_pandas` created them as `NUMBER` and the 2019 load failed on a
player id (`'00-0031285'`). An all-null Polars `String` column becomes `object` full
of `None` in pandas, which Snowflake reads as numeric. The fix casts columns by
their Polars dtype — not by name — so any future all-null string column is covered.

**dbt building into the wrong schema.** `profiles.yml` read the target schema from
`SNOWFLAKE_SCHEMA`, which the ingest layer legitimately sets to `RAW`. dbt built all
eight models into `RAW` alongside the source tables. The two concerns now use two
variables: `SNOWFLAKE_SCHEMA` for the ingest destination, `DBT_SCHEMA` for the dbt
target.

**Punt fumbles charged to the wrong team.** `fumble_lost` is a play-level flag
attributed to `posteam`, but on a punt `posteam` is the punting team while the
fumble is usually the returner's. 226 of 227 punt fumbles were misattributed.
`fct_team_game` now counts a lost fumble only when `fumbled_1_team = posteam`.

**Credentials baked into an image layer.** `.dockerignore` excluded `.env` but not
`.env.airflow`, so the Airflow image contained a file with real Snowflake values.
Both are now excluded; the file is injected at runtime instead.

**Dropbacks versus attempts.** nflverse's `pass_attempt` is a pass-*play* flag that
is 1 on sacks too, so it counts dropbacks, not official attempts — confirmed against
`RAW.PLAYER_STATS`, where mart attempts equal official attempts plus sacks for all
39 QBs with 200+ dropbacks in 2024. EPA per `pass_attempts` was therefore already
EPA per dropback, but completion percentage computed against it was wrong, and is
now divided by `pass_attempts - sacks`.

**Abbreviated player names collide.** nflverse's play-by-play gives passers
abbreviated names like `J.Daniels`, and in 2026 two different players share that
one, so grouping by name merged another player's 3 attempts into Jayden Daniels'
line. Eleven season-name pairs collide among passers since 1999. Everything keys on
`player_id` and only displays the name.

**`dbt run` then `dbt test` became `dbt build`.** With separate steps, every model
was rebuilt before any test ran, so a failing test reported bad data that the marts
already contained. `dbt build` tests each model before its dependents, so a failure
stops the bad data before it reaches the marts.

**Model results depended on row order.** A player's team for the award model was the
most common team in the player's games. For a traded player with equal games for two teams
that's a tie, broken by whatever order Snowflake returned rows in — and Snowflake
doesn't guarantee one. 22 of the 26 tied player-seasons got a different team between
two loads of identical data, which moved OPOY log loss from 1.498 to 1.468. Ties now
go to the team the player finished with, and a test shuffles the input to check it.

**Schedules use a relocated team's code from that season** (`OAK`, `SD`, `STL`),
while the facts back-apply the current code. Without mapping them, remaining-games
counts for those teams came out as zero.

## Early against late season

**Early-season team EPA predicts late-season EPA, but weakly, and with strong
regression to the mean.** Regressing each team-season's weeks 10+ EPA per play on
its weeks 1–9 EPA per play (OLS, regular season, complete seasons 1999–2025):

| | |
|---|---|
| n | 861 team-seasons |
| Slope | 0.625 (95% CI 0.569–0.682) |
| R² | 0.356 |
| p-value | 3.7e-84 |

The relationship is real — highly significant, with clean residual diagnostics. But
R² = 0.356 means early-season EPA explains only about 36% of the variation in
late-season EPA; the rest is injuries, schedule and noise.

The slope matters more than the significance. If early performance carried forward
one-for-one the slope would be 1.0. At 0.625, a team 0.10 EPA/play above average
through week 9 projects only 0.063 above average afterwards — a little over 60% of a hot
start is signal, the rest is noise. The confidence interval excludes 1.0.

Recent seasons carry over less: on 2014–2025 alone the slope is 0.556 (0.465–0.646) and
R² 0.277, over 384 team-seasons. The wider EPA spread in 1999–2000 isn't what raises the
full figure; without those two seasons the slope is 0.634.

The dashboard also includes a current-season team once it has 3 games past week 9; as
of week 15 that gives n = 893 and slope 0.624. The 2014–2025 figures moved slightly from
September (slope 0.548) with the same row counts, which points to nflverse revising
historical play values; the ingest overwrites, so the old values weren't kept to confirm
it.

## Known limitations in full

**Receiving yards on multi-lateral plays.** Play-by-play names only the last lateral
receiver, so on plays with two or more laterals the middle player's yards can't be
credited; they appear only in the play description (for example Landry to Mayfield to
Hunt, 2021 week 1: Mayfield's 11 yards). Of the 93 player-season-types that don't match
nflverse's player stats, 91 differ only in receiving yards, by 539 yards in total: 90 in
games with such a play, and one 12-yard disagreement between nflverse's two sources. The
other two are one 2004 play, New Orleans at Dallas in week 14, where a receiver threw a
second, illegal pass and play-by-play credits that receiver with the quarterback's 14 yards.

**Older seasons hold less.** Air yards, pass direction and CPOE don't exist before 2006,
and win probability is less reliable in 1999–2000. From 2018, 9–14% of incompletions
name no receiver, which lifts catch rates a little.
[coverage.md](coverage.md) has the detail.

**Blocking isn't measured.** No dataset loaded here grades a lineman or counts starts. All Players shows what there is: teams,
draft, games and snaps from 2012. "Undrafted" is said only when a roster from 2002 or later leaves the drafting club empty; for
813 players, mostly from 1999–2001, the draft is "not recorded". From 2016 a roster names one team a season, so earlier teams
come from snap counts, and a team a player never took the field for is missing.

**Jersey numbers come from the season roster, which can disagree with the games.** 226 of
16,093 offensive player-seasons show no number, nearly all because the roster's final team isn't
the team the player last played for (released and signed elsewhere without appearing).
The header leaves the number out rather than show the other team's.

**The warehouse isn't kept.** An old week's predictions can be looked up, but the data they were made
from can't be rebuilt as it was, because nflverse corrects its files in place.

**In a warehouse that is kept, `dbt build` protects only what is downstream of a failed test.** The
model whose test fails has already been rebuilt, so it holds the bad data. The public site isn't
exposed to this: the weekly warehouse is new, and nothing is published unless every test passed.

**Tackles and long careers can differ from other sites.** Tackles are counted by each stadium's
crew and re-scored during the week. Of the longest passing, rushing and receiving careers since
1999, 63–74% match Pro Football Reference exactly. Before 2012 a
defender's games are the ones with a recorded stat, because there are no snap counts to show
the others.

**Expected games don't know about injuries.** They are judged from games already missed, so a
player on injured reserve and one due back next week look alike. Quarterback totals run a
little low (28 yards on average). The per-game figures leave out players who never played
again, and the award models still assume every remaining game is played.

**The Snowflake target can't be tested**, because the account is closed. CI checks only that
dbt can parse the project.

**The game model knows only results, EPA, home field and rest.** Injuries, the starting quarterback
and the weather aren't in it, and the closing betting line was better in all ten test seasons.

**The defensive award model picks fewer winners than ranking by sacks**, 2 of 12 against 5 for
Defensive Player of the Year and 3 against 4 for the rookie, and it missed all five cornerbacks who
won ([results](model-spec-defence-v1.md#results-one-run-2026-12-27)).

**The offensive award models rest on 27 seasons, scored on 12, and on winners only.** One race moves
the accuracy figures a lot, and without vote shares the model can't tell a landslide from
a near miss. Every version was compared on the same 12 races, so the figures are
development scores and next season's are likely to be worse
([why](projections.md#how-far-to-trust-these-numbers)). Receivers get no MVP estimate, because none
has won since 1999. The second source for each 2014–2025 winner is a different Wikipedia article,
because Pro-Football-Reference and FootballDB refused automated access; 1999–2013 winners were checked against ESPN, Yahoo Sports or Fox Sports lists.

**The trigger is GitHub's cron, not a running Airflow scheduler.** GitHub Actions starts
the workflow, which executes the DAG once with `airflow dags test`. There is no
long-lived scheduler, so Airflow features that depend on one, such as the DAG's own
`schedule`, sensors or a persistent run history, do not apply to the weekly run.
Scheduled runs have started between 4.6 and 22.4 hours after the cron time; one fired on
a Wednesday.

**GitHub disables scheduled workflows after 60 days without repository activity.**
This happened: the weekly run stopped after December 2, 2026 and missed three weeks
until it was re-enabled.

## Operating it

### GitHub Actions

`.github/workflows/weekly-pipeline.yml` runs the DAG every Tuesday at 13:00 UTC (`0 13 * * 2`), or on
demand with `gh workflow run weekly-pipeline.yml`. It needs no secrets. The workflow's token is
read-only except in the `publish` job, which gets `contents: write` to replace the files on the
`data-latest` release and runs only if the pipeline job succeeded.

### Models without the warehouse

Cache the inputs once with
`uv run python -c "from projections import load; load.cache('data/projections')"` and set
`PROJECTIONS_DATA_DIR=data/projections`.

### Hosting the public dashboard

On Streamlit Community Cloud: repository `ayushnair2/Gridiron-Warehouse`, branch `main`,
main file `dashboard/public_app.py`, Python 3.13 under Advanced settings. It runs with no
secrets. To switch on the [AI reader](#the-ai-reader), make a key at
[aistudio.google.com/apikey](https://aistudio.google.com/apikey) in a project without billing, open the app's **Settings → Secrets**, add
the line `GEMINI_API_KEY = "..."`, save, and reboot the app. Locally, set it as an environment variable, or in
`.streamlit/secrets.toml`, which git ignores. Remove the line to switch it off. Community Cloud uses `dashboard/requirements.txt` because it sits next to the
entrypoint. The app downloads the startup files once per server process, the rest as
pages need them, and checks for a new release every hour; Community Cloud puts an app to
sleep after 12 hours without visitors.

To undo a release, see [rollback.md](rollback.md).
