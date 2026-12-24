# Award model specification: `award-logit-v4` (written before any result)

Committed before the code was changed or run. Results are appended under "Results"; any
deviation is listed there. v4 is kept whatever the result, unless a bug is found.

## What changes from v3

1. **MVP candidates are quarterbacks and running backs only.** Of the 28 MVP winner rows
   since 1999, 24 are quarterbacks and 4 are running backs. No receiver or tight end has
   won, so v3 had none to learn from and scored them like running backs. v4 gives them no
   estimate instead of an unsupported one. OPOY and OROY keep every position.
2. **A wider regularization range for all three awards.** v3 searched C from 0.01 to 10, and
   all 24 OPOY and OROY folds chose 10, the edge. v4 searches 0.001, 0.003, 0.01, 0.03, 0.1,
   0.3, 1, 3, 10, 30, 100, 300, 1000: two steps further down and four further up.

## What does not change

Labels (1999-2025, shared 2003 MVP), volume floors, features (MVP: `epa_z, yards_z, tds_z,
win_pct, is_qb, is_rookie`), production standardized within season and position, the
estimator, C chosen by leave-one-season-out inside the training seasons, a tie going to the
stronger penalty, normalization to 1 over the field, and `proj-ridge-v2` with every season.

## Comparison, run once

- Test seasons 2014-2025, each held out in turn. Three models on the same seasons:
  v2 (older: 2014-2025 training, quarterback-only MVP), v3 (current) and v4 (new). v2 and v3
  are rerun from frozen definitions and must reproduce their published figures.
- Reported per award: mean winner log loss, winner ranked first, winner in the top three,
  and seasons in which v4 beats each other model.
- **How much one race matters:** for v4 against v2 and against v3, the season with the
  largest improvement, its share of the total change, and the mean log loss of both models
  with that season left out.
- Reported whether or not they're good: folds that still choose the edge of the range, and
  the smallest and largest C chosen.
- Log loss is not strictly comparable for MVP: a smaller field spreads probability over
  fewer candidates, so part of any gain is mechanical. The field sizes are reported.
