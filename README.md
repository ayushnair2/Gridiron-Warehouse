# Gridiron-Warehouse

An ELT pipeline and modeling layer over nflverse play-by-play data, from the 2014 NFL
season through the current one, refreshed weekly. Python pulls four nflverse datasets
into Snowflake, dbt builds staging views and analytics marts on top of them, regression
models project each player's rest of season and score the AP award races, an Airflow
DAG runs the chain on a weekly GitHub Actions schedule, and a Streamlit dashboard reads
the results, either from Snowflake or from a weekly parquet snapshot that the pipeline
publishes so the dashboard can be hosted with no database credentials. As of December 23, 2026 the warehouse holds about 894K raw rows;
play-by-play alone is 619K. Counts grow each week as the current season is played.

| Home | Player | Teams |
|---|---|---|
| [![Home: the week's leaders, award favourites and risers](docs/images/home.jpg)](docs/images/home.jpg) | [![Player page: stat tiles, percentiles and EPA by game](docs/images/player.jpg)](docs/images/player.jpg) | [![Teams: offence against defence for all 32](docs/images/teams.jpg)](docs/images/teams.jpg) |

The dashboard has ten pages (Home, Search, Player, Compare, Explorer, Teams, Award
Races, Projections, Methods, QB Efficiency); see [Dashboard](#dashboard).

## Architecture

```mermaid
flowchart LR
    GHA[GitHub Actions<br/>weekly cron] -->|airflow dags test| AF
    subgraph AF [Airflow DAG: gridiron_pipeline]
        direction LR
        T1[ingest] --> T2[dbt_build] --> T3[project] --> T4[export]
    end
    NV[nflverse<br/>via nflreadpy] --> T1
    T1 --> RAW[(Snowflake RAW<br/>4 source tables)]
    RAW --> T2
    T2 --> MARTS[(Snowflake ANALYTICS<br/>staging views, facts,<br/>dims, award seed)]
    MARTS --> T3
    T3 --> PRED[(Snowflake PREDICTIONS<br/>projections, award odds,<br/>backtest results)]
    MARTS --> APP[Streamlit dashboard<br/>snowflake mode]
    PRED --> APP
    MARTS --> T4
    PRED --> T4
    T4 --> REL[(GitHub Release data-latest<br/>parquet + manifest)]
    REL --> PUB[Streamlit dashboard<br/>snapshot mode, public]
```

Raw data lands in `RAW`, dbt builds into `ANALYTICS`, and the models write to
`PREDICTIONS`. Each layer has its own schema, so no step writes where another reads
from mid-run.

The weekly run happens on GitHub Actions: the workflow builds the Astro Runtime image
and executes the DAG in it with `airflow dags test`. Astro (`astro dev`) is the local
development environment for the same image and DAG. `project` only runs if every dbt
test passed, so the models never train on marts that failed a test.

`export` runs only if ingest, dbt_build and project all succeeded. It runs each of the
dashboard's queries ([dashboard/queries.py](dashboard/queries.py), the only copy of
them) and writes the results to parquet, plus a manifest with the export time, the
season and week the data runs through, row counts, sha256 hashes and the model versions
in PREDICTIONS. A separate `publish` job, the only one in the workflow allowed to write,
uploads them to one GitHub Release, `data-latest`, replaced each week. Data files have
versioned names and go up first; the manifest goes up last and is renamed into place.
The app downloads the manifest, then every file it names, and checks each hash before
switching to the new set. An interrupted upload or download leaves the app on the
previous week's complete set, never a mix of two exports.

## Data model

Staging is a thin pass over each source: light casting only, no business logic.
`stg_pbp` prunes play-by-play from 372 columns to the 58 used downstream; the other
three staging models pass their source through whole.

Row counts as of December 23, 2026:

| Model | Grain | Scope |
|---|---|---|
| `fct_player_game` | one row per player per game (69,707) | offensive skill positions only — the grain comes from the passer, rusher, receiver and lateral ids on each play, so linemen and defenders have no row; yards and TDs gained after a lateral go to the player who gained them |
| `fct_team_game` | one row per team per game (7,038) | offense only, scrimmage plays (pass/run); a team's defensive performance is its opponent's row |
| `dim_player` | one row per player (10,598) | descriptive attributes from the player's most recent roster season; team excluded because it changes per season |
| `dim_team` | one row per team code (32) | codes as they appear in the facts; nflverse back-applies current codes to relocated franchises |
| `dim_player_season` | one row per player per season (38,217) | that season's roster position, team and jersey number; 2014–2015 roster team codes (`ARZ`, `BLT`, `CLV`, `HST`, `SL`) and pre-move codes mapped to the facts' codes |
| `award_winners` (seed) | one row per award per season (36) | AP MVP, Offensive Player and Offensive Rookie of the Year, 2014–2025 |
| `teams` (seed) | one row per team (32) | names and colours from nflverse `load_teams()`; colours are for identity on the dashboard, never to encode a value |

Two-point conversions are excluded from both facts, and lateral yards and touchdowns are
credited to the player who gained them; attempts, targets, receptions and the play's EPA
stay with the player on the snap. Season yards and TDs then match nflverse's player
stats for **9,454 of 9,502 player-season-types (99.5%)**, up from 9,290 of 9,500
(97.8%) before laterals were credited. Every remaining difference is receiving yards
(see [Known limitations](#known-limitations)); passing yards and TDs, rushing yards and
TDs, and receiving TDs match exactly, and a dbt test holds them to it.

## Player projections

For each skill player, the model predicts **rest-of-season per-game EPA, yards and
touchdowns** from a snapshot taken after week *k* of the season. Yards, TDs and EPA
combine passing, rushing and receiving. There is one ridge regression per position
group (QB, RB, WR/TE) and target.

Features use only what was known after week *k*: per-game production, EPA and volume
to date, games played, EPA per play, the team's remaining games, and the player's full
previous season (zero-filled with a flag when there isn't one). Projected season totals
are stats to date plus the projected per-game rate times the team's remaining
regular-season games, **which assumes the player plays every remaining game**.

**Backtest.** Each season from 2016 to 2025 was predicted by a model trained only on
earlier seasons; the ridge penalty and the baseline's shrink strength were chosen by
cross-validation inside those earlier seasons. Two baselines: *pace* (the per-game rate
so far) and *shrunk pace* (pace pulled toward the position average).

| Group | Target | Snapshots | Ridge MAE | Pace MAE | Shrunk-pace MAE | Ridge R² | 80% interval coverage |
|---|---|---|---|---|---|---|---|
| QB | EPA / game | 5,151 | 3.628 | 4.223 | **3.624** | 0.189 | 0.821 |
| QB | TDs / game | 5,151 | **0.561** | 0.633 | 0.572 | 0.193 | 0.787 |
| QB | yards / game | 5,151 | **48.0** | 54.4 | 49.2 | 0.208 | 0.798 |
| RB | EPA / game | 9,153 | 1.280 | 1.554 | **1.274** | 0.025 | 0.789 |
| RB | TDs / game | 9,153 | **0.287** | 0.328 | 0.298 | 0.155 | 0.760 |
| RB | yards / game | 9,153 | **20.5** | 21.3 | 20.9 | 0.391 | 0.793 |
| WR/TE | EPA / game | 19,538 | **1.343** | 1.672 | 1.381 | 0.102 | 0.806 |
| WR/TE | TDs / game | 19,538 | **0.213** | 0.255 | 0.224 | 0.107 | 0.795 |
| WR/TE | yards / game | 19,538 | **15.1** | 16.6 | 15.9 | 0.388 | 0.803 |

Ridge beats pace on all 9 and shrunk pace on 7 of 9. **It loses to shrunk pace on QB
and RB EPA**, by 0.004 and 0.006 — effectively a tie. Season by season it beats pace in
89 of 90 comparisons and shrunk pace in 68 of 90. Per-game EPA is hard to predict for
everyone (R² 0.025–0.189); yards are easier (up to 0.391).

The 80% intervals cover 76–82% of held-out per-game outcomes. Converted to season
totals they cover only 65–88%, because in about half of all snapshots the player missed
at least one remaining team game — the every-game assumption, not the per-game model,
is what fails there.

## Award races

One logistic regression per award (MVP, OPOY, OROY) scores every candidate, and the
scores are normalized to sum to 1 within each race. With only 12 winners per award the
features are kept few: EPA, yards and TDs standardized within season and position group,
team win percentage, position, and rookie status. **The MVP field is quarterbacks
only**: every 2014–2025 MVP was a quarterback, so the data can't estimate anyone else's
chance (see [docs/projections.md](docs/projections.md) for why the position flag
wasn't enough). Candidates need a real season's
volume, and the rookie award's field is limited to verified rookies (roster
`rookie_year` equals the season). Labels are **winners only**: no reachable source had
complete voting results for all three awards, so the model doesn't know how close a
race was.

**Leave one season out**, 2014–2025 (12 races per award). The baseline ranks
candidates by total EPA.

| Award | Winner ranked 1st | EPA baseline | Winner in top 3 | EPA baseline | Log loss | EPA baseline | Uniform |
|---|---|---|---|---|---|---|---|
| MVP | 6 / 12 | 6 / 12 | **11 / 12** | 9 / 12 | **1.327** | 1.428 | 3.573 |
| OPOY | **7 / 12** | 2 / 12 | **12 / 12** | 2 / 12 | **1.489** | 4.108 | 5.038 |
| OROY | 2 / 12 | **6 / 12** | **11 / 12** | 8 / 12 | **1.487** | 2.243 | 3.225 |

The model ties the EPA ranking for MVP top-1, **loses to it for Offensive Rookie top-1**,
and wins on top-3 and log loss for all three. OPOY is where it helps most: EPA alone
undervalues running backs, who won 5 of the 12 races.

**From week-*k* snapshots**, which is the accuracy that applies to a race in progress:
each 2016–2025 race scored from projected totals that never saw that season, using the
award model that never saw its winner (10 races per award).

| Award | Week 6 top-1 / top-3 | Week 9 | Week 12 | Week 15 | EPA ranking, week 15 |
|---|---|---|---|---|---|
| MVP | 3 / 5 | 3 / 7 | 4 / 9 | 7 / 9 | 7 / 8 |
| OPOY | 1 / 6 | 3 / 9 | 3 / 8 | 6 / 9 | 2 / 2 |
| OROY | 1 / 6 | 2 / 7 | 3 / 9 | 4 / 10 | 6 / 8 |

The award model is `award-logit-v2`: the same logistic regressions, with the MVP field
limited to quarterbacks. The 2026 races as of week 15:

| Award | 1st | 2nd | 3rd |
|---|---|---|---|
| MVP | Brock Purdy 52.2% | Josh Allen 26.6% | Joe Burrow 8.3% |
| OPOY | Jahmyr Gibbs 38.1% | Jaxon Smith-Njigba 35.1% | Brock Purdy 8.7% |
| OROY | Carnell Tate 68.3% | Fernando Mendoza 12.0% | KC Concepcion 6.6% |

## Testing

40 dbt tests run on every pipeline run:

| Category | Count | What it covers |
|---|---|---|
| Grain uniqueness | 4 | `(player_id, game_id)`, `(team, game_id)`, `(player_id, season)` in `dim_player_season`, and `(season, award)` in the award seed |
| `unique` | 3 | `dim_player.player_id`, `dim_team.team`, `teams.team` |
| `not_null` | 16 | fact and dim keys; the award seed's season, award, player and source URLs; both team colours |
| `relationships` | 6 | facts' `player_id` and `team`, the award seed's `player_id` and `dim_player_season.team` resolve to their dims; every `dim_team` code has a row in `teams` |
| `accepted_values` | 3 | `stg_pbp.season_type`, `stg_schedules.game_type`, the seed's award names |
| Value ranges | 5 | success rates in 0–1; seed seasons in 2014–2025 |
| Singular | 3 | `completions <= pass_attempts`, `receptions <= targets`, and season passing yards and TDs, rushing yards and TDs, and receiving TDs equal to nflverse's player stats for every player, season and season type |

The DAG runs `dbt build`, which tests each model before building its dependents. A
failed test skips everything downstream of it, so those marts keep their last good
version instead of being rebuilt on bad data. The task then exits non-zero, which fails
the DAG run and the workflow, and `project` never starts.

This was checked with a deliberately failing test attached to `stg_pbp`.
`fct_player_game`, `fct_team_game` and `dim_team` — everything downstream of
`stg_pbp` — were skipped, and their `last_altered` timestamps were unchanged to the
millisecond. `dim_player`, which depends only on `stg_rosters`, still built.

268 pytest tests cover the modeling code, the ingest's publish step, the dashboard and
the public snapshot, with no Snowflake needed:
- **Leakage:** features unchanged after deleting every game past the snapshot week;
  checked to fail when a one-week leak is injected. Backtests never train on the test
  season; award validation holds the scored season out.
- **Keys and edge cases:** unique player/season/week keys, players with no prior
  season, partly played weeks, relocated team codes.
- **Awards:** probabilities sum to 1 per race; the rookie field is rookies only.
- **Ingest publish:** a row-count mismatch, an empty table, a dropped column or a
  retyped column all stop the run before any swap; existing tables are swapped and the
  old copy dropped, and a first-ever load renames instead.
- **Predictions write:** on a SQLite-backed fake with real transactions, a new model
  version replaces the week's rows in every table and leaves other weeks alone, and a
  failure on the second table's insert leaves all old rows in place.
- **Search:** 69 tests: leaders, per-game stats, player seasons, compares, team
  rankings, stat typos, misspelled and ambiguous names (including the real 2023 and
  2025 Allens), out-of-scope questions and injection attempts. Page tests check that answers are escaped and that no executed
  SQL contains the user's text.
- **Dashboard:** Streamlit's AppTest renders all ten pages against a fake database
  (which the tests prove is the only one reached: they pass with Snowflake credentials
  set to an unreachable account). Cases: no predictions yet, any other database error
  surfacing instead of reading as "no data", an empty explorer result, a player with one
  game, a traded player, two players with the same name, and an unknown id in the URL.
- **Snapshot:** the fake warehouse is exported with the pipeline's own export code, and
  every page and 28 search questions must render identically from Snowflake and from
  the export, with no query run in snapshot mode. A fresh interpreter loads every
  dataset in snapshot mode and imports neither the connector, `db` nor `dotenv`. A file
  that fails its hash or is missing keeps the old set; publishing uploads data, then the
  manifest, then prunes, and a failure at any of three points leaves last week's set
  whole. An unreachable release shows a message, or the last good copy with its date.
  The same comparison against production gave identical results for 12 page views and
  24 search questions.
- **Design rules:** every team's jersey number clears 4.5:1 on its badge and every team's
  identity colour clears 3:1 on the page; percentile fills clear 4.5:1 under white text;
  season rates are totals over totals (a two-game case where the average of game rates
  would give a different answer).

`.github/workflows/ci.yml` runs these tests and `dbt parse` on every push, with no secrets
and no Snowflake connection.

## Findings

**Early-season team EPA predicts late-season EPA, but weakly, and with strong
regression to the mean.** Regressing each team-season's weeks 10+ EPA per play on
its weeks 1–9 EPA per play (OLS, regular season, complete seasons 2014–2025):

| | |
|---|---|
| n | 384 team-seasons |
| Slope | 0.556 (95% CI 0.465–0.646) |
| R² | 0.277 |
| p-value | 9.1e-29 |

The relationship is real — highly significant, with clean residual diagnostics. But
R² = 0.277 means early-season EPA explains only about 28% of the variation in
late-season EPA; the rest is injuries, schedule and noise.

The slope matters more than the significance. If early performance carried forward
one-for-one the slope would be 1.0. At 0.556, a team 0.10 EPA/play above average
through week 9 projects only 0.056 above average afterwards — about half of a hot start
is signal, half is noise. The confidence interval excludes 1.0.

The dashboard also includes a current-season team once it has 3 games past week 9; as
of week 15 that gives n = 416 and slope 0.555. These figures moved slightly from
September (slope 0.548) with the same row counts for 2014–2025, which points to nflverse
revising historical play values; the ingest overwrites, so the old values weren't kept
to confirm it.

## Engineering notes

**Ingest OOM in the container.** Loading nine seasons of play-by-play at once held
the Polars frame, its pandas copy and the parquet chunks in memory simultaneously,
peaking near 4.4 GB and getting SIGKILLed inside Airflow's 7.65 GB Docker
allocation. The loader now pulls one season at a time, overwriting the table on the
first season and appending the rest. Peak memory dropped to about 1.8 GB.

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
line. Six season-name pairs collide across the data. Everything keys on `player_id`
and only displays the name.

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

## Dashboard

`uv run streamlit run dashboard/app.py` reads Snowflake (set `DBT_SCHEMA` to preview
another dbt build). With `GRIDIRON_DATA_SOURCE=snapshot` it reads the published release
instead, and never imports the Snowflake connector or reads `.env`;
[dashboard/public_app.py](dashboard/public_app.py) is that mode with nothing to set, and
[dashboard/requirements.txt](dashboard/requirements.txt) is its dependency list (the
root `requirements.txt` belongs to the Airflow image). Both modes load the same
datasets and slice them the same way in pandas, so a page can't differ between them.
If a new snapshot can't be downloaded, the app keeps serving the last good copy with a
notice saying how old it is; with no copy at all it says so instead of failing. Every
page's footer gives the data date, the nflverse attribution, a link to this repository
and a note that projections are model estimates.

Ten pages under one theme ([dashboard/theme.py](dashboard/theme.py)): dark background,
one accent colour, a fixed type scale and tabular numerals. Tables, tiles, percentile
bars and charts are shared components, so pages don't style themselves.

- **Home:** the season and last complete week, when the data last changed, a question
  box and a player search, top-5 leaders, award favourites (model estimates), and
  risers: the biggest change in EPA-per-play percentile over the last four weeks,
  ranked among players at the same position who cleared a volume floor in both spans
  (plays per week: QB 25, RB 10, WR 6, TE 5), with both sample sizes shown.
- **Search:** plain questions such as "most passing yards 2024", "Lamar Jackson EPA by
  season", "Allen vs Mahomes 2025" or "best offense 2023", answered with a sentence and a
  table or chart. Rule-based: a fixed set of query types, a closed stat vocabulary, and
  answers computed from data already loaded, so user text never reaches SQL. The
  interpretation is always shown. "Per game" divides the season total by games played,
  and a rate asked per game is refused. A name shared by several players narrows only
  by what the question states (season, position word); in a compare, it resolves only
  if exactly one of them qualified at the compared position that season, so "Allen vs
  Mahomes 2025" answers Josh Allen and "Allen vs Kelce 2023" lists the options. A
  misspelled name gets suggestions rather than an answer.
- **Player:** search keyed on `player_id`, shareable `?player=<id>&season=<year>` URL,
  jersey-number badge in team colours, ranked stat tiles, percentile bars against
  qualified players at the position, game-by-game EPA with a 4-game rolling average,
  career table, and the rest-of-season projection with its coverage warning.
- **Compare:** 2–4 player-seasons at one position, any seasons, side by side with
  percentiles and an overlaid EPA trend; shareable URL.
- **Explorer:** a scatter of any two metrics above a ranked leaderboard; each metric
  cell shows the value and its percentile among qualified players.
- **Teams:** offence against defence for all 32, rankings, and a page per team with its
  weekly trend and top players. Defence is the opponent's offensive row in the same
  games, so it is EPA per play allowed.
- **Award Races, Projections, Methods, QB Efficiency:** model estimates with their
  main factors, held-out accuracy and assumptions; projected season totals; backtests,
  definitions and the early-vs-late regression; and the original QB table, kept because
  CPOE appears nowhere else.

Rules the components follow: team colours identify a team and never encode a value;
percentiles use a blue–gray–red scale whose poles stay distinct under every common
colour-vision deficiency, and the number is always printed beside the colour; every rate
is a season total divided by a season total. Qualifiers are the NFL record-book
minimums: 14 attempts, 6.25 carries or 1.875 receptions per team game.

## Known limitations

**Receiving yards on multi-lateral plays.** Yards and touchdowns gained after a lateral
are credited to the player who gained them (`lateral_receiver_player_id`,
`lateral_rusher_player_id`, `td_player_id`); attempts, targets, receptions and the
play's EPA stay with the player on the snap. Play-by-play names only the last lateral
receiver, though, so on plays with two or more laterals the middle player's yards
can't be credited. After the fix, season yards and TDs match nflverse's player stats
for 9,454 of 9,502 player-season-types, 99.5% (before: 9,290 of 9,500, 97.8%). Every
remaining difference is receiving yards, in 48 player-games: 46 are in games with a
multi-lateral play, where the middle player's yards appear only in the play description
(for example Landry to Mayfield to Hunt, 2021 week 1: Mayfield's 11 yards), 293 yards in
absolute terms; the other 2 are games where nflverse's player stats and its own
play-by-play disagree (20 yards, e.g. Ezekiel Elliott, 2017 week 5). The other five
stats match exactly and a dbt test holds them to it.

**Jersey numbers come from the season roster, which can disagree with the games.** In
143 player-seasons the roster's final team isn't the team the player last played for
(released and signed elsewhere without appearing). The player header then shows no
number rather than the other team's.

**The four RAW tables are each replaced atomically, but not together.** Every source
loads into a `__LOADING` table first; only after all four have loaded, their row counts
match what was written, and no column the live table has was dropped or retyped, does
each one swap into place with `ALTER TABLE … SWAP WITH`. A run that fails or is killed
before that point leaves `RAW` exactly as it was — tested by killing a load with SIGKILL
partway through: `RAW.PBP` kept its row count and `last_altered`, and the next run
overwrote the leftover partial table and published normally. The four swaps run back to
back (about one second apart when measured), but they are four separate statements, and
Snowflake commits each DDL statement on its own, so they are not one transaction. A
failure between swaps would leave some tables on this week's data and some on last
week's until the next run. Before this change, a run that died mid-load once left
`RAW.PBP` holding six of nine seasons.

**`dbt build` protects only what is downstream of a failed test.** The model whose
test fails has already been rebuilt by the time its test runs, so it holds the bad
data; only its dependents are spared. A write-audit-publish pattern — build into a
staging schema, test there, then swap — would protect the failing model too.

**Projections assume every remaining game is played.** In about half of past
snapshots the player missed at least one, so season totals run high and their
intervals under-cover. Snapshots where a player never played again are left out of
training and evaluation entirely, so the per-game numbers describe players who kept
playing.

**Award models rest on 12 winners each, and on winners only.** One race moves the
accuracy figures a lot, and without vote shares the model can't tell a landslide from
a near miss. The second source for each winner is a different Wikipedia article;
Pro-Football-Reference and FootballDB refused automated access.

**The trigger is GitHub's cron, not a running Airflow scheduler.** GitHub Actions
starts the workflow, which executes the DAG once with `airflow dags test`. There is
no long-lived scheduler, so Airflow features that depend on one, such as the DAG's
own `schedule`, sensors or a persistent run history, do not apply to the weekly run.
Scheduled runs have started between 4.6 and 22.4 hours after the cron time; one fired on a Wednesday.

**GitHub disables scheduled workflows after 60 days without repository activity.**
This happened: the weekly run stopped after December 2, 2026 and missed three weeks
until it was re-enabled.

## Running locally

Prerequisites: Python 3.13, [uv](https://docs.astral.sh/uv/), a Snowflake account
with key-pair auth configured, Docker, and the
[Astro CLI](https://www.astronomer.io/docs/astro/cli/overview) for the Airflow
parts.

```bash
uv sync
```

Credentials come from two files at the repo root, neither committed:

- **`.env`** — used by the ingest script, local dbt runs, the models and the
  dashboard. `SNOWFLAKE_ACCOUNT`, `SNOWFLAKE_USER`, `SNOWFLAKE_PRIVATE_KEY_PATH`,
  `SNOWFLAKE_ROLE`, `SNOWFLAKE_WAREHOUSE`, `SNOWFLAKE_DATABASE`, `SNOWFLAKE_SCHEMA`.
- **`.env.airflow`** — the same seven variables for the containers, with
  `SNOWFLAKE_PRIVATE_KEY_PATH` pointing at the in-container mount
  (`/usr/local/airflow/keys/nfl_rsa_key.p8`) instead of the host path, plus
  `DBT_SCHEMA=ANALYTICS`.

The split exists because the key lives at a different path inside the container, and
because dbt's target schema must not follow the ingest layer's.

```bash
# load 2014 through the current season into RAW
uv run python ingest/load_raw.py

# build and test the models (needs the .env vars exported)
cd dbt/gridiron && uv run dbt deps && uv run dbt build && cd ../..

# backtest, project the current season, and publish to PREDICTIONS
uv run python -m projections.run --write

# tests (no Snowflake needed)
uv run pytest

# Airflow, from the repo root — the --env flag is required
astro dev start --env .env.airflow

# dashboard, from Snowflake
uv run streamlit run dashboard/app.py

# dashboard, from the published snapshot: no .env, no Snowflake
GRIDIRON_DATA_SOURCE=snapshot uv run streamlit run dashboard/app.py
```

To iterate on the models without hitting Snowflake, cache the inputs once with
`uv run python -c "from projections import load; load.cache('data/projections')"` and
set `PROJECTIONS_DATA_DIR=data/projections`.

The Airflow UI is at `http://localhost:8080`; the DAG is `gridiron_pipeline`. Keep
it paused in the local stack — the weekly run comes from GitHub Actions, and an
unpaused local copy would run the pipeline a second time.

### GitHub Actions

`.github/workflows/weekly-pipeline.yml` runs the DAG every Tuesday at 13:00 UTC
(`0 13 * * 2`), or on demand. It needs three repository secrets under
**Settings → Secrets and variables → Actions**:

- `SNOWFLAKE_ACCOUNT`
- `SNOWFLAKE_USER`
- `SNOWFLAKE_PRIVATE_KEY` — the full contents of the private key file

The role, warehouse, database and both schemas are plain values in the workflow. The
workflow's token is read-only except in the `publish` job, which gets
`contents: write` to replace the files on the `data-latest` release and runs only if
the pipeline job succeeded.
To run it on demand:

```bash
gh workflow run weekly-pipeline.yml
```

### Hosting the public dashboard

On Streamlit Community Cloud: repository `ayushnair2/Gridiron-Warehouse`, branch `main`,
main file `dashboard/public_app.py`, Python 3.13 under Advanced settings, and no
secrets. Community Cloud uses `dashboard/requirements.txt` because it sits next to the
entrypoint. The app downloads the release once per server process and checks for a new
one every hour; Community Cloud puts an app to sleep after 12 hours without visitors.

See [docs/projections.md](docs/projections.md) for how each model works and why.

## Attribution

Code in this repository is MIT licensed — see [LICENSE](LICENSE).

Data from [nflverse](https://github.com/nflverse), used under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). No nflverse data is committed
to this repository; `ingest/load_raw.py` downloads it at runtime. The weekly files on
the [`data-latest` release](https://github.com/ayushnair2/Gridiron-Warehouse/releases/tag/data-latest)
are derived from nflverse data (aggregated and transformed by the dbt models, plus the
models' predictions) and are shared under the same CC BY 4.0 terms with that
attribution, which the release notes, the manifest and every dashboard page repeat.
Projections and award probabilities in them are model estimates. Award winners are from Wikipedia's AP award and season articles, recorded
per row in the seed.
