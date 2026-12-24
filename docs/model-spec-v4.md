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

## Results (one run, 2026-12-24)

v2 and v3 reproduce their published figures. An earlier attempt stopped on an error in the
summary table before printing any score; the fix touched only that table.

| Award | Model | Log loss | Winner 1st | Top 3 | Mean field |
|---|---|---|---|---|---|
| MVP | v2 | 1.327 | 6 / 12 | 11 / 12 | 36 |
| | v3 | 1.308 | 8 / 12 | 11 / 12 | 154 |
| | **v4** | **1.258** | 8 / 12 | 11 / 12 | 76 |
| OPOY | v2 | 1.489 | **7 / 12** | 12 / 12 | 154 |
| | v3 | 1.303 | 4 / 12 | 11 / 12 | 154 |
| | **v4** | **1.288** | 4 / 12 | 11 / 12 | 154 |
| OROY | v2 | 1.487 | 2 / 12 | 11 / 12 | 25 |
| | v3 | 1.367 | 6 / 12 | 10 / 12 | 25 |
| | **v4** | **1.366** | 6 / 12 | 10 / 12 | 25 |

**How much one race matters**

| Award | v4 against | Seasons better | Total gain | Largest single race | Mean without it: other, v4 |
|---|---|---|---|---|---|
| MVP | v2 | 4 / 12 | 0.83 | 2023: 1.33 | 0.973, 1.019 |
| MVP | v3 | 8 / 12 | 0.60 | 2025: 0.26 | 1.280, 1.248 |
| OPOY | v2 | 6 / 12 | 2.40 | 2016: 3.31 | 1.135, 1.217 |
| OPOY | v3 | 10 / 12 | 0.18 | 2014: 0.06 | 1.270, 1.260 |
| OROY | v2 | 7 / 12 | 1.46 | 2017: 0.94 | 1.446, 1.399 |
| OROY | v3 | 8 / 12 | 0.01 | 2015: 0.02 | 1.391, 1.392 |

- **Against v2, the MVP and OPOY gains are one race each.** Without 2023 and 2016, v2 has the
  lower mean. The rookie gain survives losing its best race.
- **Against v3, MVP improves in 8 of 12 seasons** with no single race behind it, **but the gain
  is the smaller field, not a better fit.** Checked afterwards: drop receivers from v3's
  held-out estimates and rescale the rest to 1, with nothing refitted, and v3 scores 1.198,
  better than v4's 1.258 and better in 10 of 12 seasons. Refitting without receivers cost
  a little. v4 is used for its field rule, not for its accuracy.
- **On races in progress v4 is slightly worse than v3 on most counts**: from week 15 the MVP is
  ranked first in 6 of 10 races instead of 7.
- **OPOY still ranks the winner first less often than v2** (4 seasons against 7).
- **The wider range barely changed OPOY and nothing for OROY.** 6 of 12 OPOY and 11 of 12 OROY
  folds now choose C = 1000, the new edge. At that size there is almost no penalty left, and
  the scores have stopped moving, so a still wider range would not matter.
