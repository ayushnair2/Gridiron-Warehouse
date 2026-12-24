# Projection and award models

Two models sit on top of the warehouse: one projects each skill player's rest of
season, the other estimates who wins the AP awards. Both read the `ANALYTICS` marts,
are retrained on every weekly run, and publish to `NFL_ANALYTICS.PREDICTIONS`. All
numbers below are measured held-out results on the data as of December 24, 2026, from
1999 through week 15 of 2026.

The current versions are `proj-ridge-v2` and `award-logit-v3`. Both came with the
extension of the data from 2014 back to 1999. Their specification was committed before
either was run, and the comparison with the previous versions was run once:
[model-spec-v3.md](model-spec-v3.md).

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

**Training window.** Each model trains on every earlier season since 1999. Training on
only the last 5 or 10 seasons was tried on validation seasons 2009–2015, before the test
seasons: relative to using every season, the average error was 0.998 for the last 5 and
1.001 for the last 10. The rule set in advance gave ties within 0.002 to the longer
window, so every season is used.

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
| QB | EPA/game | **3.596** | 4.223 | 3.609 | 0.202 | 0.827 |
| QB | TDs/game | **0.558** | 0.633 | 0.570 | 0.203 | 0.755 |
| QB | yards/game | **48.0** | 54.4 | 48.9 | 0.242 | 0.779 |
| RB | EPA/game | **1.261** | 1.554 | 1.271 | 0.050 | 0.830 |
| RB | TDs/game | **0.286** | 0.328 | 0.300 | 0.166 | 0.799 |
| RB | yards/game | **20.3** | 21.3 | 20.9 | 0.402 | 0.825 |
| WR/TE | EPA/game | **1.338** | 1.672 | 1.378 | 0.109 | 0.818 |
| WR/TE | TDs/game | **0.212** | 0.255 | 0.224 | 0.115 | 0.785 |
| WR/TE | yards/game | **15.1** | 16.6 | 15.9 | 0.391 | 0.781 |

*Pace* is the player's per-game rate so far. *Shrunk pace* pulls that rate toward the
position average, more strongly the fewer games the player has played — a hard baseline,
because it's what a careful analyst would do by hand.

Ridge beats both baselines on all nine. On QB and RB EPA its lead over shrunk pace is
only 0.013 and 0.009 — close to a tie. Across individual seasons it beats pace 89 times
out of 90 and shrunk pace 72 times out of 90, but only 6 times out of 10 for each QB
target and for RB EPA.

The 80% intervals are built from the model's own out-of-sample misses in training
seasons, separately for players with 1–3, 4–7 and 8+ team games left. They contain
75–83% of held-out outcomes.

**What the longer history changed.** On the same 101,526 test rows (each a snapshot and
target), 8 of the 9 errors fell from the previous version's, by at most 1.5%. QB yards
didn't: 48.04 against 48.02, and 47.92 when the same model trains from 2014 only. The QB
touchdown and yardage intervals also hold less often than before, 75% and 78% against
79% and 80%, probably because passing volume before 2010 was lower and steadier.

**Weaknesses.**
- **EPA per game is mostly unpredictable.** R² is 0.050 for RBs and 0.202 at best. A
  lot of EPA is down-and-distance luck the features can't see.
- **The every-game assumption fails half the time.** In about half of all past
  snapshots the player missed at least one remaining team game. Season totals
  therefore run high, and their 80% intervals cover 65–89%: 65–75% for yards, 71–81% for
  touchdowns, 87–89% for EPA.
- **Old seasons are on a slightly different scale.** EPA is more spread out in 1999–2000
  (standard deviation 1.39 and 1.35 a play, against 1.11–1.25 later) and is used
  uncorrected. A window per position is worth testing: on 2009–2015 the last five seasons
  gave a 2.7% lower error on QB yards and a 1.5% higher one on RB yards.
- **Survivorship.** A snapshot whose player never played again has no target, so it's
  left out. The per-game numbers describe players who kept playing.
- **"Games played" means games with a touch.** A receiver who played but drew no
  target isn't counted as having played that game.
- **No context features:** no opponent strength, no depth chart, no injury reports.

## 2. Award races

**What it predicts.** The probability each candidate wins AP Most Valuable Player,
Offensive Player of the Year or Offensive Rookie of the Year. Each race's
probabilities sum to 100%.

**Labels.** The 82 winner rows from 1999–2025: 27 seasons of three awards, plus a second
row for the 2003 MVP, which Peyton Manning and Steve McNair shared. They are stored as a
dbt seed with a source URL per row and a second URL it was checked against. Each
winner's `player_id` comes from that season's roster; four names were shared with
another player in the same season and were resolved by position and team, and two
winners were on the roster under another form of their name. Only the winner is known —
no reachable source had full voting results for all three awards — so the model can't
tell a landslide from a near miss. A shared award labels both winners; that season's log
loss is the mean over the two, and its rank the better one.

**Candidates.** One row per player, season and award, for players with a real season:
200 dropbacks for a QB, 150 touches for an RB, 70 targets for a WR/TE (rookies: 150,
100, 50). The rookie award only considers players whose rookie year equals the season,
from the roster or, where that is missing (as in every 1999–2001 roster), from nflverse's
players table. Every past winner clears these bars.

**The MVP field is every position.** The previous version (`award-logit-v2`) scored only
quarterbacks. Every MVP from 2014 to 2025 was one, so the data held no example of anyone
else winning, and the size of a quarterback flag would have been set by the penalty
strength instead of evidence. Leaving the others out made that assumption explicit, at
the cost of giving them exactly 0%. The seasons back to 1999 include four running backs
who won (Marshall Faulk 2000, Shaun Alexander 2005, LaDainian Tomlinson 2006, Adrian
Peterson 2012) against 24 quarterbacks, so the flag can now be estimated.

What the data still can't say is how voters treat a receiver, because none has won. The
model has one flag, quarterback or not, so it treats receivers like running backs. And
because production is standardized *within* position, a receiver far ahead of other
receivers scores like a quarterback far ahead of other quarterbacks, less the flag. With
each season held out, the best receiver got as much as 18% (Cooper Kupp, 2021) and 17%
(Puka Nacua, 2025), and non-quarterbacks together averaged 14% of a race that a
quarterback won every time. In 2026, Jaxon Smith-Njigba's projected EPA, yards and TDs
are 3.95, 3.49 and 3.98 standard deviations above the average receiver in the field,
which gives Smith-Njigba 24.1%, second to Brock Purdy's 39.2%. Read that as "a season
this far ahead would win about this often if voters treated receivers like running
backs".

**Inputs.** Kept to at most seven, because there is only one winner a season:
- EPA, yards and TDs, each standardized within its season and position group
- team win percentage from the schedule
- whether the player is a QB; for OPOY and the rookie award also whether an RB (WR/TE is
  the baseline)
- for MVP and OPOY, whether the player is a rookie

Standardizing within season and position group matters for two reasons: a QB's 4,500
yards and an RB's 2,000 aren't comparable raw numbers, and the league changes: passing
volume grew, and the season went from 16 to 17 games in 2021, which inflates every raw
total after that.

**Why logistic regression, then normalized.** Logistic regression gives each candidate a
probability from a few interpretable weights, and its penalty is the main defense
against overfitting 27 winners. It treats candidates independently, though, so the raw
probabilities in a season don't sum to 1; dividing by their sum turns each race into a
proper distribution over its field.

**How leakage is prevented.** Each season is scored by a model fitted on the other 26,
and the penalty strength is picked by the same leave-one-season-out procedure inside
those 26. Only 2014–2025 are scored, the seasons the previous version was reported on;
earlier ones are training data. For races in progress, the projected totals come from
projection models trained only on earlier seasons, and the award model is the one that
never saw that season's winner.

**Results.**

Final-season stats, leave one season out (12 races per award). The baseline ranks
candidates by total EPA.

| Award | Winner ranked 1st | EPA ranking | Winner in top 3 | EPA ranking | Log loss | EPA baseline |
|---|---|---|---|---|---|---|
| MVP | 8 / 12 | 6 / 12 | 11 / 12 | 9 / 12 | 1.308 | 1.473 |
| OPOY | 4 / 12 | 2 / 12 | 11 / 12 | 2 / 12 | 1.303 | 4.097 |
| OROY | 6 / 12 | 6 / 12 | 10 / 12 | 8 / 12 | 1.367 | 2.192 |

Log loss is the average of −log(probability given to the actual winner); guessing
uniformly across the field would score 5.04 for MVP and OPOY (about 154 candidates) and
3.23 for the rookie award (about 25).

Against the previous version on the same 12 races:

| Award | Log loss v2 | v3 | Ranked 1st v2 | v3 | Top 3 v2 | v3 | Races v3 is better |
|---|---|---|---|---|---|---|---|
| MVP | 1.327 | **1.308** | 6 | 8 | 11 | 11 | 4 of 12 |
| OPOY | 1.489 | **1.303** | 7 | 4 | 12 | 11 | 6 of 12 |
| OROY | 1.487 | **1.367** | 2 | 6 | 11 | 10 | 7 of 12 |

The mean is lower on all three awards, but for two of them that is one race:
- **MVP:** 2023 (Lamar Jackson) goes from 5.23 to 3.98. Without it v3 averages 1.07
  against v2's 0.97, because an open field takes probability from the quarterbacks who won
  every one of these races.
- **OPOY:** 2016 (Matt Ryan) goes from 5.38 to 2.11. Without it v3 averages 1.23 against
  1.13, and it ranks the winner first less often.
- **OROY** is the clearest improvement, better in 7 races.

Twelve races can't separate the two versions with confidence. v3 is used because every
position belongs in the MVP field, not because it is proven better.

From week-*k* snapshots (2016–2025, 10 races per award), winner ranked 1st / in the
top 3:

| Award | Week 6 | Week 9 | Week 12 | Week 15 | EPA ranking, week 15 |
|---|---|---|---|---|---|
| MVP | 3 / 5 | 3 / 7 | 5 / 9 | 7 / 9 | 7 / 8 |
| OPOY | 1 / 3 | 1 / 8 | 2 / 8 | 6 / 9 | 2 / 2 |
| OROY | 3 / 6 | 3 / 7 | 3 / 8 | 4 / 10 | 6 / 8 |

**Weaknesses.**
- **Tiny sample.** 27 winners per award to learn from, 28 for MVP, and 12 races to score;
  one race changes every percentage.
- **A receiver's MVP estimate has no precedent behind it**, as above.
- **It doesn't beat a plain EPA ranking for the rookie race's top spot**: 6 of 12 each on
  final stats, and 4 of 10 against 6 from week 15. It puts the winner in its top 3 more
  often (10 of 12 against 8).
- **It assumes voters haven't changed since 1999.** No receiver won OPOY from 1999 to
  2013; four of the twelve winners since are receivers. Older races may be teaching the
  model preferences that no longer hold.
- **Voters weigh things it can't see**: narrative and team storylines.
- **Known miss: Lamar Jackson, 2023.** With 2023 held out the model gave Jackson 1.9%
  (9th of 157 candidates, 7th among quarterbacks), and ranked Jackson 13th from week 15.
  The feature values explain it: among quarterbacks, 45 EPA (9th, z = 0.77), 4,499 yards
  (6th, z = 1.08) and 29 TDs (tied 7th, z = 0.77), against Baltimore's 13–4 record, the
  best in the field (0.765). The model puts more weight on production than on team record,
  and Josh Allen (z 1.90 / 1.37 / 2.25), Dak Prescott and Brock Purdy all had more EPA and
  touchdowns.
- **Winners only, no vote shares**, as above.
- **The penalty choice hit the top of its search grid in 24 of 36 folds**, every OPOY and
  rookie fold, so a weaker penalty might fit better. The grid was fixed in the
  specification and wasn't widened after seeing held-out results, to avoid tuning to them.

## 3. Interview questions

**1. How do you know there's no leakage?**
Three layers. Features for week *k* only read weeks ≤ *k*, and a test proves it by
deleting every later game and checking the features don't move — I confirmed that test
fails when I inject a one-week leak. Every tuning choice (ridge penalty, baseline
shrinkage, interval width) is made by season-split cross-validation inside the training
seasons. And the backtest is strictly forward: season *S* is predicted by a model that
only saw seasons before *S*.

**2. How much better than a simple baseline is it?**
A little. It beats shrunk pace on all nine targets, but on QB and RB EPA by only 0.013 and
0.009 MAE, and in 6 test seasons out of 10. Shrunk pace is a strong baseline, and EPA per
game is mostly noise that no feature set here explains (R² ≤ 0.20). The previous version,
trained from 2014, lost to it on both, by 0.004 and 0.006, and I reported that too.

**3. Why ridge and not gradient boosting?**
The features are few and highly correlated, the target is noisy, and the model retrains
weekly. Ridge handles collinearity, is stable season to season, and its coefficients
are readable. A boosted model would be the next experiment, judged against the same
forward backtest and the same baselines.

**4. What does an 80% interval mean here, and is it honest?**
It's built from the model's out-of-sample errors on training seasons, separately by how
many games are left. On held-out seasons the per-game intervals contain 75–83% of
outcomes. The season-total intervals don't hold up (65–89%, and 65–75% for yards),
because they inherit the assumption that the player plays every remaining game.

**5. Why leave-one-season-out for awards but forward-only for projections?**
Projections have tens of thousands of snapshots, so a strict forward split still leaves
plenty of training data and mirrors how the model is used. Awards have one winner a
season; forward-only would give the first scored season 15 winners per award to learn
from instead of 26. The cost is real: scoring 2016 with a model that saw 2017–2025
assumes voters' preferences don't drift, and later winners do inform earlier races. The
in-progress backtest is the stricter check, since its projections only ever saw earlier
seasons.

**6. Why normalize the probabilities?**
Logistic regression scores each candidate independently, so a season's raw
probabilities can sum to anything. Exactly one player wins each award, so dividing by
the sum makes each race a proper distribution. Log loss is then measured on the
probability given to the actual winner.

**7. How did you get the labels, and how do you know they're right?**
Each winner came from Wikipedia's per-award list and was checked against a second page:
that season's Wikipedia article for 2014–2025, and an ESPN, Yahoo Sports or Fox Sports
list for 1999–2013. Pro-Football-Reference and FootballDB blocked automated access, so for
the later seasons the second source isn't a different publisher — that's a stated
limitation. Each `player_id` came from the season's roster, and four shared names were
resolved by position and team.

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
After that, write-audit-publish for the dbt layer: the ingest already checks its data in
staging tables and publishes in one transaction, but a mart whose own test fails has
already been rebuilt.
