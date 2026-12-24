# Model specification for the 1999 history (written before any result)

Committed before the backtests were run. Nothing below was changed after seeing them; the
results are appended in "Results", and any deviation is listed there.

## Awards: `award-logit-v3`

- **Labels:** AP MVP, OPOY and OROY winners, 1999-2025 (27 seasons, 82 winner rows).
- **MVP field:** all positions again (QB, RB, WR/TE), the volume floors unchanged.
- **MVP features:** `epa_z, yards_z, tds_z, win_pct, is_qb, is_rookie`. One quarterback
  indicator, no running-back one: the question the data can now speak to is quarterback
  or not (5 of the 28 MVP rows in 1999-2025 are running backs, none a receiver).
- **OPOY and OROY features:** unchanged.
- **Shared award (2003 MVP):** both winners are labelled 1. The season's log loss is the
  mean of -log p over its co-winners, its rank the better of the two.
- **Rookies:** `rookie_year` from the roster, else `rookie_season` from nflverse's players
  table (1999-2001 rosters have no rookie year).
- **Estimator, C grid and nested leave-one-season-out:** unchanged.
- **Comparison:** test seasons 2014-2025 for both. Old = v2 as published (trained on the
  other 11 seasons of 2014-2025; quarterback-only MVP field). New = v3 trained on the
  other 26 seasons of 1999-2025. Primary metric: mean winner log loss. Secondary: winner
  ranked first, winner in the top three. Run once. With 12 test seasons, one race moves
  the mean noticeably, so per-season differences are reported too.
- **Adoption:** v3 is used either way, because modelling every position is a requirement;
  if it scores worse than v2 the report says so.

## Player projections: `proj-ridge-v2`

- **Model, features, targets, alpha and shrink grids:** unchanged from v1.
- **Test seasons:** 2016-2025, as before.
- **Two reported runs:** training seasons from 2014 (v1), and every season from 1999.
- **Training window for the product** is chosen without the test seasons. Candidates: the
  last 5 seasons, the last 10, or all. Each is scored on validation seasons 2009-2015,
  training only on earlier seasons. Score: MAE divided by the all-seasons MAE, averaged
  over the nine position-target pairs. Lowest wins; a tie within 0.002 goes to the
  longer window, since more data gives steadier intervals.
- **Known scale issue:** EPA has a larger spread in 1999-2000 (sd 1.35-1.39 a play against
  1.11-1.25 later). It is not corrected; the window comparison will show whether it hurts.

## Corrections and readings (added before the first run)

- **Correction:** 4 of the 28 MVP rows are running backs, not 5 (Faulk 2000, Alexander
  2005, Tomlinson 2006, Peterson 2012); the other 24 are quarterbacks. The model is
  unaffected.
- **Window score:** each position-target MAE is pooled over all 2009-2015 rows, as the
  published summary does, not averaged over seasons.
- **Window tie:** the longest window within 0.002 of the lowest score.
- **"From 2014" run:** uses the new inputs, where a 2014 training row can see the player's
  2013 season. The published v1 could not, so it is reported as a third run.
- **Rookies in 2016:** 17% of 2016 roster rows have no rookie year either, so the fallback
  can change v3's 2016 rookie field.

## Results (one run, 2026-12-24)

v2's rows reproduce the published figures exactly, so both sides ran on what was published.

**Awards, test seasons 2014-2025** (lower log loss is better)

| Award | Log loss v2 | v3 | Winner ranked 1st, v2 | v3 | Top 3, v2 | v3 | Seasons v3 is better |
|---|---|---|---|---|---|---|---|
| MVP | 1.327 | **1.308** | 6 | 8 | 11 | 11 | 4 of 12 |
| OPOY | 1.489 | **1.303** | 7 | 4 | 12 | 11 | 6 of 12 |
| OROY | 1.487 | **1.367** | 2 | 6 | 11 | 10 | 7 of 12 |

- v3 has the lower mean on all three awards, but not evenly. **For MVP the gain is one
  race:** 2023 (Lamar Jackson) goes from 5.23 to 3.98. Without it, v3 averages 1.07
  against v2's 0.97, because letting 119 non-quarterbacks into the field takes probability
  from the quarterbacks who won every one of these races.
- **For OPOY it is also one race:** 2016 goes from 5.38 to 2.11. Without it v3 averages
  1.23 against 1.13, and it ranks the winner first in 4 seasons instead of 7.
- OROY is the clearest improvement: better in 7 seasons, winner first in 6 instead of 2.
- Twelve races can't separate these models with confidence. v3 is used because every
  position belongs in the MVP field, not because it is proven better.

**Projections, test seasons 2016-2025, 101,526 identical test rows** (MAE per game)

| Group | Target | v1 published | From 2014 | From 1999 | 80% range holds: v1 | From 1999 |
|---|---|---|---|---|---|---|
| QB | EPA | 3.628 | 3.650 | **3.596** | 82% | 83% |
| QB | TDs | 0.561 | 0.561 | **0.558** | 79% | 75% |
| QB | yards | 48.02 | **47.92** | 48.04 | 80% | 78% |
| RB | EPA | 1.280 | 1.280 | **1.261** | 79% | 83% |
| RB | TDs | 0.287 | 0.287 | **0.286** | 76% | 80% |
| RB | yards | 20.49 | 20.35 | **20.30** | 79% | 83% |
| WR/TE | EPA | 1.343 | 1.341 | **1.338** | 81% | 82% |
| WR/TE | TDs | 0.213 | 0.212 | **0.212** | 80% | 79% |
| WR/TE | yards | 15.13 | 15.11 | **15.11** | 80% | 78% |

- More history helps a little: 8 of 9 errors fall, by at most 1.5%. **Quarterback yards
  gets slightly worse** than training from 2014, and quarterback touchdown and yardage
  ranges hold less often (75% and 78% instead of 80%), probably because passing volume
  before 2010 was lower and steadier.
- The ridge still doesn't clearly beat shrunk pace for quarterback EPA (6 of 10 seasons).

**Training window**, chosen on 2009-2015 only: last 5 seasons 0.9984, last 10 1.0007, all
1.0000. The spread is inside the 0.002 tie, so the rule picks **all seasons**
(`TRAIN_WINDOW = None`). The five-season window was better for quarterbacks (yards error 2.7%
lower) and worse for running back yards (1.5% higher) in those years, so a window per
position is worth testing, on seasons before 2016 again.

**The penalty search hit its edge.** Every OPOY and OROY fold (24 of 24) chose C = 10, the
largest value in the grid, so a weaker penalty might fit better. The grid was fixed in
advance and wasn't widened after seeing this; a wider one belongs in the next specification.
