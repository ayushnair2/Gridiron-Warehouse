# Gridiron-Warehouse

**Live site: [gridiron-warehouse.streamlit.app](https://gridiron-warehouse.streamlit.app)**
(it sleeps when nobody visits; if it asks, press the button and give it about a minute)

An ELT pipeline and modeling layer over nflverse play-by-play data, from 1999, the first
season nflverse has it for, through the current one, refreshed weekly. Python pulls nine
nflverse datasets into Snowflake, dbt builds staging views and analytics marts on top of
them, regression models project each player's rest of season and score the AP award
races, an Airflow DAG runs the chain on a weekly GitHub Actions schedule, and a Streamlit
dashboard reads the results, either from Snowflake or from a weekly parquet snapshot that
the pipeline publishes so the dashboard can be hosted with no database credentials.

The raw tables hold 2.46M rows: 1,319,308 of play-by-play, 491,408 of player stats
(offence, defence and kicking), 369,732 of snap counts, 95,957 of injury reports, 69,589 of
rosters, 68,682 of coverage and pressure stats, 26,514 players, 12,927 draft picks back to
1980 and 7,548 games. Row counts in this file are from the production run of December 26,
2026 (2026 through week 15 and part of week 16), model results as of week 15.

| Home | Player | Teams |
|---|---|---|
| [![Home: the MVP race, leaders and the team board](docs/images/home.jpg)](docs/images/home.jpg) | [![Player page: ranked tiles, percentiles, running EPA and the passing map](docs/images/player.jpg)](docs/images/player.jpg) | [![Teams: offence against defence for the 31 teams of 1999](docs/images/teams.jpg)](docs/images/teams.jpg) |
| **Game** | **Stat Finder** | **Graphics Studio** |
| [![Game page: win probability with the biggest plays numbered](docs/images/game.jpg)](docs/images/game.jpg) | [![Stat Finder: 763 games with 300 yards and 3 touchdowns since 2010](docs/images/stat-finder.jpg)](docs/images/stat-finder.jpg) | [![Studio: a leaderboard graphic with its live preview](docs/images/studio.jpg)](docs/images/studio.jpg) |

The dashboard has nineteen pages: Home, Search, Stat Finder, Records, Player, Defenders,
Kickers, Compare, Explorer, QB Efficiency, Teams, Season, Games, Matchups, Draft, Award Races,
Projections, Methods and the Graphics Studio; see [Dashboard](#dashboard).

## Architecture

```mermaid
flowchart LR
    GHA[GitHub Actions<br/>weekly cron] -->|airflow dags test| AF
    subgraph AF [Airflow DAG: gridiron_pipeline]
        direction LR
        T1[ingest] --> T2[dbt_build] --> T3[project] --> T4[export]
    end
    NV[nflverse<br/>via nflreadpy] --> T1
    T1 --> RAW[(Snowflake RAW<br/>9 source tables)]
    RAW --> T2
    T2 --> MARTS[(Snowflake ANALYTICS<br/>staging views, facts,<br/>dims, seeds)]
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
uploads them to one GitHub Release, `data-latest`.

The four large datasets (player games, plays, situational splits and passing zones) are
written one file per season. Every file is named by a hash of its content, so a season
that hasn't changed keeps its name and isn't uploaded again. The export is 131 files and
41.1 MB. The app downloads the manifest and the 14 files every visit needs (1.71 MB) at
startup, and fetches the rest when a page first asks for them.

New data files go up first; the manifest goes up last and is renamed into place, and only
then are files deleted that neither it nor the previous manifest names. The app checks
every file against the hash in its manifest, at startup or on first use, and switches to
a new manifest only once all its startup files verify. An interrupted upload or download
leaves the app on the previous set, never a mix of two exports.

### Loading 28 seasons

A finished season rarely changes, so a weekly run downloads only the current and previous
seasons, plus any season a raw table is missing. That last rule makes the first run a
backfill with no special case, and it works per table: adding snap counts backfilled snap
counts, not 28 seasons of play-by-play.

Every source loads into a `__LOADING` table first. Once all nine have loaded, the run
checks that row counts match what was written, that no finished season in the batch came
back empty, and that no column the live table has was dropped or retyped. Then one
transaction deletes the loaded seasons from the seven season tables, empties `PLAYERS` and
`DRAFT_PICKS` (which have none), and inserts the new rows. Snap counts, coverage stats and
injury reports come out some days after the games, so a season that has just started may be
missing from them; the table then keeps what it has. DDL commits an open transaction in
Snowflake, so creating a table or adding a new source column happens before it starts. A
failure at any point rolls back and leaves the rows in `RAW` as they were.

| Load | Time (laptop, home internet) |
|---|---|
| Weekly: current and previous season | 82 s |
| All 28 seasons, first load | 12m39s |
| All 28 seasons, full refresh | 11m33s |

`dbt build` then takes about 25 s for its 148 nodes. The four newer sources add nothing measurable to a
weekly run. A full refresh and an incremental load gave
identical tables, comparing the five original raw tables and their marts and seeds value by value
(floats to 9 decimals), except betting odds on unplayed games that moved between the
downloads.

nflverse does revise old seasons now and then, and the weekly run won't see it. A full
refresh reloads everything since 1999:

```bash
gh workflow run weekly-pipeline.yml -f full_refresh=true   # on GitHub Actions
uv run python ingest/load_raw.py --full-refresh            # locally
```

## Data model

Staging is a thin pass over each source: casts, plus corrections for values the source
gets wrong, so nothing downstream has to know about them. `stg_pbp` prunes play-by-play
from 372 columns to the 65 used downstream, `stg_player_stats` turns zeros that mean "not
recorded" into nulls, and `stg_players` keeps only players with a current-format id.

Row counts as of December 26, 2026:

| Model | Grain | Scope |
|---|---|---|
| `fct_player_game` | one row per player per game (146,348) | offensive skill positions only — the grain comes from the passer, rusher, receiver and lateral ids on each play, so linemen have no row, and defenders and kickers have their own tables; yards and TDs gained after a lateral go to the player who gained them |
| `fct_team_game` | one row per team per game (15,002) | offense only, scrimmage plays (pass/run); a team's defensive performance is its opponent's row |
| `fct_player_season` | one row per player per season (16,094) | regular-season totals, with the player's main and finishing team; rates are left to the reader as totals over totals |
| `fct_game_play` | one row per play with a win probability (1,225,940) | nflverse's home win probability before and after each play, in clock order; text only for each game's ten biggest swings |
| `fct_passing_zone` | one row per passer or receiver, season, depth and direction (84,696) | regular season, 2006 on; throws with no recorded zone are kept as `unknown`; a `LEAGUE` row per zone to compare with |
| `fct_split` | one row per player or team, role, season and situation (217,777) | down, distance, red zone, quarter and score; regular season; a player needs 20 plays in the role; `LEAGUE` rows as above |
| `fct_receiver_season` | one row per targeted player per season (13,222) | target share, air-yards share and depth of target, over the games the player had a target in; the air-yards columns are null before 2006 |
| `fct_similar_season` | ten rows per qualified player-season (52,290) | the closest seasons at the same position by other players; each stat is scaled to its own season's qualified average, and the distance is the root mean square of the gaps |
| `fct_defender_game` | one row per player per game (319,962) | anyone with a defensive stat or, since 2012, a defensive snap; a stat is null for a game its source doesn't cover |
| `fct_defender_season` | one row per player per season (40,735) | regular-season totals; the pool for ranks is a defensive position with a stat in at least 60% of the team's games |
| `fct_kicker_game`, `fct_kicker_season` | one row per kicker per game (14,877) or season (1,147) | field goals by distance, blocked kicks counted as attempts; extra points; points |
| `fct_punter_game`, `fct_punter_season` | one row per punter per game (14,991) or season (1,140) | official gross and net averages, blocked punts kept apart; how each punt ended |
| `fct_returner_game`, `fct_returner_season` | one row per returner per game (28,655) or season (6,198) | punt and kickoff returns; touchdowns counted from play-by-play |
| `fct_team_season` | one row per team per season (893) | record, division and conference of that season, points, and how far the team went in the playoffs |
| `fct_draft_pick` | one row per pick since 1980 (12,927) | career to date, and what the pick's slot usually returns, scaled to the class |
| `fct_injury_report` | one row per player, team and week since 2009 (95,955) | the weekly injury report |
| `dim_player` | one row per player (20,450) | descriptive attributes from the player's most recent roster season, else from nflverse's players table; team excluded because it changes per season |
| `dim_player_season` | one row per player per season (68,224) | that season's roster position, team and jersey number, with old team codes mapped to the facts' codes |
| `dim_game` | one row per scheduled game (7,548) | played or not; current team codes, while `game_id` keeps the codes of its season |
| `dim_team` | one row per team code (32) | codes as they appear in the facts; nflverse back-applies current codes to relocated franchises |
| `award_winners` (seed) | one row per winner (191) | the six AP player awards and the Super Bowl MVP, 1999–2025; a shared award has two rows. The award model reads MVP, OPOY and OROY only |
| `teams` (seed) | one row per team (32) | names and colours from nflverse `load_teams()`; colours are for identity on the dashboard, never to encode a value |
| `team_names` (seed) | one row per former name (12) | what a franchise was called in earlier seasons, back to 1980 for draft classes |
| `team_divisions` (seed) | one row per team and era (63) | six divisions to 2001, eight since; tested against the schedule's own division-game flag |

Two-point conversions are excluded from the player and team stats, and lateral yards and
touchdowns are credited to the player who gained them; attempts, targets, receptions and
the play's EPA stay with the player on the snap. Season totals then match nflverse's
official player stats on all seven stats compared (passing, rushing and receiving yards
and TDs, and receptions) for **19,312 of 19,405 player-season-types (99.52%)** since 1999.
Of the 93 that differ, 91 differ only in receiving yards and the other two come from one
play (see [Known limitations](#known-limitations)).

### What the older seasons don't have

[docs/coverage.md](docs/coverage.md) has the measurements, season by season. In brief:

- **Air yards, pass direction and CPOE start in 2006.** Before that they are null and
  shown as "not recorded", never as zero. nflverse's own player stats have zeros there.
- **2003–2008 play-by-play names no receiver on incompletions**, which would make every
  catch rate 100%. `stg_pbp` recovers the target from another column of the same play.
- **EPA is more spread out in 1999–2000** (standard deviation 1.39 and 1.35 a play,
  against 1.11–1.25 later), so percentiles stay within a season and similar seasons scale
  each stat to its own year. The projection models use it uncorrected.
- **Three played games have no play-by-play**: one in 1999 and two in 2000.
- **Defensive stats start at different times.** Sacks, tackles and interceptions go back to
  1999. Tackles for loss are missing for 2003–2011 and QB hits for 2003–2005, where nflverse
  has zeros; snaps start in 2012, and pressures and coverage in 2018.
- **There were 31 teams before 2002.**

[docs/datasets.md](docs/datasets.md) lists every nflverse dataset with its real first season,
size and licence, which ones are loaded, why the others aren't, and how the defensive and
kicking totals were checked against Pro Football Reference and official final scores.

## Player projections

For each skill player, the model predicts **rest-of-season per-game EPA, yards and
touchdowns** from a snapshot taken after week *k* of the season. Yards, TDs and EPA
combine passing, rushing and receiving. There is one ridge regression per position
group (QB, RB, WR/TE) and target.

Features use only what was known after week *k*: per-game production, EPA and volume
to date, games played, EPA per play, the team's remaining games, and the player's full
previous season (zero-filled with a flag when there isn't one). Projected season totals
are stats to date plus the projected per-game rate times the games the player is **expected
to play**, from a logistic regression on past absences and role.

**Backtest.** Each season from 2016 to 2025 was predicted by a model trained on every
earlier season since 1999; the ridge penalty and the baseline's shrink strength were
chosen by cross-validation inside those earlier seasons. Two baselines: *pace* (the
per-game rate so far) and *shrunk pace* (pace pulled toward the position average).

| Group | Target | Snapshots | Ridge MAE | Pace MAE | Shrunk-pace MAE | Ridge R² | 80% interval coverage |
|---|---|---|---|---|---|---|---|
| QB | EPA / game | 5,151 | **3.596** | 4.223 | 3.609 | 0.202 | 0.827 |
| QB | TDs / game | 5,151 | **0.558** | 0.633 | 0.570 | 0.203 | 0.755 |
| QB | yards / game | 5,151 | **48.0** | 54.4 | 48.9 | 0.242 | 0.779 |
| RB | EPA / game | 9,153 | **1.261** | 1.554 | 1.271 | 0.050 | 0.830 |
| RB | TDs / game | 9,153 | **0.286** | 0.328 | 0.300 | 0.166 | 0.799 |
| RB | yards / game | 9,153 | **20.3** | 21.3 | 20.9 | 0.402 | 0.825 |
| WR/TE | EPA / game | 19,538 | **1.338** | 1.672 | 1.378 | 0.109 | 0.818 |
| WR/TE | TDs / game | 19,538 | **0.212** | 0.255 | 0.224 | 0.115 | 0.785 |
| WR/TE | yards / game | 19,538 | **15.1** | 16.6 | 15.9 | 0.391 | 0.781 |

Ridge beats both baselines on all 9, but **on QB and RB EPA it beats shrunk pace by only
0.013 and 0.009**, close to a tie. Season by season it beats pace in 89 of 90 comparisons
and shrunk pace in 72 of 90, but only 6 of 10 for each QB target and RB EPA. Per-game
EPA is hard to predict for everyone (R² 0.050–0.202); yards are easier (up to 0.402).

Training from 1999 instead of 2014 helped a little: 8 of the 9 errors fell from the
previous version's, by at most 1.5%, and QB yards was level (48.04 against 48.02). It
also made the QB touchdown and yardage intervals hold less often, 75% and 78% against 79%
and 80%.

The 80% intervals cover 75–83% of held-out per-game outcomes, and 79–84% of season totals.
Until `proj-ridge-v3` totals assumed every remaining game was played, which on the same
38,307 snapshots covered 54–90%, and only 54–69% for yards. The average miss fell for all
nine position and stat pairs (quarterback yards from 540 to 438). **Touchdown ranges for RBs
and WR/TEs got worse**, from 80% to 84% and 83%.
[docs/projections.md](docs/projections.md) has the full table.

## Award races

One logistic regression per award (MVP, OPOY, OROY) scores every candidate, and the
scores are normalized to sum to 1 within each race. It learns from the 27 seasons from
1999 to 2025, still only one winner a season (two for the shared 2003 MVP), so the
features are kept few: EPA, yards and TDs standardized within season and position group,
team win percentage, position, and rookie status. Candidates need a real season's
volume, and the rookie award's field is limited to verified rookies (rookie year equals
the season). Labels are **winners only**: no reachable source had complete voting results
for all three awards, so the model doesn't know how close a race was.

**MVP candidates are quarterbacks and running backs only**, the positions that have won since
1999 (24 and 4 times). No receiver has, so there is nothing to base a receiver's chance on,
and the model gives none instead of a guess. OPOY and OROY consider every position.
[docs/projections.md](docs/projections.md) explains how the field changed.

**Leave one season out**, scored on 2014–2025 (12 races per award), each by a model
trained on the other 26 seasons. The baseline ranks candidates by total EPA.

| Award | Winner ranked 1st | EPA baseline | Winner in top 3 | EPA baseline | Log loss | EPA baseline | Uniform |
|---|---|---|---|---|---|---|---|
| MVP | **8 / 12** | 6 / 12 | **11 / 12** | 9 / 12 | **1.258** | 1.420 | 4.332 |
| OPOY | **4 / 12** | 2 / 12 | **11 / 12** | 2 / 12 | **1.288** | 4.097 | 5.038 |
| OROY | 6 / 12 | 6 / 12 | **10 / 12** | 8 / 12 | **1.366** | 2.192 | 3.225 |

The model ties the EPA ranking for Offensive Rookie top-1 and beats it everywhere else.
OPOY is where it helps most: EPA alone undervalues running backs, who won 5 of the 12
races, and receivers, who won 4.

**Against the older model** (`award-logit-v2`) on the same 12 races, mean log loss is lower on
all three awards (MVP 1.327 to 1.258, OPOY 1.489 to 1.288, OROY 1.487 to 1.366). For MVP and
OPOY **that gain is one race each**: without 2023 the new MVP model is worse (1.02 against
0.97), and without 2016 so is the new OPOY model (1.22 against 1.13), whose top pick was right
in 4 races instead of 7. OROY improves in 7 of 12 races. Against the version in between, the
MVP gain comes from leaving receivers out of the field, not from a better fit. Each specification was committed
before its comparison was run, once: [v3](docs/model-spec-v3.md),
[v4](docs/model-spec-v4.md).

**From week-*k* snapshots**, which is the accuracy that applies to a race in progress:
each 2016–2025 race scored from projected totals that never saw that season, using the
award model that never saw its winner (10 races per award).

| Award | Week 6 top-1 / top-3 | Week 9 | Week 12 | Week 15 | EPA ranking, week 15 |
|---|---|---|---|---|---|
| MVP | 2 / 5 | 3 / 6 | 5 / 8 | 6 / 9 | 7 / 8 |
| OPOY | 1 / 3 | 1 / 8 | 3 / 8 | 6 / 9 | 2 / 2 |
| OROY | 3 / 6 | 2 / 7 | 3 / 8 | 4 / 9 | 6 / 8 |

From week 15, a plain EPA ranking still picks the winner more often for MVP and the rookie
award.

The 2026 races as of week 15 (`award-logit-v4`):

| Award | 1st | 2nd | 3rd |
|---|---|---|---|
| MVP | Brock Purdy 44.4% | Josh Allen 19.3% | Christian McCaffrey 10.3% |
| OPOY | Jahmyr Gibbs 38.4% | Jaxon Smith-Njigba 37.0% | Christian McCaffrey 6.3% |
| OROY | Carnell Tate 36.7% | Jonah Coleman 24.6% | Emmett Johnson 16.7% |

## Testing

116 dbt tests run on every pipeline run:

| Category | Count | What it covers |
|---|---|---|
| Grain uniqueness | 21 | the composite key of every mart whose grain is more than one column, such as `(player_id, game_id)` and `(game_id, play_number)`, and `(season, award, player_id)` in the award seed |
| `unique` | 4 | `dim_player.player_id`, `dim_team.team`, `dim_game.game_id`, `teams.team` |
| `not_null` | 32 | fact and dim keys; the award seed's season, award, player and source URLs; team colours |
| `relationships` | 20 | players, teams and games in the facts, dims and seeds resolve to their dims; every `dim_team` code has a row in `teams` |
| `accepted_values` | 9 | season and game types, the seed's award names, and the roles, depths, directions and situations of the zone and split marts |
| Value ranges | 15 | rates, shares and win probabilities in 0–1; seed seasons in 1999–2025; passing zones from 2006 only; ten matches per similar season |
| Singular | 15 | see below |

The singular tests check that:
- season passing yards and TDs, rushing yards and TDs, and receiving TDs equal nflverse's
  player stats for every player, season and season type, apart from one named play
- `completions <= pass_attempts` and `receptions <= targets`
- air yards and CPOE are null before 2006, and no season's league catch rate is above 75%,
  which is what losing the targets on incompletions looks like
- a player's passing zones add up to the season's attempts and completions
- a team's splits add up to its plays, defence mirrors the opponents' offence, and the
  league row is the sum of the teams
- receivers' targets in the usage mart add up to the league's
- each game's win probability runs in clock order, joins up from play to play and ends at
  the result
- defensive totals reach the marts whole, agree with Pro Football Reference game by game since
  2018 and with its career totals for players drafted since 1999, and are null, never zero,
  for seasons a source doesn't cover
- kicks agree with official final scores: what is left of a team's points after field goals
  and extra points must be even and not negative, in every game since 1999
- league-wide wins equal losses, divisions match the schedule's flag, and every finished
  season has one champion

The DAG runs `dbt build`, which tests each model before building its dependents. A
failed test skips everything downstream of it, so those marts keep their last good
version instead of being rebuilt on bad data. The task then exits non-zero, which fails
the DAG run and the workflow, and `project` never starts.

This was checked, before the newer marts existed, with a deliberately failing test
attached to `stg_pbp`. `fct_player_game`, `fct_team_game` and `dim_team` — everything
then downstream of `stg_pbp` — were skipped, and their `last_altered` timestamps were
unchanged to the millisecond. `dim_player`, which at the time depended only on
`stg_rosters`, still built.

1,444 pytest tests cover the modeling code, the ingest, the dashboard and the public
snapshot, with no Snowflake needed:
- **Leakage:** features unchanged after deleting every game past the snapshot week;
  checked to fail when a one-week leak is injected. Backtests never train on the test
  season; award validation holds the scored season out.
- **Keys and edge cases:** unique player/season/week keys, players with no prior
  season, partly played weeks, relocated team codes.
- **Awards:** probabilities sum to 1 per race; the rookie field is rookies only; a shared
  award labels both winners; seasons that aren't scored still train.
- **Ingest:** a weekly run picks this season and last, and a season missing from any one
  table is backfilled. A row-count mismatch, an empty table, a finished season with no
  rows, a dropped column or a retyped column all stop the run before anything is
  published. All tables are replaced in one transaction with no DDL inside it, and a
  failure part-way rolls back.
- **Predictions write:** on a SQLite-backed fake with real transactions, a new model
  version replaces the week's rows in every table and leaves other weeks alone, and a
  failure on the second table's insert leaves all old rows in place.
- **Search:** leaders, per-game stats, player seasons, compares, team
  rankings, passing maps, splits, usage, similar seasons, games, stat typos, misspelled
  and ambiguous names (including the real 2023 and 2025 Allens), former team names,
  out-of-scope questions and injection attempts. Page tests check that answers are
  escaped and that no executed SQL contains the user's text.
- **Dashboard:** Streamlit's AppTest renders all nineteen pages against a fake database
  (which the tests prove is the only one reached: they pass with Snowflake credentials
  set to an unreachable account). Cases: no predictions yet, any other database error
  surfacing instead of reading as "no data", an empty explorer result, a player with one
  game, a traded player, two players with the same name, an unknown id in the URL, a
  season before 2006, a game without play-by-play, and a snapshot older than a page.
- **Graphics Studio:** every template renders at every size with no text outside the image or
  overlapping; rows, ranks and ties equal values recomputed from the source rows; edited and
  hostile titles change no number; and page buttons draw the rows their page shows.
- **Snapshot:** the fake warehouse is exported with the pipeline's own export code, and
  page views and search questions must render identically from Snowflake and from
  the export, with no query run in snapshot mode. A fresh interpreter loads every
  dataset in snapshot mode and imports neither the connector, `db` nor `dotenv`. A file
  that fails its hash or is missing keeps the old set, lazy files are verified on first
  use, and an unchanged export keeps its file names. Publishing uploads data, then the
  manifest, then prunes, and a failure at any of three points leaves last week's set
  whole. An unreachable release shows a message, or the last good copy with its date; a page
  whose data was never downloaded says so instead of failing.
- **Design rules:** every team's jersey number clears 4.5:1 on its badge and every team's
  identity colour clears 3:1 on the page; percentile fills clear 4.5:1 under white text;
  season rates are totals over totals (a two-game case where the average of game rates
  would give a different answer).

`.github/workflows/ci.yml` runs these tests and `dbt parse` on every push, with no secrets
and no Snowflake connection.

## Findings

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

## Engineering notes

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

## Dashboard

`uv run streamlit run dashboard/app.py` reads Snowflake (set `DBT_SCHEMA` to preview
another dbt build). With `GRIDIRON_DATA_SOURCE=snapshot` it reads the published release
instead, and never imports the Snowflake connector or reads `.env`;
[dashboard/public_app.py](dashboard/public_app.py) is that mode with nothing to set, and
[dashboard/requirements.txt](dashboard/requirements.txt) is its dependency list (the
root `requirements.txt` belongs to the Airflow image). Both modes load the same datasets
and slice them the same way in pandas, so a page can't differ between them. The large
ones load one season at a time, only when a page needs that season. If a new snapshot
can't be downloaded, the app keeps serving the last good copy with a notice saying how
old it is; with no copy at all it says so instead of failing. Every page's footer gives
the data date, the nflverse attribution, a link to this repository and a note that
projections are model estimates.

Nineteen pages in one design, a dense analytics terminal: black, monospaced, ruled panes, one
focal point a page. [dashboard/theme.py](dashboard/theme.py) and
[dashboard/components.py](dashboard/components.py) hold all of it, so pages don't style
themselves, and a test keeps it that way. Terms with a dotted underline define themselves on
hover or tap, from one glossary. A phone shows fewer columns first, with the rest a tap away.
The font, Iosevka Charon Mono (SIL Open Font License), is served by the app itself, 16 KB a
weight.

- **Home:** the season and last complete week, when the data last changed, a question
  box and a player search, top-10 leaders, award favourites (model estimates), and
  risers: the biggest change in EPA-per-play percentile over the last four weeks,
  ranked among players at the same position who cleared a volume floor in both spans
  (plays per week: QB 25, RB 10, WR 6, TE 5), with both sample sizes shown.
- **Search:** plain questions, answered with a sentence and a table or chart. It covers
  leaders ("most passing yards 2024"), a player's season or career ("Lamar Jackson EPA by
  season"), compares ("Allen vs Mahomes 2025"), team rankings and seasons ("best offense
  2001"), passing maps ("Mahomes deep passing 2023"), situations ("Eagles defense third
  down 2024"), receiver usage ("top target share 2024"), similar seasons ("seasons like
  Randy Moss 2003") and games ("Bills vs Chiefs 2021", "super bowl 2016"). Rule-based: a
  fixed set of query types, a closed stat vocabulary, and answers computed from the
  dashboard's own datasets, so user text never reaches SQL. The interpretation is always
  shown. "Per game" divides the season total by games played, and a rate asked per game
  is refused. "Ever" and "all time" are read as since 1999, and the answer says so. A name shared by several players
  narrows only by what the question states (season, team, position word); in a compare, it
  resolves only if exactly one of them qualified at the compared position that season, so
  "Allen vs Mahomes 2025" answers Josh Allen and "Allen vs Kelce 2023" lists the options.
  A misspelled name gets suggestions rather than an answer.
- **Stat Finder and Records:** build a question over every game, season or career since 1999
  ("QB games with 300+ pass yards and 3+ pass TDs since 2010"), with up to six filters, any
  sort and a link that holds it all. Records lists the leaders, labelled "since 1999" because
  older ones aren't here. Both run on one engine ([dashboard/finder.py](dashboard/finder.py)),
  which also gives each question its title, its minimum volume and the seasons left out
  because a stat wasn't recorded.
- **Defenders and Kickers:** leaderboards, percentiles within the position group, and player
  pages with game logs and careers.
- **Season:** any season's standings in that season's divisions, playoffs, leaders and award
  winners. It doesn't name division winners, because the NFL's tiebreakers aren't applied.
- **Matchups:** each upcoming game, with one side's strengths against the other's weaknesses
  as ranks of 32, injuries, form and past meetings. A comparison of averages, not a forecast.
- **Draft:** every class since 1980 by pick and by team, against what each pick usually
  returns. The last two classes are marked too early to judge.
- **Graphics Studio:** a "Make graphic" button on every leaderboard, player page, comparison,
  chart and search answer opens it with that stat loaded. Eight templates in three sizes, with
  title, colours and row count to choose, a live preview and a PNG to download. The address
  holds the question, never a number: the image is rebuilt from the same functions as the page,
  and the line giving the filters, seasons, minimum volume, date and credit can't be edited.
- **Games:** every played game since 1999, playoffs included, by season, week or round,
  and team. A game's page has nflverse's win probability through the game with the six
  biggest plays numbered on the line and listed below it, then team and player box
  scores. The three games with no play-by-play say so.
- **Player:** search keyed on `player_id`, shareable `?player=<id>&season=<year>` URL,
  jersey-number badge in team colours, ranked stat tiles, percentile bars against
  qualified players at the position, game-by-game EPA with a 4-game rolling average,
  career table, and the rest-of-season projection with its measured coverage. One further
  section at a time, so only its data loads:
  - *Passing map* (2006 on): throws by depth and direction for a passer, or to a receiver,
    shaded against the league in the same zone; zones under 10 throws aren't shaded.
  - *Situations*: EPA, success rate and completion rate by down, distance, red zone,
    quarter and score, against the league, with the play count on every row.
  - *Receiving usage*: target share, air-yards share and depth of target.
  - *Similar seasons*: the ten closest seasons since 1999, with the size of the gap and
    the method. It describes stat lines and isn't a forecast.
- **Compare:** 2–4 player-seasons at one position, any seasons, side by side with
  percentiles and an overlaid EPA trend; shareable URL.
- **Explorer:** a scatter of any two metrics above a ranked leaderboard; each metric
  cell shows the value and its percentile among qualified players.
- **Teams:** offence against defence for every team in a season, rankings, and a page
  per team with its weekly trend, top players, games and situational splits. A team goes
  by its name of the season (the 2000 Rams are in St. Louis). Defence is the opponent's
  offensive row in the same games, so it is EPA per play allowed.
- **Award Races, Projections, Methods, QB Efficiency:** model estimates with their
  main factors, held-out accuracy and assumptions; projected season totals; backtests,
  definitions and the early-vs-late regression; and the original QB table, kept because
  CPOE appears nowhere else.

Rules the components follow: team colours identify a team and never encode a value; blue is
better or above, orange is worse or below, a pair that stays distinct under every common
colour-vision deficiency, and the number is always printed beside the colour; a team goes by
the name and code it used that season; every rate
is a season total divided by a season total. Qualifiers are the NFL record-book
minimums: 14 attempts, 6.25 carries or 1.875 receptions per team game.

## Known limitations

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
[docs/coverage.md](docs/coverage.md) has the detail.

**Jersey numbers come from the season roster, which can disagree with the games.** 226 of
16,093 player-seasons show no number, nearly all because the roster's final team isn't
the team the player last played for (released and signed elsewhere without appearing).
The header leaves the number out rather than show the other team's.

**A weekly run doesn't see revisions to older seasons.** It reloads only the current and
previous ones, so a correction nflverse makes further back waits for a full refresh,
which nothing schedules.

**`dbt build` protects only what is downstream of a failed test.** The model whose
test fails has already been rebuilt by the time its test runs, so it holds the bad
data; only its dependents are spared. A write-audit-publish pattern — build into a
staging schema, test there, then swap — would protect the failing model too.

**Tackles and long careers can differ from other sites.** Tackles are counted by each stadium's
crew and re-scored during the week. Of the longest passing, rushing and receiving careers since
1999, 63–74% match Pro Football Reference exactly. Before 2012 a
defender's games are the ones with a recorded stat, because there are no snap counts to show
the others. Punters aren't covered.

**The Back button doesn't undo a filter.** Pressing it after changing an input changes the
address but not the page: Streamlit doesn't rerun for that. Back from another page works.

**Expected games don't know about injuries.** They are judged from games already missed, so a
player on injured reserve and one due back next week look alike. Quarterback totals run a
little low (28 yards on average). The per-game figures leave out players who never played
again, and the award models still assume every remaining game is played.

**Award models rest on 27 seasons, scored on 12, and on winners only.** One race moves
the accuracy figures a lot, and without vote shares the model can't tell a landslide from
a near miss. Receivers get no MVP estimate, because none has won since 1999. The second source for each 2014–2025 winner is a different
Wikipedia article, because Pro-Football-Reference and FootballDB refused automated
access; 1999–2013 winners were checked against ESPN, Yahoo Sports or Fox Sports lists.

**The trigger is GitHub's cron, not a running Airflow scheduler.** GitHub Actions starts
the workflow, which executes the DAG once with `airflow dags test`. There is no
long-lived scheduler, so Airflow features that depend on one, such as the DAG's own
`schedule`, sensors or a persistent run history, do not apply to the weekly run.
Scheduled runs have started between 4.6 and 22.4 hours after the cron time; one fired on
a Wednesday.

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
# load RAW: every season since 1999 the first time (about 12 minutes), then the current
# and previous seasons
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

To work against development schemas, set `SNOWFLAKE_SCHEMA`, `DBT_SCHEMA` and
`PREDICTIONS_SCHEMA` (for example `RAW_DEV`, `ANALYTICS_DEV`, `PREDICTIONS_DEV`); every
step reads them.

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
workflow's token is read-only except in the `publish` job, which gets `contents: write`
to replace the files on the `data-latest` release and runs only if the pipeline job
succeeded. To run it on demand:

```bash
gh workflow run weekly-pipeline.yml                        # as the schedule does
gh workflow run weekly-pipeline.yml -f full_refresh=true   # every season since 1999
```

### Hosting the public dashboard

On Streamlit Community Cloud: repository `ayushnair2/Gridiron-Warehouse`, branch `main`,
main file `dashboard/public_app.py`, Python 3.13 under Advanced settings, and no
secrets. Community Cloud uses `dashboard/requirements.txt` because it sits next to the
entrypoint. The app downloads the startup files once per server process, the rest as
pages need them, and checks for a new release every hour; Community Cloud puts an app to
sleep after 12 hours without visitors.

See [docs/projections.md](docs/projections.md) for how each model works and why.

Loaded tables are cached once per server and shared by every visitor, using pandas
copy-on-write so no page can change the shared copy. In a Linux container capped at 600 MB with no
swap, the process peaked at 427 MB on a walk of 47 pages, 455 MB with eight people making 100
graphics at once, and 465 MB with eight visitors opening 112 pages after that, with no failed page.

## Attribution

Code in this repository is MIT licensed — see [LICENSE](LICENSE).

Data from [nflverse](https://github.com/nflverse), used under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). No nflverse data is committed
to this repository; `ingest/load_raw.py` downloads it at runtime. The weekly files on
the [`data-latest` release](https://github.com/ayushnair2/Gridiron-Warehouse/releases/tag/data-latest)
are derived from nflverse data (aggregated and transformed by the dbt models, plus the
models' predictions) and are shared under the same CC BY 4.0 terms with that
attribution, which the release notes, the manifest and every dashboard page repeat.
Projections and award probabilities in them are model estimates. Snap counts, coverage stats
and draft careers reach nflverse from Pro Football Reference, whose Approximate Value the Draft
page uses; [docs/datasets.md](docs/datasets.md) has the licence of each dataset. No share-alike
data, such as FTN's charting, is loaded. Award winners are from Wikipedia's award lists, each
checked on a second page; both URLs are recorded per row in the seed.
