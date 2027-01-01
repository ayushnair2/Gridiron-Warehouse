# Defensive award model specification: `award-defence-v1` (written before any result)

AP Defensive Player of the Year (DPOY) and Defensive Rookie of the Year (DROY). Committed
before the model was run on real data. Results are appended under "Results"; any deviation is
listed there. The model is used whatever the result, and the Award Races page must say plainly
where a simple ranking does better.

## Model

The same model as the offensive awards (`award-logit-v4`), with a defender's stats.

- **Labels:** the 1999-2025 winners in `award_winners.csv`: 27 per award, none shared.
- **Candidates:** one row per defender-season. A defender has a roster position in one of three
  groups: DL (DE, DT, NT, DL), LB (LB, ILB, OLB, MLB) or DB (CB, S, SS, FS, SAF, DB), the
  grouping the defensive tables use. DROY keeps only players whose rookie year is that season.
- **Volume floor, both awards and all groups:** a recorded defensive stat in at least 60% of the
  team's games. This is the site's existing rule for ranking defenders (`is_qualified` in
  `fct_defender_season`), not one fitted to the winners. All 54 winners clear it; the closest is
  Julius Peppers in 2002, with 12 games of 16 (75%). The field is about 510 for DPOY and 55 for
  DROY.
- **Features (9):** `sacks_z, interceptions_z, forced_fumbles_z, tackles_z, passes_defended_z,
  defensive_tds_z`, each standardised within the award's field by season and position group;
  `win_pct` (team regular-season record); `is_dl, is_lb` (DB is the reference). Every stat is
  recorded in all 27 seasons. Tackles for loss, QB hits, snaps and pressures are not used: each
  has gaps (docs/datasets.md).
- **No rookie flag for DPOY.** No rookie has won since 1999, so its weight would only say that.
- **Estimator:** L2-regularised logistic regression, normalised to 1 over the field. C is chosen
  by leave-one-season-out inside the training seasons, from the v4 grid (0.001 to 1000).

One weight per stat is shared by all three groups, so a defensive back who is two standard
deviations above other defensive backs in sacks gets the same push as a lineman two above linemen.
27 winners can't support separate weights. This is a known limit.

## Test on full seasons

Test seasons 2014-2025, each held out in turn; the other 26 train. Metrics: mean winner log
loss, winner ranked first, winner in the top three. Baselines:

1. **Uniform** over the field (log loss only).
2. **Most sacks:** rank the field by sacks (ranks only; it gives no probabilities).
3. **Stat sum:** a softmax over the sum of the six standardised stats, with one temperature
   fitted on the training seasons.

A tie takes the better rank, for the model and for the baselines.

**A win:** on log loss, a lower mean than both uniform and the stat sum. On winner first and
winner in the top three, a higher count than both rankings. Each is reported separately, losses
first. Also reported: the season behind the largest gain over the stat sum and the means without it,
and the folds that chose the edge of the C grid.

## Test on races in progress

There is no projection model for defenders, so a season total is **the total to date plus the
player's own per-game pace times the team's remaining games**. Pace is per game played. It
is not shrunk toward an average, and assumes no more missed games. The floor is applied to the
team's games so far, and `win_pct` is the record so far.

From weeks 6, 9, 12 and 15 of 2016-2025, the seasons the offensive awards use. The award model is
the held-out one that never saw that season. Baselines: the **sack leader so far** and the stat
sum of the paced totals. A winner below the floor in that week counts as a miss for all three.
Nothing after the snapshot week may be used; a test deletes later games and results and checks
that nothing changes. As for the offensive awards, a player's position is the season roster's.

## Known miss shown on the page

For each award, the test season whose winner got the lowest full-season probability.

## Results (one run, 2026-12-27)

No deviations. **A simple ranking beats the model on most counts.**

| Award | | Model | Most sacks | Stat sum | Uniform |
|---|---|---|---|---|---|
| DPOY | Winner 1st | 2 / 12 | **5 / 12** | 2 / 12 | |
| | Winner top 3 | 4 / 12 | **7 / 12** | 2 / 12 | |
| | Log loss | **3.538** | | 4.120 | 6.223 |
| DROY | Winner 1st | 3 / 12 | **4 / 12** | **4 / 12** | |
| | Winner top 3 | 6 / 12 | 6 / 12 | **7 / 12** | |
| | Log loss | 3.045 | | **2.670** | 4.030 |

- **DPOY:** loses to the sack ranking on both counts. It wins only on log loss, where it beats the
  stat sum in 8 of 12 seasons. That gain isn't one race: without the best one (2018, 2.12), the
  means are 3.62 against 4.06.
- **DROY:** loses to the stat sum on all three counts. It has the lower log loss in 9 of 12 seasons,
  but three large misses outweigh them. Without its best race (2021, 1.28) it loses 3.20 to 2.68.
- **It misses every cornerback** (looked at afterwards). In the five test races a cornerback won, the
  winner ranked 58th (Gilmore 2019) and 155th (Surtain 2024) for DPOY, and 19th (Peters 2015), 29th
  (Lattimore 2017) and 35th (Gardner 2022) for DROY. The mean log loss is 6.74 and 5.93 in those
  races, worse than uniform (6.18 and 4.12), and 2.90 and 2.08 in the others. Sacks carry much of
  the weight and corners have almost none; coverage has only been recorded since 2018.
- **C** was between 0.1 and 3 in every fold, never at an edge of the grid.

Races in progress, winner 1st / in the top three, of 10:

| Award | From week | Model | Sack leader so far | Stat sum |
|---|---|---|---|---|
| DPOY | 6 | 0 / 1 | 1 / 3 | 0 / 0 |
| | 9 | 1 / 3 | 1 / 6 | 0 / 0 |
| | 12 | 1 / 3 | 2 / 6 | 1 / 1 |
| | 15 | 2 / 2 | 4 / 5 | 1 / 1 |
| DROY | 6 | 1 / 3 | 1 / 4 | 2 / 3 |
| | 9 | 1 / 5 | 3 / 5 | 1 / 4 |
| | 12 | 3 / 6 | 3 / 5 | 2 / 6 |
| | 15 | 2 / 5 | 3 / 6 | 2 / 5 |

The sack leader does at least as well as the model on 15 of these 16 counts. The one exception is
the DROY top three from week 12. Joey Bosa (DROY 2016) was below the floor in weeks 6 and 9 and counts as a miss there.

**Known misses shown on the page:** Patrick Surtain II, DPOY 2024: 0.06%, 155th of 479.
Sauce Gardner, DROY 2022: 0.07%, 35th of 62.

The full-season sack ranks and field sizes were recomputed from `fct_defender_season`, a separate
aggregation, and all 24 races match.

**Added after review: the solver's stopping rule.** The published fits use scikit-learn's default
tolerance and stop slightly short of convergence. Refitting to convergence (tolerance 1e-9) moves the
DPOY winner into the top three in 5 of 12 seasons instead of 4 (Donald 2018 goes from 4th to 3rd), and
Surtain 2024 from 155th to 159th. Log loss barely moves (DPOY 3.519, DROY 3.046) and every DROY count
is the same. Sacks still lead on 5 of 12 and 7 of 12, so the conclusion stands. This was a check only:
the model and the results above are unchanged.
