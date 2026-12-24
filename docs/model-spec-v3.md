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
