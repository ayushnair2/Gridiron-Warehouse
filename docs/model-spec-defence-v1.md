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
