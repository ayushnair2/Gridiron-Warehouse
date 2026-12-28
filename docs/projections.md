# Projection and award models

Four kinds of model sit on top of the warehouse. This page covers the first two in full and sums up
the other two, whose results are in their specifications.

| Model | Version | Where |
|---|---|---|
| Rest-of-season player projections, with expected games | `proj-ridge-v3` | [section 1](#1-rest-of-season-player-projections) |
| Offensive awards: MVP, Offensive Player, Offensive Rookie | `award-logit-v4` | [section 2](#2-award-races) |
| Defensive awards: Defensive Player, Defensive Rookie | `award-defence-v1` | [section 3](#3-defensive-awards-and-games), [full results](model-spec-defence-v1.md) |
| Chance of winning a game | `game-logit-v1` | [section 3](#3-defensive-awards-and-games), [full results](model-spec-games-v1.md) |

All read the `ANALYTICS` marts, are retrained on every weekly run, and publish to
`NFL_ANALYTICS.PREDICTIONS`. The numbers are held-out results on data from 1999 through week 15 of
2026, measured on December 24 and 27, 2026. Rebuilding everything in DuckDB on December 28 gave the same
results.

`proj-ridge-v3` keeps v2's per-game model and lets season totals allow for missed games
([model-spec-games-played-v1.md](model-spec-games-played-v1.md)). The data went back from 2014 to 1999 with `proj-ridge-v2` and `award-logit-v3`; v4 then changed the MVP
field and the penalty range. Each specification since then was committed before its one comparison run:
[model-spec-v3.md](model-spec-v3.md) and [model-spec-v4.md](model-spec-v4.md).

### How far to trust these numbers

Writing the rules first and running once stops one kind of luck: trying many settings and keeping the
best. It doesn't stop another. **Every version was scored on the same seasons**, 2014–2025 for the
offensive awards (v1 to v4) and 2016–2025 for the projections (v1 to v3), and each new version was
designed after seeing how the last one did there. So 8 of 12 for MVP is a *development score*. The
clean test is a season nobody has seen, and 2026 is the first; its result is likely to be worse. The
defensive awards and the game model have had one version and one run each.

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

**From per-game to season totals.** Projected total = stats to date + projected per-game
rate × the games the player is **expected to play**. Until `proj-ridge-v3` it was × every game the
team had left.

*Expected games* come from one logistic regression per position group, in which each remaining
team game is one trial, played or missed. It uses games missed in a row up to the snapshot (1, 2,
or 3 and more), the share of team games played so far and last season, the week, the games
left, and the player's role (volume per game and EPA per play). It was chosen over a plain table
and a smaller model on 2009–2015, before the test seasons.

*The 80% range of a total* replays past players of the same position with a similar number of
games left and a similar expected share: each supplies the share of games it went on to play
and how far its per-game projection missed. Applying both to this player gives one possible total
per past player, and the range is the narrowest one holding 80% of them.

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

**Season totals, before and after allowing for missed games** (2016–2025; before = every remaining
game is played). Both use the same 38,307 snapshots, including the 4,465 whose player never
played again, which the tests published before `proj-ridge-v3` left out. Bold = better than before.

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

- **It lost on touchdown ranges for RBs and WR/TEs**, which held 80% before and 83–84% now,
  though they are narrower.
- **For quarterbacks who played again, yards were predicted better in only 4 of 10 seasons**,
  though the ten-season average fell. On all rows, all nine pairs are better in all 10 seasons.
- MAE falls for all nine, and coverage gets closer to 80% for seven. It now runs from 79% to
  84%, against 54% to 90%.
- Yardage ranges are 4–32% wider, because a missed game costs more yards than the old range allowed.
- On only the snapshots whose player played again, the old test's rows, old coverage was 65–89%
  (as published) and is now 75–82%. The same two touchdown ranges get further from 80%.

Expected games miss by 1.41–1.51 on average, against 1.74–2.10 for assuming every game and
1.69–2.10 for a constant share per position. All tables are in the specification.

**What the longer history changed.** On the same 101,526 test rows (each a snapshot and
target), 8 of the 9 errors fell from the previous version's, by at most 1.5%. QB yards
didn't: 48.04 against 48.02, and 47.92 when the same model trains from 2014 only. The QB
touchdown and yardage intervals also hold less often than before, 75% and 78% against
79% and 80%, probably because passing volume before 2010 was lower and steadier.

**Weaknesses.**
- **EPA per game is mostly unpredictable.** R² is 0.050 for RBs and 0.202 at best. A
  lot of EPA is down-and-distance luck the features can't see.
- **Games played are judged from past absences only.** Nothing says why a player is out. One on
  injured reserve and one due back next week look the same after three missed games, so the first
  is expected to play too much and the second too little. An injury the week after a snapshot is
  only an average risk.
- **Some yardage ranges start under the current total.** In week 15 of 2026, 41 of 298 begin more
  than 10 yards below what the player already has: the replayed misses allow a per-game rate below
  zero, which hardly happens in reality. Touchdown ranges stop at the touchdowns already scored.
- **Quarterback totals now run a little low**, by 28 yards and 0.5 touchdowns on average.
- **Old seasons are on a slightly different scale.** EPA is more spread out in 1999–2000
  (standard deviation 1.39 and 1.35 a play, against 1.11–1.25 later) and is used
  uncorrected. A window per position is worth testing: on 2009–2015 the last five seasons
  gave a 2.7% lower error on QB yards and a 1.5% higher one on RB yards.
- **Survivorship, per game only.** A snapshot whose player never played again (10–16% of them)
  has no per-game target, so the per-game numbers describe players who kept playing. The
  season-total results include those players.
- **The award models still assume every game is played**, so a player's projected total there is
  higher than on the projections page. Their published backtests depend on it, and changing it needs
  its own specification and test. Their in-progress backtest also leaves out players who never
  played again.
- **"Games played" means games with a touch.** A receiver who played but drew no
  target isn't counted as having played that game.
- **No context features:** no opponent strength, no depth chart, no injury reports.

## 2. Award races

This section covers the offensive awards; the defensive ones are in [section 3](#3-defensive-awards-and-games).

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

**MVP candidates are quarterbacks and running backs.** They are the only positions that
have won since 1999: 24 and 4 winner rows (Marshall Faulk 2000, Shaun Alexander 2005,
LaDainian Tomlinson 2006, Adrian Peterson 2012). The field has changed twice. v2 had only
2014–2025, when every MVP was a quarterback, and scored quarterbacks alone. v3 added the
seasons back to 1999 and let every position in, but no receiver has won, so it treated
receivers like running backs and gave Jaxon Smith-Njigba 24% of the 2026 race. v4 leaves
out the positions with no winner to learn from. The cost is that a receiver gets no
estimate, though one could win. OPOY and the rookie award keep every position.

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

**How leakage is prevented.** Each season is scored by a model fitted on the other 26, later seasons
included, so it never sees the race it scores but does see how voters behaved afterwards. The penalty
strength is picked by the same leave-one-season-out procedure inside those 26. Only 2014–2025 are
scored, the seasons the previous version was reported on; earlier ones are training data. For races in progress, the projected totals come from
projection models trained only on earlier seasons, and the award model is the one that
never saw that season's winner.

**Results.**

Final-season stats, leave one season out (12 races per award). The baseline ranks
candidates by total EPA.

| Award | Winner ranked 1st | EPA ranking | Winner in top 3 | EPA ranking | Log loss | EPA baseline |
|---|---|---|---|---|---|---|
| MVP | 8 / 12 | 6 / 12 | 11 / 12 | 9 / 12 | 1.258 | 1.420 |
| OPOY | 4 / 12 | 2 / 12 | 11 / 12 | 2 / 12 | 1.288 | 4.097 |
| OROY | 6 / 12 | 6 / 12 | 10 / 12 | 8 / 12 | 1.366 | 2.192 |

Log loss is the average of −log(probability given to the actual winner); guessing
uniformly across the field would score 4.33 for MVP (about 76 candidates), 5.04 for OPOY
(154) and 3.23 for the rookie award (25).

Every version on the same 12 races:

| Award | Log loss v2 | v3 | v4 | Ranked 1st v2 | v3 | v4 | Races v4 beats v2 |
|---|---|---|---|---|---|---|---|
| MVP | 1.327 | 1.308 | **1.258** | 6 | 8 | 8 | 4 of 12 |
| OPOY | 1.489 | 1.303 | **1.288** | 7 | 4 | 4 | 6 of 12 |
| OROY | 1.487 | 1.367 | **1.366** | 2 | 6 | 6 | 7 of 12 |

v4 has the lowest mean on all three, but against v2 two of the gains are one race:
- **MVP:** without 2023 (Lamar Jackson), v4 averages 1.02 against v2's 0.97.
- **OPOY:** without 2016 (Matt Ryan), v4 averages 1.22 against 1.13, and it ranks the winner
  first in 4 races instead of 7.
- **OROY** still wins without its best race, 1.40 against 1.45, but not without its best two.

Against v3, v4's MVP model is better in 8 of 12 races, but only because it spreads
probability over half as many candidates. With receivers dropped from v3's estimates and
the rest rescaled, v3 scores 1.198, better than v4. v4 is used because of its field rule,
not because it fits better. Twelve races can't separate the versions with confidence.

From week-*k* snapshots (2016–2025, 10 races per award), winner ranked 1st / in the
top 3:

| Award | Week 6 | Week 9 | Week 12 | Week 15 | EPA ranking, week 15 |
|---|---|---|---|---|---|
| MVP | 2 / 5 | 3 / 6 | 5 / 8 | 6 / 9 | 7 / 8 |
| OPOY | 1 / 3 | 1 / 8 | 3 / 8 | 6 / 9 | 2 / 2 |
| OROY | 3 / 6 | 2 / 7 | 3 / 8 | 4 / 9 | 6 / 8 |

Ranking by EPA picks the rookie winner more often from week 9 on, and the MVP from weeks 6 and 15.
Its first picks from weeks 6, 9, 12 and 15 were right in 3, 3, 4 and 7 of 10 for MVP, 1, 1, 1 and 2
for OPOY, and 3, 6, 7 and 6 for OROY.

The 2026 races as of week 15, to show what the output looks like (the live figures are on the site):

| Award | 1st | 2nd | 3rd |
|---|---|---|---|
| MVP | Brock Purdy 44.4% | Josh Allen 19.3% | Christian McCaffrey 10.3% |
| OPOY | Jahmyr Gibbs 38.4% | Jaxon Smith-Njigba 37.0% | Christian McCaffrey 6.3% |
| OROY | Carnell Tate 36.7% | Jonah Coleman 24.6% | Emmett Johnson 16.7% |

**Weaknesses.**
- **Tiny sample.** 27 winners per award to learn from, 28 for MVP, and 12 races to score;
  one race changes every percentage.
- **Receivers get no MVP estimate**, as above, though one could win.
- **From week 15 a plain EPA ranking picks more winners for MVP (7 of 10 against 6) and the
  rookie award (6 against 4).** On final stats the rookie award ties, 6 of 12 each; there the model
  puts the winner in its top 3 more often (10 of 12 against 8).
- **It assumes voters haven't changed since 1999.** No receiver won OPOY from 1999 to
  2013; four of the twelve winners since are receivers. Older races may be teaching the
  model preferences that no longer hold.
- **Voters weigh things it can't see**: narrative and team storylines.
- **Known miss: Lamar Jackson, 2023.** With 2023 held out the model gave Jackson 2.0%
  (8th of 78 candidates), and ranked Jackson 10th from week 15.
  The feature values explain it: among quarterbacks, 45 EPA (9th, z = 0.77), 4,499 yards
  (6th, z = 1.08) and 29 TDs (tied 7th, z = 0.77), against Baltimore's 13–4 record, the
  best in the field (0.765). The model puts more weight on production than on team record,
  and Josh Allen (z 1.90 / 1.37 / 2.25), Dak Prescott and Brock Purdy all had more EPA and
  touchdowns.
- **Winners only, no vote shares**, as above.
- **OPOY and OROY want almost no penalty.** v3's search stopped at C = 10 and every fold
  chose it. v4 searched up to 1000, and 17 of those 24 folds chose 1000. The scores barely
  moved, so searching further wouldn't matter; these two models are close to plain,
  unpenalized logistic regressions.

## 3. Defensive awards and games

**Defensive awards** use the same model on a defender's stats: sacks, interceptions, forced fumbles,
tackles, passes defended, defensive touchdowns, team record and position. **Simple rankings beat it on
most counts** ([full results](model-spec-defence-v1.md)). The *stat sum* adds up the six stats, each
standardized within season and position group.

| Award | | Model | Most sacks | Stat sum |
|---|---|---|---|---|
| DPOY | Winner ranked 1st | 2 / 12 | **5 / 12** | 2 / 12 |
| | Winner in top 3 | 4 / 12 | **7 / 12** | 2 / 12 |
| | Log loss | **3.538** | – | 4.120 |
| DROY | Winner ranked 1st | 3 / 12 | **4 / 12** | **4 / 12** |
| | Winner in top 3 | 6 / 12 | 6 / 12 | **7 / 12** |
| | Log loss | 3.045 | – | **2.670** |

**Chance of winning a game** comes from three team ratings (offence, defence, points), home field and
rest. Over 2,751 games from 2016 to 2025 it picked 63.4% of winners. **The closing betting line picked
66.5% and had the better log loss in all ten seasons**; the better record picked 61.2% and the home team
55.0% ([full results](model-spec-games-v1.md)). It gives home teams slightly too much, most of all in
close games.

## 4. Interview questions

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
outcomes. The season-total intervals used to fail (54–69% for yards once players who never
played again are counted), because they assumed the player plays every remaining game. They now
replay how much past players in the same position really played, and contain 79–84%.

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
equal games for two teams was assigned whichever team came first in the warehouse's
result (Snowflake at the time), and a database doesn't guarantee row order — 22 of 26 such players flipped,
which moved OPOY log loss from 1.498 to 1.468. Ties now go to the team the player
finished with, and a test shuffles the input to prove the result doesn't change.

**9. How does a rerun avoid duplicating predictions?**
Each run replaces the snapshot for its season and as-of week, whatever model version
wrote the old rows. Rows go to staging tables first, because creating a table is DDL and
DDL in Snowflake commits any open transaction. Then one transaction deletes the week's
old rows from every table and inserts the new ones, so a failure keeps the old
snapshot whole. (Game estimates have their own week, which runs on through the playoffs, so they are
written the same way in a second transaction.) The weekly warehouse starts empty, so earlier weeks are first
loaded back from the published release. The key used to include the model version; when the award model
moved to v2, the next run added v2 rows beside v1's for the same week instead of replacing
them (347 v1 and 223 v2 award rows for 2026 week 15). Tests on a SQLite-backed fake
check both cases: a new version replaces the week and leaves other weeks alone, and a
failure on the second table's insert leaves every table's old rows in place. When a version
publishes a new column, it is added to the existing table before the transaction, also because
DDL commits; older rows read null there.

**10. What would you improve first?**
Injury information for expected games: today's model only sees that a player has been missing,
not why. It needs a source that records when each report came out. Then vote shares for the award
labels if a licensed source were available, because winners-only labels throw away most of the
information in a race. After that, scoring the award models on 2026 and later seasons without
changing them, which is the only test that no version has been designed around.
