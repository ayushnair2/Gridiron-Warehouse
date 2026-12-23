# Progress — feature/projections

Goal: make true "Designed a Streamlit dashboard projecting NFL awards and future
player performance with regression models."

Branch: `feature/projections` (from `main` at `93b3c9a`). Never merged.

## Status

| Phase | State |
|---|---|
| 0 Health | done |
| 1 Player projections | done |
| 2 Award data | done |
| 3 Award model | not started |
| 4 Pipeline | not started |
| 5 Dashboard | not started |
| 6 Documentation | not started |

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

## Blocked

(none yet)

## Next step

Phase 3: award candidate table + per-award logistic regression, leave-one-season-out.
