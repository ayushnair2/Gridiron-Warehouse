# Progress — feature/projections

Goal: make true "Designed a Streamlit dashboard projecting NFL awards and future
player performance with regression models."

Branch: `feature/projections` (from `main` at `93b3c9a`). **Merged into main on 2026-12-23** as `786833d` (merge commit, approved).

## Status

| Phase | State |
|---|---|
| 0 Health | done |
| 1 Player projections | done |
| 2 Award data | done |
| 3 Award model | done |
| 4 Pipeline | done |
| 5 Dashboard | done |
| 6 Documentation | done |
| Optional 1 Branch review | done |
| Optional 2 Atomic ingest | done (per table; four swaps not one transaction) |
| Optional 3 Secretless CI | done |

## Phase 0 findings (after refresh)

- Run 51276290716 (manual, 2026-12-23) succeeded in 6m34s: ingest + dbt_build
  PASS=29. RAW.PBP now 619,001 rows; MAX(game_date) 2026-12-21; 2026 regular
  season complete through week 15 (224 of 272 games), 3 weeks left.

## Phase 0 findings (before refresh)

- Snowflake connection works (role NFL_ENGINEER, warehouse NFL_WH, X-Small).
- Weekly workflow was **`disabled_inactivity`** — GitHub's 60-day rule, exactly the
  limitation in the README. Re-enabled with `gh workflow enable`.
- Last 15 runs: 9 consecutive successful scheduled runs, 2026-10-06 through
  2026-12-02, plus two manual runs on 2026-10-01. No failures.
- Missed weeks: none Oct 6 – Dec 2. After Dec 2 the workflow was disabled, so the
  Dec 8, 15 and 22 runs never happened.
- Scheduled runs fire hours late: cron is Tue 13:00 UTC but runs started between
  17:35 and 22:48 UTC, and the Dec 2 run fired on a Wednesday. GitHub queue delay.
- Before refresh: `MAX(game_date)` in RAW.PBP = 2026-11-30 (2026 week 12), 23 days
  old, so one run was triggered (run 51276290716).

## Decisions (review these)

1. **Award labels are winners only, no vote share.** Pro-Football-Reference and
   FootballDB return HTTP 403 to automated fetches; ESPN's award history URL is 404.
   No reachable source has complete voting results for all three awards. The spec
   allows winners-only when complete voting data isn't available.
2. **Second source for award winners is a different Wikipedia article.** Primary:
   the per-award Wikipedia lists. Second: each season's Wikipedia article, Awards
   table, read verbatim. All 36 winners agree. MVP also matches the NFL Honors
   ceremony list. These are not fully independent publishers; the independent
   sports-reference sites refused access.

## Phase 1 results (held-out, test seasons 2016-2025, pooled)

Rest-of-season per-game prediction, ridge vs two baselines (lower MAE is better):

| Group | Target | n | Ridge MAE | Pace MAE | Shrunk MAE | Ridge R² | 80% PI coverage |
|---|---|---|---|---|---|---|---|
| QB | EPA | 5151 | 3.628 | 4.223 | **3.624** | 0.189 | 0.821 |
| QB | TDs | 5151 | **0.561** | 0.633 | 0.572 | 0.194 | 0.787 |
| QB | yards | 5151 | **48.011** | 54.395 | 49.196 | 0.207 | 0.798 |
| RB | EPA | 9153 | 1.280 | 1.554 | **1.274** | 0.024 | 0.789 |
| RB | TDs | 9153 | **0.287** | 0.328 | 0.298 | 0.154 | 0.758 |
| RB | yards | 9153 | **20.454** | 21.263 | 20.838 | 0.391 | 0.794 |
| WR/TE | EPA | 19538 | **1.343** | 1.672 | 1.381 | 0.102 | 0.806 |
| WR/TE | TDs | 19538 | **0.213** | 0.255 | 0.224 | 0.108 | 0.795 |
| WR/TE | yards | 19538 | **15.120** | 16.551 | 15.897 | 0.388 | 0.804 |

- Ridge beats pace on all 9; beats shrunk pace on 7 of 9. **Loses to shrunk pace on
  QB EPA and RB EPA** (by 0.004 and 0.006 MAE — effectively a tie, reported as a loss).
- Per-season: beats pace in 89 of 90 season comparisons, shrunk in 68 of 90.
- Season totals (assume every remaining team game is played): ridge beats pace on all
  9, shrunk on 7 of 9 (same two exceptions). Total-interval coverage is only 65-88%
  because the player missed at least one remaining team game in ~50% of snapshots —
  the availability assumption, not the per-game model, is what fails there.
- 2026 projected through week 15: 298 players.
- Tests: 9 pass. Leakage test verified to fail when a one-week leak is injected.

## Decisions (Phase 1)

3. One definition of EPA/yards/TDs for every position: passing + rushing + receiving.
4. Eligibility per snapshot: >= 2 games to date and a real role (QB >= 15 dropbacks/g,
   RB >= 6 touches/g, WR/TE >= 3 targets/g). Snapshots after weeks 3..(final-1).
5. Rows with no rest-of-season games (injured/benched) have no target, so they are
   excluded from training and evaluation. This flatters every method equally but
   means the per-game numbers describe players who keep playing.
6. Missing prior season = zero-filled features plus a `has_prior` flag.
7. 80% intervals = split-conformal from out-of-fold training residuals, bucketed by
   team games remaining (1-3, 4-7, 8+).
8. A "game played" is a game the player appears in the fact table (had at least one
   pass, rush or target), so games with zero touches aren't counted.

## Phase 2 results

- Seed `dbt/gridiron/seeds/award_winners.csv`: 36 rows (3 awards x 2014-2025),
  loaded to ANALYTICS.AWARD_WINNERS. Winners only (decision 1).
- player_id matched by normalized name within the season's roster: 34 unique,
  2 resolved explicitly (both names belonged to a DB that same season):
  2023 Lamar Jackson -> QB BAL 00-0034796; 2019 Michael Thomas -> WR NO 00-0032765.
- All 12 OROY winners have roster rookie_year == season.
- dbt tests on the seed: 9 pass (season+award unique, not_null, accepted award
  names, season 2014-2025, player relationship to dim_player). Full build:
  8 models, 30 tests, 1 seed, PASS=39.
- No vote-share range test: there is no vote-share column to test (decision 1).

## Phase 3 results

Leave-one-season-out, 2014-2025 (12 races per award). C chosen by LOSO inside the
remaining 11 seasons each time. Baseline = rank by total EPA (log loss from a
softmax over EPA z-scores, temperature fit on the training seasons).

| Award | Top-1 model | Top-1 EPA | Top-3 model | Top-3 EPA | Log loss model | Log loss EPA | Log loss uniform |
|---|---|---|---|---|---|---|---|
| MVP | 6/12 | 6/12 | **11/12** | 9/12 | **1.405** | 1.510 | 5.038 |
| OPOY | **7/12** | 2/12 | **12/12** | 2/12 | **1.497** | 4.108 | 5.038 |
| OROY | 2/12 | **6/12** | **11/12** | 8/12 | **1.488** | 2.243 | 3.225 |

- **OROY top-1 loses to the EPA baseline (2 vs 6).** MVP top-1 ties (6 vs 6).
- Winner was in the candidate field in 36 of 36 races.
- The chosen C hit the top of the grid (10.0) in 3 of 36 outer folds (MVP 2023,
  OPOY 2016, OPOY 2022); C=3.0 in 27, C=1.0 in 6. I did not widen the grid after
  seeing held-out results.

In-progress backtest, 2016-2025 (10 races per award), Phase 1 projections trained
only on earlier seasons, award model = the LOSO model that never saw that season:

| Award | Week | Top-1 model / EPA | Top-3 model / EPA |
|---|---|---|---|
| MVP | 6 | 2 / 3 | 5 / 5 |
| MVP | 9 | 3 / 4 | 7 / 7 |
| MVP | 12 | 4 / 4 | 9 / 8 |
| MVP | 15 | 7 / 7 | 9 / 8 |
| OPOY | 6 | 1 / 1 | 6 / 2 |
| OPOY | 9 | 3 / 2 | 9 / 2 |
| OPOY | 12 | 3 / 1 | 8 / 2 |
| OPOY | 15 | 6 / 2 | 9 / 2 |
| OROY | 6 | 1 / 3 | 6 / 6 |
| OROY | 9 | 2 / 6 | 7 / 7 |
| OROY | 12 | 3 / 7 | 9 / 7 |
| OROY | 15 | 4 / 6 | 10 / 8 |

Winner in the field at every checkpoint (120 of 120).

2026 races, as of week 15 (model trained on all 2014-2025 seasons):
- MVP: Brock Purdy 0.512, Josh Allen 0.254, Jaxon Smith-Njigba 0.089
- OPOY: Jahmyr Gibbs 0.372, Jaxon Smith-Njigba 0.354, Brock Purdy 0.088
- OROY: Carnell Tate 0.683, Fernando Mendoza 0.121, KC Concepcion 0.066

Tests: 14 pass (5 new: probabilities sum to 1 per race, OROY field is rookies only,
LOSO holds the scored season out, deterministic candidate order, ties count half).

## Decisions (Phase 3)

9. Candidate fields need season volume: QB >= 200 dropbacks, RB >= 150 touches,
   WR/TE >= 70 targets (rookies: 150 / 100 / 50). OROY field = roster
   rookie_year == season. Every 2014-2025 winner clears these.
10. Production features are z-scored within season and position group, because raw
    yards aren't comparable QB vs RB and season length changed (16 -> 17 games).
11. Logistic regression probabilities are divided by their sum within each race.
12. Candidate rows are sorted before fitting: the solver's result changed in the
    third decimal with input row order.
13. In-progress races use projected totals (assume every remaining game played) and
    team win percentage to date.
14. **Bug found and fixed (after Phase 4):** a player's main team was a plain mode,
    so a traded player with equal games for two teams got whichever team came first
    in Snowflake's (unordered) result. 26 player-seasons tie; 22 flipped between two
    loads of identical data, moving OPOY log loss 1.498 -> 1.468. Ties now go to the
    team the player finished with. Both loads now give MVP 1.405, OPOY 1.497,
    OROY 1.488; top-1/top-3 counts never changed. Regression test added and checked
    to fail against the old logic. Player names in snapshots are also now picked
    from the latest game rather than an arbitrary row.

## Phase 4 results

- `projections/write.py` publishes to NFL_ANALYTICS.PREDICTIONS (schema created;
  role has CREATE SCHEMA). Six tables: PLAYER_PROJECTIONS, AWARD_PROBABILITIES,
  PROJECTION_BACKTEST, PROJECTION_BACKTEST_TOTALS, AWARD_BACKTEST,
  AWARD_IN_PROGRESS_BACKTEST. Every row carries season, as_of_week, model_version
  (`proj-ridge-v1+award-logit-v1`) and run_ts.
- Idempotency verified live: two identical writes -> still 1 snapshot and 1 run_ts
  per table (298 / 347 / 9 / 9 / 3 / 12 rows). Rows stage in a session temp table,
  then one transaction deletes the snapshot and inserts.
- DAG is now `ingest >> dbt_build >> project`, retries=0 on all three. project only
  runs if every dbt test passed.
- requirements.txt: scikit-learn==1.10.0 (installs on the image's Python 3.14).
  projections/ is bind-mounted (override + workflow) and dockerignored, same pattern
  as ingest/ and dbt/.
- DAG tests in the image: 3 pass. Full DAG in the container: exit 0 in 6m27s,
  dbt_build PASS=39, project wrote all six tables.
- Workflow change is on this branch only; scheduled runs use main's workflow, so the
  `project` task won't run on schedule until the branch is merged.

## Phase 5 results

- New tabs: **Player Projections** (position + player filters; games, yards, TDs,
  EPA to date; projected season totals with 80% intervals; held-out per-game MAE
  vs pace and shrunk pace, with a note naming any target where ridge doesn't win)
  and **Award Races** (award selector; top 10 with probabilities and the two
  largest factor contributions; held-out top-1/top-3/log loss vs the EPA ranking,
  plus the in-progress figure for the nearest checkpoint week; a small-sample
  warning).
- Both read the newest snapshot from NFL_ANALYTICS.PREDICTIONS and show a message
  (not an error) when the tables don't exist yet.
- Fixed in existing tabs: the regression caption said "nine seasons (2016-2024)";
  it now reads the range from the data. An empty fit no longer calls st.stop(),
  which would have blanked every tab after it. Replaced the deprecated
  `use_container_width`.
- AppTest (tests/dashboard, fake `db` module, no Snowflake): all 5 tabs render;
  filters rerender; missing prediction tables show messages and the warehouse tabs
  still work. Verified the tests fail when the award table references a bad column.
- Real dashboard against Snowflake via AppTest: 5 tabs, 5 tables, no exceptions.
- Test suite: 18 pass — projections 9, awards 5, writer 1, dashboard 3.

## Phase 6 results

- README.md rewritten for the new architecture (ingest >> dbt_build >> project ->
  PREDICTIONS -> dashboard), with projection and award methods, backtest tables,
  2026 races, testing (30 dbt + 19 pytest), and limitations. Numbers taken from the
  published PREDICTIONS tables and live queries on 2026-12-23.
- docs/projections.md: each model in plain English (inputs, target, why, leakage,
  results, weaknesses) and 10 interview questions with answers.
- Found while documenting: the README's dbt test table had omitted the 2 `unique`
  tests since it was first written (rows summed to 19 while the text said 21). Fixed.
- Found while documenting: the early/late regression moved from slope 0.548 to 0.556
  on complete seasons 2014-2025 with identical row counts — most likely nflverse
  revised historical play values. Not provable: the ingest overwrites, so September's
  values weren't kept. Documented as such.
- Run delays: scheduled runs started 4.6-22.4 h after the cron time (the Dec 2 run
  fired on a Wednesday).

## Optional 1: branch review

- Checked: no season is wrongly treated as in progress (the cancelled 2022 game isn't
  in the schedule unscored); all 12 seasons 2014-2025 are completed.
- Fixed: the dashboard treated *any* PREDICTIONS error as "no projections yet", which
  would hide a permissions or network failure. Now only "does not exist" means empty;
  anything else raises. New AppTest covers it (20 pytest pass).
- Removed unused `config.FIRST_SEASON`.
- Reviewed leakage paths again (snapshot features, targets, tuning, intervals, award
  LOSO, in-progress projections); no new issues beyond the documented LOSO caveat.

## Optional 2: atomic ingest

- Each source loads into RAW.<table>__LOADING. After all four load: row counts must
  equal what was written (and be > 0), and no column the live table has may be
  dropped or retyped (new columns allowed). Only then does each table swap in with
  `ALTER TABLE ... SWAP WITH`; the old copy (now under the staging name) is dropped.
  First-ever load renames instead. Any failed check raises -> exit 1, nothing swapped.
- **The four swaps are not one transaction** (each DDL commits on its own). They run
  back to back after every check passes; measured ~1 s apart. A failure between
  swaps would leave a mix of this week's and last week's tables until the next run.
- Live verification on 2026-12-23:
  - Normal run: published 619,001 / 232,737 / 38,456 / 3,567; no __LOADING left;
    MAX(game_date) 2026-12-21; 13 seasons.
  - Mid-run: RAW.PBP stayed at 619,001 rows / last_altered 00:07:52 while
    PBP__LOADING held 285,016.
  - Kill test (SIGKILL ~75 s in): RAW.PBP 619,001 rows, last_altered 00:26:01
    unchanged; leftover PBP__LOADING 190,647 rows. Running the publish sequence
    against that leftover raised "PBP__LOADING has 190647 rows, expected 619001",
    exit code 1, zero tables published.
  - Rerun: exit 0 in 4m46s, overwrote the leftover, column check passed, all four
    published within 1 s, no __LOADING left.
  - After the swap: NFL_ENGINEER owns all four RAW tables; read, insert and delete
    succeed (zero-row, rolled back). dbt build PASS=39.
- 9 new unit tests (fake cursor): count mismatch, empty table, matching counts,
  dropped column, retyped column, new column allowed, first load with nothing to
  compare, swap-then-drop, rename on first load. Suite: 29 pass.

## Optional 3: secretless CI

- `.github/workflows/ci.yml`: on push and pull_request, `uv sync`, `pytest` (29) and
  `dbt deps && dbt parse` with placeholder credentials. No secrets; never connects.
- First run failed at setup: `astral-sh/setup-uv@v10` isn't a published tag. Pinned
  to `v10.4.2` (verified the tag exists). Second run: success in 39 s, 29 passed.

## Blocked

Nothing blocked.

## Merge and first production run (2026-12-23)

1. Dashboard: the Player Projections caption now says totals assume the player misses
   no games and that the 80% ranges held the actual season total only 65%-88% of the
   time (read from PROJECTION_BACKTEST_TOTALS, so it updates on retrain). New AppTest
   asserts both; 30 pytest pass. Commit 051c313.
2. Pre-merge: CI success on 051c313; no weekly-pipeline run queued or in progress;
   origin/main had no commits missing from the branch (branch added 14). Merged with
   `--no-ff` as 786833d (parents 93b3c9a, 051c313), no co-author trailer, normal push.
3. Triggered weekly-pipeline on main: run 51290335583, sha 786833d, success,
   08:47:44 -> 08:56:12 UTC (8m28s).
4. On that run: ingest published all four RAW tables, dbt_build PASS=39,
   project wrote all six PREDICTIONS tables; all three tasks success.
   19/19 RAW, ANALYTICS and PREDICTIONS objects last_altered inside the run window;
   no __LOADING tables; each PREDICTIONS table holds exactly 1 snapshot and 1 run_ts
   (08:55:44). 749-line log: account, user and a private-key line each appear 0 times.
5. Weekly pipeline and CI both `active`. Next scheduled run: Tuesday 2026-12-29
   13:00 UTC (from the cron; GitHub has started runs 4.6-22.4 h late). The 60-day
   inactivity clock restarts with today's push and runs out around 2027-02-21 if
   nothing is pushed — likely in the offseason.

## Commits (feature/projections, oldest first)

fe918e6 projections + backtest · cbc9453 award seed · 67c018a award models ·
235d17d progress correction · 75f9204 publish + DAG project task · 254de32 dashboard
tabs · c9b3a12 row-order fix · 053c80f docs · a001fda review fixes · d1b4072 atomic
ingest · 766b81a CI · fb3c2d7 CI tag pin · e0a46f7 progress · 051c313 coverage caption ·
786833d merge into main (plus this progress update)

## Next step

Done and merged. Watch the 2026-12-29 scheduled run; push something before ~2027-02-21
or re-enable the workflow next season.

---

# feature/dashboard-v2 (started 2026-12-23)

Branch from main at 4267fa1. Don't merge; nothing is published to PREDICTIONS from
this branch (the first pipeline run on main after the merge does that).

## Part 1: MVP field limited to quarterbacks — done

Diagnosis (read-only, before the change): `is_qb` was the largest MVP coefficient
(+2.37 per SD at C=3), but z-scores are within position, so Jaxon Smith-Njigba's
3.96 / 3.51 / 3.97 (beyond any winner's) cancelled 85% of the QB gap and gave him
8.9%. All 12 winners are QBs, so the QB effect isn't identified (it plateaus near
4.0 as the penalty weakens); its size was set by C. Held out, non-QBs got 3.5% of
MVP probability on average (LOSO) and 5.1% at week 15, all of it wasted.

Change: `FIELD_GROUPS["MVP"] = {"QB"}`; MVP features are epa_z, yards_z, tds_z,
win_pct, is_rookie. OPOY/OROY features and column order unchanged.
AWARD_MODEL_VERSION -> award-logit-v2. One rerun on the cached inputs (same cache
that reproduces the published v1 numbers), no variants tried:

| MVP | v1 (all positions) | v2 (QB only) |
|---|---|---|
| LOSO top-1 / top-3 | 6 / 11 | 6 / 11 |
| LOSO log loss (EPA baseline) | 1.405 (1.510) | 1.334 (1.428) |
| C chosen | 3.0 in 10 folds, 1.0 and 10.0 once | 1.0 in 11 folds, 3.0 once |
| Week 6/9/12/15 top-1 | 2/3/4/7 | 3/3/4/7 |
| Week 6/9/12/15 top-3 | 5/7/9/9 | 5/7/9/9 |
| Week-15 log loss | 1.660 | 1.549 |
| 2026 top 3 | Purdy 51.2, Allen 25.4, Smith-Njigba 8.9 | Purdy 52.3, Allen 26.4, Burrow 8.3 |

Per-season LOSO winner ranks are identical except 2023 (8 -> 7). Winner probability
went up in 5 seasons and down in 7. OPOY and OROY results are bit-identical
(asserted). Known miss documented: Lamar Jackson 2023, 0.6% LOSO (7th of 36),
0.1% at week 15 (8th); 9th in EPA, 6th yards, tied-8th TDs, best record (0.765).
Award Races tab states the QB-only assumption (falls back to a "predates" note if the
published snapshot still has non-QBs) and the known miss. 32 pytest pass.

## Parts 2-4: design system, player page, explorer — done

Warehouse inputs (verified before use): nflverse `load_teams()` has `team_color` and
`team_color2` (36 rows incl. OAK/SD/STL/LAR); season rosters carry `jersey_number`
(Int32) with one row per player, season and team. Neither was in the marts, so:
- seed `teams` (32 fact codes, names + both colours) and mart `dim_player_season`
  (player, season -> roster position, team, jersey; latest roster week wins).
- 2014-2015 rosters use gsis codes ARZ/BLT/CLV/HST/SL plus pre-move OAK/SD; mapped in
  the mart. Every fact player-season has a roster row; the roster's team equals the
  last team played for in 7,655 / 7,804, and 143 single-team seasons differ (player
  moved without playing), so the header shows a number only when they agree.
- Built from this branch with `dbt seed --select teams` and `dbt build --select
  dim_player_season teams` plus `dbt test --select dim_team`: new objects only, no
  existing table rebuilt. 17/17 tests pass. dbt now has 39 tests.

App: `st.navigation` (top), pages in dashboard/views/. The five old tabs were moved by
script (block cut + dedent), so their bodies are unchanged; the projections caption now
calls the shared `coverage_note()`. Theme tokens, contrast helpers, percentile scale and
Altair theme in theme.py; header / tiles / percentile bars / legend / leaderboard
shading in components.py; season metrics, qualifiers, percentiles and search index in
metrics.py (pure pandas); queries in warehouse.py (cached, bound parameters, 6 h TTL).

Colour checks (tests/dashboard/test_design.py): jersey text >= 4.5:1 on all 32 badges
(tightest LAC 4.51); identity colour >= 3:1 on the page for all 32 (primary, else
secondary, else primary lightened: NYJ, JAX, ATL, TB, ARI, NYG, HOU); white on every
percentile fill 5.4-7.5:1. Percentile poles (blue/red) validated with the dataviz
validator: CVD dE 22.3 protan, 32.2 tritan.

Checks:
- pytest: 84 pass (32 before). Run with SNOWFLAKE_ACCOUNT=blocked.invalid to prove the
  dashboard tests never reach Snowflake. They did at first: test_design imported
  warehouse, binding the real `connect` before the fake; fixed by evicting dashboard
  modules per test and moving player_index to metrics.
- Totals vs RAW.PLAYER_STATS (REG, 14 columns each): Lamar Jackson 2023, Sammy Watkins
  2022 (GB/BAL), Saquon Barkley 2024, Travis Kelce 2023 all match. Josh Allen 2024 is
  short 7 receiving yards and 1 receiving TD: a lateral (2024_13_SF_BUF, play 2394),
  which the facts don't credit. 162 lateral plays / 1,011 yards in all. Mart limitation,
  documented in README, not fixed (would rebuild an existing ANALYTICS table).
- Playwright at 1440 and 390, inspected and fixed: icon font overridden by my CSS
  (the menu icon rendered as "keyboard_double_arrow_right" text), projection tile labels
  truncated, default-page URL 404 dialog, faint median lines, no thousands separators,
  phone leaderboard showing no metric before scrolling.
- Load times (fresh server, Snowflake, measured to the last element rendering):
  explorer cold 4.5-5.8 s, cached 0.35-0.95 s; player cold 3.1-4.2 s (season table
  already cached), cached 0.4-0.7 s (one 1.8 s outlier at 390 / 2x scale).
  Cold time is mostly key-pair connection setup: each uncached query opens its own
  connection (~1 s each).

Not done: commits per part. Parts 2-4 share the data layer and app entry point, so
they went in as one commit after all checks passed.

---

# Dashboard round 2 (2026-12-23, same branch)

## Part 1: design review — done

Critique of the round-1 screenshots (as a databallr / StatMuse user):
Explorer — (1) four labelled filters plus two full-width axis pickers before any
data; (2) the leaderboard was a wall of saturated colour, every metric cell filled,
"value · pct" text noise; (3) default Streamlit grid: checkbox column, 35 px rows, no
rank, sort hidden in header clicks; (4) no line saying what's shown (season, group
size, sort) until captions under the data; (5) scatter with x and y grid, unlabelled
medians. Player — (1) six identical outlined tiles, uppercase labels, no context for
whether a number is good, dead space at 1440; (2) qualifier and coverage text as grey
paragraphs; (3) EPA chart with 55°-rotated labels and a detached legend; (4) default
grid for the career table, current season not marked; (5) default h3 weights, so
sections ran together.

Fixes, all in theme.py / components.py / new charts.py: kicker line under every
title; compact widget labels; section headers with a rule and a one-line note; tiles
as one ruled strip (auto-fit, sentence-case labels, rank "23rd of 33 QBs" as the sub
when the player qualifies, via metrics.rank_in); percentile bars reordered to
label · value · bar · number with a 50th tick; a dense HTML table component (rank
column, sticky first column for phones, team swatch, links to the player page, cells
tinted by percentile at 50 % into the page with the number printed, current row
marked with an accent rule); chart theme with y-grid only, no ticks or domain,
two-line week/opponent labels at 0°, "median" tags on the dashed lines. The
leaderboard sort is an explicit "Sort by" control. Contrast on tints: text 9.0-10.3:1,
secondary text 4.7-5.4:1.

Rounds: v2 fixed the hierarchy but showed the kicker overlapping the title, section
titles rendering tiny (Streamlit's markdown h4 styles won), and the table's max-height
leaking rows under the legend; v3 fixed all three (div titles, kicker margin, no inner
scroll cap). 84 pytest pass.

## Part 2: data and speed fixes — done

Laterals. Verified RAW.PBP first: lateral_receiver_player_id / lateral_receiving_yards
(162 plays), lateral_rusher_player_id / lateral_rushing_yards (30), td_player_id. On a
lateral play the target's receiving_yards is only his own part; every pass TD whose
td_player_id isn't the target is a lateral TD by the lateral receiver (6 plays; 2 on
runs). stg_pbp now carries those 7 columns; fct_player_game unions a lateral-credit row
(yards + TD, no attempt/target/reception, null EPA and success) into the rushing and
receiving CTEs, and credits a TD to td_player_id when it names someone else.

Built and tested only in ANALYTICS_DEV (DBT_SCHEMA=ANALYTICS_DEV dbt build: PASS=50).
fct_player_game 69,707 rows vs 69,695 in ANALYTICS: 12 player-games where a lateral was
the player's only touch. Carries, targets and receptions: 0 changed of 69,707.
EPA: 6 player-games differ by at most 4.4e-16 (summation order).

Parity, season yards and TDs per player / season / season type vs RAW.PLAYER_STATS:
| | all six match | rushing yds | rushing TD | receiving yds | receiving TD |
|---|---|---|---|---|---|
| ANALYTICS (before) | 9,290 / 9,500 (97.79%) | 30 off (net -214) | 4 off | 174 off (net -960) | 11 off |
| ANALYTICS_DEV (after) | 9,454 / 9,502 (99.49%) | 0 | 0 | 48 off (net +51) | 0 |
Passing matched before and after. The 48 left: 46 player-games in games with
multi-lateral plays (pbp names only the last lateral receiver; e.g. Landry -> Mayfield
-> Hunt, Mayfield's 11 yards exist only in the description), 293 abs yards; 2 games
where nflverse player stats and pbp disagree (20 yards, e.g. E.Elliott 2017 wk 5).
Not exact, so no test on receiving yards; added
tests/assert_season_stats_match_player_stats.sql for the five exact stats. PASS on
ANALYTICS_DEV; the same SQL against ANALYTICS (read-only) returns 42 failing rows.

Backtests, once, same code, ANALYTICS vs ANALYTICS_DEV (projections/load.py now reads
DBT_SCHEMA, default ANALYTICS, as the pipeline sets): no top-1/top-3 count changed.
Projection held-out MAE moved in the 3rd decimal (RB yards 20.454 -> 20.487, QB yards
48.011 -> 48.019, WR/TE yards 15.120 -> 15.128); coverage within 0.0014. Award log
loss MVP 1.334 -> 1.327, OPOY 1.497 -> 1.489, OROY 1.488 -> 1.487; week-k log losses
moved by at most 0.023. 2026: MVP Purdy 52.3 -> 52.2, Allen 26.4 -> 26.6; OPOY Gibbs
37.2 -> 38.1, Smith-Njigba 35.4 -> 35.1; OROY unchanged. 21 current projections moved
>0.5, all from lateral yards they gained (largest: Deebo Samuel +80 to date, +88.7
projected).

Connection: one cached key-pair connection (st.cache_resource); an expired session or
token or a dropped connection (errno 390111/390112/390114/250001/250002, or
is_closed()) clears it and retries once; anything else raises. 6 new tests.
Load times, fresh server each trial, 3 trials (explorer cold, then player):
| | explorer cold | player (after explorer) | explorer cached | player cached |
|---|---|---|---|---|
| before | 5.11-5.61 s | 0.90-1.57 s | 0.86-2.02 s | 0.85-0.88 s |
| after | 3.98-4.65 s | 0.31-0.40 s | 0.84-0.87 s | 0.29-0.30 s |

## Part 3: new pages — done

Navigation (top): Gridiron [Home, Teams] · Players [Player, Compare, Explorer, QB
Efficiency] · Models [Award Races, Projections, Methods].
- Home: season and last complete week (from fct_team_game), "data updated" from
  INFORMATION_SCHEMA.TABLES.last_altered (schema bound as a parameter), player search,
  top-5 leaders (pass / rush / rec yards, total EPA), award favourites labelled model
  estimates, risers (EPA per play last 4 weeks vs earlier, totals over totals, 25+ and
  50+ plays).
- Compare: 2-4 player-seasons at one position, any seasons; side-by-side table with
  the best cell per row bolded and percentile tints per player's own season; percentile
  bars; overlaid 4-game rolling EPA by game number. URL ?pos=QB&p=<id>:<season>,...
  Players from another position in a link are dropped with a warning.
- Teams: offence vs defence scatter for all 32 (defence axis flipped so up = better),
  rankings by net EPA/play, ?team=KC page with ranked tiles, week-by-week offence vs
  defence-allowed lines, and top players. Defence is labelled everywhere as the
  opponent's offensive row in the same games.
- Award Races rebuilt: ranked bar per candidate (top 10), "percentages are model
  estimates" in the kicker and axis, main factors per candidate, held-out accuracy
  tiles (with the latest week-k line), assumptions box; the QB-only line only appears
  when the published field is QB-only.
- Methods: definitions, projection backtest (per game and season totals), award
  backtests, early-vs-late regression.
- Retired: Team EPA (all of it is on Teams) and Early vs Late (on Methods). Kept:
  QB Efficiency, because CPOE exists nowhere else and the marts only hold a per-game
  average of it (see decisions to review). Projections lost its backtest table to
  Methods and became a linked leaderboard.

Empty and error states: every page shows a message on an empty warehouse (new
parametrized AppTest); unrouted fake queries now fail the test instead of falling
back to a default table. Review fixes from screenshots: captions overlapping tables
(Streamlit pulls the next element up under markdown blocks; wrappers now carry
margin), duplicate end labels on the trend chart (concatenated frames shared index
values) and colliding end labels (now pushed apart), a duplicate chart legend,
team title under its season picker. Gendered pronouns removed from UI copy, docs and
comments. 112 pytest pass.

## Part 4: search — done

dashboard/search.py parses a question into one of: leaders, player_seasons,
player_season, compare, team_rank, team_season, or ambiguous / unknown_name /
unsupported. Answers are pandas over the cached season and team tables: no SQL is
built from user text, and search runs no queries. Rules:
- season: a 4-digit year (refused outside the loaded range), "this season", or the
  current season with a note; "top N" capped at 25.
- stats: a closed vocabulary of 36 phrases; a misspelling within 0.86 similarity of a
  phrase of 6+ characters is corrected and the correction shown. Rates and "fewest"
  lists use qualified players.
- names: exact full name (punctuation, case and Jr./II suffixes ignored), or a last
  name narrowed by the stated season, then the position in play, then qualification,
  each step reported ("'allen' → Josh Allen (the only one with 2025 games, at QB,
  qualified)"). Still more than one → options. A last name after a non-matching first
  name ("patrik mahomes", "kyle mahomes") → "did you mean", never an answer.
- out of scope (kickers, tackles, playoffs, defensive sacks, weather...) → says why
  and suggests examples. Defensive sacks get a pointer to "sacks taken".
Tests: 61 unit tests over 62 questions (tests/dashboard/test_search.py), plus 7
page tests: answer + interpretation + table, options for an ambiguous name, examples
with no question, the Home box routing to Search, and three injection strings that
render escaped and never appear in any SQL the fake database received. Found by the
tests and fixed: a wrong first name was silently ignored when the last name was unique,
and "...; delete from teams" was read as a team ranking. 182 pytest pass.

## Checks — done

- pytest: 182 pass (projections 17, ingest 9, dashboard 156: AppTests for all ten pages
  plus empty-warehouse, missing/erroring predictions, unknown ids, one-game, traded and
  same-name players; search 61; warehouse 6; design 42).
- dbt build against ANALYTICS_DEV: PASS=51. ANALYTICS and PREDICTIONS untouched this
  round (the dev schema was the only one built; predictions were read, never written).
- CI green on every commit of this round (dd53a21, 3437016, 74b8972, 4ced015, and the
  final review commit).
- Screenshots of every page at 1440 and 390 (24) reviewed; fixed in the final round:
  Search compare numbers left-aligned; "Interpreted as: nothing I can answer" on an
  ambiguous name (now "Player lookup · 'allen' · more than one player fits"); Teams
  scatter at 390 with 32 colliding labels and the corner text over JAX (now 12
  standouts, corner text dropped, axis labels thinned); QB Efficiency still the default
  grid with raw column names (now the shared table with links); ranges like
  "-100.5–-48.2" (now "-100.5 to -48.2"). Copies in ~/Desktop/gridiron-shots, not
  committed.
- Load times, fresh server on ANALYTICS_DEV, 1440 px: Home cold 5.6 s (it is the
  heaviest page: season table, team games, player weeks, predictions, freshness);
  every other page first visit after that 0.8-2.4 s, cached 0.8-1.6 s.

## Decisions to review

1. Search narrows a last name by the other player's position in a compare: "Allen vs
   Kelce 2023" answers Davis Allen (TE) and says so. Alternative: refuse and list.
2. QB Efficiency stays a page because its CPOE (an attempt-weighted average of per-game
   CPOE) exists nowhere else and isn't a totals-over-totals rate. Adding play-level
   CPOE to the marts would let it retire.
3. "Fewest X" search answers and leaderboards use qualified players only.
4. Teams scatter labels 12 standouts, not all 32.
5. The lateral fix is in ANALYTICS_DEV only; merging and the next pipeline run put it in
   ANALYTICS and PREDICTIONS. The 12 lateral-only player-games add a game to those
   players' counts.
6. Risers on Home mix positions on EPA per play; receivers dominate because a target
   is worth more than a carry or dropback.

---

# Pre-merge fixes and merge (2026-12-24)

## Part 1: fixes — done

1. Search names. A shared name narrows only by what the question states: the season and
   a position word. No narrowing by the stat's usual position or by qualification for a
   single player. In a compare, a name still shared after that resolves only if exactly
   one of its players qualified that season at the position of the players already
   identified; otherwise the options are listed. Real data: 2025 Allens with games are
   Josh (QB, qualified), Keenan (WR, qualified), Kyle, Brandon, Davis, Braelon, LeQuint;
   only Josh is a qualified QB, so "Allen vs Mahomes 2025" answers. 2023: Josh and
   Keenan qualified, Davis (the only TE) didn't, so "Allen vs Kelce 2023" lists 4.
   "jackson 2023" and "allen passing yards 2025" now list options too.
2. Per game: "per game / a game / each game" divides the season total by games
   played, the interpretation says so, and per-game leaders use qualified players. 13
   counting stats support it; a rate ("yards per attempt per game") is refused with
   "already a rate". "passing yards per game 2024": Joe Burrow 289.3.
3. Risers: ranked by the change in EPA-per-play percentile among players at the same
   position who cleared a floor in that span (plays per week: QB 25, RB 10, WR 6, TE 5,
   times the weeks in the span). The table shows position, percentile before -> recent,
   EPA per play, plays in each span and the comparison group sizes. First try used
   QB 20 / RB 8 / WR 4 / TE 3 and let a TE in on 17 recent plays; raised before commit.
   2026 leaders: Justin Herbert 6 -> 74 (123 recent plays, 24/29 QBs), Cam Ward,
   Bryce Young, Chase Brown.
4. Tests: search 68 (Allen cases with the real pattern, stated position narrows, stat
   doesn't, 5 per-game cases), new test_teamstats.py (4: within-position percentiles,
   sample and group sizes, floor in both spans, no second span). 167 dashboard tests
   pass. Screenshots retaken (Home, Search: Allen vs Mahomes, Allen vs Kelce, per game)
   and copied to ~/Desktop/gridiron-shots.

## Part 2: README — done

Numbers taken from real output: projection and award backtests and 2026 races from the
corrected-data run (ANALYTICS_DEV, same code that the pipeline runs), parity from the
full player-season comparison, row counts from INFORMATION_SCHEMA, the regression
recomputed (2014-2025: n 384, slope 0.556, CI 0.465-0.646, R² 0.277, p 9.1e-29 —
unchanged), dbt test count from `dbt ls` (40), pytest from collection (193).
Updated: screenshots table near the top (docs/images/home.jpg 78 KB, player.jpg 78 KB,
teams.jpg 74 KB: top 1,000 px at 1440, resized to 1,200 wide, JPEG q78); data model
(fct_player_game 69,707, lateral crediting, 99.5% match); projection table (R², RB
shrunk-pace yards 20.9, coverage); award log loss (MVP 1.327, OPOY 1.489, OROY 1.487)
and award-logit-v2; 2026 races; dashboard and search sections (risers, per game, name
rules); limitations (99.5%, the 48 remaining). docs/projections.md tables updated the
same way; the v1/v2 MVP comparison stays on its original (pre-fix) data and says so.
These figures will be checked against PREDICTIONS after the first production run.

## Part 3: merge and verify — done, with one failed check

1. Pre-merge: CI success on 7b64e59 (run 51496201845); no weekly-pipeline run queued
   or in progress; origin/main had 0 commits missing from the branch (branch +10).
   Merged with --no-ff as e18976a (parents 4267fa1, 7b64e59), no co-author trailer,
   normal push 4267fa1..e18976a.
2. weekly-pipeline on main: run 51496359318, sha e18976a, success,
   02:59:51 -> 03:07:33 UTC (7m42s).
3. Verification:
   - tasks: 3 x new_state=success; dbt_build "Done. PASS=51 WARN=0 ERROR=0 SKIP=0";
     project wrote all six PREDICTIONS tables (298 / 223 / 9 / 9 / 3 / 12 rows) under
     proj-ridge-v1+award-logit-v2, season 2026, week 15.
   - timestamps: 21/21 RAW, ANALYTICS and PREDICTIONS objects last_altered inside the
     window (RAW 03:05:55-57, ANALYTICS 03:06:08-13, PREDICTIONS 03:07:08-27); no
     __LOADING tables.
   - lateral test on ANALYTICS: assert_season_stats_match_player_stats PASS in the
     run's dbt build; the same SQL run read-only afterwards returns 0 rows (it returned
     42 against the pre-merge model).
   - PREDICTIONS current snapshot: FAILED. Every table holds both award-logit-v1 rows
     (run 2026-12-23 08:55:44) and award-logit-v2 rows (2026-12-24 03:07:03) for
     season 2026 week 15 (AWARD_PROBABILITIES 347 v1 + 223 v2; PLAYER_PROJECTIONS
     298 + 298; backtests 9+9, 9+9, 3+3, 12+12). Cause: write_snapshot replaces rows
     keyed by (season, as_of_week, model_version), so a new model version adds a
     snapshot beside the old one instead of replacing it. The dashboard's query takes
     only the newest run_ts, and returns only v2 for all six tables. Not changed by
     hand; needs a decision (delete the v1 rows, or key the replace on season and week).
4. App against production (no DBT_SCHEMA): Search "josh allen receiving yards 2024" ->
   "7 receiving yards in 16 games", "... receiving tds 2024" -> "1 receiving TDs";
   RAW.PLAYER_STATS 2024 REG: 7 and 1; ANALYTICS.FCT_PLAYER_GAME: 7 and 1 (was 0 and 0).
   Award Races kicker: "model proj-ridge-v1+award-logit-v2 · published 2026-12-24 03:07
   UTC"; the "predates" notice is gone and the quarterback-only notice shows.
   README figures checked against PREDICTIONS: award backtest, 2026 races, all 9
   projection rows, 89/90 and 68/90, 65-88% coverage, and mart row counts all match.
5. The pipeline didn't fail; nothing rerun or reverted.

# Progress — feature/public-site (2026-12-24)

Branch from main at 8c19fb6; merged as `4751dfe`. Nothing hosted yet.

## Part 1: fixes — done (7195f7d)

- projections/write.py replaces every row for (season, as_of_week), whatever the model
  version, across all six tables in one transaction. Tests on a SQLite-backed fake: a new
  version replaces the week and keeps other weeks; a failure on the second table's insert
  keeps all old rows. Both fail when the transaction is removed.
- Search counts of one are singular ("1 receiving TD in 16 games", "in 1 game").

## Part 2: public snapshot — done (cbbef38, b8d1445)

- dashboard/queries.py holds the only copy of the SQL: 13 parameter-free datasets, sliced
  in pandas in both modes. Checked against the old queries on production: QB table equal
  for 13 seasons, player weeks for 2025-2026, game logs for 5 players.
- snapshot/export.py is the DAG's fourth task (all_success after project).
  snapshot/publish.py runs in a separate job, the only one with contents: write. Data
  files have versioned names; the manifest goes up last, then older files are pruned (the
  set just replaced is kept). The app checks every sha256 before switching.
- Known gap: replacing the manifest is a delete then a rename. If the rename fails, the
  release has no manifest until the next publish; running apps keep their last good copy,
  a newly started one shows the "couldn't be downloaded" message.
- GRIDIRON_DATA_SOURCE=snowflake (default) or snapshot. dashboard/public_app.py pins
  snapshot, so hosting needs no setting or secret.
- Parity: 13 page views and 28 questions in tests; on production, 12 page views and 24
  questions, 36/36 identical.
- Also fixed: "data updated" printed a Pacific time labelled UTC (8 hours off).
- Community Cloud docs: a dependency file beside the entrypoint wins over the root's;
  Python is chosen at deploy and can't be changed later; memory about 690 MB minimum,
  2.7 GB maximum ("as of February 2024"); apps sleep after 12 hours without traffic.
- 268 pytest tests pass.

## Part 3: merge and verify — done, all checks passed

- CI success on b8d1445, no pipeline active, main 0 commits ahead. Merged --no-ff, no
  co-author trailer.
- Run 51634544290 on 4751dfe: success, 17:28:25 -> 17:36:42 UTC. 4 tasks succeeded, dbt
  PASS=51 of 51, publish job uploaded 13 files and the manifest.
- PREDICTIONS: all six tables hold only proj-ridge-v1+award-logit-v2 for 2026 week 15
  (298 / 223 / 9 / 9 / 3 / 12 rows). Before the run each held v1 and v2.
- Release data-latest: 13/13 files match their hash and row count, and equal a fresh
  production query of the same dataset.
- Clean environment (Python 3.13.5, dashboard/requirements.txt only, no .env, empty
  environment, macOS) against the real release: 12 page loads, 0 errors. First load
  7.2 s including the download, then 0.4-1.3 s; peak memory 325 MB (386 MB in the
  highest earlier run).

## Next step

Deploy on Streamlit Community Cloud with the settings in README "Hosting the public
dashboard".

# Progress — feature/history-analytics (2026-12-24)

Branch from main at 2f656b5. **Not merged**: main deploys to the live site. Built in RAW_DEV,
ANALYTICS_DEV and PREDICTIONS_DEV; no production table was written.

## Part 1: three designs — ready, none applied

~/Desktop/gridiron-designs: terminal, broadcast, editorial; Home and player page at 1440
and 390, README.txt and the prototype code.

## Part 2: seasons back to 1999 — done

- Coverage and parity by season: docs/coverage.md. 1,318,610 plays; 19,312 of 19,405
  player totals match official stats on all seven (99.52%, lowest season 98.93%).
- 2003-2008 targets were missing on incompletions (every catch rate would have read 100%);
  recovered from `receiver_id`. nflverse's fake zeros are null in staging.
- One player (3 player-games, 1999) matches no roster; three 1999-2000 games have no plays.
- Ingest: this season and last, plus any season RAW lacks; delete and insert for all tables
  in one transaction. A failure on the third of five tables was tested on real Snowflake:
  nothing changed. `-f full_refresh=true` reloads everything.
- Incremental vs full refresh, final code: every raw table and all 15 marts and seeds
  identical (floats to 9 decimals), except betting columns of unplayed games in SCHEDULES,
  which moved in the hours between the two downloads.
- Times on this Mac: first full load 12m39s, full refresh 11m33s, weekly 82 s, dbt 13 s,
  models 55 s. Production's last ingest was 5m07s for 13 seasons.
- Rehearsal of the first production run (2014+ present, history missing): 6m45s.

## Part 3: models — done (docs/model-spec-v3.md, committed before the run)

- 46 winner rows for 1999-2013, two independent sources each; only the 2003 MVP is shared.
- Same 2014-2025 test seasons, log loss v2 -> v3: MVP 1.327 -> 1.308, OPOY 1.489 -> 1.303,
  OROY 1.487 -> 1.367. The MVP and OPOY gains are one race each.
- Projections: 8 of 9 errors fall by at most 1.5%; quarterback yards doesn't improve.
- Training window chosen on 2009-2015 only: all seasons.

## Part 4: analytics — done

Marts: dim_game, fct_player_season, fct_game_play, fct_passing_zone, fct_split,
fct_receiver_season, fct_similar_season. Pages: Games, and passing map, situations, usage and
similar seasons on the player and team pages. Search covers all of them and every season.

## Part 5: public site limits — done

| | main | branch |
|---|---|---|
| Snapshot | 2.3 MB, all at startup | 32.6 MB, 1.71 MB at startup |
| Peak memory, page walk (Linux, 600 MB cap) | 345 MB (12 pages) | 403 MB (20 pages) |
| Peak with 8 visitors at once | 604 MB | 566 MB, after a heavier walk |
| Median page load (Linux container) | 0.42 s | 0.39 s |

Real data, both modes: 48 of 48 renders identical (20 page views, 28 questions).

## Review

An agent that wrote none of the code reviewed the diff and recomputed the marts from the raw
files. 1 must-fix (pages crashed when a file couldn't be downloaded), 4 should-fix, 6 minor
and 1 suspected issue: all fixed. 459 pytest and 76 dbt tests pass.

## Next step

Decisions for the owner: which design, merge, and the MVP field. After merging, run the
pipeline at once: until it finishes the live site shows the old snapshot, without the new
sections. The new code was run against that snapshot with no errors.

# Progress — award-logit-v4 (2026-12-24, feature/history-analytics)

- Spec committed first (docs/model-spec-v4.md): MVP field QB and RB only; penalty range
  0.001-1000 for all three awards; nothing else changed. Run once on 2014-2025.
- Log loss v2 / v3 / v4: MVP 1.327 / 1.308 / 1.258; OPOY 1.489 / 1.303 / 1.288; OROY 1.487 /
  1.367 / 1.366. Against v2 the MVP and OPOY gains are one race each (2023, 2016).
- OPOY's top pick is right in 4 of 12 seasons, against v2's 7: stated on Award Races and
  Methods. Player pages show the measured coverage of the ranges for the player's position.
- Reviewed by an agent that didn't write it. Main finding, recomputed and confirmed: v4's MVP
  gain over v3 is the smaller field, not a better fit (v3 on the same field: 1.198). The docs
  say so; the model is kept as specified.

# Progress — merge to production (2026-12-24)

- Merged feature/history-analytics as `2a2fc84`. Pipeline run 51684770145: success,
  23:16:08 -> 23:28:13 UTC (12m05s). Ingest 6m32s (17 seasons, backfilling 1999-2013), dbt 27 s,
  models 2m32s, export 53 s, publish 39 s.
- RAW: PBP 1,318,610; PLAYER_STATS 491,133; ROSTERS 69,589; SCHEDULES 7,548; PLAYERS 26,514;
  1,913,394 in total. All four season tables hold 28 seasons, 1999-2026.
- Parity identical to the branch in every season (19,312 of 19,405). PREDICTIONS holds only
  proj-ridge-v2+award-logit-v4 for 2026 week 15.
- Release: 121 files, 32.6 MB; every hash, row count and value matches a fresh production query.
- Clean app from main, no secrets: 20 pages, 0 errors, 382 MB peak.
- Dropped RAW_DEV_TMP, RAW_DEV_FULL and ANALYTICS_DEV_FULL after listing them and finding no
  reference from any view, file or setting.

# Progress — feature/redesign (finished 2026-12-25)

- Dense analytics terminal on every page, through shared theme, components and glossary. Pushed
  (`072810e`), not merged. 563 tests pass.
- Two critiques by agents that built none of it, as a first-time visitor and as a recruiter, and an
  independent code review. Worst findings, all fixed: Explorer crashed with one stat on both
  axes; a generated sentence about least-used zones was false for 310 of 352 receivers; three
  tests could no longer fail; the phone menu stayed open after choosing a page; award reasons
  contradicted each other.
- Declined: US spelling (the site uses British), moving the Super Bowl markers further apart.
- Before and after screenshots: ~/Desktop/gridiron-shots/redesign.

# Progress — feature/studio (started 2026-12-25)

## Part 1: more data — done

- All nflverse datasets measured from the files: docs/datasets.md (loaded, skipped and why,
  licences, when each stat starts, how totals were checked).
- Defensive and kicking stats since 1999 were already in RAW.PLAYER_STATS. New in RAW:
  SNAP_COUNTS (2012), PFR_DEFENSE (2018), INJURIES (2009), DRAFT_PICKS (1980). RAW_DEV only so far.
- Ingest batches are per table now, so adding a table backfills that table and not 28 seasons of
  plays. Snap counts, coverage and injuries may lack the season that has just started; nothing
  else may.
- False zeros nulled: tackles for loss 2003-2011, QB hits 2003-2005.
- Marts: fct_defender_game/_season, fct_kicker_game/_season, fct_team_season, fct_draft_pick,
  fct_injury_report. Seeds: team_divisions (the 1999-2001 divisions too), four more awards
  (109 rows, each checked on two pages), franchise names back to 1980.
- dbt build in ANALYTICS_DEV: 148 of 148. New checks against Pro Football Reference and against
  final scores.
- dashboard/finder.py: one query engine for the Stat Finder, Records and the Studio.

## Part 2: new views — done

Stat Finder, Records, Defenders, Kickers, Season, Matchups, Draft, each with its own agent and files,
then Search extended to all of them and the menu grouped (every page fits one phone screen).
Checked by recomputing from the raw files: 319,780 defender games and 40,728 seasons, 14,869 kicker
games, 893 team seasons and 30 varied queries, no mismatch.

## Part 3: Graphics Studio — done

dashboard/studio: model.py (what a graphic holds), sources.py (the same functions as the pages),
draw.py and templates.py (Pillow, 8 templates, 3 sizes, dark and light), views/studio.py. The address
holds a question, never a number. Twelve samples: ~/Desktop/gridiron-graphics.

## Part 4: limits and checks — done

- Found while testing the second weekly load: nflverse changed the injury files' columns in 2025,
  so every load after the first would have been refused. Every season gets the same columns now.
- Memory: the first page walk peaked at 616 MB, and eight people making graphics then stalled the
  server. Fixed: repeated text loaded as codes, freed memory handed back, big questions one at a
  time, one game's plays read instead of a season's, departed visitors dropped after 30 seconds, and one
  allocator setting that had left 325 MB of a 480 MB process as holes between freed blocks.
- Reviewed by two agents that wrote none of it. Fixed: a dbt test that would have failed in week 1
  of a new season, Search reading "no more than 5" as 6 or more and "0 interceptions" as any,
  a target-share graphic that printed the team code as its number, headlines cut off on phones,
  two ranking rules for the same table.

## Decisions to review

1. nflverse licenses its compilation as CC BY 4.0, but snaps, coverage stats and draft careers
   originate at Pro Football Reference. Approximate Value (Draft page) is their own measure.
2. FTN data (share-alike) isn't used, so nothing here has to be published as share-alike.
3. A team's old code is used for old seasons everywhere (STL, SD, OAK); links keep today's.
4. "Built by Ayush Nair" is on Home. Remove it in views/home.py if it shouldn't be.
5. The app keeps a disconnected visitor for 30 seconds instead of Streamlit's 120.
6. Merging: production RAW lacks the four new tables. The first run after the merge creates and
   backfills them (about 2 minutes more, once); until it finishes the live site shows the old
   snapshot, and the new pages say their data isn't loaded yet.

## Final checks (2026-12-26, commit 64c9215)

- 1,435 pytest tests and 148 dbt nodes (dev) pass. Data modes: 83 of 84 renders identical; the other
  is the Methods chart, whose values differ at the 18th decimal.
- 600 MB container: process peak 427 MB (47 pages), 455 MB (eight people, 100 graphics), 465 MB
  (eight visitors, 112 pages after that), no failures. Before the allocator fix: 637 MB.
- Weekly run in dev, before -> after: ingest 163 s -> 126 s (network noise), dbt 29 -> 31 s, export 69 ->
  70 s. Snapshot 32.6 -> 41.1 MB; at startup 1.71 MB both.
- Page loads side by side, 36 each: main 1.03 s, this branch 1.28 s median, on a busy laptop with a new
  browser each time. **The 0.4 s target is not confirmed.**

## Not done

- Browser Back after changing an input changes the address and not the page (Streamlit).
- Comparing two defenders, punters, and three-way head-to-head graphics.

## After the checks (2026-12-26)

- A part-played week reads "week 15 and part of week 16" on every page and graphic.
- Server time per page, warm: every page under 200 ms (game 401 -> 169 ms, Home 302 -> 160, Explorer 277 -> 119).
  Altair checked each chart twice; the first round is off. Browser time comes on top.
- Search reads a bare year, fg%, xp% and four team nicknames.
- Start-up work 471 -> 74 ms: old team codes are looked up once per table, not once per row.
- Each browser tab names its page, player pages have a heading, and the second menu row shows focus.
- 1,444 pytest tests pass at cc9757c.

# Release of feature/studio

## Before the merge (2026-12-26, code 5be0808) — done

- CI green; 1,444 tests pass there and locally. feature/redesign is fully included, main has nothing
  the branch lacks, no pipeline run active.
- 600 MB container, snapshot mode: peak 490 MB with four people browsing while four make graphics
  (212 page loads, none failed), and 534 MB with eight and eight. In that heavier run 26 of 212
  loads passed the 60-second limit, on a laptop short of CPU; the server stayed up.
- Full page load in a browser, 28 each, alternating: 0.72 s median (0.98 s at the 90th percentile)
  against 0.86 s for main.
- Approximate Value is credited to Pro Football Reference, via nflverse, on the Draft page, in Search,
  the glossary, every draft graphic, the manifest and the release notes. No share-alike data is loaded
  or published; docs/datasets.md has each dataset's licence.
- Rollback: docs/rollback.md. The live release is saved in
  ~/Desktop/gridiron-backup/data-latest-before-studio. The old code runs on the new data and the new
  code on the old, both checked in a browser, so either can go back first.

## Merged and published (2026-12-26) — done

- Merged as `3944742`, CI green on main. Weekly pipeline run 52046494490: every task passed first time,
  6 min 53 s in all (it also backfilled the four new tables). dbt 148 of 148.
- Production RAW: 2,461,665 rows in nine tables, 1,319,308 of play-by-play. The four new ones:
  SNAP_COUNTS 369,732, PFR_DEFENSE 68,682, INJURIES 95,957, DRAFT_PICKS 12,927.
- Release: 131 files, all matching their hashes and row counts, and equal to a fresh production query.
- Totals against nflverse's player stats: 19,313 of 19,406 player-seasons identical on seven offensive
  stats, the rest lateral yards plus the one named play, as before.

## Live site (2026-12-26) — done

- https://gridiron-warehouse.streamlit.app, confirmed as this app and serving this week's release. It was
  asleep; waking took 36 seconds.
- In a browser at 1440 and 390 px: 42 page views, ten searches, a Stat Finder question built by hand and one
  download of each of the eight templates. No errors, no sideways overflow. A new visitor's page takes
  about 5 s there, against 0.6 s from the same code on a laptop: most of it is the host's own start.
- The link is at the top of the README and in the GitHub repo's website field.

# feature/next (from main at 0df24df) — in progress, not merged

Main is only for the owner to merge: it redeploys the live site.

## 2. Load: 16 people at once — done

**The timeouts were the laptop, not the site.** Sixteen real browsers against `main` in a 600 MB container on
a quiet GitHub machine: 184 pages and graphics, none failed, 9.5 s median with nobody pausing between pages.
On the laptop, with other work running, the same test failed 26 to 122 of 212.

Profiling it still found waste in the server, and fixing that halved the waits. Measured without browsers
(visitors simulated over Streamlit's own socket: 260 different pages and graphics, eight people browsing and
eight drawing), each step on its own machine, two runs each:

| | Finished a second | Median wait | Process peak |
|---|---|---|---|
| main | 1.7 | 9.3 s | 477 MB |
| Three pages run at a time, not sixteen | 3.5 | 4.4 s | 482 MB |
| and garbage collected every ten seconds, not after every page (**kept**) | 4.1 | 3.8 s | 503 MB |
| and no watching of source files (not kept) | 6.7 | 2.3 s | 495 MB |

Python runs one thread at a time, so sixteen page scripts at once mostly passed the turn round. The last step
was left out: the hosted app might then keep old code after a push until somebody reboots it.
The scripts are in commit 0f62f2d.

## 3 to 7: done, all merged into feature/next

Each was built by one agent and reviewed by another, which recomputed the results independently.

- **3 Punters and returners:** four marts, two pages, Stat Finder, Records, and Compare for every position. Net
  punting matches the official formula in all 14,991 punter-games. Returners qualify with 0.75 returns a team
  game, not the league's 1.25, which leaves two kickoff returners in 2023.
- **4 Defensive awards:** the model **loses to ranking by sacks**: Defensive Player 2 of 12 first against 5, Defensive
  Rookie 3 against 4. The page says so. docs/model-spec-defence-v1.md.
- **5 Missed games:** 80% ranges on season totals held 54-90% of the time before and 79-84% after, on the same
  rows; the average error falls for all nine. Losses: two touchdown ranges are further from 80%, and quarterback
  yardage ranges are 32% wider. docs/model-spec-games-played-v1.md.
- **6 Game win probability:** 63.4% picked right over 2016-2025, against 66.5% for the betting line, 61.2% for the
  better record and 55.0% for the home team. **The line is better in all ten seasons.** docs/model-spec-games-v1.md.
- **7 Graphics of the week:** 14 rules, five picks, each checked against nflverse's official player stats
  (team EPA has only a recount). The pipeline image gets its own environment for the dashboard's packages.

**Dev run of everything (2026-12-27):** dbt's new models and tests 29 of 29; all models in 2 min 54 s, written to
PREDICTIONS_DEV, where new columns were added to existing tables; the export is 139 files, 42.7 MB, 1.82 MB at start-up.
Production's prediction tables belong to NFL_ENGINEER, so the same column additions will work there.

8 docs/walkthrough.md: done.

## 9. Audits — in progress

Round 1: one agent checks 25 random players, teams and games against the source; one uses the site as a fan, one as
a recruiter. **Next step:** fix the worst findings, a test for each, then round 2.

**Known gaps:** before a season's first game, week 1 estimates are made but Matchups has no season to show them in.
Search and the Studio's own cards don't know punters or returners yet.

## Paused (2026-12-28) for the move to DuckDB on feature/duckdb

Snowflake is closed: nothing here may connect to it. Resume afterwards, on DuckDB only, in this order:
1. Merge main (with DuckDB) into feature/next; the four punter and returner marts, the wider models, the graphics of the
   week and the made-field-goal text need checking on DuckDB against ~/Desktop/gridiron-backup/snowflake-dev-2026-12-27.
2. CI is red on one test: test_design `[home]`, a `style=` attribute in views/home.py (from the weekly graphics).
3. next-punters: review fixes (search knows punters and returners, Compare verdicts and warnings, links from Draft,
   Season and Matchups) were asked for and not finished. Its worktree is clean at its last commit.
4. next-docs: a shorter README with the detail moved to docs, half written.
5. Fan findings: Search answers "most punt return tds" with total touchdowns; Back sticks on nine pages that write
   their defaults into the address; "will the chiefs win" doesn't link the preview; Compare's Enter key adds four seasons.
6. Audit round 1's number check (25 random pages) was cut off by the usage limit and gave no result.

# feature/duckdb (2026-12-28): off Snowflake, for $0

The Snowflake account is closed; nothing may connect to it. The last files it produced are in
~/Desktop/gridiron-backup/release-2026-12-27 (production) and snowflake-dev-2026-12-27 (dev, with the features on
feature/next), and the raw nflverse files of 24 December in nflverse-raw-2026-12-24.

- `WAREHOUSE=duckdb|snowflake`, DuckDB by default, through ingest/db.py and dbt/gridiron/profiles.yml.
- dbt core unchanged (1.12), dbt-duckdb 1.12.0. 148 nodes pass. Six models changed, in one or two lines each.
- The weekly workflow builds everything from nflverse on the runner and needs no secrets. snapshot/history.py brings past
  prediction snapshots back from the release, and the export publishes them all under history/.
- Trial on GitHub's runner without publishing (run 52368864421): 4 min 47 s, peak 5.9 GB, 137 files.
- Comparison with the last Snowflake release, on the same games: every key, row, integer, text and date matches
  but for an updated injury report and two stadium roofs (nflverse). Decimals differ by rounding only: Snowflake divides
  whole numbers to six places. 123 defenders' snap percentages print one point apart, at exact halves.
- An independent review found an integer overflow on the QB page and nine smaller things; all fixed, each with a test.

**Live since 2026-12-28:** merged as `66c93d5`; run 52374679556 passed and published 137 files; all 101 finished-season
files are identical to Snowflake's; the live site passed 42 page views, ten searches and eight downloads and shows
the 15 week 16 games played so far. The SNOWFLAKE_ secrets are deleted. (Run 52371106930 is stuck in GitHub's queue with no
jobs and can't be cancelled; it is harmless.)

## Resumed on feature/next, DuckDB only

- main is merged in. 177 dbt steps pass; every model result equals the Snowflake dev run; the punter, returner,
  award, projection and game tables are identical to ~/Desktop/gridiron-backup/snowflake-dev-2026-12-27, bar the touchdown
  floor changed on purpose afterwards. The local warehouse for this branch: `DUCKDB_PATH`, any copy.
- **Audit round 1, numbers:** 10,786 values on 25 random pages and the main boards compared with nflverse's own files.
  One bug, **live on main too**: ranks on the player page's Usage tab were nearly all "1st", because shares were rounded to
  whole numbers before ranking. Fixed here with a test, and the auditor's 10 wrong cases now match. Also fixed: win percentages
  round halves up as the NFL does, the page says which games count, the game-winner definition is honest.
- README is 255 lines (from 768), with the detail in docs/engineering.md and docs/dashboard.md; the walkthrough is corrected
  and covers the move to DuckDB.
- **Audit round 1, the fan's findings:** fixed and checked in a real browser. Back works on every page (settings enter the
  address on the first change; a small script reloads on Back). Search knows punters, returners, nicknames, tonight's game and
  "will the chiefs win", compares defenders, and refuses rather than answer about another stat.
- **The whole branch on GitHub's free runner, without publishing** (run 52381513196): 177 of 177 dbt steps, all models, five
  graphics, 148 files, 7 min 43 s, 6.0 GB.
- **Audit round 2, numbers:** 13,618 values on 25 new pages, all five award races, all 298 projections, all 17 game
  estimates, the five graphics of the week and eight Studio graphics. **No wrong figure on a sampled page.** Three Search
  misreadings found and fixed with tests ("in a playoff game", "punts inside the 20", defenders from different groups);
  rows that print the same value now share a place.
- **Known gaps:** the longest single return isn't in the data; "will mahomes win mvp" answers with past wins; week 1
  estimates aren't shown before a season's first game; a returner's address can keep the other kind of return; three Detroit
  totals this season are 3 to 9 yards off because one play had several laterals (documented).
- **Code review:** Back needed two presses on the hosted site, because Community Cloud runs the app in a frame; fixed and
  checked in an imitation of that page. **Check Back once on the live site after the merge.** Three Search misreadings fixed.
  `_parse` and `_finder_question` are split into named steps (204 and 179 lines to 126 and 76), with identical answers on
  3,536 questions before and after.
- **Audit round 3:** nothing got worse, and nine of the fan's first fifteen findings are gone.
  - From the hiring manager, all fixed with tests: a second run in the same week no longer deletes forecasts of games played in between; columns are
    checked on an empty warehouse (ingest/columns.json); a missing or shorter prediction history stops the run; CI tests the
    package versions production installs; overclaims corrected ("compiles" for Snowflake, the time comparison).
  - From the fan: clearer words on Draft, Season, Home, game pages and the defensive awards. Search now gives a team's last
    result and next game, whole careers, and the award favourite; it corrects typos, counts everyone, and says in the headline when it
    couldn't use a word. The player page has a career row. 42 of 447 recorded answers changed, each on purpose.
  - The full chain from an empty warehouse, with the new checks: 177 of 177 dbt steps, 148 files, 285 s on the laptop.
- **2026-12-31:** the first scheduled DuckDB run on main (Dec 29) succeeded unattended in 7 min 40 s.
- **Playoff picture and real standings order:** dashboard/seeding.py applies the NFL's published tiebreakers. Checked on every
  finished season: 27 of 27 playoff fields and the right home team in all 282 conference playoff games. The old order had eight
  divisions wrong, two of them at the top (2002 AFC East, 2011 AFC West); fixed on main on January 1. Season and Search use it.
- **Simplified:** `winprob`, `_rows`, the defender page (now built from the same steps as specialists.py) and
  `_specialist_question`. Nothing changed in 5,760 graphics, 419 page states and 8,010 Search answers.

## Merged to main, 2027-01-01

- feature/next is on main as `b9f8609` and live. An agent that wrote none of it reviewed the diff: no blockers; its two
  documentation findings were fixed first. CI: 1,703 tests.
- Weekly graphics now leave out a best that more than half of weeks matched. This week has three, not five.
- README says Claude Code wrote most of the code, and the operating mode in CLAUDE.md matches how the work is done.
- **First production run** (53179649106): 8 min 2 s, 5.9 GB peak, 177 of 177 dbt steps (32 models, 139 tests), 2,466,867 raw rows,
  28 seasons, 148 files, every hash right, the week 15 predictions kept.
- **Live check** at 1440 and 390 px: 54 page views, 20 searches, 16 graphics, Back with one press in 8 cases, eight Usage ranks
  equal to ones worked out separately, and the 2002 AFC East and 2011 AFC West in the right order. One fault:
- **Explorer was 22 px too wide at 390 px** (52 at 360), from before this merge. Fixed next, in the shared pane heading: on a phone a
  long name wraps and "Make graphic" drops below it. tests/dashboard/test_phone.py now opens every page in Chromium at 360 and
  390 px and fails if one is wider than the screen. It found a second case, a last axis label on Projections that could leave the
  screen; fixed too. At 1440 px Explorer, Home and a player page are pixel for pixel as before. 1,753 tests.
- **Smaller things noticed:** Jaxon Smith-Njigba's season total was dropped from the weekly graphics because its words don't
  fit; a week with no graphics at all would print the same workflow warning as a failure; Search calls a running season
  "records and the champion".
- **Rollback:** the release from before the run is in ~/Desktop/gridiron-backup/release-2027-01-01/snapshot; steps in docs/rollback.md.
- **Next step:** none agreed.

## AI search, passer rating and every player, merged to main 2027-01-02

- **Passer rating:** the NFL formula on totals, for games, seasons and careers, in Search, Stat Finder, Records, Studio, QB Efficiency, player
  pages and the glossary. nflverse's official passing lines and ours agree in all but 2 of 18,279 passer-games. Of the 35 perfect games
  Wikipedia's table gave since 1999, 34 are in ours (one dated a day apart) and the other had 14 attempts, under the 15-attempt minimum.
- **AI reader** (dashboard/ai.py, aicheck.py): off until a Gemini key is set. Only questions the rules refuse, or read with words left over,
  go to it; every word has to be accounted for before its reading is used. **Not yet tried with the real model**: there was no key. Run
  tests/dashboard/ai_live.py with one before trusting it.
- **Reviewed twice** by an agent that hadn't written it. Round one got about 30 kinds of wrong answer past the first version, which was
  then rewritten around one rule. Round two found seven narrower ones, fixed. On 29 fresh questions that need it, 21 correct
  readings got through before those fixes and 24 after; the rest are refused. Those 24 aren't a clean score: the fixes were made from them.
- **Every player:** 16,605 people rostered since 1999; 5,282 had no page and 5,373 couldn't be found by name. Now all have a page, and typing the
  name reaches 16,595. Two new marts, 14 new dbt tests, an All Players page, sacks and interceptions on Home.
- **Old answers:** 3,471 questions on the same data, old code against new: the same answers. Three wordings changed: "lowest" instead of
  "fewest" for a rate, a player's own best no longer called the league's, and "no stats" instead of "no games" for a blocker who played.
- **A mart changed:** for players on two rosters in 1999–2001, dim_player_season now uses the team they finished with. It moved a jersey
  number on 69 rows and a position on two.
- **Tests:** 2,322 pass, and 193 of 193 dbt steps (34 models, 153 tests). 40 pages checked at 360, 390 and 1440 px on real data.
- **Size:** snapshot 43.5 to 44.8 MB, the same 1.8 MB at startup. Peak in a 600 MB container: 478 MB over 52 pages, 474 MB before over 45.
- **"Who led the league in rushing in 2012"** found a defender called T.J. Rushing. In a question that ranks, "rushing", "passing" and
  "receiving" alone now mean yards, and "rushing", "rush" and "pass" are never a surname without a first name. Searching him by name still works. Team
  rankings say when they can't use "passing" or "rushing".
- **Decided by Ayush, 2027-01-02:** the live site gets no Gemini key. AI search ships switched off; the code stays.
- **Terms to decide on:** Google's free tier may not be offered to people in the EEA, Switzerland or the UK (the page keeps it off there, by
  time zone), nor on a site likely to be used by under-18s.
- **Merged** as `ce6f282` with CI green. Weekly run 53263339613: under 8 minutes, 6.0 GB peak, 193 of 193 dbt steps, 150 files, past predictions kept,
  16,605 players and 68,228 player-seasons published.
- **The live site broke until it was rebooted:** 17 of 22 pages failed from soon after the push (06:59 UTC) until the reboot at 07:54,
  because new files met old modules in memory. A first reboot hadn't taken effect. docs/rollback.md now says to reboot straight after such a push.
- **Live check after the reboot:** all 22 pages load. At 360, 390 and 1440 px the playoff passer rating, the 2012 rushing leader, Penei
  Sewell's page, All Players, the Home leaders and a refused question are right, fit the screen and mention no AI.
- **Rollback copy** of the release before this one: ~/Desktop/gridiron-backup/release-2027-01-02/snapshot.
- **Next step:** none agreed.

## Where They Rank, merged to main 2027-01-02

- **New page** (`/ranks`): pick a player and every suitable stat is checked for a lead, a top 3, 5 or 10, or a top 10% or 25%, over this season, any
  seasons, two dates, the last N games or since 1999. Weaknesses too. Linked from every player page; Search reads "what does X lead the league in".
- **One set of stats:** finder.py's adding-up code was split into shared functions. standout.py has the new rules, listed in docs/engineering.md.
- **Checked:** a second calculation by an agent that hadn't seen the code agrees on 1,128 combinations of real data and 720 made-up ones.
  It found an old fault: the Stat Finder ranked on a rounding that isn't the printed one. Fixed; 1,157 of 150,388 places moved.
- **Reviewed** by another agent trying to get misleading claims out of it: sixteen findings, all fixed (a hang on shared names, "bottom 10" read as
  top 10, team questions taken over, long careers called weak).
- **Old answers:** 0 of 3,471 changed. 15 of 446 aimed at this kind of question did, all of them questions of this kind.
- **Load and memory:** first view 1.4 s on a server just started with its files on disk, then 0.4 s. Peak 501 MB over 58 pages in a 600 MB
  container, 477 MB before over 47.
- **Left alone:** metrics.rank_in and seasonhub round the same old way; no wrong rank was looked for there.
- **Merged** as `e4aee5b`, pushed 19:32 UTC with CI green, and rebooted at 19:33.
- **Live check:** all 23 pages load. At 360, 390 and 1440 px: Puka Nacua's last 10 games, Brandon Aubrey's "nothing fits" and a suggested link from it,
  Penei Sewell, the link from a player page, and the Search question. All right, and all fit the screen.
- **Two faults seen live, fixed on feature/next only:** "last 10 games" didn't say it reached into the season before, so the page, the graphic and Search now
  give the dates and how many are this season's (Nacua: 18 December 2025 to 8 November 2026, 7 of the 10 in 2026). And a list link too wide
  for its column dropped below its ">"; it now wraps beside it.
- **Next step:** merge those two fixes when wanted. They change shared dashboard modules, so reboot straight after the push.
