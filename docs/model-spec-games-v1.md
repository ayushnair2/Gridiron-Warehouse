# Game model specification: `game-logit-v1` (written before any result)

Committed before the model was run on real data. Results are appended under "Results"; any
deviation is listed there. The model estimates the chance that the home team wins a game,
using only what was known before that game's week. It never sees the betting line.

**Expectation:** the closing betting line will be better. It knows injuries, the starting
quarterbacks and the weather, and it closes days after this model runs. The useful questions
are how far behind the model is, and whether it beats simple rules.

## Data

Checked before writing this, on inputs only:

- 7,548 games, 1999-2026, regular season and playoffs. Offence per team and game exists for
  all but three played games (1999-2000); those count in the points ratings only.
- `result` is home minus away points. **`spread_line` is positive when the home team is
  favoured** (mean result +6.0 when positive, -4.4 otherwise). It exists for every played game.
- Moneylines are missing for 1999-2005 and for part of 2006-2009. In the test seasons one game
  has none (2017). They agree with the spread on the favourite in 99.6% of games.
- Schedules keep old team codes (OAK, SD, STL); they are mapped to the current franchise.
- 103 games were at a neutral site. Ten games in the test seasons were ties.

## Team strength

Three ratings per team: offence, defence (both in EPA per play) and points. One method makes
them all. For every team in every game of this season **before the week being predicted**:

    value = league average + offence(team) - defence(opponent) + error

- For EPA, `value` is the team's EPA per play. For points, it is points scored, and the points
  rating is the points offence plus the points defence.
- All teams are solved together by least squares, so a rating allows for the opponents faced.
- A penalty of `K` pulls each rating toward `carry` x that team's final rating of last season,
  as if that starting point were K games of evidence. This is ridge regression around last
  season instead of around zero.
- **Week 1** has no games yet, so the rating is exactly `carry` x last season's final one.
  1999 starts every team at zero, and so does Houston in 2002.
- League average: the plain mean of the values so far. Home field is left out of the ratings,
  because it nearly balances over a season; it is a feature below.

## Win probability

A logistic regression on five features, each home minus away:

1. offence rating, 2. defence rating, 3. points rating,
4. home field: 1, or 0 at a neutral site,
5. rest days, limited to 7 either way.

Each is divided by its training standard deviation and not centred, and there is no intercept,
so two equal teams at a neutral site get exactly 50%. The usual L2 penalty with C = 1. Ties are
left out of training.

**Why not Elo?** Elo is a little simpler, but it needs the same two tuned settings and gives
one number per team. This page is about offence against defence, so an estimate that can say
which of them drives it is worth five coefficients. Elo was not tried, so this is a choice and
not a finding.

## Settings chosen inside the training seasons

`K` in 2, 4, 8, 16, 32 and `carry` in 0.25, 0.5, 0.75, 1.0, the same for all ratings. For each
test season: lowest mean log loss over leave-one-season-out folds of its training seasons. A tie
goes to the first in the order listed. Choices at the edge of the range are reported.

## Test

- Test seasons 2016-2025. Each is predicted by a model trained on 2000 up to the season before
  (1999 only starts the ratings). Within a season the coefficients stay fixed, and the ratings
  move week by week.
- A week-k game uses games from weeks before k. A Thursday game never informs that Sunday's.
- **Leakage test:** delete every result and play total from week k on; the week-k
  probabilities must not change.

**Baselines**

1. *Home team*: always the pick; its probability is the home win rate of the training seasons.
   At a neutral site this is the team listed as home.
2. *Betting line*: the closing moneylines turned into probabilities and divided by their sum,
   which removes the bookmaker's margin. Without moneylines: a logistic fit on the spread, no
   intercept, training seasons only.
3. *Better record*: a pick only. The higher share of wins this season before week k, a tie
   counting half; the home team when level or when either team has not played.

A method at exactly 50% picks the home team.

**Metrics**: log loss, Brier score and share picked right, for all games together, the
regular season, the playoffs, and each season. Tied games are left out of all of them, and
counted. Also in how many of the ten seasons the model has the lower log loss than the home
rate and the line, and more correct picks than each baseline (an equal count is not a win).

**Uncertainty**: a paired bootstrap over games, 10,000 resamples, seed 2026, for the model's
log loss minus the line's; 95% interval from the percentiles.

**Calibration**, two published tables: ten equal-sized groups by home win probability, and the
favoured team's probability in 50-60%, 60-70%, 70-80% and 80% or more, with how often it won.

## What counts

- Better or worse than the line only if the 95% interval leaves out zero. Otherwise "no clear
  difference".
- The model is published whatever the result, with its result against the line beside it. It
  is described as useful only if its log loss beats the home rate.

## Live use

- Trained on every completed season. Estimates cover the first week that still has games to
  play, and also the week after when that first week has started. Such a later week has one
  week less behind its ratings than in the test, and each row counts the earlier games that
  were still to be played.
- What drives an estimate: each feature's coefficient x value, in log-odds. They add up to
  the estimate exactly.

## Known limits, before any result

It does not know who is injured, which quarterback starts, the weather, or whether a team
rests its starters. Home field is one number from all seasons since 2000, though it may have
shrunk. Offence, defence and points overlap, so how an estimate is split between them is less
certain than the estimate.

## Results

Not run yet.
