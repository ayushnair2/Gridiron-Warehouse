# Every nflverse dataset, and what this project does with it

Measured from the files on the `nflverse-data` release on 2026-12-24, not taken from the
documentation; current-season files have grown since. Sizes are parquet, all seasons together.

## Loaded

| Dataset | First season | Rows | Columns | Size | Used for |
|---|---|---|---|---|---|
| `pbp` play-by-play | 1999 | 1,318,610 | 372 | 551 MB | Offence, EPA, win probability, situations, passing maps |
| `stats_player` weekly | 1999 | 491,133 | 150 | 21 MB | **Defensive, kicking, punting and return stats since 1999**; also the check on offence |
| `rosters` | 1920 (1999 loaded) | 69,589 loaded | 36 | 18 MB | Position, team, number and status each season; who was on a team at all |
| `schedules` | 1999 | 7,548 | 46 | 0.5 MB | Results, standings, playoffs, upcoming games |
| `players` | all time | 26,514 | 39 | 3.6 MB | Ids across sources, rookie seasons, draft round |
| `snap_counts` (`snap_counts_new_*`) | 2012 | 369,361 | 18 | 8.4 MB | Snaps on offence, defence and special teams; games for players no stat counts. The plain `snap_counts_2012` file is empty and the plain files have no nflverse ids; the `_new` files in the same release have both |
| `pfr_advstats` weekly defence | 2018 | 68,682 | 29 | 1.4 MB | Pressures, coverage targets and yards allowed, missed tackles; an independent check on sacks, interceptions and tackles |
| `injuries` | 2009 | 95,923 | 17 | 2.1 MB | Who is out, on the matchup preview |
| `draft_picks` | 1980 | 12,927 | 36 | 0.7 MB | Draft classes; career totals that check the defensive stats |

## Skipped

| Dataset | First season | Size | Why |
|---|---|---|---|
| `ftn_charting` | 2022 | 2.7 MB | **Share-alike (CC BY-SA 4.0).** Tables built from it would have to be published under the same licence. Nothing here needs it |
| `pbp_participation` | 2016 | 34.8 MB | **Share-alike from 2023** (FTN), and no view needs who was on the field. The current season arrives only after the Super Bowl |
| `nextgen_stats` | 2016 | 2.4 MB | Passing, rushing and receiving only: nothing on defenders, kickers, punters or returners |
| `pfr_advstats` pass, rush, receive | 2018 | 1.2 MB | Same: offence already has fuller measures from play-by-play |
| `espn_data` QBR | 2006 | 0.6 MB | ESPN's own proprietary rating; EPA per dropback covers the question from 1999 |
| `contracts` | 1983, thin before 2011 | 11.5 MB | No view uses money, and 3,548 rows have no player id |
| `combine` | 2000 | 0.4 MB | Measurements, not performance; the Draft page is about how careers turned out |
| `depth_charts` | 2001 | 17.4 MB | The format changed in 2025 (no season or week column), and snaps say who really played |
| `weekly_rosters` | 2002 | 15.5 MB | Season rosters are enough |
| `stats_team` | 1999 | 8.5 MB | Already built from play-by-play |
| `officials`, `trades` | 2001, 2002 | 0.3 MB | No view uses them |
| `player_stats` | 1999 | 60 MB | Deprecated by nflverse in favour of `stats_player` |

## Licences and credit

- **nflverse** publishes its data under
  [CC BY 4.0](https://github.com/nflverse/nflverse-data/blob/main/LICENSE.md), except FTN's, which
  is CC BY-SA 4.0. Everything loaded here is under CC BY 4.0. Credit is on every page's footer and
  every graphic.
- **Upstream sources** are credited on the Methods page as well: snap counts, defensive coverage
  stats and draft careers come from Pro Football Reference, injury reports and play-by-play from
  the NFL. nflverse's own note says that data "belong to their respective owners, and are governed
  by their terms of use", so the licence covers nflverse's compilation; it isn't a grant from Pro
  Football Reference. This project never contacts Pro Football Reference. *Approximate Value*, on
  the Draft page, is their own measure, so it is the item to drop first if that ever matters.
- **Award winners** are facts read from Wikipedia and checked on a second page, one row per winner
  with both links in [award_winners.csv](../dbt/gridiron/seeds/award_winners.csv).
- **Before 1999** only draft picks are used, from the same openly licensed release.

## Stats that start later than the data

nflverse stores 0 where a stat didn't exist. These are null in staging, and shown as
"not recorded".

| Stat | Recorded | nflverse has |
|---|---|---|
| Tackles for loss | 1999–2002 and 2012 on | 0 for 2003–2011 |
| QB hits | 1999–2002 and 2006 on (counts double in 2006, when charting became complete) | 0 for 2003–2005 |
| Defensive snaps | 2012 on | nothing before |
| Pressures, coverage, missed tackles | 2018 on | nothing before |

## How the defensive, kicking, punting and return totals were checked

| Check | Result |
|---|---|
| Sacks per player-game against Pro Football Reference, 2018–2026 | 99.8–100% identical each season |
| Interceptions, same | 100% |
| Tackles, same | 97.1–99.99% identical, nearly all of the rest off by one after scoring changes. 2019 is 92%: that weekly file is about 2% short, while Pro Football Reference's own 2019 season totals match ours for 96% of players |
| Career interceptions of players drafted since 1999, against their draft records | 99.5% identical, none off by more than one |
| Career sacks, same | 87% identical, 98% within one (24,466 against 24,512.5 in total) |
| Long offensive careers since 1999 (5,000+ yards), same | Exact for 74% of passers, 63% of rushers and 67% of receivers. nflverse's own player stats match for 81% of receivers: on plays with laterals this project credits yards from the play-by-play, which names only the last receiver, so 19 long careers are a few yards apart |
| Net punting yards against the official formula | Identical in all 14,991 punter-games since 1999 |
| Punt return touchdowns, returners against punters | Identical in every game but one, where the source has no returner id |
| Kicks against final scores | In every team-game since 1999 that has player stats, points left after field goals and extra points are even and not negative, as touchdowns, two-point tries and safeties require |

Tackles are not an official league stat: each stadium's crew counts its own, and some are more
generous. Before 2012 a defender's games are games with a recorded stat, because there are no
snap counts to show the quiet ones.
