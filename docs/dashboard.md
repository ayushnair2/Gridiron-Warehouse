# The dashboard

The detail behind the [README](../README.md): how the app reads its data, what each of its 23 pages
does, and the rules they all follow.

## How it runs

`uv run streamlit run dashboard/app.py` reads the local
warehouse (set `DBT_SCHEMA` to preview another dbt build). With `GRIDIRON_DATA_SOURCE=snapshot` it reads the published release
instead, and never opens a database or reads `.env`;
[dashboard/public_app.py](../dashboard/public_app.py) is that mode with nothing to set, and
[dashboard/requirements.txt](../dashboard/requirements.txt) is its dependency list (the
root `requirements.txt` belongs to the Airflow image). Both modes load the same datasets
and slice them the same way in pandas, so a page can't differ between them. The large
ones load one season at a time, only when a page needs that season. If a new snapshot
can't be downloaded, the app keeps serving the last good copy with a notice saying how
old it is; with no copy at all it says so instead of failing. Every page's footer gives
the data date, the nflverse attribution, a link to this repository and a note that
projections are model estimates.

## The pages

Twenty-three pages in one design, a dense analytics terminal: black, monospaced, ruled panes, one
focal point a page. [dashboard/theme.py](../dashboard/theme.py) and
[dashboard/components.py](../dashboard/components.py) hold all of it, so pages don't style
themselves, and a test keeps it that way. Terms with a dotted underline define themselves on
hover or tap, from one glossary. A phone shows fewer columns first, with the rest a tap away.
The font, Iosevka Charon Mono (SIL Open Font License), is served by the app itself, 16 KB a
weight.

- **Home:** the season and last complete week, when the data last changed, a question
  box and a player search, top-10 leaders on offence, the top five in sacks and interceptions, award favourites (model estimates), and
  risers: the biggest change in EPA-per-play percentile over the last four weeks,
  ranked among players at the same position who cleared a volume floor in both spans
  (plays per week: QB 25, RB 10, WR 6, TE 5), with both sample sizes shown. Below them, up to five
  **graphics of the week**, picked by fixed rules, none of them matched in more than half of weeks, each saying how rare its number is, with a
  download button ([how they are chosen and checked](engineering.md#publishing-the-snapshot)).
- **Search:** plain questions, answered with a sentence and a table or chart. It covers
  leaders ("most passing yards 2024"), a player's season or career ("Lamar Jackson EPA by
  season"), compares ("Allen vs Mahomes 2025"), team rankings and seasons ("best offense
  2001"), passing maps ("Mahomes deep passing 2023"), situations ("Eagles defense third
  down 2024"), receiver usage ("top target share 2024"), similar seasons ("seasons like
  Randy Moss 2003") and games ("Bills vs Chiefs 2021", "super bowl 2016"). Rule-based: a
  fixed set of query types, a closed stat vocabulary, and answers computed from the
  dashboard's own datasets, so user text never reaches SQL. The interpretation is always
  shown. "Per game" divides the season total by games played, and a rate asked per game
  is refused. "Ever" and "all time" are read as since 1999, and the answer says so. A name
  shared by several players narrows only by what the question states (season, team, position word); in a compare, it
  resolves only if exactly one of them qualified at the compared position that season, so
  "Allen vs Mahomes 2025" answers Josh Allen and "Allen vs Kelce 2023" lists the options.
  A misspelled name gets suggestions rather than an answer.
  - *Passer rating* can be a game's, a season's or a career's. When a question doesn't say, the page says which it chose
    ("highest passer rating in the playoffs" is whole careers) and offers the others.
  - *AI reader* ([dashboard/ai.py](../dashboard/ai.py)), only when a Gemini key is set, which it isn't on the live site: a question the rules refuse, or read
    with words left over, goes to Google's Gemini, which fills in a Stat Finder search. It never writes a number, and what
    it returns is checked against the question before it is used. The answer is labelled "Read by AI", shows how it was read and
    links to the same search in the Stat Finder. [How it is kept honest](engineering.md#the-ai-reader).
- **Stat Finder and Records:** build a question over every game, season or career since 1999
  ("QB games with 300+ pass yards and 3+ pass TDs since 2010"), with up to six filters, any
  sort and a link that holds it all. Records lists the leaders, labelled "since 1999" because
  older ones aren't here. Both run on one engine ([dashboard/finder.py](../dashboard/finder.py)),
  which also gives each question its title, its minimum volume and the seasons left out
  because a stat wasn't recorded. Passer rating is the one rate that is a formula on five totals and not one total over another.
- **Defenders, Kickers, Punters and Returners:** leaderboards, percentiles within the position
  group, and player pages with game logs and careers. Punters are read by net average, which takes
  off return yards and 20 yards a touchback. Punt and kickoff returners are ranked apart, and
  qualify with 0.75 returns per team game: the league's own 1.25 would leave two kickoff
  returners in 2023 and in 2024.
- **All Players:** everyone on a roster since 1999, 16,605 people, by name, position, team or season. It is the page for those no
  stat counts: blockers, long snappers, backups. A profile has the teams and status by season, draft, size, college, and
  regular-season games and snaps from 2012 on. Starts are Pro Football Reference's seasons as main starter, for drafted players.
  Whatever a source lacks says "not recorded". Search opens it for a name that has no stats anywhere.
- **Where They Rank:** pick a player, and every suitable stat is checked for the ones they stand out in: the lead, the top 3, 5 or 10, the top
  10% or 25%. Compared with the position, a wider group or everyone; over this season, any seasons, two dates, the last few
  games or since 1999; or weaknesses instead. Each row gives the rank, how many were ranked, who leads and the minimum, opens the same
  list in the Stat Finder where there is one, and makes a graphic. When nothing fits it says so, shows the three closest and offers
  other questions that were checked first. [The rules](engineering.md#where-they-rank).
- **Season:** any season's standings in that season's divisions, playoffs, leaders and award
  winners. The order comes from the NFL's tiebreakers ([dashboard/seeding.py](../dashboard/seeding.py)),
  which give the real playoff field and the right home team in all 282 conference playoff games
  from 1999 to 2025. From eight games each it also shows who would be in the playoffs if the
  season ended now. It doesn't work out who has clinched.
- **Matchups:** each upcoming game, with one side's strengths against the other's weaknesses
  as ranks of 32, injuries, form and past meetings. The game model's estimate of who wins is shown
  above, with what drives it and how the betting line did better in the tests.
- **Draft:** every class since 1980 by pick and by team, against what each pick usually
  returns. The last two classes are marked too early to judge.
- **Graphics Studio:** a "Make graphic" button on every leaderboard, player page, comparison,
  chart and search answer opens it with that stat loaded. Eight templates in three sizes, with
  title, colours and row count to choose, a live preview and a PNG to download. The address
  holds the question, never a number: the image is rebuilt from the same functions as the page,
  and the line giving the filters, seasons, minimum volume, date and credit can't be edited.
- **Games:** every played game since 1999, playoffs included, by season, week or round,
  and team. A game's page has nflverse's win probability through the game with the six
  biggest plays numbered on the line and listed below it, then team and player box
  scores. The three games with no play-by-play say so.
- **Player:** search keyed on `player_id`, shareable `?player=<id>&season=<year>` URL,
  jersey-number badge in team colours, ranked stat tiles, percentile bars against
  qualified players at the position, game-by-game EPA with a 4-game rolling average,
  career table, and the rest-of-season projection with its measured coverage. One further
  section at a time, so only its data loads:
  - *Passing map* (2006 on): throws by depth and direction for a passer, or to a receiver,
    shaded against the league in the same zone; zones under 10 throws aren't shaded.
  - *Situations*: EPA, success rate and completion rate by down, distance, red zone,
    quarter and score, against the league, with the play count on every row.
  - *Receiving usage*: target share, air-yards share and depth of target.
  - *Similar seasons*: the ten closest seasons since 1999, with the size of the gap and
    the method. It describes stat lines and isn't a forecast.
- **Compare:** 2–4 player-seasons at one position, offence, defenders, kickers,
  punters and returners included, any seasons, side by side with percentiles and a trend over the season; shareable URL.
- **Explorer:** a scatter of any two metrics above a ranked leaderboard; each metric
  cell shows the value and its percentile among qualified players.
- **Teams:** offence against defence for every team in a season, rankings, and a page
  per team with its weekly trend, top players, games and situational splits. A team goes
  by its name of the season (the 2000 Rams are in St. Louis). Defence is the opponent's
  offensive row in the same games, so it is EPA per play allowed.
- **Award Races, Projections, Methods, QB Efficiency:** model estimates with their
  main factors, held-out accuracy and assumptions, defensive awards included; projected season
  totals; backtests of every model, definitions and the early-vs-late regression; and the original
  QB table, kept because CPOE appears nowhere else.

## Rules the components follow

Team colours identify a team and never encode a value; blue is
better or above, orange is worse or below, a pair that stays distinct under every common
colour-vision deficiency, and the number is always printed beside the colour; a team goes by
the name and code it used that season; every rate
is a season total divided by a season total. Qualifiers are the NFL record-book
minimums: 14 attempts, 6.25 carries or 1.875 receptions per team game.

## Memory and load

Loaded tables are cached once per server and shared by every visitor, using pandas
copy-on-write so no page can change the shared copy. On 1 January 2027, in the 600 MB container below, one walk of 52 pages peaked at 480 MB, against 474 MB for the version before
on 45 pages with the same data. In December, in a Linux container capped at 600 MB with no
swap, the process peaked at 427 MB on a walk of 47 pages, 455 MB with eight people making 100
graphics at once, and 465 MB with eight visitors opening 112 pages after that, with no failed page.

Three pages run at a time, whoever asks: Python runs one thread at a time, and with sixteen page
scripts going at once two fifths of the CPU went on passing the turn round. With that and with memory
cleaned up every ten seconds instead of after every page, 16 simulated visitors were served 4.1
pages and graphics a second instead of 1.7, and the median wait fell from 9.3 s to 3.8 s.
