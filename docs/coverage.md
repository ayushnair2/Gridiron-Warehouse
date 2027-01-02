# What the data covers, by season

Measured from nflverse's files on 2026-12-24 (2026 through week 15), not taken from its
documentation. The warehouse holds 1999 onward: 1,318,610 play-by-play rows on that day.

## When each stat can be trusted

| Stat | From | Before that, or the catch | What the warehouse does |
|---|---|---|---|
| Yards, touchdowns, attempts, completions, sacks | 1999 | | |
| Targets, catch rate, target share | 1999 | **2003-2008 play-by-play names no receiver on incompletions and interceptions**, and nflverse's own player stats show 0 targets. Used as is, every catch rate would be 100% and receiving EPA five times too high | Takes the target from the play's `receiver_id`, which agrees with the official column on 99.98%+ of plays that have both ([stg_pbp.sql](../dbt/gridiron/models/staging/stg_pbp.sql)). Other seasons are untouched |
| EPA, success rate | 1999 | 1999-2000 values are more spread out (standard deviation 1.39 and 1.35 a play, against 1.11-1.25 later) for a reason I could not find | Compared within a season only |
| Win probability | 1999 | Biggest swings are less reliable in 1999-2000: 19 of the 42 plays that moved it more than 60 points are in those two seasons | Shown, labelled a model estimate |
| Air yards, depth of target, air-yards share | 2006 | Null in play-by-play; nflverse's player stats have **0 instead of null** | Null, and shown as "not recorded" |
| Pass direction | 2006 | 93% recorded in 2006 (seven Kansas City home games have almost none), 97% in 2007 | Unrecorded throws are counted as "unknown" |
| CPOE | 2006 | 92% recorded in 2006 | Null before 2006 |
| QB hits | 1999-2002 and 2006 on | nflverse has zeros for 2003-2005 that mean "not recorded" | Null for those seasons ([datasets.md](datasets.md#stats-that-start-later-than-the-data)) |
| No-huddle | about 2006 | Zeros that mean "not recorded" | Not used |

Other things that differ in old seasons:

- **Missing games.** Three played games have no play-by-play or player stats:
  1999_01_BAL_STL, 2000_03_SD_KC and 2000_06_BUF_MIA.
- **Kneel-downs counted as runs.** About 112 in 1999, 420 in 2000, 289 in 2001 and 131 in
  2002, against 16-70 a season since. They lower team rushing EPA slightly in those years.
- **Teams.** 31 before 2002. Play-by-play uses today's code for a relocated team in every
  season (the 1999 Rams are LA); schedules, rosters and `game_id` use the code of the time,
  mapped in [current_team.sql](../dbt/gridiron/macros/current_team.sql).
- **Season length.** 17 weeks to 2020, 18 since; playoff rounds come from the schedule.
- **Rosters.** 1999-2001 rosters have no rookie year or week. Rookie year comes from
  nflverse's players table; for the 50-54 players a season on two rosters in those years,
  position and jersey number come from the team they finished with, which the status codes show.
- **Who was on a team.** Rosters name about 2,000 players a season to 2015 and 3,000 since 2016, when they start to
  include everyone on a practice squad or released.
- **Unnamed targets.** From 2018, 9-14% of incompletions name no receiver (3-5% in
  2009-2017; throwaways and spikes are part of both), which lifts catch rates a little.

## Rows that can't be matched to a player

- One player in the facts is in no roster and not in the players table: P. Franklin of the
  1999 Saints (3 player-games). The name comes from play-by-play; position is unknown.
- One 2000 run carries the placeholder id `0`. It counts for the team, not for a player.
- 2 completions of the 312,173 since 1999 name no receiver.
- Two placeholder ids in nflverse's player stats (`0`, 42 rows; `XX-0000001`, 1 row) are
  shared by different people and left out of the comparison below.

Defensive, kicking, punting, return, injury and draft data: when each stat starts and how the totals were checked
is in [datasets.md](datasets.md).

## Coverage and parity by season

Parity compares each player's season totals built from play-by-play with nflverse's official
player stats: passing yards and TDs, rushing yards and TDs, receptions, receiving yards and
TDs. A player with regular-season and playoff totals counts twice. "Exact" means all seven
agree.

| Season | Teams | Games | Plays | Air yards | Direction | CPOE | Target named on incompletions, source | after the fix | Player totals | Exact | | Receiving yards off |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1999 | 31 | 258 of 259 | 46,136 | none | none | none | 95% | 95% | 670 | 669 | 99.85% | 3 |
| 2000 | 31 | 257 of 259 | 45,491 | none | none | none | 95% | 95% | 665 | 665 | 100.00% | 0 |
| 2001 | 31 | 259 | 44,969 | none | none | none | 95% | 95% | 647 | 647 | 100.00% | 0 |
| 2002 | 32 | 267 | 47,355 | none | none | none | 94% | 94% | 651 | 650 | 99.85% | 10 |
| 2003 | 32 | 267 | 46,811 | none | none | none | 0% | 95% | 651 | 646 | 99.23% | 27 |
| 2004 | 32 | 267 | 46,705 | none | none | none | 0% | 95% | 665 | 663 | 99.70% | 0 |
| 2005 | 32 | 267 | 46,823 | none | none | none | 0% | 95% | 647 | 645 | 99.69% | 13 |
| 2006 | 32 | 267 | 46,299 | 100% | 93% | 92% | 0% | 96% | 638 | 634 | 99.37% | 32 |
| 2007 | 32 | 267 | 46,266 | 100% | 97% | 96% | 0% | 95% | 657 | 656 | 99.85% | 2 |
| 2008 | 32 | 267 | 45,917 | 100% | 99% | 98% | 0% | 96% | 659 | 654 | 99.24% | 23 |
| 2009 | 32 | 267 | 46,519 | 100% | 99% | 98% | 96% | 96% | 678 | 674 | 99.41% | 10 |
| 2010 | 32 | 267 | 46,892 | 100% | 99% | 98% | 96% | 96% | 680 | 677 | 99.56% | 10 |
| 2011 | 32 | 267 | 47,434 | 100% | 99% | 98% | 97% | 97% | 696 | 693 | 99.57% | 12 |
| 2012 | 32 | 267 | 47,834 | 100% | 100% | 99% | 97% | 97% | 699 | 692 | 99.00% | 30 |
| 2013 | 32 | 267 | 48,158 | 100% | 100% | 98% | 96% | 96% | 688 | 681 | 98.98% | 54 |
| 2014 | 32 | 267 | 47,629 | 100% | 100% | 99% | 96% | 96% | 703 | 699 | 99.43% | 27 |
| 2015 | 32 | 267 | 48,122 | 100% | 100% | 99% | 97% | 97% | 712 | 705 | 99.02% | 57 |
| 2016 | 32 | 267 | 47,651 | 100% | 99% | 98% | 95% | 95% | 706 | 703 | 99.58% | 22 |
| 2017 | 32 | 267 | 47,245 | 100% | 100% | 98% | 95% | 95% | 703 | 698 | 99.29% | 35 |
| 2018 | 32 | 267 | 47,109 | 100% | 100% | 97% | 91% | 91% | 730 | 725 | 99.32% | 25 |
| 2019 | 32 | 267 | 47,260 | 100% | 100% | 96% | 88% | 88% | 731 | 731 | 100.00% | 0 |
| 2020 | 32 | 269 | 47,705 | 100% | 100% | 96% | 88% | 88% | 775 | 773 | 99.74% | 14 |
| 2021 | 32 | 285 | 49,922 | 100% | 100% | 96% | 89% | 89% | 786 | 783 | 99.62% | 21 |
| 2022 | 32 | 284 | 49,434 | 100% | 100% | 96% | 87% | 87% | 750 | 747 | 99.60% | 20 |
| 2023 | 32 | 285 | 49,665 | 100% | 100% | 95% | 86% | 86% | 724 | 722 | 99.72% | 5 |
| 2024 | 32 | 285 | 49,492 | 100% | 100% | 96% | 86% | 86% | 746 | 738 | 98.93% | 50 |
| 2025 | 32 | 285 | 48,771 | 100% | 100% | 95% | 86% | 86% | 758 | 756 | 99.74% | 13 |
| 2026 | 32 | 224 | 38,996 | 100% | 99% | 95% | 86% | 86% | 590 | 586 | 99.32% | 24 |
| **All** | | | | | | | | | **19,405** | **19,312** | **99.52%** | **539** |

Of the 93 that differ, 91 differ only in receiving yards, one game each, by 539 yards in
total. In 90 of those games a play had two or more laterals: play-by-play names only the
last receiver, so the yards of a player in the middle can't be credited. The other one
(2015_12_OAK_TEN, 12 yards) is a disagreement between nflverse's two sources. The last two
of the 93 are one play in 2004_14_NO_DAL, where a receiver threw a second, illegal pass and
play-by-play names that player as the passer of the quarterback's 14 yards. A dbt test
checks the other six stats for every player and season on every run and lets only that play
through. Receiving yards aren't tested; the table above measures them.
