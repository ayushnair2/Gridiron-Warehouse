# The dbt project

| Folder | What belongs there |
|---|---|
| `models/staging` | One view per nflverse table: casts, and fixes for values the source gets wrong. No joins, no totals |
| `models/marts` | Tables with one stated grain each, built only from staging, seeds and other marts |
| `seeds` | Small hand-checked lists: team names and colours by era, divisions, award winners with their sources |
| `macros` | Rules used by more than one model, such as today's code for a team that moved |
| `tests` | Checks a column test can't make: totals against official stats, kicks against final scores |

Every mart has a test that its grain is unique. `dbt build` runs a table's tests before anything that reads it.

`DBT_SCHEMA` sets where it builds (`ANALYTICS` in production, `ANALYTICS_DEV` for development) and
`SNOWFLAKE_SCHEMA` which raw tables it reads. Tables and their columns are described in
`models/marts/_marts.yml`; the root README lists them with their row counts.
