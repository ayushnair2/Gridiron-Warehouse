# Walkthrough: how this project works, and why

Written so you can explain and defend every part of it. Read it with the code open: each section
names the files it describes. Numbers are from late December 2026, with 2026 through week 15 or 16.

1. [The one-minute version](#1-the-one-minute-version)
2. [Follow one number from nflverse to a page](#2-follow-one-number-from-nflverse-to-a-page)
3. [The main design choices](#3-the-main-design-choices)
4. [The move from Snowflake to DuckDB](#4-the-move-from-snowflake-to-duckdb)
5. [Every model in plain English](#5-every-model-in-plain-english)
6. [Bugs worth telling](#6-bugs-worth-telling)
7. [What it doesn't do](#7-what-it-doesnt-do)
8. [Interview questions](#8-interview-questions)

## 1. The one-minute version

Once a week, a job on GitHub Actions runs four steps in order:

| Step | What it does | Code |
|---|---|---|
| `ingest` | Python downloads nine nflverse datasets, every season since 1999, into the warehouse's `RAW` schema | `ingest/load_raw.py` |
| `dbt_build` | dbt builds clean tables in `ANALYTICS` and tests each one | `dbt/gridiron/` |
| `project` | Past predictions are loaded back, then regression models train on those tables and add this week's estimates to `PREDICTIONS` | `snapshot/history.py`, `projections/` |
| `export` | The site's own queries are saved as parquet files, and up to five graphics of the week are drawn. A separate job publishes them to a GitHub Release | `snapshot/` |

The public website is a Streamlit app that reads those files. It never connects to a database, so it
needs no password and costs nothing to host.

**The warehouse** is DuckDB, a database that lives in one file on the machine doing the work. It was
Snowflake, a cloud database, until December 2026. [Section 4](#4-the-move-from-snowflake-to-duckdb) says why it
moved and how that was checked.

**Size:** 1.32 million plays, 2.47 million raw rows, 28 seasons, 23 pages. A full run takes about seven minutes
on GitHub's free machine, publishing included.

## 2. Follow one number from nflverse to a page

Take **Joe Burrow's 4,918 passing yards in 2024**.

1. **nflverse** publishes one file of plays per season. Each row is a play, with 372 columns.
   Among them: who threw it, how many yards it gained, and EPA.
2. **Ingest** downloads the file and writes it to a temporary table, `RAW.PBP__LOADING`. Row counts are
   checked, and so are the columns and types that staging reads (`ingest/columns.json`). Then one database transaction moves the rows into `RAW.PBP`. If anything
   fails, the transaction is undone and the run stops.
3. **Staging** (`stg_pbp`) is a view that keeps the 67 columns the project uses and fixes known faults
   in the source, so later tables rarely have to know about them.
4. **The mart** `fct_player_game` adds plays up to one row per player per game. Passing, rushing and
   receiving are added up separately and then joined, because one player can do all three. The join
   must be a *full outer* join: a running back with no passes still needs a row.
5. **dbt tests** run before anything uses the table. One of them,
   `assert_season_stats_match_player_stats`, adds the season up again and compares it with nflverse's
   official player stats. If Burrow's total were wrong, the run would stop here and nothing would be published.
6. **Export** runs the query in `dashboard/queries.py` that the site uses and writes
   `season_totals.<hash>.parquet`. The hash is made from the file's content, so an unchanged file
   keeps its name and isn't uploaded again.
7. **Publish** uploads the new files first and the list of files (`manifest.json`) last. A visitor
   sees either all of last week's data or all of this week's, never a mix.
8. **The app** downloads the manifest, checks each file against its hash, and keeps the table in
   memory for every visitor. The Player page picks out Burrow's row and prints 4,918.

## 3. The main design choices

**Why load first and transform later (ELT)?** The raw data is loaded as it came. When a rule turns out to
be wrong, the fix is a change to SQL and a rebuild, and the source's version is still there to compare with.

**Why dbt?** It runs SQL files in the right order, because each file says which tables it needs, and it
tests them. `dbt build` tests each table *before* building the ones that depend on it, so bad data
stops there instead of spreading.

**Why staging and marts?** Staging fixes the source, one view per dataset. Marts answer questions, one
table per kind of row (a player's game, a team's season). A source fault is fixed in one place.

**Why write down each table's grain?** The *grain* is what one row stands for. Most wrong totals come
from joining tables of different grain and counting rows twice. Every mart has a test that its key is unique.

**Why rebuild everything every week?** nflverse corrects recent games for weeks, and old seasons now and
then. Loading only new games would keep old mistakes. Loading all 28 seasons takes about two minutes, so
there is no reason to be clever. A run always starts from nothing, so it can't inherit a problem from last week.

**Why does the code still load only two seasons sometimes?** A warehouse that is kept, like the one on your
laptop, already has the old seasons. The rule is: load this season, last season, and any season a table is
missing. On an empty warehouse that means all of them. One rule covers both cases.

**Why delete and insert, not merge?** A season is replaced whole, so a play that nflverse removed
disappears too. A merge would leave it behind. Running the load twice gives the same table, which is
what *idempotent* means.

**Why Airflow inside GitHub Actions?** Airflow states the steps and their order; GitHub Actions gives
a free machine once a week. `airflow dags test` runs the whole thing once, with no server to keep
alive. Say this plainly in an interview: it isn't a running Airflow scheduler.

**Why does the public site read files and not a database?** There is no database login on a public host and no cost per
visitor, and a failed run changes nothing: the site keeps last week's files. The cost is that data is as old as the
last weekly run, which suits weekly football.

**Why carry past predictions in the release?** The warehouse is thrown away after each run, and nflverse
can give everything back except what the models said in earlier weeks. So each export publishes all the past
predictions, and the next run loads them first (`snapshot/history.py`). If they can't be read the run stops,
because going on would publish a history with weeks missing.

**Why ridge and logistic regression and nothing fancier?** The award models learn from 27 winners
each. With so few examples a complex model memorises them. A small one can be explained one weight at a
time, and the tests on past seasons show how good it is.

**Why always a baseline?** "63% of games picked right" means nothing alone. Against 55% for always
picking the home team it is good; against 66.5% for the betting line it isn't. Every model here is
published next to the simplest thing that could replace it.

**Why write a model's specification before running it?** If you try ten versions and keep the best, its score is
partly luck. Writing the rules first and running once stops that.

**But it doesn't make the award scores clean.** Versions 2, 3 and 4 of the offensive award model were all scored
on the same 2014–2025 races (so was version 1), and each was designed after seeing the last one's result. So "8 of 12"
is a *development score*: next season's result is likely to be worse. Say this before you are asked. The
defensive award model and the game model had one version and one run each.

**Why is "not recorded" never shown as zero?** nflverse stores 0 for stats nobody counted yet. A
page that shows 0 tackles for loss in 2005, when nflverse has none for anybody, tells a lie. Those zeros become
null in staging and print as a dash.

**Why count return touchdowns from the plays?** Punters and returners come from nflverse's player stats, but those
only have "special-teams touchdowns", which mix in blocked kicks and fumbles. So `fct_returner_game` counts them from the
plays, and a test checks that each punt returned for a touchdown is also charged to a punter.

**Why is passer rating computed from totals?** Averaging two games' ratings counts a 15-attempt game as much as a
40-attempt one. So the five totals (attempts, completions, yards, touchdowns, interceptions) are added up first and the NFL's formula is
applied once. Each of its four parts is held between 0 and 2.375, which is why the best possible is 158.3: four
parts at 2.375, divided by 6, times 100. It is one function in `metrics.py`, used by the season tables and the Stat Finder.

**The AI reader is built but switched off.** The live site has no key and answers by rules alone, and the reader has only been tested with
made-up replies. Google's free terms don't suit a public site anyone can open. Say that first if you are asked about it.

**Why do rules read a question first and an AI model only second?** The rules are free, instant and always give the same
answer, and each refusal says why. What they lack is vocabulary: "who piled up the most passing yardage" isn't in
their word lists. A model is good at exactly that. So it does one job, turning words into a form.

**How can an AI model be on a stats site without making numbers up?** It never gets the chance (`dashboard/ai.py` asks, `dashboard/aicheck.py` checks):

1. It gets the question and a form: position, stat, seasons, limits, team. Each field is a choice from a closed list, except a
   player's name and the numbers.
2. Plain code holds the form to the question with one rule: **every word has to be accounted for.** It takes the
   question apart one kind of phrase at a time (player, playoffs, team, seasons, numbers, position) and compares each with the form.
   Every word left over must name a stat the form uses, or be on a list of words that change nothing ("who", "piled up").
   "At home" and "rookie" are on no list, so a form that lost them is refused and the page names the word.
3. What passes becomes a `finder.Query`, the same object a Stat Finder link makes, and `finder.py` works out the answer.
4. Nothing the model wrote is shown. Even "this needs salary data" is a choice from a list, and the sentence is ours.

So the worst a wrong reply can do is ask a different valid question, and the page shows what was asked. That is also the
defence against *prompt injection*, where a question tells the model to misbehave: there is no field for misbehaviour to come out of.

**What is the price of that rule?** It refuses questions the model understood, when they use a word nobody listed. That is the
right way round: a refusal costs the visitor a rewording, a wrong answer costs them the truth.

**What can't it catch?** A choice the question leaves open: career or best season, all touchdowns or only rushing ones. Code can't say
which was meant, so "Read as" shows the choice and the Stat Finder link changes it.

**How was it tested?** The first version looked for particular mistakes, and passed my own tests. Then a reviewer that hadn't
written it got wrong answers through it with 30 questions, such as "most passing yardage at home". That is why it was rewritten around one rule, and
those questions are tests now.

**What happens when Google is slow, down or over its limit?** The visitor gets the rules' answer and one sentence. There is a
six-second limit, one try, 10 questions a visit, 200 a day for the whole site, and a question already read is remembered for everybody.

**Why did a third of the players have no page?** Every table was built from stats, and a lineman has none. Of 16,605 people on a
roster since 1999, 5,282 had no page, 1,588 of them linemen. So two tables start from the rosters instead:
`fct_roster_season` (a player's season: teams, status, games, snaps) and `dim_roster_player` (who they are and where they
were drafted). Snap counts start in 2012, so earlier games are null and the page says "not recorded". Nobody gets a grade, because
no source here has one.

**How did search learn 5,000 names without changing old answers?** More names mean more shared names: with them all in one list,
"Josh Allen" could mean a centre. So the roster names are a second list, asked only when the first finds nobody. Old and new code were
run on 3,471 questions over the same data, and every old answer stayed. That test caught a real mistake in the first version.

**How does Where They Rank avoid flattering a player?** Checking 15 stats and showing only the good ones is how you make anybody
look special. So the page limits what it may say. It groups stats that move together, skips ones that only measure use, and
always shows how many players were ranked and the minimum. Two rules are worth knowing. A total's rank counts anyone with as much,
even in fewer games, so nobody better is left out. And a tie only counts if it fits the standing. `standout.py` has all of it.

**What did the review of it teach?** The ranks were right and some claims were still wrong. "Bottom 10 in interceptions since 1999" was true of
Tom Brady, and meant only that the career lasted 23 years. A correct number can make a false point, so that count is now ranked within one season.

**Why does it share the Stat Finder's code?** Two versions of one stat would disagree sooner or later. So `finder.py` adds games up in one
function, and both use it. When a row links to the Stat Finder, the rank there is the same, and a test checks that.

## 4. The move from Snowflake to DuckDB

**What changed.** The project was built and run on Snowflake. On December 28, 2026 the scheduled
pipeline moved to DuckDB, and the Snowflake account was closed. The tables, the dbt models, the tests and the
site stayed the same.

**Why.** Cost, and depending on an account. A cloud database is billed for its running time and needs
credentials. This job is 2.5 million rows, once a week, for one user. DuckDB does that inside the free machine
GitHub already provides, with no account and no secrets.

**How one project runs on two databases:**

- **One connection layer.** `ingest/db.py` opens either database. A small class makes DuckDB answer the same calls
  as Snowflake's connection, so the ingest, the models and the export didn't need two versions.
- **One set of SQL.** Four small functions that DuckDB lacks, such as `iff`, are defined in it when dbt
  starts. Three kinds of syntax that differ are in *macros*, which are reusable pieces of SQL that dbt
  fills in for the database in use. Six models changed, by a line or two in most.
- **One setting.** `WAREHOUSE` is `duckdb` or `snowflake`.

**How it was checked.** The same games were built in DuckDB and compared with the last files Snowflake made:

- Every row, key, count, text and date matched. The exceptions were changes nflverse had made itself: an
  updated injury report and two stadium roofs.
- Decimals differ by rounding. Snowflake divides whole numbers to six decimal places, DuckDB to about fifteen.
  For 123 defenders who sit exactly on a half, a printed percentage is one point apart.
- After the first live run, all 101 files of finished seasons were identical to Snowflake's.
- The model results came out the same too.

**What broke:**

| Problem | Why | Fix |
|---|---|---|
| A sum on the QB page overflowed | Exported whole numbers were stored in 8 bits, which hold up to 127. The page works out 14 attempts × 17 games = 238 | Export 32 bits, and widen before multiplying |
| Decimals lost digits, with no error | `::float` means 64 bits in Snowflake and 32 in DuckDB | Write `::double`, which is 64 bits in both |
| A column name clashed with SQL | The play text is in a column called `desc`, which SQL reads as "descending" | Put quotes round every column name |
| Two builds of the same data differed | The last digits of an average depend on the order the rows are added up in | Round the average, and make every tie-break explicit |

**What was given up.** Many people querying at the same time, more computing power at the turn of a
setting, going back to an earlier version of a table (*time travel*), and roles that limit who sees what. DuckDB lets
only one program write at a time. A company with analysts sharing live data would miss all four.

**Be exact about the present.** The Snowflake code is still there and automatic checks confirm that dbt can read it, but nobody
can run it now, so nobody can say the SQL still works there. Say "it ran on Snowflake until December 2026", never "it runs on both".

## 5. Every model in plain English

### Rest-of-season projections (`projections/train.py`)

- **Question:** how many yards, touchdowns and EPA *per game* will this player have from here on?
- **Method:** ridge regression, one per position group and stat. Ridge is ordinary regression with a
  penalty on large weights, which stops it over-reacting to noise when inputs overlap.
- **Inputs:** this season's per-game numbers, volume, games played, games left, and last season's numbers.
- **Test:** each season from 2016 to 2025, predicted by a model trained only on earlier ones.
- **Result:** better than "keeps the same pace" on all nine targets, by 5 to 20%. On EPA for quarterbacks and
  running backs it barely beats pace pulled toward the average.
- **Range:** the 80% range comes from how far past predictions missed. It held 75 to 83% of the time.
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
- **Test:** 2014 to 2025, each season scored by a model trained on the other 26. That includes *later* seasons, so it
  is a kinder test than predicting the future.
- **Result on full seasons:**

| Winner ranked first, of 12 | Model | Most EPA |
|---|---|---|
| MVP | **8** | 6 |
| Offensive Player | **4** | 2 |
| Offensive Rookie | 6 | 6 |

- **Where it loses.** Partway through a season, ranking by EPA alone often does better. Winners ranked first, of 10,
  model against EPA:

| Called from | Week 6 | Week 9 | Week 12 | Week 15 |
|---|---|---|---|---|
| MVP | 2 against **3** | 3 against 3 | **5** against 4 | 6 against **7** |
| Offensive Player | 1 against 1 | 1 against 1 | **3** against 1 | **6** against 2 |
| Offensive Rookie | 3 against 3 | 2 against **6** | 3 against **7** | 4 against **6** |

- **An older version did better on one count.** Version 2 ranked the Offensive Player first in 7 of 12; version 4
  manages 4, though its percentages are better on average. The site says so.
- **These are development scores**, as [section 3](#3-the-main-design-choices) explains: four versions, the same 12 races.
- **Weak point:** 27 examples, winners only. It can't tell a landslide from a close vote.

### Defensive awards (`projections/defence_awards.py`)

- **Method:** the same as the offensive ones, on sacks, interceptions, forced fumbles, tackles, passes defended,
  defensive touchdowns, team wins and position.
- **Result: simple rankings do better.** The *stat sum* adds up the six stats, each compared with the player's position.

| Of 12 seasons | Model | Most sacks | Stat sum |
|---|---|---|---|
| Defensive Player: winner first | 2 | **5** | 2 |
| Defensive Player: winner in top three | 4 | **7** | 2 |
| Defensive Player: log loss (lower is better) | **3.538** | – | 4.120 |
| Defensive Rookie: winner first | 3 | **4** | **4** |
| Defensive Rookie: winner in top three | 6 | 6 | **7** |
| Defensive Rookie: log loss | 3.045 | – | **2.670** |

- **The rookie model loses to the stat sum on all three measures.** During the season, most sacks so far is also at
  least as good as the model on 15 of 16 counts.
- **Why, most likely:** good cornerbacks make quarterbacks throw elsewhere, and no stat back to 1999 shows a
  pass that wasn't thrown. All five cornerbacks who won were missed.
- **Why publish it:** the specification said it would be published whatever the result. It gives every candidate a chance and a
  reason, and the page says to use it to see who is in the race, not to pick the winner.

### Game win probability (`projections/games.py`)

- **Question:** how likely is the home team to win?
- **Method:** each team has an offence, defence and points rating, adjusted for opponents and pulled
  toward last season's figure early on. Logistic regression turns the differences, home field and
  days of rest into a probability.
- **Result over 2,751 games, 2016 to 2025:**

| | Picked right | Log loss (lower is better) |
|---|---|---|
| Betting line | 66.5% | 0.609 |
| **Model** | 63.4% | 0.636 |
| Better record | 61.2% | – |
| Always the home team | 55.0% | 0.689 |

- **The betting line is better, in every one of the ten seasons.** It knows about injuries, the
  starting quarterback and the weather. The model knows only results and EPA.
- **The lead over a simple rule is small.** Picking the better record is only 2.2 points behind, level in 2016 and
  2019, and ahead in 2024 and 2025.
- **It leans to the home team**, most of all in close games.

### Similar seasons (`fct_similar_season`)

Not a prediction. Each season is described by its stats, scaled to that year's average. The ten nearest by
straight-line distance are listed.

### Early against late season (Methods page)

An ordinary regression of a team's EPA per play after week 9 on its figure before. The slope is 0.625: about
60% of a hot start carries on, on average. R² is 0.36, so most of the differences between teams late in the season are
still unexplained.

### Graphics of the week (`snapshot/weekly.py`)

Not a model either. Fourteen fixed rules each name the week's best at one thing: passing yards, sacks, a
comeback. A 400-yard game and a 4-sack game can't be compared by size, so each is judged by one question: in how many
weeks since 1999 was the best at least this good? Up to five of the rarest are drawn, and nothing that more than half of weeks matched. A player's number must match nflverse's
official stats, its rank is counted again by separate code, and anything that disagrees is dropped.

## 6. Bugs worth telling

Good stories, because each has a cause that wasn't obvious. Those of the move to DuckDB are in
[section 4](#4-the-move-from-snowflake-to-duckdb).

| What went wrong | Cause | Fix |
|---|---|---|
| Every receiver from 2003 to 2008 caught 100% of passes | Play-by-play left the receiver blank on incompletions | Another column still named the target; staging uses it for those seasons |
| The ingest was killed for using 4.4 GB | All seasons were held in memory at once | One season at a time; the peak stopped growing with history |
| A load failed on a player id | A text column that was all empty in 2016 was created as a number | Types come from the source's declared type, not from guessing |
| dbt built its tables next to the raw data | Ingest and dbt shared one setting for the schema | Two settings |
| Punt fumbles were charged to the wrong team, 226 of 227 | "Team with the ball" on a punt is the kicking team | Count a lost fumble only when that team fumbled |
| Two players became one | Play-by-play shortens names, and two people were J.Daniels | Everything joins on the player's id; names are only displayed |
| 22 players changed team between identical loads | A tie was broken by whatever row the database returned first | Ties go to the team the player finished with; a test covers it |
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

## 7. What it doesn't do

Say these before the interviewer finds them.

- The data is weekly, not live.
- The Snowflake version can't be run or tested any more.
- The warehouse is thrown away each week. Old predictions are kept, but the data behind them can't be rebuilt as it was.
- If nflverse is down on a Tuesday the run fails, and the site keeps last week's files.
- The award models learn from winners only, and score on 12 races. One race moves the figures a lot, and those races were
  used to compare every version.
- The defensive award model picks fewer winners than ranking by sacks.
- The game model doesn't know who is injured, and the betting line is better.
- 99.5% of player seasons match the official stats exactly on all seven offensive stats. The rest are nearly all
  plays with several laterals, where the source names only the last player.
- There is no running Airflow scheduler, and GitHub's timer often starts hours late.
- The free host puts the site to sleep when nobody visits.

## 8. Interview questions

**The project**

1. **What does it do, in one sentence?** It turns every NFL play since 1999 into tested tables,
   predictions and a public website, refreshed weekly without anyone touching it.
2. **What was the hardest part?** Trusting old data. nflverse fills missing stats with zeros, so I had to
   measure when each stat really starts before showing any history.
3. **How do you know the numbers are right?** Three kinds of test compare them with other sources, and a mismatch stops the run.
   Six season stats must equal nflverse's official player stats for every player, apart from one named play. Sacks
   and interceptions may differ from Pro Football Reference in at most 0.5% of a season's player-games. Kicks must fit the
   final scores. Receiving yards are the exception: they are measured, not tested, because the source can't credit
   some plays with several laterals. With them included, 99.5% of player seasons match.
4. **What would you do differently?** Keep a copy of each week's raw files. The warehouse is rebuilt from nflverse, which
   corrects its files in place, so an old week can't be reproduced. I would also set aside some award seasons at the
   start and not look at them until the end.
5. **How did you use AI on it?** Answer this honestly, in your own words. You should be able to open any
   file and say why it is written that way.

**Pipeline and warehouse**

6. **ELT or ETL, and why?** ELT. Raw data lands unchanged, so a wrong rule is fixed with SQL and a rebuild, not another
   download.
7. **What happens if the ingest dies halfway?** Nothing visible. Data goes to `__LOADING` tables, and one
   transaction moves it in after all the checks pass. The later steps don't start, so the site keeps last week's files.
8. **Why is no table created inside that transaction?** In Snowflake, creating a table commits whatever transaction is
   open. So all of that happens first, and the transaction holds only deletes and inserts. The order still works in DuckDB.
9. **What makes the load idempotent?** It replaces whole seasons. Running it twice gives the same rows.
10. **Why not load only new games?** The source corrects earlier games. Appending would keep the mistakes.
11. **How does it notice a season is missing?** Before each run it compares the seasons each table should have
    with those it has, and loads the gaps. An empty warehouse is just one with every season missing.
12. **How do you handle credentials?** The pipeline needs none now, which is the safest answer. On Snowflake it used a key pair,
    never a password, held outside the repo and in GitHub's secrets. Those secrets are deleted. The public site never had a database key; the one secret it can hold now is the optional key for Search's AI reader.
13. **What does it cost?** Nothing. The repository is public, so GitHub's machine and storage are free, and so is the host.
    On Snowflake it was the smallest warehouse for a few minutes a week.
14. **How would it scale to 100 times the data?** First, load only changed seasons again instead of rebuilding, and make the
    big tables incremental, which means dbt adds to them instead of rebuilding them. One bigger machine goes a long way with DuckDB. When
    several people need the data at once, move back to a shared warehouse; the models were written for Snowflake first and kept portable.

**dbt and modelling**

15. **What is the grain of `fct_player_game`?** One row per player per game, with a test that the pair is unique.
16. **Why a full outer join there?** Passing, rushing and receiving are added up separately, and a player may have only
    one of them. An inner join would drop almost everyone.
17. **Why are your staging models views and your marts tables?** Views cost nothing to store and are always current. Marts are read many
    times, so they are computed once.
18. **What do your 153 dbt tests check?** Unique keys, no nulls, valid links between tables, ranges, and 19 custom ones that
    compare totals with official stats, final scores or each other.
19. **How do you average a rate over a season?** Never by averaging the games' rates. Divide the season's total by the season's
    total, or a two-throw game counts as much as a fifty-throw one.
20. **How do you handle teams that moved?** Facts use today's code so a franchise's history joins up. Pages show the name
    of that year, such as the St. Louis Rams.

**Models**

21. **What is EPA?** Expected points added. Before each play there is an average number of points a team goes on to score
    from there. EPA is how much the play changed it. nflverse calculates it; I don't.
22. **Why ridge rather than plain regression?** The inputs overlap: yards, EPA and volume rise together. The penalty keeps the
    weights small and stable.
23. **How do you avoid leakage?** *Leakage* is a model seeing something it couldn't have known. A snapshot after week 9 may
    use only weeks 1 to 9 and last season, and a test deletes every later game and checks that the inputs don't change. The
    projections and game models are tested on seasons after the ones they trained on. The award test is looser: it holds out
    one season and trains on all the others, later ones too, because there is only one winner a year. And versions 2, 3
    and 4 were scored on the same 2014–2025 races, so 8 of 12 is a development score and next year is likely to be worse.
24. **Why hold out whole seasons, not random rows?** One player's week 9 and week 10 rows are nearly the same. Splitting them between
    training and test would let the model copy the answer.
25. **What is log loss, and why use it?** It scores probabilities, and punishes being confident and wrong. Being right by luck at
    51% and at 99% aren't the same.
26. **Which of your models lose to something simpler?** Four things to name:
    - **Games:** the betting line picks 66.5% against 63.4%, and is better in all ten seasons.
    - **MVP, during the season:** ranking by EPA wins from week 15, 7 to 6 of 10, and from week 6, 3 to 2.
    - **Offensive Rookie, during the season:** EPA wins from week 15, 6 to 4, and by more from weeks 9 and 12. On full seasons
      it ties, 6 of 12 each.
    - **Defensive awards:** most sacks picks the Defensive Player 5 times to 2 and the rookie 4 to 3. The rookie model also loses to a
      plain sum of six stats on all three measures: first, top three and log loss.

    And one near tie: projected EPA for quarterbacks and running backs barely beats pace pulled toward the average.
27. **Then why keep them?** They were to be published whatever the result, so that losses can't be hidden. They give each
    candidate or team a probability with reasons, which a ranking doesn't. For picking the Defensive Rookie there is no other
    argument: the simple sum is better. The pages say which simple rule did better.

**The site**

28. **Why Streamlit?** The whole project is Python and SQL, and the subject is the data. The price is limited control: each click reruns the
    page, and making the Back button work took a small script.
29. **How does it run in 600 MB?** One shared copy of each table for all visitors, repeated text stored as codes, old seasons
    loaded only when asked for, and freed memory handed back.
30. **How do you publish new data without breaking a visitor's page?** Files are named by their content, uploaded first, and the list
    that points to them is switched last. The app checks every file against its hash and keeps the old set if one
    doesn't match.

**Search and AI**

- **Where does the AI sit, and what can it get wrong?** It reads a question the rules can't and fills in a search form. Plain code checks
  the form against the question, and `finder.py` does the arithmetic. It can pick the wrong stat or level, which the page
  shows; it can't invent a number.
- **How do you test something that calls a model?** Two ways. CI feeds in made-up replies, right ones and wrong ones, to test the
  checks. A script run by hand with a key asks the real model the questions the rules can't read and counts right, refused and wrong.
- **What about prompt injection?** Assume it works. The model's text is never shown and its form holds only listed choices, so the best an
  attacker can get is an ordinary search.

**The move to DuckDB**

31. **Why DuckDB?** The job is 2.5 million rows, once a week, for one user. DuckDB is a fast analytical database that runs
    inside the program using it, so there is no server, no account and no bill. It also speaks nearly the same SQL.
32. **What did you give up by leaving Snowflake?** Many people reading and writing at once, computing power that grows without
    moving the data, going back to yesterday's table, and roles that control access. One weekly job needs none of them. A
    team would.
33. **How did you prove the migration was right?** By comparing outputs, not by reading code. The same games were built in both.
    Every row, key and count was equal, decimals differed only by rounding, and all 101 files of finished seasons were
    identical after the first live run. The few other differences were traced to changes in nflverse's own files.
34. **What broke?** Four things, some without any error message: whole numbers stored in 8 bits overflowed on a page, `::float` meant
    32 bits instead of 64, a column called `desc` clashed with an SQL word, and averages changed in the last digit with
    row order.
35. **Can I run it on Snowflake?** The setting is there and dbt can still parse the project for it, but nothing has run there since the
    account closed. I would test it again before trusting it.
36. **What happens to history if the warehouse is thrown away?** Football data comes back from nflverse each week. Past predictions
    can't, so they travel in the published release and are loaded before new ones are added. If a week runs twice,
    the second run replaces the first, but a forecast for a game played in between is kept. If the history is missing or shorter
    than before, the run stops instead of publishing over it.

**The bigger question**

37. **What does the project show that the tools don't do for you?** Judgment about the data and about the results. Tools move rows
    and fit models; they don't notice that a zero means "not recorded", or that a model isn't worth its baseline. The
    evidence is in the code:
    - Old stats were measured season by season before being shown, and false zeros became null
      (`stg_player_stats`, [coverage.md](coverage.md)).
    - Tests compare totals with other sources instead of only checking that keys are unique
      (`assert_kicks_match_final_scores`).
    - Every model is published with the simple rule that beats it or nearly does.
    - A failed test or load leaves the site on last week's data (`snapshot/publish.py`). The weekly graphics are the one
      exception: if they fail, the rest is still published.

    Use only the examples you can explain without notes.
