# Gridiron-Warehouse

**Live site: [gridiron-warehouse.streamlit.app](https://gridiron-warehouse.streamlit.app)**
(it sleeps when nobody visits; if it asks, press the button and give it about a minute)

Every NFL play since 1999, turned into tested tables, predictions and a public website, and
refreshed by an automatic weekly job.

Built by Ayush Nair with Claude Code, which wrote most of the code.

**The warehouse was built and run on Snowflake.** Since December 28, 2026 the scheduled pipeline runs
on DuckDB, inside the GitHub Actions runner, so it costs nothing and needs no account. One set of dbt
models, tests and queries serves both. The Snowflake target can no longer be tested, because the
account is closed; see [Two databases](#two-databases).

| Home | Player | Teams |
|---|---|---|
| [![Home: the MVP race, leaders and the team board](docs/images/home.jpg)](docs/images/home.jpg) | [![Player page: ranked tiles, percentiles, running EPA and the passing map](docs/images/player.jpg)](docs/images/player.jpg) | [![Teams: offence against defence for the 31 teams of 1999](docs/images/teams.jpg)](docs/images/teams.jpg) |
| **Game** | **Stat Finder** | **Graphics Studio** |
| [![Game page: win probability with the biggest plays numbered](docs/images/game.jpg)](docs/images/game.jpg) | [![Stat Finder: 763 games with 300 yards and 3 touchdowns since 2010](docs/images/stat-finder.jpg)](docs/images/stat-finder.jpg) | [![Studio: a leaderboard graphic with its live preview](docs/images/studio.jpg)](docs/images/studio.jpg) |

**What it uses, and for what:**

- **Python** loads nine public [nflverse](https://github.com/nflverse) datasets, about 2.5 million
  rows, in one all-or-nothing transaction. The warehouse is **DuckDB** now and was **Snowflake** until
  December 2026.
- **dbt** builds 34 models in two layers and runs 153 tests, some against official statistics and
  final scores.
- **Airflow** defines the pipeline and **GitHub Actions** runs it weekly. A second workflow tests
  every push.
- **Regression models** (ridge and logistic, scikit-learn) project players, award races and games.
  Each is published beside a simpler rule, including where the rule wins.
- **Streamlit** serves 22 pages from published files, with no database login on the public host.
- **Gemini** (optional, free) reads search questions that the site's own rules can't. It fills in a search form and never
  writes a number ([how it is kept honest](docs/engineering.md#the-ai-reader)).

**Read next:** [how it works and why](docs/walkthrough.md) ·
[engineering notes](docs/engineering.md) · [the models](docs/projections.md) ·
[the dashboard](docs/dashboard.md) · [the source data](docs/datasets.md) ·
[what each season covers](docs/coverage.md)

## Architecture

```mermaid
flowchart LR
    GHA[GitHub Actions<br/>weekly cron] -->|airflow dags test| AF
    subgraph AF [Airflow DAG: gridiron_pipeline]
        direction LR
        T1[ingest] --> T2[dbt_build] --> T3[project] --> T4[export]
    end
    NV[nflverse<br/>via nflreadpy] --> T1
    T1 --> RAW[(RAW<br/>9 source tables)]
    RAW --> T2
    T2 --> MARTS[(ANALYTICS<br/>staging views, facts,<br/>dims, seeds)]
    MARTS --> T3
    T3 --> PRED[(PREDICTIONS<br/>projections, award and<br/>game odds, backtests)]
    MARTS --> APP[Streamlit dashboard<br/>local, from the warehouse]
    PRED --> APP
    MARTS --> T4
    PRED --> T4
    T4 --> REL[(GitHub Release data-latest<br/>parquet + manifest)]
    REL --> PUB[Streamlit dashboard<br/>snapshot mode, public]
```

- **Each layer has its own schema.** Raw data lands in `RAW`, dbt builds into `ANALYTICS` and the
  models write to `PREDICTIONS`, so no step writes where another reads.
- **Each weekly run builds the whole warehouse from nflverse** and throws it away. Rows are checked in
  staging tables, then moved in by one transaction.
- **A failed test stops the run.** `project` starts only if every dbt test passed, so the models never
  train on tables that failed one, and the site keeps last week's files.
- **Past predictions are carried forward.** They are the one thing nflverse can't give back, so each
  export publishes all of them and the next run loads them first
  ([snapshot/history.py](snapshot/history.py)).
- **The public site reads files, not a database.** `export` saves the dashboard's own queries as
  parquet, and a separate job publishes them to a GitHub Release, the list of files last. A visitor
  gets all of last week's data or all of this week's, never a mix.

| Step, on GitHub's free runner (4 CPUs, 16 GB) | Time |
|---|---|
| Load nine datasets, 1999 to now | 2 min 13 s |
| Build and test the dbt project | 25 s |
| Retrain and backtest the models | 2 min 13 s |
| Export | 5 s |
| **Whole run, image build and publishing included** | **7 min 4 s** |

The first live run on DuckDB, December 28, 2026, before the newest models and pages. Memory peaked at
6.0 GB. The last run on Snowflake took 6 min 54 s: about the same time, now for no money.

### Two databases

`WAREHOUSE` picks the database for every step: `duckdb` (the default) or `snowflake`.

- **One set of SQL.** Four small functions that DuckDB lacks are defined in it when dbt starts
  ([duckdb.sql](dbt/gridiron/macros/duckdb.sql)), and three kinds of syntax that differ sit in macros.
- **One connection.** [ingest/db.py](ingest/db.py) opens either and answers the same calls, so the
  ingest, the models and the export don't know which they got.
- **Checked against each other.** On the same games, every row, key, count, text and date matched the
  last files Snowflake produced, except where nflverse itself had changed (an injury report and two
  stadium roofs). Decimals agree to rounding: Snowflake divides whole numbers to six places, DuckDB to
  about fifteen.
- **The Snowflake code is kept** because the project was built on it. CI still checks that dbt can parse
  it, not that the SQL runs, and nothing has run on it since the account closed.

The loading and publishing steps, the move and the problems met on the way are in
[docs/engineering.md](docs/engineering.md).

## How good are the models?

Every model against the best simple rule, **losses first**. All were tested on seasons held out of
training. Bold is the better one.

| Model | Tested on | Model | Simple rule |
|---|---|---|---|
| **Loses:** game winner | 2,751 games, 2016–2025 | 63.4% right | **66.5%**, the betting line |
| **Loses:** Defensive Player of the Year | 12 seasons | 2 of 12 winners | **5 of 12**, most sacks |
| **Loses:** Defensive Rookie of the Year | 12 seasons | 3 of 12 | **4 of 12**, most sacks |
| **Loses:** MVP, called from week 15 | 10 seasons | 6 of 10 | **7 of 10**, most EPA |
| **Loses:** Offensive Rookie, from week 15 | 10 seasons | 4 of 10 | **6 of 10**, most EPA |
| Ties: Offensive Rookie, full season | 12 seasons | 6 of 12 | 6 of 12, most EPA |
| Wins: MVP, full season | 12 seasons | **8 of 12** | 6 of 12, most EPA |
| Wins: Offensive Player of the Year, full season | 12 seasons | **4 of 12** | 2 of 12, most EPA |
| Wins: Offensive Player, from week 15 | 10 seasons | **6 of 10** | 2 of 10, most EPA |
| Wins: game winner | 2,751 games | **63.4%** | 61.2%, better record |
| Wins: rest-of-season stats per game | 9 position and stat pairs | **lower error on all 9**, by 0.4–5.6% | pace so far, pulled toward the average |
| Wins: games a player has left | 38,307 player-weeks | **off by 1.4–1.5 games** | 1.7–2.1, a fixed share per position |

*EPA*, expected points added, measures how much a play changed the points a team can expect.

- **The betting line was better in all ten seasons.** It knows injuries, the starting quarterback and
  the weather; this model doesn't.
- **For the offensive rookie, most EPA also wins from weeks 9 and 12 (6 and 7 of 10, against 2 and 3), and for MVP from
  week 6** (3 of 10, against 2).
- **The offensive award scores are development scores.** That model is the fourth version scored on
  the same 2014–2025 races, so next season's result is likely to be worse than 8 of 12.
- **These specifications were committed before their tests were run**, and the results were added
  whatever they said: [games](docs/model-spec-games-v1.md), [defensive awards](docs/model-spec-defence-v1.md),
  [games played](docs/model-spec-games-played-v1.md), awards [v3](docs/model-spec-v3.md) and
  [v4](docs/model-spec-v4.md).

How each model works, with every table, is in [docs/projections.md](docs/projections.md).

## Data model

Nine staging views fix most of each source's faults. Relocated teams' codes are mapped in the marts. The
marts below answer questions. Each has one stated grain (what one row stands for) and a test that its
key is unique. Row counts are from a DuckDB build of December 28, 2026, through 15 of the 16 games of
week 16. Most grow every week of the season.

| Table | One row per | Rows |
|---|---|---|
| `fct_game_play` | play with a win probability | 1,227,705 |
| `fct_player_game` | player and game: passing, rushing, receiving | 146,564 |
| `fct_player_season` | player and season, regular season | 16,103 |
| `fct_team_game` | team and game, offence; defence is the opponent's row | 15,024 |
| `fct_team_season` | team and season: record, division, playoff finish | 893 |
| `fct_defender_game`, `fct_defender_season` | defender and game, or season | 320,479 and 40,759 |
| `fct_kicker_game`, `fct_kicker_season` | kicker and game, or season | 14,898 and 1,147 |
| `fct_punter_game`, `fct_punter_season` | punter and game, or season | 15,019 and 1,140 |
| `fct_returner_game`, `fct_returner_season` | returner and game, or season | 28,712 and 6,200 |
| `fct_passing_zone` | passer or receiver, season, depth and direction, from 2006 | 84,776 |
| `fct_split` | player or team, role, season and situation (down, distance, score) | 217,883 |
| `fct_receiver_season` | targeted player and season: share of the team's targets | 13,228 |
| `fct_similar_season` | player season and one of its ten closest matches | 52,310 |
| `fct_draft_pick` | draft pick since 1980 | 12,927 |
| `fct_injury_report` | player, team and week on the injury report, from 2009 | 95,958 |
| `dim_roster_player`, `fct_roster_season` | everyone on a roster since 1999: player; player and season, with games and snaps from 2012 | 16,605 and 68,224 |
| `dim_player`, `dim_player_season` | player; player and season | 20,450 and 68,224 |
| `dim_game`, `dim_team` | scheduled game; team | 7,548 and 32 |
| `award_winners` (seed) | award winner, with two source links | 191 |
| `teams`, `team_names`, `team_divisions` (seeds) | team; former name; team and division era | 32, 12 and 63 |

Scope, definitions and edge cases are in
[_marts.yml](dbt/gridiron/models/marts/_marts.yml).

## How quality is ensured

- **153 dbt tests** run in every pipeline run: unique keys, no nulls, valid links between tables,
  ranges, and 19 written for this data.
- **Totals must match other sources.** Six season stats must equal nflverse's official player stats
  for every player since 1999, apart from one named play. Receiving yards are measured instead,
  because plays with several laterals can't match: on all seven stats together, about 99.5% of
  player seasons are identical ([by season](docs/coverage.md#coverage-and-parity-by-season)).
- **Sacks and interceptions** may differ from Pro Football Reference in at most 0.5% of a season's
  player-games since 2018, and **kicks** must fit the official final scores.
- **"Not recorded" is never zero.** nflverse stores 0 for stats nobody counted yet. Those become
  null in staging, and pages say so.
- **1,753 pytest tests** run on every push, with `dbt parse`, and need no database. They delete the future
  and check that no model input changes, make the ingest fail part-way, and draw every page.

The full list is in [docs/engineering.md](docs/engineering.md#tests).

## Known limitations

- The data is weekly, not live. The warehouse isn't kept, so an old week's predictions can be looked up
  but the data behind them can't be rebuilt as it was.
- There is no running Airflow scheduler: GitHub's cron starts the DAG once a week, often hours late,
  and GitHub switches the schedule off after 60 days without activity.
- Award models learn from 27 seasons, winners only, and are scored on 12. One race moves the figures
  a lot.
- Blocking has no stats here. Linemen have teams, draft, games and snaps (2012 on), and no source gives starts game by game.
- Search's AI reader can still pick the wrong stat, or a season where a career was meant. The page shows how it read the question, and a link corrects it.
- No model knows why a player is missing. The game model doesn't know who is hurt.
- Older seasons hold less: air yards and pass direction start in 2006, defenders' snaps in 2012, and
  coverage stats in 2018.

Each is explained in [docs/engineering.md](docs/engineering.md#known-limitations-in-full).

## Running locally

Python 3.13 and [uv](https://docs.astral.sh/uv/). No account and no secrets. Search's AI reader is off unless you
set a [Gemini key](docs/engineering.md#hosting-the-public-dashboard).

```bash
uv sync

# the dashboard alone, from the published files
GRIDIRON_DATA_SOURCE=snapshot uv run streamlit run dashboard/app.py

# load RAW into data/nfl_analytics.duckdb: every season the first time (about 2 minutes), then the
# current and previous ones
uv run python ingest/load_raw.py

# build and test the tables
cd dbt/gridiron && uv run dbt deps && uv run dbt build && cd ../..

# bring back published prediction snapshots, then backtest, project and add this week's
uv run python snapshot/history.py
uv run python -m projections.run --write

# the dashboard, from the local warehouse
uv run streamlit run dashboard/app.py

# tests; the browser, needed once, measures every page at phone width
uv run playwright install chromium
uv run pytest
```

- **DuckDB lets one program write at a time**, so close the dashboard before a load. `DUCKDB_PATH`
  points every step at another file; its name must stay `nfl_analytics.duckdb`, because DuckDB names a
  database after its file.
- **Airflow locally** needs Docker and the
  [Astro CLI](https://www.astronomer.io/docs/astro/cli/overview): `astro dev start`, then
  `http://localhost:8080`. Keep the DAG `gridiron_pipeline` paused; the weekly run comes from GitHub
  Actions, every Tuesday at 13:00 UTC or with `gh workflow run weekly-pipeline.yml`. It needs no secrets.
- **Snowflake instead:** set `WAREHOUSE=snowflake` and the settings listed in
  [docs/engineering.md](docs/engineering.md#two-databases). It can't be tested any more.
- **Hosting the public site** and caching the model inputs are in
  [docs/engineering.md](docs/engineering.md#operating-it).

## Attribution

Code in this repository is MIT licensed — see [LICENSE](LICENSE).

Data from [nflverse](https://github.com/nflverse), used under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The only nflverse data
committed to this repository is a test fixture, the final scores of 783 games; `ingest/load_raw.py`
downloads the rest at runtime. The weekly files on
the [`data-latest` release](https://github.com/ayushnair2/Gridiron-Warehouse/releases/tag/data-latest)
are derived from nflverse data (aggregated and transformed by the dbt models, plus the
models' predictions) and are shared under the same CC BY 4.0 terms with that
attribution, which the release notes, the manifest and every dashboard page repeat.
Projections and award probabilities in them are model estimates. Snap counts, coverage stats
and draft careers reach nflverse from Pro Football Reference, whose Approximate Value the Draft
page uses; [docs/datasets.md](docs/datasets.md) has the licence of each dataset. No share-alike
data, such as FTN's charting, is loaded. Award winners are from Wikipedia's award lists, each
checked on a second page; both URLs are recorded per row in the seed.
