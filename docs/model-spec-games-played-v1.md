# Games-played model specification: season totals in `proj-ridge-v3`

Committed before any result was seen. Results are appended under "Results"; any deviation or
rerun is listed there.

## The problem

A projected season total is stats so far + per-game rate × **every** game the team has left.
In about half of past snapshots the player missed at least one, so totals run high and their
80% ranges held 65–89% of the time. The published test also leaves out players who never
played again, the worst misses of all.

## What is predicted

The share of the team's remaining regular-season games the player plays:
`ros_games / team_games_remaining`, capped at 1 (a traded player can fit in one extra game;
21 of 101,851 snapshots). "Played" means having a dropback, carry or target, as everywhere in
the projections.

**Rows.** Every eligible snapshot of a completed season whose team has a game left, **including
players with 0 future games**. The eligibility rule doesn't change. 26 snapshots from 1999–2001
with no team game left have nothing to predict and are left out.

## Features

All known after week *k*, from the player's games up to week *k*, the previous season and the
schedule:

- `missed_1`, `missed_2`, `missed_3plus`: team games missed in a row up to week *k* (none is the
  reference, meaning the player played in the team's latest game)
- `share_to_date`: games played / games the team has played, capped at 1
- `prior_share`: last season's games / that season's schedule length; 0 with `has_prior` = 0
- `week`, `team_games_remaining`

Role features, tried as a larger set: dropbacks, carries and targets per game, EPA per play.

**Left out.** The injury report: the table has no publication time, so it can't be shown to have
been out before the prediction. Age: it isn't in the models' inputs.

## Candidates, chosen before the test seasons

Chosen on **validation seasons 2009–2015**, each predicted from earlier seasons only, as v3 chose
its training window. Test seasons are not used for any choice.

**Step 1, the share of games.** One model per position group (QB, RB, WR/TE):

1. *Table*: the training mean by games missed in a row (0, 1, 2, 3+) × games left (1–3, 4–7, 8+).
2. *Logistic, small*: a logistic regression in which each remaining team game is one trial, played
   or missed. Standardized features, fixed penalty C = 1, no tuning.
3. *Logistic, role*: the same plus the role features.

Rule: lowest RMSE of games relative to "every game is played", averaged over the three groups. A
candidate within 0.002 of the best counts as tied, and the simplest (first listed) tied one wins.

**Step 2, the range,** using step 1's winner. Every design starts from the same projected total:
stats so far + per-game rate × expected games. Donors are the training snapshots of the same
position with a similar number of games left (1–3, 4–7, 8+) and expected share (cut at 0.25, 0.5,
0.75 and 0.9). A cell with under 100 donors uses all of its games-left group. Donors' expected
shares and per-game misses are out-of-fold.

1. *Residual*: the 10th and 90th percentiles of the donors' miss in total per remaining team game,
   × games left, added to the projected total.
2. *Replay, middle 80%*: each donor supplies the share of games it went on to play and its
   per-game miss. Replaying both on this player gives a total: so far + games left × share × (rate
   + miss). The range is the 10th to 90th percentile of those totals.
3. *Replay, narrowest 80%*: the same totals, but the narrowest range holding 80% of them. A
   percentile range can hold far more than 80% when many donors never played again, because they
   all sit on one value.

Every range is widened, if needed, to include its own projected total.

Rule: smallest mean distance of coverage from 80% over 27 cells (3 groups × 3 stats × 3
games-left groups). Designs within 0.5 percentage points count as tied, and the narrowest tied one
wins (mean width relative to the every-game range).

## Test, run once

Test seasons 2016–2025, each trained only on earlier seasons since 1999. The per-game models are
unchanged and must reproduce their published figures.

- **Games:** MAE, RMSE and mean bias, against "every game is played" and a constant share per
  position (training games played / training games available).
- **Totals**, per position group and stat: MAE, mean bias (projected − actual), coverage of the
  80% range and its mean width, before (`proj-ridge-v2`, every game) and after. MAE with the
  constant share is reported too.
- **Two sets of rows, never mixed:** *all rows* (including 0 future games; the main result) and
  *played again* (the rows published until now). Before and after always use the same rows. On
  *played again*, "before" must reproduce the published MAE and coverage.
- Losses are reported first.

**What counts as better.** Games: RMSE and absolute bias below both baselines. Totals: coverage
closer to 80% than before, and a lower MAE, counted out of 9 on all rows.

**A loss expected in advance.** Most players play every game left, so the middle outcome is close
to all of them. MAE rewards predicting the middle outcome, not the mean, so expected games may
have a *higher* MAE than "every game", and so may some totals.

**Use.** It is published whatever the result, unless a bug is found: a range that ignores missed
games answers the wrong question.

## Leakage

Training rows are earlier seasons only. Expected shares and per-game misses used for ranges are
out-of-fold, with folds split by season. A test deletes every game after week *k* and checks that
neither the features nor the published projections change.

## What does not change

- **The per-game projections**: same rows, features, penalties and ranges as `proj-ridge-v2`.
- **The award models.** `awards.projected_players` still builds totals from the per-game rates
  assuming every game, and the in-progress award backtest still sees only the played-again rows,
  because its published results depend on both. A test pins this. The two pages will therefore
  show different totals for the same player.

## Publishing

`MODEL_VERSION` becomes `proj-ridge-v3`. `PLAYER_PROJECTIONS` keeps its columns, whose totals and
ranges now allow for missed games, and gains `EXPECTED_GAMES` (of the team's remaining ones).
`PROJECTION_BACKTEST_TOTALS` keeps one row per group and stat, measured on all rows, with
before-and-after columns for both sets of rows.

## Step 1 and 2 choices (validation seasons 2009–2015; one run, before the test)

RMSE of games relative to "every game is played", mean of the three groups: table 0.709, logistic
small 0.696, **logistic role 0.685**. The role features win by more than the tie margin.

| Range design | Mean distance from 80% (27 cells) | Width against the every-game range |
|---|---|---|
| Residual | 2.6 points | 0.91 |
| Replay, middle 80% | 3.6 | 0.92 |
| **Replay, narrowest 80%** | 2.7 | **0.85** |

Residual and narrowest are tied within 0.5 points, so the narrowest wins. It isn't closest in every
cell: quarterback yards with 8+ games left needed a range 1.49 times the old width.

## Results (one run on 2016–2025, 2026-12-27)

The per-game figures and, on *played again*, the "before" totals and coverage equal the published
ones for all nine pairs. The award probabilities and both award backtests are unchanged.

**Losses**

- **RB and WR/TE touchdown ranges moved further from 80%**: 80.4% to 84.1% and 80.3% to 83.0%.
  The ranges are narrower and still hold more often than they should. The same two get further away on *played again*.
- **Quarterback expected games are biased by +0.12**, more than a constant share (+0.06).
- **Quarterback totals now run low**: by 28 yards and 0.54 touchdowns on all rows, and by 97 yards
  and 1.03 touchdowns for those who played again.
- **Quarterback yards for those who played again got better in only 4 of 10 seasons**, though the
  average over all ten fell. On all rows, every pair is better in all 10 seasons.
- **Yardage ranges got wider**, QB ones by 32%. They were too narrow, but the reader gets less.

**What improved**, on all rows: games RMSE beats both baselines in all 3 groups; MAE of totals falls
for 9 of 9 and coverage gets closer to 80% for 7 of 9. The loss expected in advance didn't happen:
expected games also has the lowest MAE.

**Games**

| Group | Snapshots | Never played again | MAE: every game | constant share | model | RMSE: every | constant | model | Bias: every | constant | model |
|---|---|---|---|---|---|---|---|---|---|---|---|
| QB | 6,156 | 16.3% | 2.10 | 2.10 | **1.51** | 3.48 | 2.64 | **2.16** | +2.10 | +0.06 | +0.12 |
| RB | 10,353 | 11.6% | 1.81 | 1.76 | **1.47** | 3.09 | 2.37 | **2.09** | +1.81 | +0.06 | +0.04 |
| WR/TE | 21,798 | 10.4% | 1.74 | 1.69 | **1.41** | 3.03 | 2.36 | **2.10** | +1.74 | +0.26 | +0.15 |

**Totals, all rows** (bias = projected − actual)

| Group | Stat | MAE before | after | Bias before | after | Coverage before | after | Width before | after |
|---|---|---|---|---|---|---|---|---|---|
| QB | EPA | 17.95 | **15.55** | -3.40 | -1.70 | 89.7% | **83.4%** | 76.88 | 55.00 |
| QB | TDs | 4.17 | **3.60** | +1.82 | -0.54 | 65.7% | **78.5%** | 10.20 | 9.82 |
| QB | yards | 540 | **438** | +372 | -28 | 54.5% | **79.8%** | 897 | 1,188 |
| RB | EPA | 6.03 | **5.72** | -1.41 | -0.59 | 90.2% | **82.9%** | 27.52 | 20.67 |
| RB | TDs | 1.69 | **1.50** | +0.49 | -0.15 | 80.4% | 84.1% | 5.54 | 4.03 |
| RB | yards | 173 | **143** | +99 | -1 | 68.8% | **83.7%** | 458 | 479 |
| WR/TE | EPA | 6.78 | **6.52** | +0.81 | -0.33 | 88.3% | **81.8%** | 28.05 | 22.12 |
| WR/TE | TDs | 1.22 | **1.11** | +0.36 | 0.00 | 80.3% | 83.0% | 4.02 | 2.86 |
| WR/TE | yards | 121 | **104** | +61 | +3 | 67.3% | **81.2%** | 306 | 318 |

**Totals, played again** (the rows published until now)

| Group | Stat | MAE before | after | Bias before | after | Coverage before | after | Width before | after |
|---|---|---|---|---|---|---|---|---|---|
| QB | EPA | 19.25 | **17.94** | -2.55 | -1.81 | 88.9% | **80.1%** | 81.29 | 61.62 |
| QB | TDs | 4.10 | **3.92** | +1.30 | -1.03 | 71.1% | **75.1%** | 10.80 | 11.02 |
| QB | yards | 488 | **460** | +287 | -97 | 64.9% | **78.0%** | 948 | 1,305 |
| RB | EPA | 6.49 | **6.32** | -1.31 | -0.55 | 89.0% | **80.6%** | 28.56 | 22.28 |
| RB | TDs | 1.72 | **1.61** | +0.36 | -0.26 | 81.2% | 82.1% | 5.77 | 4.36 |
| RB | yards | 166 | **147** | +82 | -15 | 74.6% | **82.4%** | 478 | 515 |
| WR/TE | EPA | 7.20 | **7.07** | +0.58 | -0.56 | 87.1% | **79.7%** | 29.03 | 23.66 |
| WR/TE | TDs | 1.25 | **1.18** | +0.29 | -0.06 | 80.7% | 81.1% | 4.15 | 3.07 |
| WR/TE | yards | 118 | **107** | +51 | -7 | 71.6% | **80.0%** | 317 | 339 |

**MAE of totals by assumption about games, all rows**

| Group | Stat | Every game | Constant share | Games model | Shrunk pace, same games |
|---|---|---|---|---|---|
| QB | EPA | 17.95 | 16.78 | 15.55 | 15.71 |
| QB | TDs | 4.17 | 4.19 | 3.60 | 3.69 |
| QB | yards | 540 | 561 | 438 | 441 |
| RB | EPA | 6.03 | 5.81 | 5.72 | 5.80 |
| RB | TDs | 1.69 | 1.57 | 1.50 | 1.59 |
| RB | yards | 173 | 155 | 143 | 145 |
| WR/TE | EPA | 6.78 | 6.63 | 6.52 | 6.78 |
| WR/TE | TDs | 1.22 | 1.14 | 1.11 | 1.18 |
| WR/TE | yards | 121 | 111 | 104 | 108 |

**By games missed in a row** (checked afterwards, on validation seasons 2009–2015 only, so nothing
was refitted or changed). The ranges hold 79–89% whether the player has missed 0, 1, 2 or 3 or
more games, so the overall figure doesn't hide a group they fail. But for players out three or
more games, 35% of yardage and 49% of touchdown ranges end exactly at the projected total: the
narrowest 80% stops below it, and the range was widened to reach it. For them the projection is an
average of "never plays again" and "comes back", not the likeliest total.

**After review**

- **Touchdown ranges now start at the touchdowns already scored**, since those can't be lost. The
  backtest was rerun for this one change: only the touchdown widths moved (the tables above show the
  new ones). Every error, bias and coverage is identical.
- **Late in the season**, with 1–3 games left, the ranges held 83% of the time for yards, 84% for
  touchdowns and 82% for EPA (test seasons, all rows). Where the projection was also the top of its
  range, they held 85% for yards and 91% for touchdowns.
- **Limit:** a range can start below the yards a player already has. In week 15 of 2026, 41 of 298
  start more than 10 yards below, because replayed misses can push the per-game rate under zero.
