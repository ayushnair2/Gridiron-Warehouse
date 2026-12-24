# Projection and award models

Two models sit on top of the warehouse: one projects each skill player's rest of
season, the other estimates who wins the AP awards. Both read the `ANALYTICS` marts,
are retrained on every weekly run, and publish to `NFL_ANALYTICS.PREDICTIONS`. All
numbers below are measured held-out results on the data as of December 23, 2026, with
lateral yards and touchdowns credited to the player who gained them, except the v1/v2
MVP comparison, which was run before that fix (on identical data for both versions).

## 1. Rest-of-season player projections

**What it predicts.** For a quarterback, running back, wide receiver or tight end,
standing after week *k* of a season: how much EPA, how many yards and how many
touchdowns per game the player will produce for the rest of the regular season. Yards, TDs and
EPA add up passing, rushing and receiving, so one definition works for every position.

**Inputs.** Only things known after week *k*:
- per-game EPA, yards and TDs so far, and EPA per play
- volume so far: dropbacks, carries and targets per game
- games played so far, the week number, and how many games the team has left
- the player's full previous season (per-game EPA, yards, TDs, games played), or a
  "no history" flag for rookies and anyone new to the data

A snapshot is only made for a player with a real role: at least 2 games, plus 15
dropbacks a game for a QB, 6 touches for an RB, or 3 targets for a WR/TE.

**Why ridge regression.** The targets are noisy averages and the features overlap
heavily — per-game yards and per-game EPA move together, and so does this season with
last season. Ordinary least squares would split credit between correlated features
erratically; ridge's penalty shrinks the coefficients and keeps them stable. It's also
fast, linear and easy to inspect, which matters with a weekly retrain. One model per
position group and target lets a running back's yards and a quarterback's yards behave
differently without needing interaction terms.

**From per-game to season totals.** Projected total = stats to date + projected
per-game rate × the team's remaining regular-season games. That assumes the player
plays every remaining game; there's no injury model.

**How leakage is prevented.**
- Features for week *k* are built from games in weeks ≤ *k* and from the previous
  season only. A test deletes every game after week *k*, rebuilds the snapshot and
  checks the features don't change. Injecting a one-week leak makes that test fail.
- Targets come only from weeks > *k*.
- The backtest predicts each season with a model trained only on earlier seasons. The
  ridge penalty, the baseline's shrink strength, the position means the baseline uses,
  and the residuals behind the intervals all come from those earlier seasons, via
  cross-validation that splits by season.
- The season in progress is never training data, because its rest-of-season isn't
  known yet.

**Results** (test seasons 2016–2025; lower MAE is better):

| Group | Target | Ridge MAE | Pace | Shrunk pace | Ridge R² | 80% interval coverage |
|---|---|---|---|---|---|---|
| QB | EPA/game | 3.628 | 4.223 | **3.624** | 0.189 | 0.821 |
| QB | TDs/game | **0.561** | 0.633 | 0.572 | 0.193 | 0.787 |
| QB | yards/game | **48.0** | 54.4 | 49.2 | 0.208 | 0.798 |
| RB | EPA/game | 1.280 | 1.554 | **1.274** | 0.025 | 0.789 |
| RB | TDs/game | **0.287** | 0.328 | 0.298 | 0.155 | 0.760 |
| RB | yards/game | **20.5** | 21.3 | 20.9 | 0.391 | 0.793 |
| WR/TE | EPA/game | **1.343** | 1.672 | 1.381 | 0.102 | 0.806 |
| WR/TE | TDs/game | **0.213** | 0.255 | 0.224 | 0.107 | 0.795 |
| WR/TE | yards/game | **15.1** | 16.6 | 15.9 | 0.388 | 0.803 |

*Pace* is the player's per-game rate so far. *Shrunk pace* pulls that rate toward the
position average, more strongly the fewer games the player has played — a hard baseline,
because it's what a careful analyst would do by hand.

Ridge beats pace on all nine and shrunk pace on seven. On QB and RB EPA it loses to
shrunk pace by 0.004 and 0.006 — a tie in practice, but a loss as measured. Across
individual seasons it beats pace 89 times out of 90 and shrunk pace 68 times out of 90.

The 80% intervals are built from the model's own out-of-sample misses in training
seasons, separately for players with 1–3, 4–7 and 8+ team games left. They contain
76–82% of held-out outcomes, close to the 80% they promise.

**Weaknesses.**
- **EPA per game is mostly unpredictable.** R² is 0.025 for RBs and 0.189 at best. A
  lot of EPA is down-and-distance luck the features can't see.
- **The every-game assumption fails half the time.** In about half of all past
  snapshots the player missed at least one remaining team game. Season totals
  therefore run high, and their 80% intervals cover only 65–88%.
- **Survivorship.** A snapshot whose player never played again has no target, so it's
  left out. The per-game numbers describe players who kept playing.
- **"Games played" means games with a touch.** A receiver who played but drew no
  target isn't counted as having played that game.
- **No context features:** no opponent strength, no depth chart, no injury reports.

## 2. Award races

**What it predicts.** The probability each candidate wins AP Most Valuable Player,
Offensive Player of the Year or Offensive Rookie of the Year. Each race's
probabilities sum to 100%.

**Labels.** The 36 winners from 2014–2025, stored as a dbt seed with a source URL per
row and a second URL that confirms it. Each winner's `player_id` comes from that
season's roster; two names were shared with a defensive back in the same season and
were resolved by position and team. Only the winner is known — no reachable source had
full voting results for all three awards — so the model can't tell a landslide from a
near miss.

**Candidates.** One row per player, season and award, for players with a real season:
200 dropbacks for a QB, 150 touches for an RB, 70 targets for a WR/TE (rookies: 150,
100, 50). The rookie award only considers players whose roster `rookie_year` equals the
season. Every past winner clears these bars.

**MVP is a quarterback-only race.** Every MVP from 2014 to 2025 was a quarterback, so
the data hold no example of anyone else winning and can't estimate how likely it is.
The first version still let every position in, with a QB flag as a feature. That
gave Jaxon Smith-Njigba 8.9% of the 2026 race: Smith-Njigba's EPA, yards and TD z-scores (3.96,
3.51, 3.97 against other receivers) were beyond any winner's in the training data,
and because production is standardized *within* position, the best receiver by a wide
margin scored like the best quarterback by a wide margin. The QB flag was the only thing
holding that score back, and with no non-QB winners to pin it down its size was set by the
penalty strength. Limiting the field to quarterbacks makes the assumption explicit
instead of leaving it to a coefficient. The cost: a non-QB gets exactly 0%, though one
could win. OPOY and the rookie award keep every position.

**Inputs.** Kept to at most seven, because there are only 12 winners per award:
- EPA, yards and TDs, each standardized within its season and position group
- team win percentage from the schedule
- for OPOY and the rookie award, whether the player is a QB or an RB (WR/TE is the baseline)
- for MVP and OPOY, whether the player is a rookie

Standardizing within season and position group matters for two reasons: a QB's 4,500
yards and an RB's 2,000 aren't comparable raw numbers, and the season grew from 16 to
17 games in 2021, which inflates every raw total after that.

**Why logistic regression, then normalized.** Logistic regression gives each candidate
a probability from a few interpretable weights, and its penalty is the main defense
against overfitting 12 data points. It treats candidates independently, though, so
the raw probabilities in a season don't sum to 1; dividing by their sum turns each race
into a proper distribution over its field.

**How leakage is prevented.** Each season is scored by a model fitted on the other 11,
and the penalty strength is picked by the same leave-one-season-out procedure inside
those 11. For races in progress, the projected totals come from projection models
trained only on earlier seasons, and the award model is the one that never saw that
season's winner.

**Results.**

Final-season stats, leave one season out (12 races per award). The baseline ranks
candidates by total EPA.

| Award | Winner ranked 1st | EPA ranking | Winner in top 3 | EPA ranking | Log loss | EPA baseline |
|---|---|---|---|---|---|---|
| MVP | 6 / 12 | 6 / 12 | 11 / 12 | 9 / 12 | 1.327 | 1.428 |
| OPOY | 7 / 12 | 2 / 12 | 12 / 12 | 2 / 12 | 1.489 | 4.108 |
| OROY | 2 / 12 | 6 / 12 | 11 / 12 | 8 / 12 | 1.487 | 2.243 |

Log loss is the average of −log(probability given to the actual winner); guessing
uniformly across the field would score 3.57 for MVP (about 36 quarterbacks), 5.04 for
OPOY and 3.23 for the rookie award.

The quarterback-only MVP field was rerun once against the same data (before the lateral
fix); the old field's results are kept here for comparison:

| MVP, leave one season out | Winner ranked 1st | Top 3 | Log loss | EPA baseline | Non-QB share |
|---|---|---|---|---|---|
| All positions, QB flag (v1) | 6 / 12 | 11 / 12 | 1.405 | 1.510 | 3.5% average |
| Quarterbacks only (v2) | 6 / 12 | 11 / 12 | 1.334 | 1.428 | 0% |

Every winner's rank is unchanged except 2023's (8th to 7th). The lower log loss is
partly mechanical: probability that went to non-QBs, who never won, now goes to
quarterbacks. Week-15 log loss moved from 1.660 to 1.549 and week-6 top-1 from 2 to 3
of 10; other week-*k* counts are unchanged. The EPA baseline improves too, because it
is scored on the same quarterback field.

From week-*k* snapshots (2016–2025, 10 races per award), winner ranked 1st / in the
top 3:

| Award | Week 6 | Week 9 | Week 12 | Week 15 |
|---|---|---|---|---|
| MVP | 3 / 5 | 3 / 7 | 4 / 9 | 7 / 9 |
| OPOY | 1 / 6 | 3 / 9 | 3 / 8 | 6 / 9 |
| OROY | 1 / 6 | 2 / 7 | 3 / 9 | 4 / 10 |

**Weaknesses.**
- **Tiny sample.** 12 winners per award; one race changes every percentage.
- **It loses the rookie race's top spot to a plain EPA ranking** — 2 of 12 against 6
  of 12 — though it puts the winner in its top 3 more often (11 against 8).
- **Voters weigh things it can't see**: narrative and team storylines. The convention
  that MVP goes to a quarterback is built in as the field definition.
- **Known miss: Lamar Jackson, 2023.** With 2023 held out the model gave Jackson 0.6%
  (7th of 36 quarterbacks) and from week 15, 0.1% (8th). The feature values explain it:
  45 EPA (9th, z = 0.77), 4,499 yards (6th, z = 1.08) and 29 TDs (tied 8th,
  z = 0.77), against Baltimore's 13–4 record, the best in the field (0.765). The model
  puts more weight on production than on team record, and Josh Allen (z 1.90 / 1.37 /
  2.25), Dak Prescott and Brock Purdy all out-produced Jackson.
- **Winners only, no vote shares**, as above.
- **The penalty choice hit the top of its search grid in 2 of 36 folds** (both OPOY), so a
  slightly weaker penalty might fit better. The grid wasn't widened after seeing
  held-out results, to avoid tuning to them.

## 3. Interview questions

**1. How do you know there's no leakage?**
Three layers. Features for week *k* only read weeks ≤ *k*, and a test proves it by
deleting every later game and checking the features don't move — I confirmed that test
fails when I inject a one-week leak. Every tuning choice (ridge penalty, baseline
shrinkage, interval width) is made by season-split cross-validation inside the training
seasons. And the backtest is strictly forward: season *S* is predicted by a model that
only saw seasons before *S*.

**2. Your model loses to a baseline on two targets. Why ship it?**
Because it wins on seven of nine and ties on the other two — the QB and RB EPA gaps are
0.004 and 0.006 MAE. Shrunk pace is a strong baseline, and EPA per game is mostly noise
that no feature set here explains (R² ≤ 0.19). I report the loss rather than tune it
away.

**3. Why ridge and not gradient boosting?**
The features are few and highly correlated, the target is noisy, and the model retrains
weekly. Ridge handles collinearity, is stable season to season, and its coefficients
are readable. A boosted model would be the next experiment, judged against the same
forward backtest and the same baselines.

**4. What does an 80% interval mean here, and is it honest?**
It's built from the model's out-of-sample errors on training seasons, separately by how
many games are left. On held-out seasons the per-game intervals contain 76–82% of
outcomes. The season-total intervals don't hold up (65–88%), because they inherit the
assumption that the player plays every remaining game.

**5. Why leave-one-season-out for awards but forward-only for projections?**
Projections have tens of thousands of snapshots, so a strict forward split still leaves
plenty of training data and mirrors how the model is used. Awards have 12 winners per
award; forward-only would leave the early seasons almost nothing to learn from. The
cost is real: scoring 2016 with a model that saw 2017–2025 assumes voters' preferences
don't drift, and later winners do inform earlier races. The in-progress backtest is
the stricter check, since its projections only ever saw earlier seasons.

**6. Why normalize the probabilities?**
Logistic regression scores each candidate independently, so a season's raw
probabilities can sum to anything. Exactly one player wins each award, so dividing by
the sum makes each race a proper distribution. Log loss is then measured on the
probability given to the actual winner.

**7. How did you get the labels, and how do you know they're right?**
Each winner came from Wikipedia's per-award list and was checked against that season's
Wikipedia article; all 36 agreed, and MVP matched a third list. Pro-Football-Reference
and FootballDB blocked automated access, so the second source isn't a different
publisher — that's a stated limitation. Each `player_id` came from the season's roster,
and two shared names were resolved by position and team.

**8. What was the hardest bug?**
The award results changed between two runs on identical data. A traded player with
equal games for two teams was assigned whichever team came first in Snowflake's
result, and Snowflake doesn't guarantee row order — 22 of 26 such players flipped,
which moved OPOY log loss from 1.498 to 1.468. Ties now go to the team the player
finished with, and a test shuffles the input to prove the result doesn't change.

**9. How does a rerun avoid duplicating predictions?**
Each run replaces the snapshot for its season and as-of week, whatever model version
wrote the old rows. Rows go to temporary tables first — `write_pandas` issues DDL, and
DDL in Snowflake commits any open transaction — then one transaction deletes the week's
old rows from all six tables and inserts the new ones, so a failure keeps the old
snapshot whole. The key used to include the model version; when the award model moved
to v2, the next run added v2 rows beside v1's for the same week instead of replacing
them (347 v1 and 223 v2 award rows for 2026 week 15). Tests on a SQLite-backed fake
check both cases: a new version replaces the week and leaves other weeks alone, and a
failure on the second table's insert leaves every table's old rows in place.

**10. What would you improve first?**
An availability model, since the every-game assumption is the biggest source of error
in season totals. Then vote shares for the award labels if a licensed source were
available, because winners-only labels throw away most of the information in a race.
After that, write-audit-publish for the dbt layer. The ingest is already staged and
swapped per table; the remaining gap is that the four swaps aren't one transaction.
