# Walkthrough: how this project works, and why

Written so you can explain and defend every part of it. Read it with the code open: each section
names the files it describes. Numbers are from the production run of 2026-12-26 unless it says otherwise.

1. [The one-minute version](#1-the-one-minute-version)
2. [Follow one number from nflverse to a page](#2-follow-one-number-from-nflverse-to-a-page)
3. [The main design choices](#3-the-main-design-choices)
4. [Every model in plain English](#4-every-model-in-plain-english)
5. [Bugs worth telling](#5-bugs-worth-telling)
6. [What it doesn't do](#6-what-it-doesnt-do)
7. [Thirty interview questions](#7-thirty-interview-questions)

## 1. The one-minute version

Once a week, a job on GitHub Actions runs four steps in order:

| Step | What it does | Code |
|---|---|---|
| `ingest` | Python downloads nine nflverse datasets and replaces the current and previous season in Snowflake's `RAW` schema | `ingest/load_raw.py` |
| `dbt_build` | dbt builds clean tables in `ANALYTICS` and tests each one | `dbt/gridiron/` |
| `project` | Regression models train on those tables and write estimates to `PREDICTIONS` | `projections/` |
| `export` | The site's own queries are saved as parquet files and published to a GitHub Release | `snapshot/` |

The public website is a Streamlit app that reads those files. It never connects to Snowflake, so it
needs no password and costs nothing to host.

**Size:** 1.32 million plays, 2.46 million raw rows, 28 seasons, and a run of about seven minutes.

## 2. Follow one number from nflverse to a page

Take **Joe Burrow's 4,918 passing yards in 2024**.

1. **nflverse** publishes one file of plays per season. Each row is a play, with 372 columns.
   Among them: who threw it, how many yards it gained, and EPA.
2. **Ingest** downloads the file and writes it to a temporary table, `RAW.PBP__LOADING`. Row counts and
   column types are checked. Then one database transaction deletes the old season from `RAW.PBP` and
   inserts the new one. If anything fails, the transaction is undone and last week's data stays.
3. **Staging** (`stg_pbp`) is a view that keeps the 65 columns the project uses and fixes known faults
   in the source, so no later table has to know about them.
4. **The mart** `fct_player_game` adds plays up to one row per player per game. Passing, rushing and
   receiving are added up separately and then joined, because one player can do all three. The join
   must be a *full outer* join: a running back with no passes still needs a row.
5. **dbt tests** run before anything uses the table. One of them,
   `assert_season_stats_match_player_stats`, adds the season up again and compares it with nflverse's
   official player stats. If Burrow's total were wrong, the run would stop here.
6. **Export** runs the query in `dashboard/queries.py` that the site uses and writes
   `season_totals.<hash>.parquet`. The hash is made from the file's content, so an unchanged file
   keeps its name and isn't uploaded again.
7. **Publish** uploads the new files first and the list of files (`manifest.json`) last. A visitor
   sees either all of last week's data or all of this week's, never a mix.
8. **The app** downloads the manifest, checks each file against its hash, and keeps the table in
   memory for every visitor. The Player page picks out Burrow's row and prints 4,918.

## 3. The main design choices

**Why load first and transform later (ELT)?** The raw data stays in Snowflake as it came. When a rule
turns out to be wrong, the fix is a change to SQL and a rebuild, with no download.

**Why dbt?** It runs SQL files in the right order, because each file says which tables it needs, and it
tests them. `dbt build` tests each table *before* building the ones that depend on it, so bad data
stops there instead of spreading.

**Why staging and marts?** Staging fixes the source, one view per dataset. Marts answer questions, one
table per kind of row (a player's game, a team's season). A source fault is fixed in one place.

**Why write down each table's grain?** The *grain* is what one row stands for. Most wrong totals come
from joining tables of different grain and counting rows twice. Every mart has a test that its key is unique.

**Why reload two seasons a week?** nflverse corrects recent games for weeks afterwards, so appending
only new games would keep old mistakes. Reloading everything takes twelve minutes and changes almost
nothing. Two seasons is the middle ground. The cost: a correction to an older season waits for a full refresh.

**Why delete and insert, not merge?** A season is replaced whole, so a play that nflverse removed
disappears too. A merge would leave it behind. Running the load twice gives the same table, which is
what *idempotent* means.

**Why Airflow inside GitHub Actions?** Airflow states the steps and their order; GitHub Actions gives
a free machine once a week. `airflow dags test` runs the whole thing once, with no server to keep
alive. Say this plainly in an interview: it isn't a running Airflow scheduler.

**Why does the public site read files and not Snowflake?** Three reasons: no secret on a public host,
no warehouse bill per visitor, and the site stays up if Snowflake doesn't. The cost is that data is
as old as the last weekly run, which suits weekly football.

**Why ridge and logistic regression and nothing fancier?** The award models learn from 27 winners
each. With so few examples a complex model memorises them. A small one can be explained coefficient by
coefficient, and the backtests show how good it is.

**Why always a baseline?** "63% of games picked right" means nothing alone. Against 55% for always
picking the home team it is good; against 66.5% for the betting line it isn't. Every model here is
published next to the simplest thing that could replace it.

**Why write a model's specification before running it?** If you try ten versions and keep the best, its score is
partly luck. Writing the rules first and running once keeps the result honest.

**Why is "not recorded" never shown as zero?** nflverse stores 0 for stats nobody counted yet. A
page that shows 0 sacks for a player in a year without the stat tells a lie. Those zeros become
null in staging and print as a dash.

## 4. Every model in plain English

### Rest-of-season projections (`projections/train.py`)

- **Question:** how many yards, touchdowns and EPA *per game* will this player have from here on?
- **Method:** ridge regression, one per position group and stat. Ridge is ordinary regression with a
  penalty on large weights, which stops it over-reacting to noise when inputs overlap.
- **Inputs:** this season's per-game numbers, volume, games played, games left, and last season's numbers.
- **Test:** each season from 2016 to 2025, predicted by a model trained only on earlier ones.
- **Result:** better than "keeps the same pace" on all nine targets, by 5 to 20%. On EPA for quarterbacks and
  running backs it barely beats pace pulled toward the average.
- **Range:** the 80% range comes from how far past predictions missed.
- **Season totals:** they also need the number of games. That is the next model.

### Games played, and projected season totals (`projections/availability.py`)

- **Problem:** a total was "so far, plus the per-game rate times every game left". Players get hurt, so
  totals ran high, and the 80% range for a quarterback's yards held only 54.5% of the time.
- **Method:** a regression predicts the share of remaining games a player will play, mostly from recent
  absences. The range then comes from what really happened to similar past players, including those who never
  came back.
- **Result, on the same rows (2016 to 2025):**

| 80% range for season yards | Before | After | Average error before | After |
|---|---|---|---|---|
| Quarterbacks | 54.5% | 79.8% | 540 | 438 |
| Running backs | 68.8% | 83.7% | 173 | 143 |
| Receivers | 67.3% | 81.2% | 121 | 104 |

- **What it costs:** the quarterback range is a third wider, and touchdown ranges for the other two groups now hold
  a little too often (84% and 83%).
- **An honest detail:** the old published figures left out players who never played again. The new ones
  include them, and the old method is scored on the same rows, so the comparison is fair.

### Offensive awards: MVP, Offensive Player, Offensive Rookie (`projections/awards.py`)

- **Question:** which season looks most like a winning one?
- **Method:** logistic regression gives every candidate a score, and the scores in one race are scaled
  to add up to 100%.
- **Inputs:** EPA, yards and touchdowns compared with others at the position that season, the team's
  win percentage, position, and whether the player is a rookie.
- **Test:** 2014 to 2025, each season scored by a model that never saw it.
- **Result:** MVP ranked first 8 times in 12 and in the top three 11 times. Offensive Player first only 4 times,
  Offensive Rookie 6.
- **Weak point:** 27 examples, winners only. It can't tell a landslide from a close vote.

### Defensive awards (`projections/defence_awards.py`)

- **Method:** the same as the offensive ones, on sacks, interceptions, forced fumbles, tackles, passes defended,
  defensive touchdowns, team wins and position.
- **Result: ranking players by sacks picks more winners.** Sacks had the Defensive Player of the Year
  first in 5 of 12 seasons, the model in 2. For the rookie it is 4 against 3.
- **Why:** voters reward cornerbacks for passes that are never thrown their way, and no stat back to
  1999 shows that. All five cornerback winners were missed.
- **Why keep it:** its percentages are closer than those from adding the stats up (for Defensive Player), and the page says to
  use it to see who is in the race, not to pick the winner.

### Game win probability (`projections/games.py`)

- **Question:** how likely is the home team to win?
- **Method:** each team has an offence, defence and points rating, adjusted for opponents and pulled
  toward last season's figure early on. Logistic regression turns the difference, home field and
  rest into a probability.
- **Result over 2,751 games, 2016 to 2025:**

| | Picked right | Log loss (lower is better) |
|---|---|---|
| Betting line | 66.5% | 0.609 |
| **Model** | 63.4% | 0.636 |
| Better record | 61.2% | – |
| Always the home team | 55.0% | 0.689 |

- **The betting line is better, in every one of the ten seasons.** It knows about injuries, the
  starting quarterback and the weather. The model knows only results.

### Similar seasons (`fct_similar_season`)

Not a prediction. Each season is described by its stats, scaled to that year's average. The ten nearest by
straight-line distance are listed.

### Early against late season (Methods page)

An ordinary regression of a team's EPA per play after week 9 on its figure before. The slope is 0.625: about
60% of a hot start carries on, and the rest was luck. R² is 0.36, so most of the late season is
still unexplained.

## 5. Bugs worth telling

Good stories, because each has a cause that wasn't obvious and a check that now prevents it.

| What went wrong | Cause | Fix |
|---|---|---|
| Every receiver from 2003 to 2008 caught 100% of passes | Play-by-play left the receiver blank on incompletions | Another column still named the target; staging uses it for those seasons |
| The ingest was killed for using 4.4 GB | All seasons were held in memory at once | One season at a time; the peak stopped growing with history |
| A load failed on a player id | A text column that was all empty in 2016 was created as a number | Types come from the source's declared type, not from guessing |
| dbt built its tables next to the raw data | Ingest and dbt shared one setting for the schema | Two settings |
| Punt fumbles were charged to the wrong team, 226 of 227 | "Team with the ball" on a punt is the kicking team | Count a lost fumble only when that team fumbled |
| Two players became one | Play-by-play shortens names, and two people were J.Daniels | Everything joins on the player's id; names are only displayed |
| 22 players changed team between identical loads | A tie was broken by whatever row Snowflake returned first | Ties go to the team the player finished with; a test covers it |
| The weekly load would have failed every week after a good first one | nflverse changed the injury file's columns in 2025. Loading all seasons together hid it | Every season gets the same columns. Found by running the weekly load twice |
| The site used 480 MB for 140 MB of data | Freed blocks left holes that the memory allocator couldn't return | One allocator setting; the same load now stays flat |
| Sixteen visitors at once waited twice as long as they had to | Sixteen page scripts shared one Python process and spent their time passing the turn round | Three run at a time |
| The weekly job silently stopped for three weeks | GitHub switches off schedules after 60 days without a push | Switched back on; listed as a known limitation |

**The load story in full** is the best one for "tell me about a performance problem". Pages timed out in a test
with sixteen browsers. The first suspect was the code, and profiling did find waste. But the same test on a
quiet machine had no failures even before the fix: the timeouts came from the overloaded laptop. The
waste was real too, so three changes were measured one at a time. Two were kept, for 2.4 times the
throughput. The third gave the most speed but could have left the live site on old code after a push, so it was
dropped. The lesson: test the measurement before the fix.

## 6. What it doesn't do

Say these before the interviewer finds them.

- The data is weekly, not live.
- Corrections to old seasons wait for a full refresh that nothing schedules.
- `dbt build` protects tables *after* a failed test. The table that failed has already been rebuilt.
- The award models learn from winners only, and score on 12 races. One race moves the figures a lot.
- The game model doesn't know who is injured.
- 99.5% of player seasons match the official stats exactly. The rest are plays with several laterals, where
  the source names only the last player.
- There is no running Airflow scheduler.
- The free host puts the site to sleep when nobody visits.

## 7. Thirty interview questions

**The project**

1. **What does it do, in one sentence?** It turns every NFL play since 1999 into tested tables,
   predictions and a public website, refreshed weekly without anyone touching it.
2. **What was the hardest part?** Trusting old data. nflverse fills missing stats with zeros, so I had to
   measure when each stat really starts before showing any history.
3. **How do you know the numbers are right?** Season totals match nflverse's official player stats for 99.5% of player
   seasons, sacks and interceptions match Pro Football Reference game by game since 2018, and kicks add
   up to the final scores. These are tests, so a mismatch stops the run.
4. **What would you do differently?** Build into a separate schema, test there, and swap the tables in. Today a
   table that fails its own test has already replaced last week's.
5. **How did you use AI on it?** Answer this honestly, in your own words. You should be able to open any
   file and say why it is written that way.

**Pipeline and Snowflake**

6. **ELT or ETL, and why?** ELT. Raw data lands unchanged, so a wrong rule is fixed with SQL and a rebuild, not another
   download.
7. **What happens if the ingest dies halfway?** Nothing visible. Data goes to `__LOADING` tables, and one
   transaction swaps the seasons in after all the checks pass.
8. **Why can't a table be created inside that transaction?** In Snowflake, DDL such as `create table` commits
   whatever transaction is open. So all DDL happens first, and the transaction holds only deletes and inserts.
9. **What makes the load idempotent?** It replaces whole seasons. Running it twice gives the same rows.
10. **Why not load only new games?** The source corrects recent games. Appending would keep the mistakes.
11. **How does it notice a season is missing?** Before each run it compares the seasons each table should have
    with those it has, and loads the gaps. Adding a new dataset fills in its own history.
12. **How do you handle credentials?** A key pair, never a password. The key sits outside the repo and in GitHub's
    secrets. The public site has none at all.
13. **What does it cost?** An extra-small warehouse for a few minutes a week. Actions, Releases and the host are free.
14. **How would it scale to 100 times the data?** Load files through a stage with `COPY INTO`, make the big marts
    incremental by season, and cluster plays by season. At 1.3 million rows, none of that is worth it yet.

**dbt and modelling**

15. **What is the grain of `fct_player_game`?** One row per player per game, with a test that the pair is unique.
16. **Why a full outer join there?** Passing, rushing and receiving are added up separately, and a player may have only
    one of them. An inner join would drop almost everyone.
17. **Why are your staging models views and your marts tables?** Views cost nothing to store and are always current. Marts are read many
    times, so they are computed once.
18. **What do your 116 dbt tests check?** Unique keys, no nulls, valid links between tables, ranges, and 15 custom ones that
    compare totals with official stats or final scores.
19. **How do you average a rate over a season?** Never by averaging the games' rates. Divide the season's total by the season's
    total, or a two-throw game counts as much as a fifty-throw one.
20. **How do you handle teams that moved?** Facts use today's code so a franchise's history joins up. Pages show the name
    of that year, such as the St. Louis Rams.

**Models**

21. **What is EPA?** Expected points added. Before each play there is an average number of points a team goes on to score
    from there. EPA is how much the play changed it. nflverse calculates it; I don't.
22. **Why ridge rather than plain regression?** The inputs overlap: yards, EPA and volume rise together. The penalty keeps the
    weights small and stable.
23. **How do you avoid leakage?** A snapshot after week 9 may use only weeks 1 to 9 and last season. A test deletes every later game
    and checks that the inputs don't change.
24. **Why hold out whole seasons, not random rows?** One player's week 9 and week 10 rows are nearly the same. Splitting them between
    training and test would let the model copy the answer.
25. **What is log loss, and why use it?** It scores probabilities, and punishes being confident and wrong. Being right by luck at
    51% and at 99% aren't the same.
26. **Which of your models lose to something simpler?** The defensive awards lose to a ranking by sacks, and the game model loses to the betting
    line in all ten seasons. Both are stated on the site.
27. **Then why keep them?** They answer the question with stated reasons and a known error, which the baseline doesn't. The page shows the
    better method next to them.

**The site**

28. **Why Streamlit?** The whole project is Python and SQL, and the subject is the data. The price is limited control: each click reruns the
    page, and the Back button doesn't undo a filter.
29. **How does it run in 600 MB?** One shared copy of each table for all visitors, repeated text stored as codes, old seasons
    loaded only when asked for, and freed memory handed back.
30. **How do you publish new data without breaking a visitor's page?** Files are named by their content, uploaded first, and the list
    that points to them is switched last. The app checks every file against its hash and keeps the old set if one
    doesn't match.
