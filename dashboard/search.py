"""Plain-question search, rule-based, over data the app has already loaded.

A question is parsed into one of a fixed set of query types and answered with pandas
from the cached season and team tables. No SQL is built from user text; nothing here
runs a query at all. The larger datasets (splits, passing zones, receiver usage, similar
seasons, games, defenders, kickers, every player-game) come in as Loaders, called only
inside the answer that needs one.

Never guess: a name resolves only by exact full name, or by a last name that leaves one
player after narrowing by the stated season, the position in play, and qualification
(each narrowing is reported). Otherwise the options are listed. Misspelled names get
"did you mean", not an answer. Search's own words are a closed vocabulary, so a near-miss
there ("pasing yards") is corrected and the correction shown (_respelt). The newer question types
(everything but one season of offence, compares and team rankings) refuse when a word is
left over; the older ones answer, and open with the words they didn't use (_say_unused).

One word can mean two stats: "interceptions" are caught by defenders and thrown by
quarterbacks. The position, the player or the wording decides; without any, the usual
reading is taken, said, and the other one offered (Answer.readings).
"""

import datetime as dt
import difflib
import re
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from typing import Callable
from zoneinfo import ZoneInfo

import pandas as pd

import defence
import finder
import metrics
import rosters
import seasonhub as hub
import standout

MAX_LEN = 160

# stat phrase -> (season-table column, label, format, position group it belongs to)
STATS = {
    "passing yards": ("passing_yards", "passing yards", ",.0f", "QB"),
    "pass yards": ("passing_yards", "passing yards", ",.0f", "QB"),
    "passing touchdowns": ("passing_tds", "passing TDs", ".0f", "QB"),
    "passing tds": ("passing_tds", "passing TDs", ".0f", "QB"),
    "pass tds": ("passing_tds", "passing TDs", ".0f", "QB"),
    "touchdown passes": ("passing_tds", "passing TDs", ".0f", "QB"),
    "td passes": ("passing_tds", "passing TDs", ".0f", "QB"),
    **{p: ("interceptions", "interceptions thrown", ".0f", "QB") for p in (
        "interceptions", "interception", "ints", "interceptions thrown", "ints thrown", "thrown interceptions")},
    "sacks taken": ("sacks", "sacks taken", ".0f", "QB"),
    "completion percentage": ("completion_pct", "completion %", ".1f", "QB"),
    "completion rate": ("completion_pct", "completion %", ".1f", "QB"),
    **{p: ("passer_rating", "passer rating", ".1f", "QB") for p in ("passer rating", "passer ratings")},
    "yards per attempt": ("yards_per_attempt", "yards per attempt", ".2f", "QB"),
    "epa per dropback": ("epa_per_dropback", "EPA per dropback", "+.3f", "QB"),
    "rushing yards": ("rushing_yards", "rushing yards", ",.0f", None),
    "rush yards": ("rushing_yards", "rushing yards", ",.0f", None),
    "rushing touchdowns": ("rushing_tds", "rushing TDs", ".0f", None),
    "rushing tds": ("rushing_tds", "rushing TDs", ".0f", None),
    "rush tds": ("rushing_tds", "rushing TDs", ".0f", None),
    "carries": ("carries", "carries", ".0f", None),
    "yards per carry": ("yards_per_carry", "yards per carry", ".2f", "RB"),
    "epa per carry": ("rush_epa_per_carry", "EPA per carry", "+.3f", "RB"),
    "receiving yards": ("receiving_yards", "receiving yards", ",.0f", None),
    "rec yards": ("receiving_yards", "receiving yards", ",.0f", None),
    "receiving touchdowns": ("receiving_tds", "receiving TDs", ".0f", None),
    "receiving tds": ("receiving_tds", "receiving TDs", ".0f", None),
    "rec tds": ("receiving_tds", "receiving TDs", ".0f", None),
    "touchdown catches": ("receiving_tds", "receiving TDs", ".0f", None),
    "receptions": ("receptions", "receptions", ".0f", None),
    "catches": ("receptions", "receptions", ".0f", None),
    "targets": ("targets", "targets", ".0f", None),
    "yards per target": ("yards_per_target", "yards per target", ".2f", None),
    "catch rate": ("catch_rate", "catch %", ".1f", None),
    "epa per target": ("rec_epa_per_target", "EPA per target", "+.3f", None),
    "epa per play": ("epa_per_play", "EPA per play", "+.3f", None),
    "total epa": ("total_epa", "total EPA", ".1f", None),
    "epa": ("total_epa", "total EPA", ".1f", None),
    "touchdowns": ("total_tds", "total TDs", ".0f", None),
    "tds": ("total_tds", "total TDs", ".0f", None),
}
# a plain "yards": the player's main ones, settled by position (see _main_yards)
YARDS = ("yards", "yards", ",.0f", None)
# rates need a volume floor to mean anything; leaders for these use qualified players
RATES = {"completion_pct", "passer_rating", "yards_per_attempt", "epa_per_dropback", "yards_per_carry",
         "rush_epa_per_carry", "yards_per_target", "catch_rate", "rec_epa_per_target", "epa_per_play"}
LOWER_IS_BETTER = {"interceptions", "sacks", "interceptions_pg", "sacks_pg"}
# counting stats that can be shown per game (season total / games played), and the format
PER_GAME = {"passing_yards": ".1f", "passing_tds": ".2f", "interceptions": ".2f", "sacks": ".2f",
            "rushing_yards": ".1f", "rushing_tds": ".2f", "carries": ".1f", "receiving_yards": ".1f",
            "receiving_tds": ".2f", "receptions": ".1f", "targets": ".1f", "total_epa": ".2f",
            "total_tds": ".2f"}
# plural nouns in stat labels, for counts of exactly one ("1 receiving TD", "1 game")
SINGULAR = {"TDs": "TD", "yards": "yard", "carries": "carry", "receptions": "reception",
            "targets": "target", "interceptions": "interception", "sacks": "sack", "games": "game",
            "tackles": "tackle", "hits": "hit", "fumbles": "fumble", "recoveries": "recovery", "passes": "pass",
            "pressures": "pressure", "safeties": "safety", "goals": "goal", "points": "point", "seasons": "season"}
PER_GAME_WORDS = re.compile(r"\b(?:per game|a game|each game|per contest|per g)\b")
POSITIONS = {"qb": "QB", "qbs": "QB", "quarterback": "QB", "quarterbacks": "QB", "rb": "RB",
             "rbs": "RB", "running back": "RB", "running backs": "RB", "wr": "WR", "wrs": "WR",
             "receiver": "WR", "receivers": "WR", "wide receiver": "WR", "wide receivers": "WR",
             "te": "TE", "tes": "TE", "tight end": "TE", "tight ends": "TE"}
UP = {"most", "top", "best", "highest", "leader", "leaders", "led", "lead", "leading", "max", "more"}
DOWN = {"fewest", "least", "lowest", "worst", "min"}
SERIES = {"by season", "per season", "each season", "every season", "career", "by year", "per year"}
LEADING = re.compile(r"\b(?P<lead>(?:leading|top|best(?! receiver))(?: \d\d?)?) (?P<who>rusher|passer(?! rating)|receiver)s?\b")
RANKING = UP | DOWN | {"leads"}
STAT_SURNAMES = {"rushing", "rush", "pass"}  # in a ranking question these are the stat, unless a first name comes with them
TEAM_SIDES = {"offense": "off", "offence": "off", "offenses": "off", "offences": "off",
              "defense": "def", "defence": "def", "defenses": "def", "defences": "def",
              "team": "net", "teams": "net"}
VS = re.compile(r"\s+(?:vs\.?|versus|v\.?)\s+")
OUT_OF_SCOPE = {"super bowl", "odds", "bet", "betting", "salary", "contract", "injury",
                "injured", "fantasy", "playoff", "playoffs", "postseason", "weather", "coach", "coaches"}
# if one of these can't be used, the answer would be about another stat, so there is none
KICKING_WORDS = {"punt", "punts", "punting", "kick", "kicks", "kicking", "kickoff", "kickoffs", "return", "returns", "returned", "returning"}
# well-known nicknames that can only mean one player
NICKNAMES = {
    "megatron": "Calvin Johnson", "gronk": "Rob Gronkowski", "cmc": "Christian McCaffrey", "beast mode": "Marshawn Lynch",
    "jsn": "Jaxon Smith Njigba", "ochocinco": "Chad Johnson", "ocho cinco": "Chad Johnson", "tb12": "Tom Brady", "big ben": "Ben Roethlisberger",
    "matty ice": "Matt Ryan", "honey badger": "Tyrann Mathieu", "king henry": "Derrick Henry", "obj": "Odell Beckham",
    "revis island": "Darrelle Revis", "fitzmagic": "Ryan Fitzpatrick", "zeke": "Ezekiel Elliott",
    "tua": "Tua Tagovailoa", "arsb": "Amon Ra St Brown", "mvs": "Marquez Valdes Scantling", "pacman jones": "Adam Jones",
    "peanut tillman": "Charles Tillman", "hollywood brown": "Marquise Brown", "scary terry": "Terry McLaurin", "legatron": "Greg Zuerlein",
    "seabass": "Sebastian Janikowski", "muscle hamster": "Doug Martin", "snacks harrison": "Damon Harrison", "dangeruss": "Russell Wilson",
    "the sheriff": "Peyton Manning", "deebo": "Deebo Samuel", "saquon": "Saquon Barkley", "bijan": "Bijan Robinson"}
# words never read as a last name, whatever the roster says
FILLER = {"who", "what", "the", "in", "of", "a", "an", "for", "with", "and", "had", "has", "have",
          "show", "me", "stats", "stat", "season", "seasons", "year", "nfl", "league", "is", "was",
          "did", "do", "by", "per", "each", "every", "this", "last", "current", "compare", "to",
          "regular", "all", "time", "game", "games", "his", "her", "their", "on", "at", "how",
          "many", "much", "from", "does", "were", "are", "when", "it", "its", "be"} | UP | DOWN
MAX_OPTIONS = 12
# a ranking over these would need several seasons added up
MANY_SEASONS = re.compile(r"\b(?:all time|ever|in history|since|decade|career|\d{4}s|"
                          + "|".join(SERIES - {"career"}) + r")\b")
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}

# names a franchise used before its present one, back to the first draft held; its data is under the
# current team code. The same rows as dbt's team_names seed
OLD_NAMES = [("ARI", "St. Louis Cardinals", 1980, 1987), ("ARI", "Phoenix Cardinals", 1988, 1993), ("IND", "Baltimore Colts", 1980, 1983),
             ("LA", "St. Louis Rams", 1995, 2015), ("LAC", "San Diego Chargers", 1980, 2016), ("LV", "Oakland Raiders", 1980, 1981),
             ("LV", "Los Angeles Raiders", 1982, 1994), ("LV", "Oakland Raiders", 1995, 2019), ("TEN", "Houston Oilers", 1980, 1996),
             ("TEN", "Tennessee Oilers", 1997, 1998), ("WAS", "Washington Redskins", 1980, 2019), ("WAS", "Washington Football Team", 2020, 2021)]
# the ones in use since the games start; only a draft question can mean an older one
FORMER_NAMES = [(code, name, max(first, 1999), last) for code, name, first, last in OLD_NAMES if last >= 1999]
# what fans call them, where it can mean only one team
SHORT_NAMES = {"niners": "SF", "pats": "NE", "bucs": "TB", "jags": "JAX"}
FORMER_SHORT = {"st louis": "LA", "san diego": "LAC", "oakland": "LV", "redskins": "WAS"}

# award phrase -> its key. Five have a race this season (views/awards.py); past winners of all are held
RACES = {"MVP": ("mvp", "mvps", "mvp award", "mvp awards", "most valuable player"), "OPOY": ("opoy", "offensive player of the year", "offensive player of year"),
         "OROY": ("oroy", "offensive rookie of the year", "offensive rookie of year", "rookie of the year"),
         "DPOY": ("dpoy", "defensive player of the year", "defensive player of year"),
         "DROY": ("droy", "defensive rookie of the year", "defensive rookie of year")}
DEFENCE_RACES = {"DPOY", "DROY"}  # added after the others, so older data lacks them
AWARDS = {p: key for key, phrases in {
    **RACES, "CPOY": ("cpoy", "comeback player of the year", "comeback player of year", "comeback player"),
    "SBMVP": ("super bowl mvp", "sb mvp", "super bowl most valuable player")}.items() for p in phrases}
AWARD_NAMES = {key: name for key, (name, _) in hub.AWARDS.items()}
AWARD_FILLER = {"will", "race", "races", "odds", "favourite", "favorite", "favourites", "favorites", "award", "awards", "going",
                "should", "winning", "candidates", "chances", "predictions", "prediction", "past", "previous", "list", "nfl", "winners", "named"}

PLAYOFFS = {"playoff", "playoffs", "postseason"}
GAME_RANKINGS = {"comeback", "comebacks", "upset", "upsets", "blowout", "blowouts", "closest game",
                 "closest games", "highest scoring", "game winning drive", "game winning drives"}
GAME_FILLER = {"play", "played", "meet", "met", "beat", "won", "win", "winner", "score", "scores",
               "result", "results", "matchup", "matchups", "against", "between", "vs", "versus", "v",
               "or", "at"}
COMING = {"next", "next game", "upcoming", "preview", "matchup preview", "due"}
# a question about a game to come: who will win it
FORECAST = re.compile(r"\bwill (?:\w+ ){0,4}(?:win|beat)\b|\bwho (?:wins|is going to win)\b|\bpredict(?:ions?|ed)?\b|\btonights?\b|\bnext (?:\w+ ){0,3}game\b")
FORECAST_FILLER = {"will", "wins", "tonight", "tonights", "today", "prediction", "predictions", "predicted", "predict", "next", "going", "game", "games",
                   "football", "outcome", "week", "chances", "chance"}
# one team's games: a word that asks about them, and the words that can stand beside it
TEAM_GAME_WORDS = {"won", "win", "wins", "lost", "lose", "loss", "score", "scores", "result", "results", "game", "games", "next", "schedule", "play",
                   "playing", "played", "beat"}
TEAM_GAME_FILLER = {"latest", "recent", "final", "week", "yesterday", "today", "day", "date", "monday", "thursday", "friday", "saturday", "sunday",
                    "night", "after", "upcoming", "last", "nfl", "football", "win", "wins", "lost", "lose", "loss", "schedule", "playing"}
RECORD_WORDS = {"record", "won", "win", "wins", "lost", "loss", "losses"}
GAME_STAGES = {"WC": "Wild card", "DIV": "Divisional round", "CON": "Conference championship",
               "SB": "Super Bowl"}

# --- situations, throw zones and usage: closed vocabularies like STATS ---------------
AIR_YARDS_FROM = 2006
_ORDINALS = {"1": ("first", "1st"), "2": ("second", "2nd"), "3": ("third", "3rd"), "4": ("fourth", "4th")}
SPLITS = {
    **{f"{w} {noun}": ("down", v) for v, ws in _ORDINALS.items() for w in ws for noun in ("down", "downs")},
    **{f"{w} quarter": ("quarter", v) for v, ws in _ORDINALS.items() for w in ws},
    **{f"q{v}": ("quarter", v) for v in _ORDINALS},
    "overtime": ("quarter", "OT"), "ot": ("quarter", "OT"),
    "short yardage": ("distance", "short"), "medium yardage": ("distance", "medium"),
    "long yardage": ("distance", "long"),
    **{p: ("red_zone", "inside 20") for p in ("red zone", "redzone", "inside the 20", "inside 20",
                                              "inside the red zone")},
    **{p: ("red_zone", "outside 20") for p in ("outside the red zone", "outside the 20", "outside 20")},
    **{p: ("score", "behind by 9+") for p in ("trailing", "losing", "when behind", "while behind", "when down",
                                              "from behind", "behind by 9")},
    **{p: ("score", "ahead by 9+") for p in ("when leading", "while leading", "when ahead", "while ahead",
                                             "when winning", "ahead by 9")},
    **{p: ("score", "within 8") for p in ("within 8", "within one score", "one score game", "one score games",
                                          "close game", "close games")},
}
# (split, value) -> (table label, wording in the headline)
SPLIT_TEXT = {
    **{("down", v): (f"{ws[1]} down", f"on {ws[0]} down") for v, ws in _ORDINALS.items()},
    **{("quarter", v): (f"{ws[1]} quarter", f"in the {ws[0]} quarter") for v, ws in _ORDINALS.items()},
    ("quarter", "OT"): ("Overtime", "in overtime"),
    ("distance", "short"): ("1–3 yards to go", "with 1–3 yards to go"),
    ("distance", "medium"): ("4–6 yards to go", "with 4–6 yards to go"),
    ("distance", "long"): ("7+ yards to go", "with 7 or more yards to go"),
    ("red_zone", "inside 20"): ("Red zone", "in the red zone"),
    ("red_zone", "outside 20"): ("Outside the red zone", "outside the red zone"),
    ("score", "within 8"): ("Within 8 points", "with the score within 8 points"),
    ("score", "ahead by 9+"): ("Ahead by 9+", "when ahead by 9 or more"),
    ("score", "behind by 9+"): ("Behind by 9+", "when behind by 9 or more"),
}
SPLIT_NAMES = {"down": "down", "distance": "distance to go", "red_zone": "red zone", "quarter": "quarter",
               "score": "score margin"}
SPLIT_UNITS = {"passing": ("dropback", "dropbacks"), "rushing": ("carry", "carries"),
               "receiving": ("target", "targets"), "offence": ("play", "plays"), "defence": ("play", "plays")}
DOWN_AND_DISTANCE = re.compile(r"\b(?:first|second|third|fourth|1st|2nd|3rd|4th) and (?:\d+|short|medium|long|goal|inches)\b")

ZONES = {
    **{p: ("deep", None) for p in ("deep", "deep ball", "deep balls", "long ball", "downfield")},
    "medium": ("medium", None), "intermediate": ("medium", None), "short": ("short", None),
    "behind the line of scrimmage": ("behind", None), "behind the line": ("behind", None),
    **{p: (None, "middle") for p in ("over the middle", "across the middle", "down the middle", "middle")},
    **{p: (None, "left") for p in ("to the left", "left side", "left")},
    **{p: (None, "right") for p in ("to the right", "right side", "right")},
    **{p: (None, None) for p in ("passing map", "pass map", "throw map", "passing zones")},
}
# everyday words: a zone only beside a depth or a throwing word ("right now" is neither)
WEAK_ZONES = {"left", "right", "middle"}
THROWING = re.compile(r"\b(?:pass|passes|passing|throw|throws|throwing|thrown|targets?|catches)\b")
DEPTHS = {"behind": "behind the line", "short": "0–9 air yards", "medium": "10–19 air yards",
          "deep": "20+ air yards"}
DIRECTIONS = ["left", "middle", "right"]

USAGE = {
    **{p: "target_share" for p in ("target share", "targets share", "share of targets", "share of the targets")},
    **{p: "air_yards_share" for p in ("air yards share", "air yard share", "share of air yards",
                                      "share of the air yards")},
    **{p: "depth_of_target" for p in ("average depth of target", "depth of target", "average target depth",
                                      "average target", "adot")},
    **{p: "air_yards" for p in ("receiving air yards", "air yards")},
}
USAGE_COLS = {"target_share": ("target share", ".1%"), "air_yards_share": ("air-yards share", ".1%"),
              "depth_of_target": ("average depth of target", ".1f"), "air_yards": ("receiving air yards", ",.0f")}

SIMILAR = re.compile(
    r"\b(?:most )?similar(?: seasons?| players?)?(?: to)?\b|\bcomparable(?: seasons?)?(?: to)?\b"
    r"|\b(?:seasons?|years?|players?|qbs?|rbs?|wrs?|tes?|receivers?|quarterbacks?|running backs?|tight ends?) like\b"
    r"|^like\b")

ROLE_WORDS = {
    **{w: "passing" for w in ("passing", "passes", "pass", "passer", "throw", "throws", "throwing", "thrown",
                              "dropbacks")},
    **{w: "rushing" for w in ("rushing", "rush", "rushes", "running", "run", "runs", "rusher")},
    **{w: "receiving" for w in ("receiving", "as a receiver", "catching", "target")},
}
STAT_ROLE = {
    **{c: "passing" for c in ("passing_yards", "passing_tds", "interceptions", "sacks", "completion_pct",
                              "yards_per_attempt", "epa_per_dropback")},
    **{c: "rushing" for c in ("rushing_yards", "rushing_tds", "carries", "yards_per_carry", "rush_epa_per_carry")},
    **{c: "receiving" for c in ("receiving_yards", "receiving_tds", "receptions", "targets", "yards_per_target",
                                "catch_rate", "rec_epa_per_target")},
}
TOPIC_FILLER = {"play", "plays", "played", "situation", "situations", "when", "while", "he", "they", "him",
                "them", "from", "does", "were", "there", "ball", "yardage", "deepest", "biggest", "shortest",
                "map", "split", "splits", "or", "area"}

# --- defenders, kickers, punters and returners ----------------------------------------
# phrase -> (table, defence.STATS key). "interceptions" is in STATS: which one is meant depends
SPECIALIST_STATS = {p: (side, key) for side, stats in {
    "defence": {
        "sacks": ("sacks", "sack"), "tackles": ("tackles", "tackle", "total tackles", "combined tackles"),
        "solo_tackles": ("solo tackles", "solo tackle"),
        "tackles_for_loss": ("tackles for loss", "tackle for loss", "tfl", "tfls"),
        "qb_hits": ("qb hits", "qb hit", "quarterback hits"),
        "interceptions": ("interceptions caught", "interceptions made", "defensive interceptions", "interceptions by defenders"),
        "interception_yards": ("interception return yards", "interception yards"),
        "passes_defended": ("passes defended", "pass defended", "pass breakups", "pass breakup", "passes broken up"),
        "forced_fumbles": ("forced fumbles", "forced fumble", "fumbles forced"),
        "fumble_recoveries": ("fumble recoveries", "fumble recovery", "fumbles recovered"),
        "defensive_tds": ("defensive touchdowns", "defensive tds", "defensive touchdown"),
        "safeties": ("safeties scored",), "snaps": ("defensive snaps",),
        "pressures": ("pressures", "qb pressures", "quarterback pressures"),
        "missed_tackle_pct": ("missed tackle percentage", "missed tackle rate", "missed tackle %", "missed tackles"),
        "yards_per_target": ("yards allowed per target", "yards per target allowed"),
        "completion_pct_allowed": ("completion percentage allowed", "completion % allowed", "completion rate allowed")},
    "kicking": {
        "fg_pct": ("field goal percentage", "field goal %", "field goal pct", "field goal accuracy", "fg percentage", "fg%", "fg %"),
        "fg_made": ("field goals made", "field goals", "field goal", "fgs", "made field goals"),
        "fg_att": ("field goal attempts", "field goals attempted"), "fg_long": ("longest field goal", "longest field goals", "longest kick"),
        "fg_made_50": ("50 plus yard field goals", "50 yard field goals", "field goals from 50 yards", "field goals from 50"),
        "fg_pct_50": ("50 plus yard field goal percentage", "50 yard field goal percentage"),
        "pat_made": ("extra points made", "extra points", "extra point"), "pat_pct": ("extra point percentage", "extra point %"),
        "winning_fg_made": ("game winning field goals", "game winning kicks"), "points": ("points", "kicking points")},
    "punting": {
        "punts": ("punts", "punt", "punted"), "fair_catches": ("fair catches forced", "fair catches"), "punt_yards": ("punt yards", "punting yards"),
        "punt_avg": ("punt average", "punting average", "yards per punt", "gross punting average", "gross average"),
        "net_avg": ("net punting average", "net punt average", "net average", "net punting", "net yards per punt"),
        "inside_20": ("punts inside the 20", "punts inside 20", "inside the 20 punts", "inside20 punts"), "punt_long": ("longest punt", "longest punts"),
        "touchbacks": ("punt touchbacks", "touchbacks"), "punts_blocked": ("punts blocked", "blocked punts")},
    "return": {f"{kind}_{key}": tuple(f"{w} {p}" for w in words for p in phrases)
               for kind, words in (("punt", ("punt",)), ("kickoff", ("kickoff", "kick"))) for key, phrases in {
        "returns": ("returns", "return"), "return_yards": ("return yards",),
        "return_avg": ("return average", "return avg", "yards per return"),
        "return_tds": ("return tds", "return touchdowns", "return td", "return touchdown", "returns for a touchdown", "returns for touchdowns", "tds", "touchdowns", "td", "touchdown")}.items()},
}.items() for key, phrases in stats.items() for p in phrases}
# position word -> group; the Defenders page has no finer groups than these
SPECIALISTS = {p: group for group, phrases in {
    "ALL": ("defender", "defenders", "defensive player", "defensive players"),
    "DL": ("defensive lineman", "defensive linemen", "defensive end", "defensive ends", "defensive tackle", "defensive tackles", "dl",
           "d line", "defensive line"),
    "LB": ("linebacker", "linebackers", "lb", "lbs"),
    "DB": ("defensive back", "defensive backs", "cornerback", "cornerbacks", "db", "dbs", "safety", "safeties"),
    "K": ("kicker", "kickers", "placekicker", "placekickers"), "P": ("punter", "punters"),
    # "returner" alone is read as punts, and the answer says so
    "PR": ("punt returner", "punt returners", "returner", "returners"),
    "KR": ("kick returner", "kick returners", "kickoff returner", "kickoff returners")}.items() for p in phrases}
FINER = {"defensive end", "defensive ends", "defensive tackle", "defensive tackles", "cornerback", "cornerbacks", "safety", "safeties"}
TWO_WAY = 10  # tackles in a season before an offensive player's defence is worth offering
TABLES = {"defence": "defender_seasons", "kicking": "kicker_seasons", "punting": "punter_seasons", "return": "returner_seasons"}
PAGES = {"offence": "player", "defence": "defenders", "kicking": "kickers", "punting": "punters", "return": "returners"}
# side -> (what a season of it holds, said of a player, position word, what to ask for)
SIDES = {"defence": ("defensive stats", "plays defence", "defenders", "sacks, tackles, interceptions and the like", "most sacks 2024"),
         "kicking": ("kicks", "is a kicker", "kickers", "field goals, extra points and points", "field goal percentage 2024"),
         "punting": ("punts", "is a punter", "punters", "punts, averages and punts inside the 20", "net punting average 2024"),
         "return": ("returns", "returns kicks", "returners", "punt and kickoff return yards, averages and TDs", "punt return average 2024")}
GROUP_WORDS = {"K": "kicker", "P": "punter", "PR": "punt returner", "KR": "kick returner"}
RETURN_OF = {"PR": "punt_", "KR": "kickoff_"}
RETURNER = 10  # returns since 1999 before a player is known as a returner
# a specialist's season in a sentence, by group
HEADLINE = {"K": ("fg_made", "points"), "P": ("net_avg", "inside_20"), "PR": ("punt_return_yards", "punt_return_tds"),
            "KR": ("kickoff_return_yards", "kickoff_return_tds")}
# what "best" is read as, by group: the first stat of the page's own list
BEST = {"ALL": "sacks", "DL": "sacks", "LB": "tackles", "DB": "interceptions", "K": "fg_pct", "P": "net_avg", "PR": "punt_return_avg",
        "KR": "kickoff_return_avg"}
INTERCEPTIONS = {"interceptions", "interception", "ints"}
THROWN = re.compile(r"\b(?:thrown|throw|throws|threw|throwing|passers?|quarterbacks?|qbs?)\b")
# an offensive stat asked of a defender, where the defender's own stat goes by the same word
SAME_WORD = {"interceptions": "interceptions", "targets": "targets", "yards_per_target": "yards_per_target",
             "completion_pct": "completion_pct_allowed", "total_tds": "defensive_tds"}

# --- questions over many games or seasons: words for a finder.Query ----------------------
FINDER_ONLY = {  # phrase -> key: stats no one-season ranking here has
    "completions": "completions", "pass attempts": "attempts", "passing attempts": "attempts", "yards per catch": "yards_per_catch",
    "yards per reception": "yards_per_catch", "scrimmage yards": "scrimmage_yards", "yards from scrimmage": "scrimmage_yards",
    "scrimmage tds": "scrimmage_tds", "scrimmage touchdowns": "scrimmage_tds"}
FINDER_RETURNS = {p: ("return", key) for key, phrases in {  # punts and kickoffs together
    "return_yards": ("return yards", "total return yards"), "return_tds": ("return tds", "return touchdowns")}.items() for p in phrases}
FINDER_KEYS = {"catch_rate": "catch_pct", "total_epa": "epa"}  # where the two names differ
_FAMILY = {"passing": "passing", "pass": "passing", "rushing": "rushing", "rush": "rushing", "receiving": "receiving", "rec": "receiving"}
UNITS = {  # what can follow a number: phrase -> (table or "?", key)
    **{p: ("offence", f"{key}_yards") for w, key in (*_FAMILY.items(), ("scrimmage", "scrimmage")) for y in ("yard", "yards") for p in (f"{w} {y}", f"{y} {w}")},
    **{p: ("offence", f"{key}_tds") for w, key in _FAMILY.items() for t in ("td", "tds", "touchdown", "touchdowns") for p in (f"{w} {t}", f"{t} {w}")},
    **{p: ("offence", "passing_tds") for p in ("td passes", "td pass", "touchdown passes", "touchdown pass")},
    **{p: ("offence", "receptions") for p in ("reception", "receptions", "catch", "catches")},
    **{p: ("offence", "carries") for p in ("carry", "carries")}, **{p: ("offence", "targets") for p in ("target", "targets")},
    **{p: ("offence", "completions") for p in ("completion", "completions")}, **{p: ("offence", "attempts") for p in ("pass attempt", "pass attempts")},
    **{p: ("offence", "epa") for p in ("total epa", "epa")}, "passer rating": ("offence", "passer_rating"),
    **{p: ("?", "yards") for p in ("yard", "yards")}, **{p: ("?", "tds") for p in ("td", "tds", "touchdown", "touchdowns")},
    **{p: ("?", "interceptions") for p in ("interception", "interceptions", "int", "ints")}, **{p: ("?", "sacks") for p in ("sack", "sacks")},
    **{p: ("offence", "interceptions") for p in ("interceptions thrown", "ints thrown")}, "sacks taken": ("offence", "sacks"),
    **{p: v for p, v in SPECIALIST_STATS.items() if v[1] != "sacks" and not p[0].isdigit() and "%" not in p
       and v[1] in finder.DEFENCE | finder.KICKING | finder.PUNTING | finder.RETURNS},
    **{p: ("defence", "safeties") for p in ("safety", "safeties")}, "point": ("kicking", "points")}
# words around a number -> (keep the number itself?, which side): "no more than 5" is 5 or fewer, "over 5" is 6 or more
_NEVER = r"(?:no|not)"
COMPARE = {"gt": r"over|more than|above|greater than|upwards of", "lt": r"under|fewer than|less than|below",
           "gte": rf"at least|min|minimum|minimum of|{_NEVER} (?:fewer|less) than|{_NEVER} (?:under|below)",
           "lte": rf"at most|max|maximum|maximum of|up to|{_NEVER} (?:more|greater) than|{_NEVER} (?:over|above)"}
AFTER = {"gte": "plus|or more|or better|and up|min|minimum", "lte": "or fewer|or less|max|maximum"}
_BEFORE = "|".join(f"(?P<{k}>{v})" for k, v in COMPARE.items())
_UNIT = "|".join(sorted(map(re.escape, UNITS), key=len, reverse=True))
THRESHOLD = re.compile(rf"\b(?:(?:{_BEFORE})\s+)?(?P<n>\d{{1,5}}(?:p\d)?)\s+(?:(?P<mid>{'|'.join(AFTER.values())})\s+)?"
                       rf"(?P<unit>{_UNIT})\b(?:\s+(?P<after>{'|'.join(AFTER.values())})\b)?")
LONG_KICK = re.compile(rf"\b(?:(?:{_BEFORE})\s+)?(?P<n>\d\d) (?:(?P<mid>plus) )?yard (?P<kick>field goal|punt)s?\b(?! return)")
# "no interceptions", "without throwing an interception": none at all
NONE_OF = re.compile(rf"\b(?:no|zero|without)(?: (?:any|a|an|throwing|taking|scoring|making|allowing|recording))* (?={_UNIT}\b)")
NEGATIONS = {"no", "not", "non", "without", "never", "except", "excluding", "neither", "nor", "didnt", "doesnt", "dont", "isnt", "wasnt",
             "werent", "hasnt", "havent", "hadnt", "arent", "cant", "wont"}
LEVELS = {"game": re.compile(r"\b(?:in|during) (?:a|one|1)(?: single)? game\b|\bsingle games?\b|\b(?:one|1) game\b"),
          "season": re.compile(r"\b(?:in|during) (?:a|one|1)(?: single)? (?:season|year)\b|\bsingle seasons?\b|\b(?:one|1) season\b"),
          "career": re.compile(r"\bcareers?\b")}
EVER = re.compile(r"\b(?:of all time|all time|ever|in (?:nfl |league )?history)\b")
FINDER_FILLER = {"players", "player", "careers", "single", "list", "number", "total", "combined", "together", "which", "threw", "thrown",
                 "throw", "throwing", "ran", "run", "rushed", "caught", "made", "make", "kicked", "scored", "recorded", "record", "records",
                 "holder", "holds", "times", "during", "find", "nfl", "career", "having", "plus", "biggest", "ones", "been",
                 "there", "someone", "anyone", "got", "gotten", "regular", "over", "seasons", "those", "that"}

# --- seasons and drafts -------------------------------------------------------------------
STANDINGS = {"standings", "best record", "best records", "best team record", "league table", "champion", "champions",
             "season recap", "season summary", "playoff bracket", "playoff picture", "playoff teams", "playoff seeds"}
DIVISION = re.compile(r"\b(?P<conf>afc|nfc)(?: (?P<div>east|west|north|south|central))?\b")
DRAFT = re.compile(r"\b(?:nfl )?draft(?:s|ed)?(?: (?:class|classes|picks?))?\b")
DRAFT_FILLER = {"pick", "picks", "class", "biggest", "steals", "steal", "value", "round", "drafted", "history", "who", "bust", "busts", "went"}

# the words that only appear in the patterns above and below
PATTERN_WORDS = """similar comparable seasons years players like since after before until through between during inside outside over under above below
    greater fewer less more least most than and point points draft drafted drafts class classes career careers ever history time standings schedule
    against versus vs rushers rusher passer passers receivers combined first second third fourth quarter down downs short medium long goal
    record records north south east west central average rate percentage accuracy yards yard touchdown touchdowns regular current decade
    tackled field kicker punter return returned longest shortest deepest single game games season week month what which when where whose
    there their these those with without would could should about your like want tell give find good great better worse
    along around change coverage doing either found getting greatest nights pressure receive sound sport
    rookie rookies right wrong today tonight yesterday winning losing scoring leading leaders leader team teams player players""".split()
# leaving these out changes nothing, so they stay a note
SMALL_TALK = {"would", "like", "want", "please", "tell", "know", "right", "now", "currently", "can", "you", "give", "find", "about", "there"}
# the kinds of answer about one season, or about every one: they can't add up a span
SPANLESS = {"leaders", "player_season", "player_seasons", "team_season", "passing_map", "split", "usage", "similar", "specialist", "specialists",
            "specialist_seasons"}


@lru_cache
def _known_words() -> frozenset[str]:
    """Every word of every phrase Search reads, apart from the names of teams and players."""
    phrases = [*STATS, *POSITIONS, *SERIES, *TEAM_SIDES, *OUT_OF_SCOPE, *KICKING_WORDS, *(n for n in NICKNAMES if " " not in n), *FILLER, *AWARDS, *AWARD_FILLER, *PLAYOFFS,
               *GAME_RANKINGS, *GAME_FILLER, *COMING, *FORECAST_FILLER, *TEAM_GAME_WORDS, *TEAM_GAME_FILLER, *RECORD_WORDS, *SPLITS, *ZONES, *USAGE,
               *ROLE_WORDS, *TOPIC_FILLER, *SPECIALIST_STATS, *SPECIALISTS, *FINDER_ONLY, *FINDER_RETURNS, *UNITS, *NEGATIONS, *FINDER_FILLER,
               *STANDINGS, *DRAFT_FILLER, *_SMALL, *PATTERN_WORDS]
    return frozenset(w for p in phrases for w in re.findall(r"[a-z]+", p))


def normalize(text: str) -> str:
    t = text.lower().replace("’", "'")
    t = re.sub(r"[^a-z0-9%'\- ]+", " ", t)
    t = t.replace("'", "")
    return re.sub(r"\s+", " ", t).strip()


def _name_key(name: str) -> str:
    toks = [x for x in normalize(name).replace("-", " ").split() if x not in SUFFIXES]
    return " ".join(toks)


@dataclass
class Answer:
    kind: str                       # leaders | player_seasons | player_season | compare |
                                    # career | team_rank | team_season | passing_map | split | usage |
                                    # similar | games | award | finder | specialists (a ranking) |
                                    # specialist (one season) | specialist_seasons | season |
                                    # draft | ranks (where one player stands out) | rostered (no stats, only rosters) | ambiguous |
                                    # unknown_name | unsupported
    interpretation: list[str] = field(default_factory=list)
    headline: str = ""
    table: pd.DataFrame | None = None
    columns: list[tuple[str, str, str]] = field(default_factory=list)  # (key, label, fmt)
    chart: dict | None = None        # {"x":..., "y":..., "kind": "bar"} for the view to draw
    options: list[tuple[str, str]] = field(default_factory=list)       # (player_id or team, label)
    links: dict = field(default_factory=dict)
    # option player_id -> the same question with that player's full name in it
    followups: dict[str, str] = field(default_factory=dict)
    # everyone a ranking considered, in order: (rows, column, lowest first). `table` is its top
    ranked: tuple[pd.DataFrame, str, bool] | None = None
    query: finder.Query | None = None  # a "finder" answer's question, the same one the Stat Finder runs
    # other ways to read the question: (question, what it asks)
    readings: list[tuple[str, str]] = field(default_factory=list)
    pages: dict[str, str] = field(default_factory=dict)  # option player_id -> the page that has the player
    graphic: bool = True            # False when the numbers aren't a ranking or a player the Studio draws
    board: "Board | None" = None    # what a graphic of `ranked` says
    # for the AI reader (ai.py), which is asked only when the rules refuse or leave words out
    partial: bool = False           # words of the question went unused
    final: bool = False             # refused for a reason the rules are sure of
    read_by_ai: bool = False


@dataclass(frozen=True)
class Board:
    """The words of a leaderboard graphic. Its rows are `ranked`, in order, with a `detail` column."""
    title: str
    scope: str
    label: str
    fmt: str
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Loaders:
    """The datasets only some questions need, as functions that load them (see warehouse.py)."""
    splits: Callable[[int], pd.DataFrame] | None = None
    passing_zones: Callable[[int], pd.DataFrame] | None = None
    receiver_usage: Callable[[], pd.DataFrame] | None = None
    similar_seasons: Callable[[], pd.DataFrame] | None = None
    games: Callable[[], pd.DataFrame] | None = None
    defender_seasons: Callable[[], pd.DataFrame] | None = None
    kicker_seasons: Callable[[], pd.DataFrame] | None = None
    punter_seasons: Callable[[], pd.DataFrame] | None = None
    returner_seasons: Callable[[], pd.DataFrame] | None = None
    award_winners: Callable[[], pd.DataFrame] | None = None
    award_races: Callable[[], pd.DataFrame] | None = None
    team_records: Callable[[], pd.DataFrame] | None = None
    upcoming_games: Callable[[], pd.DataFrame] | None = None
    draft_picks: Callable[[], pd.DataFrame] | None = None
    game_estimates: Callable[[], pd.DataFrame] | None = None
    # a standout.Ask answered: what was found, and its sentence
    ranks: Callable[[standout.Ask], tuple[standout.Found, str]] | None = None
    roster_players: Callable[[], pd.DataFrame] | None = None
    roster_seasons: Callable[[], pd.DataFrame] | None = None
    # a finder.Query answered over every player-game, or None without that data
    find: Callable[[finder.Query], finder.Result | None] | None = None
    team_then: Callable[[str, int], str] = lambda codes, season: codes  # the codes of that season
    teams_then: Callable | None = None  # the same for a whole column; without it, one row at a time


class Names:
    """Players by full name and by last name."""

    def __init__(self, full: dict[str, set] | None = None, last: dict[str, set] | None = None):
        self.full: dict[str, set] = {k: set(v) for k, v in (full or {}).items()}
        self.last: dict[str, set] = {k: set(v) for k, v in (last or {}).items()}

    def add(self, pid: str, name: str, by_last: bool = True) -> None:
        key = _name_key(name)
        self.full.setdefault(key, set()).add(pid)
        toks = key.split()
        # "A.J. Brown" is usually typed "aj brown"
        if len(toks) >= 3 and len(toks[0]) == len(toks[1]) == 1:
            self.full.setdefault(" ".join([toks[0] + toks[1], *toks[2:]]), set()).add(pid)
        if len(toks) >= 2 and by_last:
            self.last.setdefault(toks[-1], set()).add(pid)
            if len(toks) >= 3:
                self.last.setdefault(" ".join(toks[-2:]), set()).add(pid)


class Context(Names):
    """Lookups built once from the loaded tables."""

    def __init__(self, seasons: pd.DataFrame, teams: pd.DataFrame, team_seasons: pd.DataFrame,
                 current: tuple[int, int], loaders: Loaders = Loaders(), week_words: str = ""):
        seasons = seasons.copy(deep=False)  # shares the cached table; only the new columns are its own
        for col in PER_GAME:
            seasons[f"{col}_pg"] = seasons[col] / seasons["games"].where(seasons["games"] > 0)
        for col in ("teams", "last_team"):  # what an answer prints: the codes of that season
            if f"{col}_then" not in seasons:
                seasons[f"{col}_then"] = seasons[col]
        self.seasons = seasons
        self.teams = teams
        self.team_seasons = team_seasons
        self.current_season, self.current_week = current
        self.week_words = week_words or f"week {current[1]}"
        self.loaders = loaders
        self.first_season = int(seasons["season"].min()) if not seasons.empty else current[0]
        latest = seasons.sort_values("season").groupby("player_id").tail(1).set_index("player_id")
        self.latest = latest
        super().__init__()
        for pid, name in latest["player_name"].items():
            self.add(pid, name)
        self.team_words: dict[str, str] = {}
        for code, r in teams.iterrows():
            self.team_words[normalize(r["team_nick"])] = code
            self.team_words[normalize(r["team_name"])] = code
            # codes that are also common words need the team's name instead
            if code.lower() not in {"no", "la", "ne", "lv", "was", "min", "ten"}:
                self.team_words[code.lower()] = code
        self.former = {normalize(name): code for code, name, _, _ in FORMER_NAMES} | FORMER_SHORT
        self.former = {word: code for word, code in self.former.items() if code in teams.index}
        self.team_words.update(self.former)
        self.team_words.update({word: code for word, code in SHORT_NAMES.items() if code in teams.index})

    def teams_then(self, codes, seasons) -> list[str]:
        if self.loaders.teams_then:
            return self.loaders.teams_then(codes, seasons)
        return [self.loaders.team_then(c, int(y)) for c, y in zip(codes, seasons)]

    def load(self, name: str, *args) -> pd.DataFrame | None:
        """One optional dataset, or None if this snapshot doesn't have it."""
        loader = getattr(self.loaders, name)
        df = None if loader is None else loader(*args)
        return None if df is None or df.empty else df

    def seasons_of(self, side: str) -> pd.DataFrame | None:
        """The season rows of a side of specialists; a returner has one for each kind of return."""
        d = self.load(TABLES[side])
        return defence.by_kind(d) if d is not None and side == "return" else d

    def who_has(self, side: str, ids, season: int | None = None) -> set:
        """Those of these players with a season (this one) on a side."""
        d = self.load(TABLES[side])
        return set() if d is None else set(d.loc[d["player_id"].isin(ids) & (True if season is None else d["season"] == season), "player_id"])

    @cached_property
    def team_vocabulary(self) -> set[str]:
        return {w for phrase in self.team_words for w in phrase.split()}

    @cached_property
    def name_words(self) -> set[str]:
        """Every word of a player's name."""
        return {w for name in self.everyone.full for w in name.split()}

    # --- players of every kind: built at the first question that names one ---------------

    ROW = ["player_id", "season", "player_name", "position", "group", "teams", "last_team", "plays", "side"]

    @cached_property
    def specialists(self) -> pd.DataFrame:
        """A row per season of every defender, kicker, punter and returner, in ROW's columns. `group` is
        empty for someone who only made a tackle (a lineman, a punter)."""
        parts = []
        d, k = self.load("defender_seasons"), self.load("kicker_seasons")
        if k is not None:
            parts.append(k.assign(group="K", plays=k["fg_att"] + k["pat_att"], side="kicking")[self.ROW])
        if (p := self.load("punter_seasons")) is not None:
            parts.append(p.assign(group="P", plays=p["punts"], side="punting")[self.ROW])
        if (r := self.seasons_of("return")) is not None:
            r = r.assign(group=r["position_group"], plays=r["punt_returns"].where(r["position_group"] == "PR", r["kickoff_returns"]), side="return")
            parts.append(r[r.groupby("player_id")["plays"].transform("sum") >= RETURNER][self.ROW])
        if d is not None:
            parts.append(d.assign(group=d["position_group"], plays=d["tackles"], side="defence")[self.ROW])
        return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=self.ROW)

    @cached_property
    def roles(self) -> dict[str, set[str]]:
        """player_id -> the sides the player belongs to by position. A cornerback who caught one pass is a defender."""
        out: dict[str, set[str]] = {p: {"offence"} for p in self.seasons.loc[self.seasons["group"].notna(), "player_id"].unique()}
        s = self.specialists
        for p in s.loc[(s["side"] == "defence") & s["group"].notna(), "player_id"].unique():
            out.setdefault(p, set()).add("defence")
        # a receiver's one extra point doesn't count, nor a punter's; a returner is only that when nothing else fits
        kicks = s[s["side"].isin(["kicking", "punting"])].groupby(["player_id", "side"])["plays"].sum().sort_values(ascending=False)
        for p, side in [*kicks.index, *((p, "return") for p in s.loc[s["side"] == "return", "player_id"].unique())]:
            out.setdefault(p, {side})
        for p in self.latest.index:
            out.setdefault(p, {"offence"})
        return out

    @cached_property
    def everyone(self) -> Names:
        out = Names(self.full, self.last)
        s = self.specialists.drop_duplicates("player_id", keep="last")
        for pid, name in zip(s["player_id"], s["player_name"]):
            if pid in self.roles:
                out.add(pid, name)
        # a blocker or punter with a tackle is found by full name when nobody else has it
        for pid, name in zip(s["player_id"], s["player_name"]):
            if pid not in self.roles and _name_key(name) not in out.full:
                out.add(pid, name, by_last=False)
        return out

    @cached_property
    def rostered(self) -> Names:
        """Everyone else ever on a roster: blockers, long snappers, backups. Apart from `everyone`, and asked only when a
        question finds nobody there, so a name that had one answer keeps it."""
        out, full, last = Names(), *({p for ids in names.values() for p in ids} for names in (self.everyone.full, self.everyone.last))
        d = self.load("roster_players")
        for pid, name in [] if d is None else zip(d["player_id"], d["player_name"].astype(object)):
            if isinstance(name, str) and pid not in last:  # a blocker with one tackle is in `everyone` by full name only
                one = Names()
                one.add(pid, name)
                for mine, theirs in ((out.last, one.last), *([(out.full, one.full)] if pid not in full else [])):
                    for key in theirs:
                        mine.setdefault(key, set()).add(pid)
        return out

    @cached_property
    def blockers(self) -> dict[str, str]:
        """player_id -> position, of the linemen and long snappers, whose own page is the roster one."""
        d = self.load("roster_players")
        d = d[d["group"].isin(["OL", "LS"])] if d is not None else pd.DataFrame(columns=["player_id", "position"])
        return dict(zip(d["player_id"].astype(object), (rosters.position(r) for r in d.itertuples())))

    def rows(self, ids) -> pd.DataFrame:
        """The seasons of these players, each on the side they played it."""
        o = self.seasons[self.seasons["player_id"].isin(ids)]
        o = o[o["group"].notna() | o["player_id"].map(lambda p: "offence" in self.roles[p]).astype(bool)]
        o = o.assign(side="offence")[self.ROW]
        s = self.specialists[self.specialists["player_id"].isin(ids)]
        s = s[[side in self.roles.get(p, {"defence"}) and (side != "defence" or isinstance(g, str) or p not in self.roles)
               for p, side, g in zip(s["player_id"], s["side"], s["group"])]]
        return pd.concat([o, s], ignore_index=True) if len(s) else o

    def side(self, pid: str, season: int | None = None) -> str:
        """A key of PAGES: that season's side, or the latest."""
        r = self.rows([pid]).sort_values("season", kind="stable")
        now = r[r["season"] == season] if season is not None else r
        return (now if len(now) else r)["side"].iloc[-1]

    def name(self, pid: str) -> str:
        if pid in self.latest.index:
            return self.latest.at[pid, "player_name"]
        s = self.specialists
        return s.loc[s["player_id"] == pid].sort_values("season")["player_name"].iloc[-1]

    def page(self, pid: str) -> str | None:
        """The page that has this player, or None for someone with no stats here."""
        return PAGES[self.side(pid)] if len(self.rows([pid])) else None


def _find_season(text: str, ctx: Context, notes: list[str]) -> tuple[int | None, str | None, str]:
    """(season, error, text without the season words)."""
    years = sorted(set(re.findall(r"\b(?:19|20)\d\d\b", text)))
    if len(years) > 1:
        return None, (f"One season at a time: this names {' and '.join(years)}. The Compare page puts "
                      "seasons from different years side by side."), text
    m = re.search(r"\b(19\d\d|20\d\d)\b", text)
    if m:
        y = int(m.group(1))
        text = (text[:m.start()] + text[m.end():]).strip()
        if not ctx.first_season <= y <= ctx.current_season:
            return None, f"Seasons {ctx.first_season}–{ctx.current_season} are loaded; {y} isn't.", text
        return y, None, text
    m = re.search(r"\b(this|current) season\b|\bthis year\b", text)
    if m:
        notes.append(f"'{m.group(0)}' read as {ctx.current_season}")
        return ctx.current_season, None, (text[:m.start()] + text[m.end():]).strip()
    m = re.search(r"\blast (?:season|year)\b", text)
    if m:
        notes.append(f"'{m.group(0)}' read as {ctx.current_season - 1}")
        return ctx.current_season - 1, None, (text[:m.start()] + text[m.end():]).strip()
    return None, None, text


def _name_spans(text: str, ctx: Names) -> list[tuple[int, int]]:
    """Where full player names sit, so no other vocabulary reads into one ("Patrick Pass")."""
    toks = [(m.group(), m.start(), m.end()) for m in re.finditer(r"\S+", text)]
    return [(toks[i][1], toks[i + n - 1][2]) for n in (4, 3, 2) for i in range(len(toks) - n + 1)
            if " ".join(w for w, _, _ in toks[i:i + n] if w not in SUFFIXES) in ctx.full]


def _take(text: str, vocab, ctx: Names) -> tuple[list[str], str]:
    """Every vocabulary phrase outside a player's name, in order, and the text without them."""
    names = _name_spans(text, ctx)
    found = []
    for phrase in sorted(vocab, key=lambda p: -len(p)):
        for m in re.finditer(rf"\b{re.escape(phrase)}\b", text):
            if not any(m.start() < end and start < m.end() for start, end in names):
                found.append((m.start(), phrase))
                # blanked, not cut, so the words on either side don't join into a new phrase
                text = text[:m.start()] + " " * len(phrase) + text[m.end():]
    return [p for _, p in sorted(found)], text


def _take_teams(text: str, ctx: Context, notes: list[str]) -> tuple[list[str], str]:
    """Team codes named in the text, in order; a franchise's earlier name is noted."""
    phrases, text = _take(text, ctx.team_words, ctx)
    for p in phrases:
        if p in ctx.former:
            notes.append(f"'{p}' → the franchise now called the {ctx.teams.at[ctx.former[p], 'team_name']}")
    return list(dict.fromkeys(ctx.team_words[p] for p in phrases)), text


def _name_then(code: str, season: int) -> str | None:
    return next((name for c, name, first, last in OLD_NAMES if c == code and first <= season <= last), None)


def _nick_then(code: str, season: int, ctx: Context) -> str:
    """The short name of the time: "Oilers", "Football Team"."""
    old = _name_then(code, season)
    return ctx.teams["team_nick"].get(code, code) if old is None else "Football Team" if old.endswith("Football Team") else old.split()[-1]


def _note_names_then(codes: list[str], season: int, ctx: Context, notes: list[str]) -> None:
    for code in codes:
        then = _name_then(code, season)
        if then and not any(f"called the {ctx.teams.at[code, 'team_name']}" in x for x in notes):
            notes.append(f"the {ctx.teams.at[code, 'team_name']} played as the {then} in {season}")


def _find_phrase(text: str, vocab: dict, notes: list[str], fuzzy: bool = True):
    """Longest vocabulary phrase in the text; a close misspelling is corrected and noted."""
    for phrase in sorted(vocab, key=lambda p: -len(p)):
        m = re.search(rf"\b{re.escape(phrase)}\b", text)
        if m:
            return phrase, text[:m.start()] + text[m.end():]
    if fuzzy:
        toks = text.split()
        best = None
        for phrase in sorted(vocab, key=lambda p: -len(p)):
            n = len(phrase.split())
            if len(phrase) < 6:
                continue  # short words are too easy to mismatch ("tds" vs "ted")
            for i in range(len(toks) - n + 1):
                window = " ".join(toks[i:i + n])
                score = difflib.SequenceMatcher(None, window, phrase).ratio()
                if score >= 0.86 and (best is None or score > best[0]):
                    best = (score, phrase, i, n, window)
        if best:
            _, phrase, i, n, window = best
            notes.append(f"read '{window}' as '{phrase}'")
            return phrase, " ".join(toks[:i] + toks[i + n:])
    return None, text


def _player_mentions(text: str, ctx: Names) -> tuple[list[tuple[str, set]], list[str]]:
    """Name mentions in order: (matched words, candidate ids). Also unmatched name-like words.

    A last name with an unmatched word right before it ("patrik mahomes", "kyle mahomes")
    is not a match: that word is probably a first name that doesn't fit, so the mention
    comes back with no candidates and the caller suggests names instead of answering.
    """
    toks = [t for t in text.replace("-", " ").split()]
    used = [False] * len(toks)
    ranking = not RANKING.isdisjoint(toks)
    found = []
    for table in (ctx.full, ctx.last):
        for n in range(4, 0, -1):
            for i in range(len(toks) - n + 1):
                if any(used[i:i + n]):
                    continue
                words = toks[i:i + n]
                # a full name is exact, so "A.J. Brown" and "Max Hall" keep their common words
                if table is ctx.last and any(w in FILLER or ranking and w in STAT_SURNAMES for w in words):
                    continue
                key = " ".join(w for w in words if w not in SUFFIXES)
                if table is ctx.full and n < 2:
                    continue
                if key in table:
                    ids = set(table[key])
                    if table is ctx.last and i > 0 and not used[i - 1] and toks[i - 1] not in FILLER \
                            and toks[i - 1].isalpha() and len(toks[i - 1]) > 1:
                        key, ids = f"{toks[i - 1]} {key}", set()
                        used[i - 1] = True
                    found.append((i, key, ids, table is ctx.full))
                    for j in range(i, i + n):
                        used[j] = True
    leftover = [t for t, u in zip(toks, used) if not u and t not in FILLER and not t.isdigit()
                and len(t) > 2]
    found.sort()
    return [(key, ids) for _, key, ids, _ in found], leftover


def _on_team(rows: pd.DataFrame, code: str) -> pd.Series:
    return rows["teams"].str.split("/").map(lambda ts: code in ts).astype(bool)


def _offence_only(ids: set, ctx: Context) -> set:
    """Without the defenders who only caught a pass or two, unless nobody else has the name."""
    return {p for p in ids if "offence" in ctx.roles.get(p, ())} or ids


def _narrow(ids: set, ctx: Context, season: int | None, group: str | None, notes: list[str],
            word: str, team: str | None = None) -> set:
    """Narrow a shared name by what the question states: the season, a team and a position word.

    Nothing is inferred: not the stat's usual position, not the other player in a
    compare, not who qualified. If more than one player is left, the caller lists them.
    """
    s = ctx.rows(ids)
    steps = []
    if len(ids) > 1 and season is not None:
        played = set(s.loc[(s["season"] == season) & s["player_id"].isin(ids), "player_id"])
        if played:
            ids, steps = played, steps + [f"with {season} games"]
    if len(ids) > 1 and team is not None:
        rows = s[s["player_id"].isin(ids)]
        rows = rows if season is None else rows[rows["season"] == season]
        on = set(rows.loc[_on_team(rows, team), "player_id"])
        if on:
            ids, steps = on, steps + [f"on the {ctx.teams.at[team, 'team_nick']}"]
        else:
            notes.append(f"no '{word}' on the {ctx.teams.at[team, 'team_nick']}" + (f" in {season}" if season else ""))
    if len(ids) > 1 and group is not None:
        sub = s[s["player_id"].isin(ids) & (s["group"].isin(["DL", "LB", "DB"]) if group == "ALL" else s["group"] == group)]
        if season is not None:
            sub = sub[sub["season"] == season]
        if not sub.empty:
            ids, steps = set(sub["player_id"]), steps + ["on defence" if group == "ALL" else f"at {group}, as asked"]
    if len(ids) == 1 and steps:
        pid = next(iter(ids))
        notes.append(f"'{word}' → {ctx.name(pid)} (the only one {', '.join(steps)})")
    return ids


def _label(row: pd.Series, ctx: Context) -> str:
    position = defence.position_text(row["position"], row["group"]) if row["side"] != "offence" else row["position"]
    return f"{row['player_name']} · {position} · {ctx.loaders.team_then(row['last_team'], int(row['season']))} {row['season']}"


def _newest(ids, ctx: Context) -> pd.DataFrame:
    """Each player's latest season, by player_id."""
    return ctx.rows(ids).sort_values("season", kind="stable").drop_duplicates("player_id", keep="last").set_index("player_id", drop=False)


def _unsupported(reason: str, notes: list[str] | None = None, readings: list[tuple[str, str]] | None = None) -> Answer:
    return Answer("unsupported", interpretation=notes or [], headline=reason, readings=readings or [])


def _nicknames(question: str, ctx: Context) -> tuple[str, list[str]]:
    """The question with each nickname replaced by the player's name, and a note for each that says so."""
    text, notes = _words(question), []
    for nick, name in NICKNAMES.items():
        if re.search(rf"\b{nick}\b", text) and _name_key(name) not in text and _name_key(name) in ctx.everyone.full:
            text = re.sub(rf"\b{nick}\b", _name_key(name), text, count=1)
            notes.append(f"'{nick}' read as {name}")
    return (text, notes) if notes else (question, [])


def parse(question: str, ctx: Context) -> Answer:
    # a name only the rosters have, before its letters are corrected into a word Search knows
    words = [w for w in _words(question or "")[:MAX_LEN].split() if w not in SUFFIXES]
    bare = " ".join(words)
    if 1 < len(words) < 5 and any(w.isalpha() and w not in _known_words() and w not in ctx.team_vocabulary for w in words) \
            and bare not in ctx.everyone.full and bare in ctx.rostered.full:
        return _rostered(question, _unsupported(""), ctx)
    spelt = nicks = []
    if question and len(question) <= MAX_LEN:
        question, spelt = _respelt(question, ctx)
        question, nicks = _nicknames(question, ctx)
    scored = _safeties(question, ctx)
    a = _parse(scored or question, ctx)
    if not a.final and len(question) <= MAX_LEN and (
            a.kind in ("unknown_name", "unsupported", "ambiguous") or any(x.startswith("not used: ") for x in a.interpretation)):
        a = _rostered(question, a, ctx) or a
    a.interpretation += spelt + nicks
    if a.kind == "unknown_name" and re.match(r"(?:who|most|best|lowest|worst)\b", _words(question)) and not _like_a_name(a.links["word"], ctx):
        return _unsupported(f"I couldn't read '{a.links['word']}': it isn't a stat, team or player Search knows.", spelt + nicks)
    _offer_levels(scored or question, a)
    dropped = _say_unused(question, a)
    if meant := sorted(KICKING_WORDS.intersection(dropped)):
        return _unsupported(f"I couldn't use {' and '.join(repr(w) for w in meant)}, and without it this would be about another stat. Try "
                            "'most punt return tds 2024', 'kickoff return average 2024' or 'most punts 2024'.")
    if scored and a.kind != "unsupported":
        a.interpretation.append("safeties read as the two-point score, not the position")
        rest = re.sub(r"\b(?:most|fewest|least|leaders?|leading|led|total|career|number of|in an? (?:game|season))\b", " ", _words(question))
        a.readings.append((re.sub(r" +", " ", f"best {rest}").strip(), "the best players at safety"))
    pid = a.links.get("player")
    if pid and a.links.get("side") != "return" and a.kind in ("player_season", "player_seasons", "specialist", "specialist_seasons") \
            and ctx.who_has("return", [pid], a.links.get("season")):
        a.links["returns"] = True
    ask_again(question, a, ctx)
    # "12.5" was read as "12p5", which nobody typed
    typed = lambda t: re.sub(r"\b(\d+)p(?=\d+\b)", r"\1.", t)  # noqa: E731
    a.headline, a.interpretation = typed(a.headline), [typed(x) for x in a.interpretation]
    a.readings, a.followups = [(typed(q), says) for q, says in a.readings], {pid: typed(q) for pid, q in a.followups.items()}
    return a


def ask_again(question: str, a: Answer, ctx: Context) -> None:
    """Give each listed player the question back with the full name in place of the shared one, unless the full
    name is shared too."""
    word = a.links.get("word")
    if word:
        text = _words(question)
        a.pages = {pid: ctx.page(pid) for pid, _ in a.options}
        groups = _newest([pid for pid, _ in a.options], ctx)["group"].to_dict()
        for pid, _ in a.options:
            key = _name_key(ctx.name(pid))
            alike = ctx.everyone.full[key]
            if len(alike) > 1:  # namesakes at different positions are told apart by the position
                mine = groups.get(pid)
                if not isinstance(mine, str) or sum(groups.get(p, mine) == mine for p in alike) > 1:
                    continue
                key = f"{key} {GROUP_WORDS.get(mine, mine.lower())}"
            if key != word and re.search(rf"\b{re.escape(word)}\b", text):
                a.followups[pid] = re.sub(rf"\b{re.escape(word)}\b", key, text, count=1)


ROSTER_WORDS = {"snaps", "snap", "starts", "started", "drafted", "draft", "college", "position", "bio", "profile", "career", "played", "team", "teams",
                "offensive", "line", "lineman", "linemen", "ol", "tackle", "guard", "center", "centre", "long", "snapper", "ls", "player"}


def _rostered(question: str, a: Answer, ctx: Context) -> Answer | None:
    """Someone with no stats here, found on the rosters: by full name, or by a last name that is the whole question."""
    text = _words(question)
    found, rest = _player_mentions(text, ctx.rostered)
    if len(found) != 1 or not found[0][1]:
        return None
    word, ids = found[0]
    if word not in ctx.rostered.full and (a.kind == "ambiguous" or len(text.split()) > len(word.split())):
        return None
    if word in ctx.everyone.full:
        return None  # somebody with stats has the name, and the question was read as about them
    d = ctx.load("roster_players")
    d = d[d["player_id"].isin(ids)].sort_values("last_season", ascending=False)
    if len(d) > 1:
        label = lambda r: f"{r.player_name} · {rosters.position(r)} · {ctx.loaders.team_then(r.last_team, int(r.last_season))} {r.last_season}"  # noqa: E731
        return Answer("ambiguous", interpretation=[f"Roster lookup · '{word}' · more than one player fits"],
                      headline=f"'{word}' matches {len(d)} players on the rosters. Which one?",
                      options=[(r.player_id, label(r)) for r in d.head(MAX_OPTIONS).itertuples()], pages={p: "roster" for p in d["player_id"]})
    r, year = next(d.itertuples()), re.search(r"\b(?:19|20)\d\d\b", text)
    s = ctx.load("roster_seasons")
    s = s[s["player_id"] == r.player_id].set_index("season")
    season = int(year[0]) if year else int(r.last_season)
    notes = [f"Player · {r.player_name} · on a roster {rosters.years(r.first_season, r.last_season)}", "found on the rosters"]
    by = ""
    if r.draft_status == "Drafted" and r.draft_team in ctx.teams.index:
        by = f", by the {_name_then(r.draft_team, int(r.draft_year)) or ctx.teams.at[r.draft_team, 'team_name']}"
    head = f"{r.player_name}, {rosters.position(r)}: " + (
        "draft not recorded" if rosters.draft_text(r) == rosters.MISSING else "undrafted" if r.draft_status == "Undrafted" else f"drafted in {rosters.draft_text(r)}{by}") + "."
    head += f" {rosters.season_text(s.loc[season], season)}{_so_far(season, ctx) if season == ctx.current_season else ''}." if season in s.index else f" On no roster in {season}."
    _note_unused([w for w in rest if w not in ROSTER_WORDS | FINDER_FILLER], notes)
    return Answer("rostered", interpretation=notes, headline=head, links={"player": r.player_id}, graphic=False)


def _offer_levels(question: str, a: Answer) -> None:
    """A rating can be a game's, a season's or a career's. When the question doesn't say, say which this is and offer the rest."""
    text = _words(question)
    if "passer rating" not in text or a.kind not in ("finder", "leaders", "player_season") or any(p.search(text) for p in LEVELS.values()):
        return
    year = re.search(r"\b(?:19|20)\d\d\b(?! to\b)|\b(?:this|last|current) (?:season|year)\b", re.sub(r"\bsince \d{4}", "", text))
    level = a.query.level if a.query else "season"
    others = {"season": f"{text} in a season", "career": f"career {text}", "game": f"{text} in a game"}
    if a.kind == "finder":
        a.interpretation.append({"season": "read as one season at a time", "career": "read as whole careers", "game": "read as one game at a time"}[level])
        others.pop(level)
    elif a.kind == "player_season":
        others.pop("season")
    if year:
        others.pop("season", None), others.pop("career", None)
    a.readings = [(q, {"season": "the best single seasons", "career": "whole careers", "game": "single games"}[k]) for k, q in others.items()]


def _say_unused(question: str, a: Answer) -> list[str]:
    """Words and years an answer had to leave out open its headline, where they can't be missed. Returns them."""
    notes = [x for x in a.interpretation if x.startswith("not used: ")]
    dropped = [w for note in notes for w in re.findall(r"'([^']+)'", note)]
    # these answers are about one season, or every one: a span in the question went unread
    span = _span_said(_words(question)) if a.kind in SPANLESS else ""
    said = [span] * bool(span) + [w for w in dropped if w not in span.split()]
    if said and a.kind != "unsupported" and not set(said) <= SMALL_TALK:
        a.interpretation = [x for x in a.interpretation if x not in notes]
        a.partial = True
        a.headline = f"I couldn't use {_names_text([repr(w) for w in said])}, so this is without {'it' if len(said) == 1 else 'them'}. {a.headline}"
    return dropped


def _span_said(text: str) -> str:
    """ "last 3 years" in a question, or nothing."""
    return next((" ".join(m[0].split()) for pattern, _ in SPANS if (m := pattern.search(text))), "")


def _respelt(question: str, ctx: Context) -> tuple[str, list[str]]:
    """The question with its misspelled words put right, and a note for each. A word is corrected only when it isn't one Search
    knows or part of a player's name, and exactly one word is a single edit away (two, from eight letters up). A name
    counts as such a word but is never put in: a misspelled player is asked about, not guessed."""
    text, notes = _words(question), []
    for w in dict.fromkeys(re.findall(r"\b[a-z]{5,}\b", text)):
        if w in _known_words() or w in ctx.team_vocabulary or w in ctx.name_words:
            continue
        for near in (_one_edit([w]), *([_one_edit(_one_edit([w]))] if len(w) >= 8 else [])):
            words = near & (_known_words() | ctx.team_vocabulary)
            if words or near & ctx.name_words:
                break
        if len(words) == 1 and not near & (ctx.name_words - words):
            right = words.pop()
            text = re.sub(rf"\b{w}\b", right, text)
            notes.append(f"'{w}' read as {right}")
    return (text, notes) if notes else (question, [])


def _one_edit(words) -> set[str]:
    """Every string one letter dropped, added, changed or swapped with its neighbour away from these."""
    letters, out = "abcdefghijklmnopqrstuvwxyz", set()
    for w in words:
        for a, b in ((w[:i], w[i:]) for i in range(len(w) + 1)):
            out |= {a + c + b for c in letters}
            if b:
                out |= {a + b[1:], *(a + c + b[1:] for c in letters)}
            if len(b) > 1:
                out.add(a + b[1] + b[0] + b[2:])
    return out


def _like_a_name(words: str, ctx: Context) -> bool:
    """Whether one of these words is a player's name, or an edit from one (two, from eight letters up)."""
    for w in words.split():
        near = _one_edit([w]) | {w}
        if near & ctx.name_words or len(w) >= 8 and _one_edit(near) & ctx.name_words:
            return True
    return False


def _safeties(question: str, ctx: Context) -> str | None:
    """ "most safeties" counts the two-point score; "best safeties" and "safeties tackles" mean the position.
    The question with the score spelled out, or None."""
    text = _words(question)
    if len(question) > MAX_LEN or not re.search(r"\bsafeties\b(?! scored)", text) or _direction(text) & {"best", "top", "worst"}:
        return None
    counts = re.search(r"\b(?:most|fewest|least|leaders?|leading|led|total|career|number of)\b", text)
    others = _take(text, {p for p in {**STATS, **SPECIALIST_STATS} if p != "safeties scored"}, ctx)[0]
    return re.sub(r"\bsafeties\b", "safeties scored", text, count=1) if counts and not others and not _thresholds(text)[0] else None


def _year_pair(m: re.Match) -> str:
    """ "2010-15" is a span, "2023-24" one season, named by the year it starts."""
    first, last = int(m[1]), int(m[2]) if len(m[2]) == 4 else int(m[1][:2] + m[2])
    if last == first + 1 and (len(m[2]) == 2 or m[3]):
        return f"{first}{m[3] or ''}"
    return f"{first} to {last}{m[3] or ''}" if last > first else m[0]


def _words(question: str) -> str:
    """The question as plain words. "1,000+" becomes "1000 plus", "12.5" "12p5" and "2010-15" "2010 to 2015",
    before the punctuation that says so is dropped."""
    t = re.sub(r"\bno\.\s*(?=\d)", "number ", question.lower(), flags=re.ASCII)
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t, flags=re.ASCII)
    t = re.sub(r"(?<=\d)\.(?=\d)", "p", t, flags=re.ASCII)
    t = re.sub(r"(?:≥|>=)\s*(\d[\dp]*)", r" \1 plus ", t, flags=re.ASCII)
    t = re.sub(r"(?:≤|<=)\s*(\d[\dp]*)", r" \1 or fewer ", t, flags=re.ASCII)
    t = re.sub(r"(?<=\d)\s*\+", " plus ", t, flags=re.ASCII)
    t = re.sub(r"\bxp(?=s?\s*%)", "extra point", t, flags=re.IGNORECASE)
    t = re.sub(r"\b(fg|field goal|extra point|completion)s?\s*%", r"\1 percentage", t, flags=re.IGNORECASE)
    t = re.sub(r"\b((?:19|20)\d\d)\s*[-–—/]\s*((?:19|20)?\d\d)\b(\s+season\b)?", _year_pair, t, flags=re.ASCII)
    return _ratings(re.sub(r"\s+", " ", normalize(t).replace("-", " ")).strip())


RATING = r"(?:passer|qb|quarterback|passing) ratings?"


def _ratings(text: str) -> str:
    """ "QB rating" is passer rating, and its number comes after it: "passer rating over 100" becomes "over 100 passer rating"."""
    if "rating" not in text:
        return text
    limits = "|".join([*COMPARE.values(), *AFTER.values()])
    text = re.sub(rf"\bperfect {RATING}\b", "158p3 plus passer rating", text)
    text = re.sub(rf"\b{RATING}(?: (?:of|was|is))? (?:({limits}) )?(\d{{1,3}}(?:p\d+)?)\b(?: ({limits})\b)?",
                  lambda m: " ".join(filter(None, [m[1], m[2], m[3], "passer rating"])), text)
    return re.sub(rf"\b{RATING}\b", "passer rating", text)


def _parse(question: str, ctx: Context) -> Answer:
    if not question or not question.strip():
        return _unsupported("Ask a question, for example one of these.")
    if len(question) > MAX_LEN:
        return _unsupported(f"That's longer than {MAX_LEN} characters; try a short question.")
    text = _words(question)
    if re.fullmatch(r"(?:19|20)\d\d", text, re.ASCII):
        text += " season"  # a year alone asks how that season went
    if not re.search(r"[a-z]", text):
        return _unsupported("I couldn't find any words to work with.")
    text = re.sub(r"\bpunts? inside (?:the )?20\b", "inside20 punts", text)  # or "inside the 20" reads as the red zone
    text = re.sub(r"\btop ten\b", "top 10", text)
    if re.search(r"\bqbr\b", text):
        return Answer("unsupported", headline="QBR is ESPN's own rating and isn't held here. The NFL's passer rating is.", final=True,
                      readings=[(re.sub(r"\bqbr\b", "passer rating", text), "the same question about passer rating")])
    notes: list[str] = []
    text = whole = _by_yards(_bare_yards(text, ctx, notes), notes)
    no = _negation(text, ctx)
    if no:
        return _unsupported(f"I can't read '{no}' here, and leaving it out would turn the question around. Limits I can read: "
                            "'no more than 5 interceptions', 'without an interception', 'fewer than 10 sacks'.")
    out = [w for w in sorted(OUT_OF_SCOPE, key=len, reverse=True) if re.search(rf"\b{re.escape(w)}\b", text)]

    answer = _ranks_question(text, ctx) or _whole_question(text, out, ctx)
    if answer:
        return answer
    season, err, dated = _find_season(text, ctx, notes)
    answer = _games_question(text, dated, season, err, out, ctx, notes)
    if answer:
        return answer
    if out:
        return Answer("unsupported", final=not set(out) <= PLAYOFFS, headline=(
            f"'{out[0]}' is outside what this warehouse holds: stats of players and teams, results, awards, "
            "drafts and model estimates."
            + (" For one game, ask 'super bowl 2016' (the season, not the calendar year)."
               if out[0] == "super bowl" else "")))
    if err:
        return _unsupported(err, notes)

    # --- what is asked, phrase by phrase -------------------------------------------
    text = dated
    m = re.search(r"\btop (\d{1,2})\b", text)
    n = min(max(int(m.group(1)), 1), 25) if m else 10
    if m:
        text = (text[:m.start()] + " top " + text[m.end():]).strip()
    many = bool(MANY_SEASONS.search(text))
    topic, text = _find_topic(text, ctx)
    if isinstance(topic, Answer):
        return topic
    series = next((p for p in SERIES if re.search(rf"\b{p}\b", text)), None)
    if series:
        text = re.sub(rf"\b{series}\b", " ", text)
    if not topic:
        answer = _specialist_question(text, season, series, n, ctx, notes)
        if answer:
            return answer
    group = None
    pos_word, text = _find_phrase(text, POSITIONS, notes, fuzzy=False)
    if pos_word:
        group = POSITIONS[pos_word]
    per_game = PER_GAME_WORDS.search(text)
    if per_game:
        text = (text[:per_game.start()] + " " + text[per_game.end():]).strip()
    stat_word, text = _find_phrase(text, STATS, notes, fuzzy=topic is None)
    if not (stat_word or topic) and re.search(r"\byards\b", text):
        stat_word, text = "yards", re.sub(r"\byards\b", " ", text, count=1)
    stat = YARDS if stat_word == "yards" else STATS[stat_word] if stat_word else None
    if topic:
        return _answer_topic(topic, text, season, series, many, group, bool(per_game), stat, n, ctx, notes)
    if per_game:
        if stat is None:
            return _unsupported("Say which stat to show per game, e.g. 'passing yards per game 2024'.", notes)
        if stat != YARDS and stat[0] not in PER_GAME:
            return _unsupported(f"'{stat[1]}' is already a rate, so it can't be shown per game. Ask for "
                                f"'{stat[1]}' on its own.", notes)
        stat = _a_game(stat)
        notes.append("per game = season total ÷ games played")
    # read beside the team names, so "washington football team" keeps its last word
    side_word, _ = _find_phrase(_take(text, ctx.team_words, ctx)[1], TEAM_SIDES, notes, fuzzy=False)
    if side_word:
        text = re.sub(rf"\b{side_word}\b(?!.*\b{side_word}\b)", " ", text)  # the last one
    toks = _direction(text)
    down = bool(toks & DOWN)
    up = bool(toks & UP)

    # --- compare: "A vs B" -------------------------------------------------------
    parts = VS.split(text)
    if _take_teams(dated, ctx, [])[0] and (len(parts) >= 2 or "against" in toks):
        sides = [_take(p, ctx.team_words, ctx)[1] for p in parts]
        if len(parts) < 2 or not all(_player_mentions(p, ctx)[0] for p in sides):
            return _unsupported("Stats against one opponent aren't available. Name two players to compare, or two "
                                "teams to list their games.", notes)
    if len(parts) >= 2:
        return _players_compared(parts, whole, season, series, group, stat, ctx, notes)

    # --- team questions ------------------------------------------------------------
    codes, rest = _take_teams(text, ctx, notes)
    team = codes[0] if codes else None
    named, _ = _player_mentions(rest, ctx)
    if side_word and not team and not named:
        if stat_word:
            return _unsupported("Team questions cover offence and defence EPA per play; ask for "
                                "'best offense 2023' or a team name with a season.", notes)
        if many:
            return _unsupported(ONE_SEASON, notes)
        _note_unused([w for w in ("passing", "rushing", "receiving") if w in rest.split()], notes)  # teams are ranked on every play
        return _team_rank(TEAM_SIDES[side_word], down, season, n, ctx, notes)
    mentions, leftover = _player_mentions(rest, ctx)
    if team and not mentions:
        if stat and stat[0] not in ("total_epa", "epa_per_play"):
            leftover = [stat_word, *leftover]
        won = bool(RECORD_WORDS & set(leftover)) and ctx.load("team_records") is not None
        _note_unused([w for w in leftover if not won or w not in RECORD_WORDS] + [series] * bool(series), notes)
        a = _team_season(team, season, ctx, notes)
        return _with_record(a, ctx) if won else a

    # --- players ----------------------------------------------------------------------
    if mentions:
        return _player_question(mentions, leftover, team, season, series, group, stat, ctx, notes)
    if stat is None and group and up and not leftover and not per_game:
        # "best quarterback" names no stat; the site's own measure of a season stands in, and says so
        stat = STATS["total epa"]
        notes.append(f"no stat named: 'best {pos_word}' read as most total EPA, a season's points added; "
                     f"ask for 'EPA per {SPLIT_UNITS[{'QB': 'passing', 'RB': 'rushing'}.get(group, 'receiving')][0]}' to rank by play")
    if stat and (up or down or not leftover):
        if many:
            return _unsupported(ONE_SEASON, notes)
        if stat[0] in ("yards", "yards_pg") and not group:
            return _which_yards(whole, notes)
        _note_unused(leftover, notes)
        return _leaders(_main_yards(stat, group, notes), season, group, n, down, ctx, notes)
    if leftover:
        return _unknown_name(" ".join(leftover), ctx, notes)
    return _unsupported("I couldn't tell what to look up.", notes)


# "what does X lead the league in", "stats where X is top 10", "where does X rank", "X weaknesses"
RANKS = re.compile(r"\b(?:what|which)\b.*\b(?:lead|leads|led|best at|worst at|good at|bad at|rank|ranks|ranked|top \d+)\b|\bstats? (?:where|in which|that)\b|"
                   r"\bwhere (?:does|do|did|has|have)\b.*\brank(?:s|ed)?\b|\b(?:weakness|weaknesses|strengths?)\b")
RANKS_FILLER = {"lead", "leads", "led", "best", "worst", "good", "bad", "rank", "ranks", "ranked", "where", "which", "stats", "stat", "category", "categories", "area",
                "areas", "among", "amongst", "compared", "strength", "strengths", "weakness", "weaknesses", "over", "top", "his", "her", "their", "players", "player",
                "than", "that", "games", "biggest", "main", "so", "far"}


def _ranks_question(text: str, ctx: Context) -> Answer | None:
    """Where one player stands out, over every stat. None when it isn't that: a stat named, or not exactly one player."""
    # "which season", "the bills" and "the most ... by" are other questions
    if not ctx.loaders.ranks or not RANKS.search(text) or VS.search(f" {text} ") or _take_teams(text, ctx, [])[0] or \
            re.search(r"\b(?:what|which) (?:season|year|game|week|team|player)s?\b|\bmost\b", text) or _take(text, {**STATS, **SPECIALIST_STATS, **FINDER_ONLY, **FINDER_RETURNS, **UNITS}, ctx)[0]:
        return None
    notes: list[str] = []
    if PER_GAME_WORDS.search(text):
        return _unsupported("Ranks are on totals and rates here, not on averages per game.")
    text = " ".join(w[:-1] if w.endswith("s") and w not in ctx.name_words | RANKS_FILLER | _known_words() and w[:-1] in ctx.name_words else w for w in text.split())  # "allen's"
    last_place = re.search(r"\b(?:rank|ranks|ranked|is|come|comes|in) (?:dead )?last\b(?! \d)", text)
    weak = bool(last_place or re.search(r"\b(?:worst|bad|bottom|weakness|weaknesses)\b", text))
    top, work = "1" if last_place or re.search(r"\b(?:lead|leads|led)\b", text) else "10", text
    if last_place:
        work = f"{work[:last_place.start()]} rank {work[last_place.end():]}"
    if m := re.search(r"\b(?:top|bottom) (\d+) ?(%|percent)?", work):
        top, work = m[1] + "p" * bool(m[2]), f"{work[:m.start()]} {work[m.end():]}"
    if top not in standout.STANDINGS:
        return _unsupported("Standings are checked at the lead, the top 3, 5 and 10, and the top 10% and 25%. Ask for one of those.")
    league = bool(re.search(r"\b(?:the )?(?:league|nfl)\b", work))
    everyone = re.search(r"\b(?:among |of |over )?(?:all|every) (?:players?|positions?)\b|\beveryone\b", work)
    last = re.search(r"\blast (\d+) games\b", work)
    both = re.search(r"\bregular season and (?:the )?(?:playoffs|postseason)\b|\b(?:including|counting|with) (?:the )?(?:playoffs|postseason)\b|\bplayoffs included\b", work)
    work = re.sub(r"\blast \d+ games\b|\b(?:the )?(?:league|nfl)\b", " ", work)
    for found_ in (everyone, both):
        work = work.replace(found_[0], " ") if found_ else work
    work = re.sub(r"\bregular season\b", " ", work)
    playoffs, work = _take(work, PLAYOFFS, ctx)
    ever = re.search(r"\bcareers?\b", work) or EVER.search(work)
    work = EVER.sub(" ", re.sub(r"\bcareers?\b", " ", work))
    span, err, work = _find_span(" ".join(work.split()), ctx, notes)
    if not (span or err):
        season, err, work = _find_season(work, ctx, notes)
        span = (season, season) if season else None
    for names in (ctx.everyone, ctx.rostered):  # a lineman is answered too, with why there is nothing to rank
        words, rest = _take(work, {**POSITIONS, **SPECIALISTS}, names)
        found, unused = _player_mentions(rest, names)
        if len(found) == 1 and found[0][1]:
            break
    else:
        return None
    if err:
        return _unsupported(err, notes)
    if unused := [w for w in unused if w not in RANKS_FILLER]:
        return _unsupported(f"I couldn't use {_names_text([repr(w) for w in unused])}, so I won't guess. Where They Rank takes a player, a standing, a group, and a "
                            "season, a span of them, the last few games or the playoffs.")
    if last and not standout.LAST[0] <= int(last[1]) <= standout.LAST[1]:
        return _unsupported(f"Between {standout.LAST[0]} and {standout.LAST[1]} last games can be asked for.")
    if last and (span or ever):
        return _unsupported("The last few games or a span of seasons: ask for one of them.")
    word, ids = found[0]
    if names is ctx.everyone:
        ids = _narrow(ids, ctx, span[0] if span and span[0] == span[1] else None, None, notes, word)
        if len(ids) > 1:
            return _ambiguous(word, ids, ctx, notes)
    elif len(ids) > 1:
        return None
    pid = next(iter(ids))
    if not (span or last or ever):
        played = names is ctx.everyone and ctx.rows([pid])["season"].max()
        gone = bool(played is not False and played < ctx.current_season)
        ever = gone or bool(playoffs)
        notes.append("no season given: " + ("every season since 1999" + f", as no stat is recorded for this player in {ctx.current_season}" * gone if ever else f"using {ctx.current_season}"))
    when = dict(when="last", games=int(last[1])) if last else dict(when="ever") if ever else \
        dict(when="season" if span and span[0] == span[1] else "range", first=span[0], last=span[1]) if span else {}
    ask = standout.Ask(pid, top, "all" if everyone or league and top == "1" and not weak else "position",
                       season_type="ALL" if both else "POST" if playoffs else "REG", weak=weak, **when)
    result, head = ctx.loaders.ranks(ask)
    if result.both_ways:
        notes.append(f"{result.name} plays defence too: add 'among all players' to check those stats")
    if result.began:
        notes.append(f"these games: {standout.last_games_text(ask.games, result.began, result.ended, result.this_season, ctx.current_season)}")
    asked = {defence.FINDER_WHO.get(g) or g for g in ({**POSITIONS, **SPECIALISTS}[w] for w in words)}
    if asked and result.groups and not asked & {k for k, w in finder.WHO.items() if finder._lower_label(w) in result.groups}:
        return _unsupported(f"{result.name} is ranked among {' and '.join(result.groups)}, so there is no place among {words[0]} to give.", notes)
    lines = result.lines or result.closest
    if result.lines:
        names = [standout.lower(x.name) for x in lines]
        head = f"{head.removesuffix('.')}: {_names_text([*names[:5], f'{len(names) - 5} more'] if len(names) > 6 else names)}."
    elif lines and not result.status:
        head += f" The closest: {standout.lower(lines[0].name)}, {lines[0].place}."
    table = pd.DataFrame([{"stat": x.name, "value": finder.value_text(x.stat, x.value), "place": x.place} for x in lines])
    return Answer("ranks", interpretation=[f"Where {result.name} ranks · {standout.standing_text(ask)} · {' and '.join(result.groups) or 'position'} · "
                                           f"{standout.when_text(ask, ctx.current_season)}", *notes],
                  headline=head, table=table, columns=[("stat", "Stat", ""), ("value", "Figure", ""), ("place", "Rank", "")],
                  links={"player": pid, "ranks": ask.params()}, graphic=False)


def _bare_yards(text: str, ctx: Context, notes: list[str]) -> str:
    """ "who led the league in rushing" is about rushing yards, when it names no other stat and nobody called Rushing."""
    if RANKING.isdisjoint(text.split()):
        return text
    text = re.sub(r"\b(yards|tds|touchdowns) (passing|rushing|receiving)\b(?! (?:yards|tds|touchdowns))", r"\2 \1", text)
    m = re.search(r"\b(?:passing|rushing|receiving)\b", text)
    if not m or any(re.search(rf"\b{w}\b", text) for w in ("team", "teams", *TEAM_SIDES)) \
            or _take(text, {**STATS, **SPECIALIST_STATS, **FINDER_ONLY, **UNITS}, ctx)[0] or _find_topic(text, ctx)[0] is not None \
            or any(start <= m.start() < end for start, end in _name_spans(text, ctx.everyone)):
        return text
    notes.append(f"'{m[0]}' read as {m[0]} yards")
    return f"{text[:m.end()]} yards{text[m.end():]}"


def _by_yards(text: str, notes: list[str]) -> str:
    """ "leading rusher" is whoever has the most rushing yards."""
    m = LEADING.search(text)
    if not m:
        return text
    kind = {"rusher": "rushing", "passer": "passing", "receiver": "receiving"}[m["who"]]
    notes.append(f"'{m[0]}' read as the most {kind} yards")
    return f"{text[:m.start()]}{m['lead']} {kind} yards{text[m.end():]}"


def _a_game(stat: tuple) -> tuple:
    col, label, _, group = stat
    return f"{col}_pg", f"{label} per game", PER_GAME.get(col, ".1f"), group


def _main_yards(stat: tuple | None, group: str | None, notes: list[str]) -> tuple | None:
    """A plain "yards" as the ones the position is known for; any other stat as it is."""
    if stat is None or stat[0] not in ("yards", "yards_pg"):
        return stat
    kind = _BY_GROUP.get(group, "receiving")
    notes.append(f"'yards' read as {kind} yards")
    return STATS[f"{kind} yards"] if stat == YARDS else _a_game(STATS[f"{kind} yards"])


def _which_yards(text: str, notes: list[str]) -> Answer:
    return Answer("ambiguous", interpretation=["'yards' could be any of three stats", *notes], headline="Which yards: passing, rushing or receiving?",
                  readings=[(re.sub(r"\b(yards?)\b", rf"{w} \1", text, count=1), f"{w} yards") for w in ("passing", "rushing", "receiving")])


def _whole_question(text: str, out: list[str], ctx: Context) -> Answer | None:
    """The kinds of question that are read as a whole, each by its own function: an award, a draft, a season,
    a game to come, or numbers over many games. `out` are the words in it from OUT_OF_SCOPE."""
    answer = (_award(text, ctx) if set(out) <= {"odds", "super bowl"} else None) or (
        _draft(text, ctx) if not out else None) or (_season(text, ctx) if set(out) <= PLAYOFFS | {"super bowl"} else None)
    if answer:
        return answer
    if re.search(r"\b(?:longest|yards?) (?:punt|kick|kickoff) returns?\b(?! yards?| average| avg)", text):
        return _unsupported("How far a single return went isn't held here: returns, yards, averages and TDs are.",
                            readings=[("most punt return tds since 1999", "most punt return TDs"), ("best kick returner ever", "best kickoff return average")])
    if not out and FORECAST.search(text):
        answer = _forecast(text, ctx)
        if answer:
            return answer
    if set(out) <= PLAYOFFS:
        return (_teams_over_years(text, ctx) if not out else None) or _finder_question(text, ctx)
    return None


def _teams_over_years(text: str, ctx: Context) -> Answer | None:
    """ "best defense last 3 years": the teams ranked over several seasons together."""
    if EVER.search(text):  # the best offence ever is one season's
        return None
    notes: list[str] = []
    span, _, rest = _find_span(text, ctx, notes)
    m = re.search(r"\btop (\d{1,2})\b", rest)
    if m:
        rest = rest.replace(m[0], "top")
    sides, rest = _take(rest, TEAM_SIDES, ctx)
    if not span or span[0] == span[1] or not sides or _take(rest, FILLER, ctx)[1].strip():
        return None
    return _team_rank(TEAM_SIDES[sides[-1]], bool(_direction(rest) & DOWN), None, min(max(int(m[1]), 1), 25) if m else 10, ctx, notes, span)


def _games_question(text: str, dated: str, season: int | None, err: str | None, out: list[str], ctx: Context,
                    notes: list[str]) -> Answer | None:
    """A Super Bowl, or the games between two teams. `dated` is the text without its season."""
    for word in sorted(GAME_RANKINGS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(word)}\b", text):
            return _unsupported(f"Games aren't ranked in search, so '{word}' has no answer here. Name two teams "
                                "and a season to list their games; each game's page shows its win probability.")
    if out == ["super bowl"]:
        _, rest = _take(dated, FILLER | GAME_FILLER | {"super bowl"}, ctx)
        if not rest.strip():
            return _unsupported(err, notes) if err else _super_bowl(season, ctx, notes)
    team_notes: list[str] = []
    codes, rest = _take_teams(dated, ctx, team_notes)
    parts = VS.split(rest)
    players = len(parts) > 1 and all(_player_mentions(p, ctx)[0] for p in parts)  # "eagles brown vs bengals chase"
    if len(codes) > 1 and set(out) <= PLAYOFFS and not players:
        if err:
            return _unsupported(err, notes)
        coming, rest = _take(rest, COMING, ctx)
        _, rest = _take(rest, FILLER | GAME_FILLER | PLAYOFFS, ctx)
        if len(codes) > 2 or rest.strip():
            extra = " ".join(rest.split())
            return _unsupported("With two teams, search lists the games between them in a season, for example "
                                "'bills vs chiefs 2021'. Stats against one opponent aren't available"
                                + (f"; I couldn't use '{extra}'." if extra else "."), notes)
        return _team_games(codes, season, bool(out), ctx, notes + team_notes, bool(coming))
    if len(codes) == 1 and not out and not err:
        return _one_teams_games(codes[0], rest, season, ctx, notes + team_notes)
    return None


def _one_teams_games(code: str, rest: str, season: int | None, ctx: Context, notes: list[str]) -> Answer | None:
    """ "did the lions win", "bills schedule", "bills week 3 score": the last result and the next game, one week's game, or a
    past season's results. `rest` is the text without the team; None when a word in it asks for something else."""
    rest = re.sub(r"\bmost recent\b", "recent", rest)
    words = set(rest.split())
    week = re.search(r"\bweek (\d\d?)\b", rest)
    if not (words & TEAM_GAME_WORDS or week) or words & (UP | DOWN) or re.search(r"\bhow many\b", rest):
        return None
    if week:
        rest = f"{rest[:week.start()]} {rest[week.end():]}"
    if _take(rest, FILLER | GAME_FILLER | COMING | TEAM_GAME_FILLER, ctx)[1].strip():
        return None
    g = ctx.load("games")
    if g is None:
        return None
    mine = g[(g["home_team"] == code) | (g["away_team"] == code)].sort_values(["gameday", "game_id"])
    if week:
        return _team_week(code, season or ctx.current_season, int(week[1]), mine, ctx, notes)
    if season is not None and season != ctx.current_season:
        return _team_results(code, season, mine[mine["season"] == season], ctx, notes)
    return _last_and_next(code, mine, bool(words & {"next", "schedule", "upcoming", "when"}), ctx, notes)


def _players_compared(parts: list[str], whole: str, season: int | None, series: str | None, group: str | None, stat: tuple | None, ctx: Context,
                      notes: list[str]) -> Answer:
    """ "A vs B". `parts` are the words on each side, `whole` the question before anything was taken out of it."""
    if _find_span(whole, ctx, [])[0]:
        return _unsupported("Players are compared one season at a time. Name one, or put seasons from different years side by side on the "
                            "Compare page.", notes)
    if len(parts) > 4:
        return _unsupported("Compare at most four players at a time.", notes)
    careers = series == "career" and season is None
    side_by_side = _specialists_compared(parts, season, ctx, notes)
    if side_by_side:
        _note_unused([series] if series else [], side_by_side.interpretation)
        return side_by_side
    sides, unused = [], []
    for p in parts:
        on, p = _take_teams(p, ctx, notes)
        mentions, extra = _player_mentions(p, ctx)
        if not mentions or not any("offence" in ctx.roles.get(i, ()) for i in mentions[0][1]):
            known = [(w, ids) for w, ids in _player_mentions(p, ctx.everyone)[0] if ids]
            if known:
                word, ids = known[0]
                plays = SIDES[ctx.side(next(iter(ids)))][1]
                who = ctx.name(next(iter(ids))) if len(ids) == 1 else f"every '{word}'"
                return _unsupported(f"Search compares QBs, RBs, WRs and TEs, and {who} "
                                    f"{plays}. The Compare page puts any position's seasons side by side.",
                                    notes, [(f"{word}{f' {season}' if season else ''}", f"{who if len(ids) == 1 else word.title()}{f', {season}' if season else ''}")])
            return _unknown_name(mentions[0][0] if mentions else p, ctx, notes)
        sides.append((mentions[0][0], _offence_only(mentions[0][1], ctx), on[0] if on else None))
        unused += [w for w, _ in mentions[1:]] + extra
    _note_unused(unused + ([series] if series and not careers else []), notes)
    if careers:
        return _compare_careers(sides, group, stat, ctx, notes)
    return _compare(sides, season, group, stat, ctx, notes)


def _player_question(mentions: list[tuple[str, set]], leftover: list[str], team: str | None, season: int | None, series: str | None,
                     group: str | None, stat: tuple | None, ctx: Context, notes: list[str]) -> Answer:
    """One player's season, or their seasons in a row. A name that fits several is asked about."""
    word, ids = mentions[0]
    if not ids:
        return _unknown_name(word, ctx, notes)
    ids = _narrow(_offence_only(ids, ctx), ctx, season, group, notes, word, team)
    if len(ids) > 1:
        return _ambiguous(word, ids, ctx, notes, season)
    pid = next(iter(ids))
    if len(mentions) > 1:
        return _unsupported("That names " + " and ".join(f"'{w}'" for w, _ in mentions) + ". To compare players, "
                            "put 'vs' between them.", notes)
    _note_unused(leftover, notes)
    mine = ctx.seasons[ctx.seasons["player_id"] == pid].sort_values("season")
    now = mine[mine["season"] == season]
    stat = _main_yards(stat, (now if len(now) else mine)["group"].iloc[-1], notes)
    if series == "career":
        return _player_career(pid, stat, ctx, notes)
    if series:
        return _player_seasons(pid, stat, ctx, notes)
    _note_other_team(pid, team, season, ctx, notes)
    a = _player_season(pid, season, stat, ctx, notes)
    d, year = ctx.specialists, a.links.get("season")
    if stat is None and ((d["player_id"] == pid) & (d["season"] == year) & (d["side"] == "defence") & (d["plays"] >= TWO_WAY)).any():
        a.readings = [(f"{_name_key(ctx.name(pid))} defense {year}", f"{ctx.name(pid)} on defence, {year}")]
    return a



ONE_SEASON = ("This ranking covers one season at a time. Name a season, for example 'best offense 2023', or the years to add up for a team "
              "ranking or a count: 'best offense since 2015', 'most rushing yards since 2015'.")


def _award(text: str, ctx: Context) -> Answer | None:
    """Who won an award, from the past winners held; for this season's, the model's favourite and a
    link to Award Races."""
    phrases, rest = _take(text, AWARDS, ctx)
    if not phrases:
        return None
    notes: list[str] = []
    season, err, rest = _find_season(rest, ctx, notes)
    if err:
        return _unsupported(err, notes)
    award = AWARDS[phrases[0]]
    if award == "MVP" and re.search(r"\bsuper bowl\b", rest):  # "super bowl 2024 mvp"
        award, rest = "SBMVP", re.sub(r"\bsuper bowl\b", " ", rest)
    name = AWARD_NAMES[award]
    listing = re.search(r"\b(?:winners|list|past|previous)\b", rest)
    past = re.search(r"\b(?:won|winner|last)\b", rest) and not re.search(r"\bwill\b", rest)
    _, rest = _take(rest, FILLER | GAME_FILLER | AWARD_FILLER, ctx)
    _note_unused(phrases[1:] + rest.split(), notes)
    current, race = ctx.current_season, award in RACES
    w = ctx.load("award_winners")
    if w is not None:  # named as on the player's own page ("T.J. Watt", not "T. J. Watt")
        w = w[w["award"] == award].sort_values(["season", "player_name"])
        w = w.assign(player_name=[ctx.name(p) if isinstance(p, str) and ctx.page(p) else said for p, said in zip(w["player_id"], w["player_name"])])
    if listing and season is None and w is not None and len(w):
        t = w.assign(team_name=[_name_then(c, y) or ctx.teams["team_name"].get(c, c) for c, y in zip(w["team"], w["season"])])
        t = t.sort_values(["season", "player_name"], ascending=[False, True]).reset_index(drop=True)
        notes.insert(0, f"Award winners · {name} · {int(t['season'].min())}–{int(t['season'].max())}")
        last = t[t["season"] == t["season"].max()]
        return Answer("award", interpretation=notes, table=t, graphic=False,
                      headline=f"{' and '.join(last['player_name'])} won the latest {name}, for {int(last['season'].iloc[0])}. "
                               f"Every winner since {int(t['season'].min())} is listed below.",
                      columns=[("season", "Season", "d"), ("player_name", "Winner", ""), ("position", "Pos", ""), ("team_name", "Team", "")],
                      links={"season": int(last["season"].iloc[0])}, pages=_award_pages(t, ctx))
    if season is None and rest.split() and w is not None and len(w):
        found, extra = _player_mentions(rest, ctx.everyone)
        if len(found) == 1 and found[0][1] and not extra:
            mine = w[w["player_id"].isin(found[0][1])]
            if mine["player_id"].nunique() == 1 or len(found[0][1]) == 1:
                who = ctx.name(next(iter(mine["player_id"]), next(iter(found[0][1]))))
                years = [str(y) for y in mine["season"]]
                first = int(w["season"].min())
                notes = [f"Awards won · {who} · {name} · {first}–{int(w['season'].max())}"]
                return Answer("award", interpretation=notes, links={"season": int(years[-1])} if years else {}, pages=_award_pages(mine, ctx),
                              options=[(p, who) for p in mine["player_id"].unique()],
                              headline=f"{who} won the {name} award for {_names_text(years)}." if years else
                              f"{who} hasn't won the {name} award since {first}, where the list here starts.")
    if season is None and past and w is not None and len(w):
        season = int(w["season"].max())
        notes.append(f"no season given: using {season}, the latest one decided")
    if season is not None and w is not None and (w["season"] == season).any():
        won = w[w["season"] == season]
        said = " and ".join(f"{r.player_name} ({r.position}, {_name_then(r.team, season) or ctx.teams['team_name'].get(r.team, r.team)})"
                            for r in won.itertuples())
        notes.insert(0, f"Award winner · {name} · {season} season")
        if season > ctx.first_season:
            notes.append("seasons are named by the year they start")
        return Answer("award", interpretation=notes, links={"season": season}, pages=_award_pages(won, ctx),
                      options=[(r.player_id, r.player_name) for r in won.itertuples()],
                      headline=f"{said} {'shared' if len(won) > 1 else 'won'} the {season} {name} award.")
    if award in DEFENCE_RACES:
        races = ctx.load("award_races")
        race = races is not None and (races["AWARD"] == award).any()
    if not race:
        why = ((f"The winner is only announced after the season, and the {name} race isn't in the data loaded here yet. It arrives with "
                "the next weekly update." if award in RACES else "The winner is only announced after the season, and Award Races doesn't "
                "cover this award: it has MVP, and the offensive and defensive Player and Rookie of the Year.") if season in (None, current) else f"The {season} {name} isn't something search can answer: that winner isn't held here.")
        asked = _words(phrases[0])
        return _unsupported(why, notes, [(f"{asked} {int(w['season'].max())}", f"{name}, {int(w['season'].max())}"),
                                         (f"{asked} winners", f"every {name} since {int(w['season'].min())}")] if w is not None and len(w) else [])
    notes.insert(0, f"Award race · {name} · {season or current}")
    if season and season != current:
        head = f"The {season} {name} isn't something search can answer: past winners aren't held here. Award Races covers {current}."
    else:
        head = _favourite(award, name, notes, ctx)
    return Answer("award", interpretation=notes, headline=head, links={"award": award})


def _favourite(award: str, name: str, notes: list[str], ctx: Context) -> str:
    """The model's favourite with the estimate, and for a defensive award whoever has the most sacks beside it."""
    ends, races = "The winner is only announced after the season.", ctx.load("award_races")
    r = races[(races["AWARD"] == award) & (races["SEASON"] == ctx.current_season)] if races is not None else pd.DataFrame()
    if r.empty:
        return f"Award Races has a model's estimate for every {ctx.current_season} {name} candidate. {ends}"
    top = r.sort_values("PROB", ascending=False).iloc[0]
    who = ctx.name(top["PLAYER_ID"]) if ctx.page(top["PLAYER_ID"]) else top["PLAYER_NAME"]
    notes.append(f"the percentage is a model estimate as of week {int(top['AS_OF_WEEK'])}, not betting odds or a poll")
    head = f"The model's favourite for the {ctx.current_season} {name} award is {who}, at {top['PROB']:.0%} (model estimate)."
    d = ctx.load("defender_seasons") if award in DEFENCE_RACES else None
    if d is not None:
        d = d[(d["season"] == ctx.current_season) & (d["player_id"].isin(r["PLAYER_ID"]))]  # the candidates: rookies, for a rookie award
        most = d[d["sacks"] == d["sacks"].max()]
        if len(most) and most["sacks"].iloc[0] > 0:
            head += (f" Most sacks {'by a rookie ' if award == 'DROY' else ''}so far: {_names_text(sorted(most['player_name']))}, "
                     f"{defence.text(defence.STATS['sacks'], most['sacks'].iloc[0])}.")
    return f"{head} {ends}"


def _award_pages(rows: pd.DataFrame, ctx: Context) -> dict[str, str]:
    return {p: page for p in rows["player_id"] if isinstance(p, str) and (page := ctx.page(p))}


def _note_unused(words: list[str], notes: list[str]) -> None:
    if words:
        notes.append("not used: " + ", ".join(f"'{w}'" for w in words))


def _note_other_team(pid, team, season, ctx, notes) -> None:
    """The question put a player on a team that season's rows don't show."""
    if not team:
        return
    rows = ctx.rows([pid])
    rows = rows[rows["season"] == season]
    if not rows.empty and not _on_team(rows, team).any():
        notes.append(f"{ctx.name(pid)} has no {season} games for the {ctx.teams.at[team, 'team_name']}")


# --- passing map, splits, usage, similar seasons: reading the question --------------

@dataclass(frozen=True)
class Topic:
    kind: str  # passing_map | split | usage | similar
    value: tuple = ()  # (depth, direction) | (split, value) | (column,)


TOPIC_NAMES = {"passing_map": "a passing map", "split": "a split by situation", "usage": "receiver usage",
               "similar": "similar seasons"}
TOPIC_EXAMPLES = {"passing_map": "mahomes deep passing 2023", "split": "josh allen third down 2024",
                  "usage": "ja'marr chase target share 2024", "similar": "seasons like randy moss 2003"}


def _find_topic(text: str, ctx: Context) -> tuple[Topic | Answer | None, str]:
    """Which of the newer question types this is, if any, and the text without its phrase."""
    whole = text
    m = DOWN_AND_DISTANCE.search(text)
    if m:
        return _unsupported(f"'{m.group(0)}' joins a down and a distance, and splits are held one situation at a "
                            "time. Ask for the down, or for 'short yardage' or 'long yardage'."), text
    m = re.search(r"(?<!on )\b(?:first|1st) downs\b", text)
    if m:
        return _unsupported("First downs gained aren't a search stat. For plays on first down, ask "
                            "'josh allen on first down 2024'."), text
    found = []
    m = SIMILAR.search(text)
    if m:
        text = text[:m.start()] + " " * len(m.group(0)) + text[m.end():]
        found.append(Topic("similar"))
    phrases, text = _take(text, SPLITS, ctx)
    found += [Topic("split", v) for v in dict.fromkeys(SPLITS[p] for p in phrases)]
    phrases, text = _take(text, USAGE, ctx)
    found += [Topic("usage", (c,)) for c in dict.fromkeys(USAGE[p] for p in phrases)]
    zones = ZONES if not re.search(r"\bright now\b", text) else {k: v for k, v in ZONES.items() if k != "right"}
    phrases, zone_text = _take(text, zones, ctx)
    if set(phrases) - WEAK_ZONES or (phrases and THROWING.search(text)):
        depths = {ZONES[p][0] for p in phrases} - {None}
        directions = {ZONES[p][1] for p in phrases} - {None}
        if len(depths) > 1 or len(directions) > 1:
            return _unsupported("One depth and one direction at a time, for example 'mahomes deep left 2023'. "
                                "'mahomes passing map 2023' shows every zone."), whole
        found.append(Topic("passing_map", (next(iter(depths), None), next(iter(directions), None))))
        text = zone_text
    if not found:
        return None, whole
    # a surname on its own is a name, whatever else the word means
    alone = [w for w in whole.split() if w not in FILLER and not w.isdigit()]
    if len(alone) == 1 and alone[0] in ctx.last:
        return None, whole
    if len(found) > 1:
        kinds = list(dict.fromkeys(TOPIC_NAMES[t.kind] for t in found))
        return _unsupported(f"That mixes {' and '.join(kinds)}; ask for one at a time." if len(kinds) > 1
                            else f"Ask for one at a time: that names more than one part of {kinds[0]}."), whole
    return found[0], text


def _answer_topic(topic: Topic, text, season, series, many, group, per_game, stat, n, ctx, notes) -> Answer:
    """Read who the question is about, strictly: any word left over is a refusal."""
    what, example = TOPIC_NAMES[topic.kind], TOPIC_EXAMPLES[topic.kind]
    if VS.search(f" {text} ") or re.search(r"\bagainst\b", text):
        return _unsupported(f"Search shows {what} for one player or team at a time, not against another.", notes)
    if per_game:
        return _unsupported(f"There are no per-game figures for {what}.", notes)
    if series and topic.kind != "usage":
        return _unsupported(f"Search shows {what} one season at a time; name the season, for example '{example}'.", notes)
    down = bool(re.search(r"\b(?:shortest|shallowest)\b", text)) or bool(_direction(text) & DOWN)
    up = bool(re.search(r"\b(?:deepest|biggest)\b", text)) or bool(_direction(text) & UP)
    codes, text = _take_teams(text, ctx, notes)
    team = codes[0] if codes else None
    side = None
    if topic.kind == "split":
        side_word, text = _find_phrase(text, TEAM_SIDES, notes, fuzzy=False)
        side = TEAM_SIDES.get(side_word)
    words, text = _take(text, ROLE_WORDS, ctx)
    roles = {ROLE_WORDS[w] for w in words}
    if stat and stat[0] in STAT_ROLE:
        roles.add(STAT_ROLE[stat[0]])
    _, text = _take(text, TOPIC_FILLER | {"shallowest"}, ctx)
    mentions, leftover = _player_mentions(text, ctx)
    if len(mentions) > 1:
        return _unsupported(f"Search shows {what} for one player at a time: this names "
                            + " and ".join(f"'{w}'" for w, _ in mentions) + ".", notes)
    if mentions and not mentions[0][1]:
        return _unknown_name(mentions[0][0], ctx, notes)
    if leftover:
        if not mentions and not team:
            return _unknown_name(" ".join(leftover), ctx, notes)
        return _unsupported("I couldn't use " + ", ".join(f"'{w}'" for w in leftover) + f" in {what}, so I won't "
                            f"guess. Try '{example}'.", notes)
    if not mentions:
        if topic.kind == "usage" and not team:
            if many:
                return _unsupported(ONE_SEASON, notes)
            return _usage_leaders(topic.value[0], season, group, n, down and not up, ctx, notes)
        if topic.kind == "split" and team:
            if roles or group:
                return _unsupported("Team splits count passes and runs together. Ask about the offence, the defence, "
                                    "or a player.", notes)
            return _team_split(team, side, topic.value, season, stat, ctx, notes)
        return _unsupported(f"Search shows {what} for one player{' or team' if topic.kind == 'split' else ''}: "
                            f"name one, for example '{example}'.", notes)
    if side:
        return _unsupported("Name a player or a team's offence or defence, not both.", notes)
    word, ids = mentions[0]
    ids = _narrow(_offence_only(ids, ctx), ctx, season, group, notes, word, team)
    if len(ids) > 1:
        return _ambiguous(word, ids, ctx, notes, season)
    pid = next(iter(ids))
    name = ctx.latest.at[pid, "player_name"]
    played = ctx.seasons.loc[ctx.seasons["player_id"] == pid, "season"]
    if topic.kind == "usage" and series:
        return _usage_seasons(pid, topic.value[0], ctx, notes)
    if season is None:
        season = int(played.max())
        notes.append(f"no season given: using {name}'s latest, {season}")
    if season not in set(played):
        return Answer(topic.kind, interpretation=[f"{what.removeprefix('a ').capitalize()} · {name} · {season}", *notes],
                      headline=f"{name} has no regular-season games in {season}.", links={"player": pid})
    _note_other_team(pid, team, season, ctx, notes)
    if topic.kind == "passing_map":
        return _passing_map(pid, season, *topic.value, roles, ctx, notes)
    if topic.kind == "split":
        return _player_split(pid, season, topic.value, roles, stat, ctx, notes)
    if topic.kind == "usage":
        return _usage(pid, season, topic.value[0], ctx, notes)
    return _similar(pid, season, ctx, notes)


# --- questions over many games, seasons or careers: read into a finder.Query ----------------

_SMALL = {w: i for i, w in enumerate(["two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"], start=2)}
_YEAR = r"(?:the )?((?:19|20)\d\d)"
SPANS = [(re.compile(rf"\b(?:from |between )?{_YEAR} (?:to|through|thru|until) {_YEAR}\b|\bbetween {_YEAR} and {_YEAR}\b"), "both"),
         (re.compile(rf"\bsince {_YEAR}\b|\bfrom {_YEAR} on(?:wards?)?\b"), "from"), (re.compile(rf"\bafter {_YEAR}\b"), "after"),
         (re.compile(rf"\bbefore {_YEAR}\b"), "before"), (re.compile(rf"\b(?:through|until|up to) {_YEAR}\b"), "to"),
         (re.compile(r"\b(?:in )?(?:the )?((?:19|20)\d0)s\b"), "decade"),
         (re.compile(rf"\b(?:in |over )?(?:the )?(?:last|past) (\d\d?|{'|'.join(_SMALL)}) (?:seasons|years)\b"), "recent"), (EVER, "ever")]


def _find_span(text: str, ctx: Context, notes: list[str]) -> tuple[tuple[int, int] | None, str | None, str]:
    """((first, last) season, error, text without the words). The data's own limits are applied and said."""
    start, now = finder.FIRST_SEASON, ctx.current_season
    for pattern, kind in SPANS:
        m = pattern.search(text)
        if not m:
            continue
        said = " ".join(m[0].split())
        n = [x for x in m.groups() if x]
        years = [int(x) for x in n if x.isdigit()]
        first, last = {"both": lambda: tuple(sorted(years)), "from": lambda: (years[0], now), "after": lambda: (years[0] + 1, now),
                       "before": lambda: (start, years[0] - 1), "to": lambda: (start, years[0]), "decade": lambda: (years[0], years[0] + 9),
                       "recent": lambda: (now + 1 - (years[0] if years else _SMALL[n[0]]), now), "ever": lambda: (start, now)}[kind]()
        text = f"{text[:m.start()]} {text[m.end():]}"
        if last < start or first > now:
            return None, f"Seasons {start}–{now} are loaded, so there is nothing for '{said}'.", text
        if kind == "ever":
            notes.append(f"'{said}' read as since {start}, where this data starts: earlier records aren't here")
        elif first < start:
            notes.append(f"'{said}' starts at {start}, where this data starts")
        elif kind in ("after", "recent", "before"):
            notes.append(f"'{said}' read as {finder.years(first, min(last, now))}")
        return (max(first, start), min(last, now)), None, text
    return None, None, text


def _direction(text: str) -> set[str]:
    """The words of a question that can say which end comes first: the "least" of "at least" doesn't."""
    return set(re.sub(r"\bat (?:least|most)\b", " ", text).split())


def _negation(text: str, ctx: Context) -> str | None:
    """A "not", "no" or "without" no rule here reads. Dropping it would answer the opposite question."""
    found, _ = _take(_thresholds(text)[1], NEGATIONS, ctx)
    return found[0] if found else None


def _thresholds(text: str) -> tuple[list[tuple[tuple[str, str], str, float]], str]:
    """Every "300+ passing yards" in the text as ((table, key), "gte", 300), and the text without them."""
    text = NONE_OF.sub("0 ", text)
    found = []
    for pattern in (LONG_KICK, THRESHOLD):
        for m in pattern.finditer(text):
            g = m.groupdict()
            before = text[:m.start()].split()[-2:]
            if before[-1:] and before[-1] in {"top", "bottom", "week", "inside", "outside", "within", "by", *NEGATIONS} \
                    or before in (["inside", "the"], ["outside", "the"]):
                continue
            how = next((k for k in COMPARE if g[k]), None)
            for word in (g.get("mid"), g.get("after")):
                how = how or next((k for k, words in AFTER.items() if word in words.split("|")), None)
            unit = UNITS[g["unit"]] if "unit" in g else ("kicking", "fg_long") if g["kick"] == "field goal" else ("punting", "punt_long")
            # "2019 passing yards" names a season; "2000 yard rushing seasons" doesn't
            if re.fullmatch(r"(?:19|20)\d\d", g["n"]) and not (how or before[-1:] == ["with"] or g["unit"].split()[0] in ("yard", "yards")):
                continue
            v = float(g["n"].replace("p", "."))
            how = how or ("lte" if v == 0 else "gte")  # "0 interceptions" is none, "300 yards" is 300 or more
            step = 0.5 if unit[1] == "sacks" else 0.0 if unit[1] in ("epa", "passer_rating") else 1.0
            v += {"gt": step, "lt": -step}.get(how, 0)
            found.append((m.start(), unit, "lte" if how in ("lt", "lte") else "gte", v))
            text = text[:m.start()] + " " * len(m[0]) + text[m.end():]
    return [f[1:] for f in sorted(found)], text


_BY_GROUP = {"QB": "passing", "RB": "rushing", "WR": "receiving", "TE": "receiving"}
_VERBS = [(THROWN, "passing"), (re.compile(r"\b(?:ran|rushed|rusher|rushers|running)\b"), "rushing"), (re.compile(r"\bcaught\b"), "receiving")]


@dataclass
class ManyGames:
    """What a question over many games says, once each phrase in it has been found. A stat is (table, key), and its
    table is "?" while the word could mean more than one: "sacks" made or taken."""
    text: str  # as asked
    rest: str  # what is left of it
    n: int  # how many rows
    stats: list[tuple[str, str]]  # to rank by
    limits: list[tuple[tuple[str, str], str, float]]  # (stat, "gte" or "lte", number)
    level: str | None  # game, season or career
    playoffs: bool
    span: tuple[int, int] | None  # first and last season
    groups: list[str]  # positions
    teams: list[str]
    opponent: str
    players: list[tuple[str, set]]  # (the words, the ids they fit)
    per_game: bool
    special: bool  # a stat only the Stat Finder has
    unused: list[str]
    error: str | None  # a season that can't be read
    notes: list[str]

    @property
    def asked(self) -> list[tuple[str, str]]:
        """Every stat named: the ones to rank by, then the ones with a limit."""
        return [*self.stats, *[stat for stat, _, _ in self.limits]]

    @property
    def year(self) -> int | None:
        """The season, when it is about one."""
        return self.span[0] if self.span and self.span[0] == self.span[1] else None


def _finder_question(text: str, ctx: Context) -> Answer | None:
    """A question over many games, as a finder.Query and its answer. None when it is some other kind of question."""
    q = _read_many_games(text, ctx)
    if q is None:
        return None
    refused = _refuse_many_games(q, ctx)
    if refused:
        return refused
    notes = q.notes

    # who: a player, a position or everyone, and so whose stats (`place` is a key of PAGES)
    pid, group = "", q.groups[0] if q.groups else None
    if q.players:
        word, ids = q.players[0]
        about = {side for side, _ in q.asked}
        if len(about) == 1 and about <= set(PAGES):  # a rushing question is about the Lamar Jackson who runs
            ids = {p for p in ids if about <= ctx.roles.get(p, set())} or ids
        ids = _narrow(ids, ctx, q.year, group, notes, word, q.teams[0] if q.teams else None)
        if len(ids) > 1:
            return _ambiguous(word, ids, ctx, notes, q.year)
        pid = next(iter(ids))
        r = ctx.rows([pid]).sort_values("season").iloc[-1]
        group = r["group"] if isinstance(r["group"], str) else "ALL" if r["side"] == "defence" else None
    place = defence.GROUP_RULES.get(group) or ("offence" if group or pid else None)
    kicking_game = {side for side, _ in q.asked} & {"kicking", "punting", "return"}
    if pid and len(kicking_game) == 1 and ctx.who_has(*kicking_game, [pid]):
        place, group = next(iter(kicking_game)), None  # a receiver's or a corner's returns

    # which stats, all from one table
    asked, readings = _settle_stats(q, group, place)
    if ("offence", "yards") in asked:
        return _which_yards(text, notes)
    table = {s for s, _ in asked} or {place}
    if len(table) > 1 or place and table != {place}:
        if pid:
            return _unsupported(f"{ctx.name(pid)} {SIDES[place][1] if place in SIDES else 'plays offence'}, "
                                "so there are no numbers here for that question.", notes, [(_name_key(ctx.name(pid)), f"{ctx.name(pid)}'s own numbers")])
        return _unsupported("That mixes offence, defence, kicking, punting or returns. Ask about one of them at a time.", notes)
    table = table.pop()
    keys = [k for _, k in asked]
    if table == "offence":
        who = group if group in _BY_GROUP else "QB" if keys and all(k in PASSER_KEYS for k in keys) else "ANY"
    else:
        who = {"kicking": "K", "punting": "P", "return": "RET"}.get(table) or defence.FINDER_WHO[group or "ALL"]
    subject = finder.WHO[who]
    lost = next((k for k in keys if k not in subject.stats), None)
    if lost:
        label = next((v[1] for v in STATS.values() if v[0] == lost), None) or defence.STATS[lost].label
        return _unsupported(f"{label[0].upper() + label[1:]} is ranked one season at a time "
                            "here. Name a season, or ask for a stat the Stat Finder adds up over games.", notes)

    # ranked by what, over what, and from which end
    limits = [(key, op, number) for key, (_, op, number) in zip(keys[len(q.stats):], q.limits)]
    if q.stats:
        sort = keys[0]
    elif limits:  # by the first thing asked for, not by what there should be little of
        sort = next((key for key, op, _ in limits if op == "gte"), None) or (
            keys[0] if any(number for _, _, number in limits) or subject.sort in keys else subject.sort)
    else:
        sort = "epa" if table == "offence" else BEST[group or "ALL"]
        notes.append(f"no stat named: read as {_say(subject.stats[sort])}" + (", the points added on every play" if sort == "epa" else ""))
    stat = subject.stats[sort]
    total = bool(pid and q.level is None and not limits)
    level, span = _level_and_span(q, stat, pid, table, ctx, readings)
    words = _direction(q.rest)
    up = stat.better >= 0 if words & {"best", "top"} else stat.better < 0 if "worst" in words else not words & DOWN
    if not up and not stat.is_rate and not limits:
        return _unsupported(f"The fewest {_say(stat)} over many games is 0, shared by everyone who hardly played. Ask for a single "
                            "season, or for a rate.", notes)
    query = finder.Query(who=who, level=level, first=span[0], last=9999 if span[0] != span[1] and span[1] >= ctx.current_season else span[1],
                         season_type="POST" if q.playoffs else "REG", filters=tuple(limits), sort=sort,
                         descending=up or bool(limits and not words & DOWN), team=q.teams[0] if q.teams and not pid else "",
                         opponent=q.opponent, player=pid)
    return _finder_answer(query, q.n, total, ctx, notes, readings)


def _read_many_games(text: str, ctx: Context) -> ManyGames | None:
    """Take out of the text, one kind of phrase after another, what it says. It is over many games if it has a threshold
    ("300 yard games"), a span ("since 2015"), a level ("in a game", "career"), the playoffs or a stat only the Stat Finder has."""
    notes: list[str] = []
    work = re.sub(r"\b((?:19|20)\d\d) (?:nfl )?season\b", r"\1", text)
    m = re.search(r"\btop (\d{1,2})\b", work)
    n = min(max(int(m[1]), 1), 25) if m else 10
    work = work if not m else f"{work[:m.start()]} top {work[m.end():]}"
    counted, work = _take(work, [p for p in SPECIALIST_STATS if p[0].isdigit()], ctx)  # "50 yard field goals" is a stat, not a filter
    limits, work = _thresholds(work)
    playoffs, work = _take(work, PLAYOFFS, ctx)  # first: "in a playoff game" is one game, in the playoffs
    work = " ".join(work.split())
    level = next((k for k, p in LEVELS.items() if p.search(work)), None)
    if level:
        work = LEVELS[level].sub(" ", work)
    span, err, work = _find_span(work, ctx, notes)
    alone = {*FINDER_ONLY, *FINDER_RETURNS, "longest field goal", "longest field goals", "longest kick", "longest punt", "longest punts"}
    special = [p for p in _take(work, [*alone, *SPECIALIST_STATS], ctx)[0] if p in alone]  # not the "return yards" in "punt return yards"
    if not (limits or level or playoffs or span or err or special):
        return None
    if any(re.search(rf"\b{p}\b", work) for p in SERIES - {"career"}) or _find_topic(work, ctx)[0] is not None:
        return None

    m = re.search(r"\b(?:against|versus|vs|v) (?:the )?(" + "|".join(sorted(map(re.escape, ctx.team_words), key=len, reverse=True)) + r")\b", work)
    opponent = ctx.team_words[m[1]] if m else ""
    if m:
        work = f"{work[:m.start()]} {work[m.end():]}"
    if VS.search(f" {work} "):
        return None
    names = ctx.everyone
    vocabulary = {**{p: ("offence", FINDER_KEYS.get(v[0], v[0])) for p, v in STATS.items()}, **{p: ("offence", k) for p, k in FINDER_ONLY.items()},
                  **FINDER_RETURNS, **SPECIALIST_STATS, "sacks": ("?", "sacks"), "sack": ("?", "sacks"), **{p: ("?", "interceptions") for p in INTERCEPTIONS}}
    words, work = _take(work, {**vocabulary, **SPECIALISTS, **POSITIONS}, names)
    per_game = bool(PER_GAME_WORDS.search(work))
    stats = [vocabulary[p] for p in dict.fromkeys(counted + words) if p in vocabulary]
    groups = list(dict.fromkeys({**POSITIONS, **SPECIALISTS}[p] for p in words if p not in vocabulary))
    if not stats and not limits:
        p, work = _find_phrase(work, vocabulary, notes)
        stats = [vocabulary[p]] if p else []
    teams, work = _take_teams(work, ctx, notes)
    side_words, work = _take(work, TEAM_SIDES, names)
    if span is None and err is None:
        season, err, work = _find_season(work, ctx, notes)
        span = (season, season) if season else None
    players, unused = _player_mentions(work, names)
    unused = [w for w in unused if w not in FINDER_FILLER and w not in PLAYOFFS] + [w for w in work.split() if w.isdigit()]
    if not (stats or limits or groups or players) or side_words and not players or len(teams) > 1 or len(players) > 1:
        return None
    if players and not (limits or span or level in ("game", "season") or playoffs or special):
        return None  # "travis kelce career": one player's seasons
    return ManyGames(text=text, rest=work, n=n, stats=stats, limits=limits, level=level, playoffs=bool(playoffs), span=span, groups=groups,
                     teams=teams, opponent=opponent, players=players, per_game=per_game, special=bool(special), unused=unused, error=err, notes=notes)


def _refuse_many_games(q: ManyGames, ctx: Context) -> Answer | None:
    """What to say when part of the question can't be used: an answer without that part would be to another question."""
    if q.error:
        return _unsupported(q.error, q.notes)
    if q.players and not q.players[0][1]:
        return _unknown_name(q.players[0][0], ctx, q.notes)
    if q.unused:
        if not (q.players or q.limits or q.stats):
            return _unknown_name(" ".join(q.unused), ctx, q.notes)
        return _unsupported("I couldn't use " + ", ".join(f"'{w}'" for w in q.unused) + ", so I won't guess. The Stat Finder has every filter "
                            "that works over many games: position, team, opponent, seasons and stat minimums.", q.notes)
    if len(q.limits) > 1 and re.search(r"\bor\b", q.rest):
        return _unsupported("Limits are combined with 'and' here, not 'or'. Ask for one at a time.", q.notes)
    if q.per_game:
        return _unsupported("Per-game averages are held one season at a time. Ask for the total, or name a season, for example "
                            "'passing yards per game 2024'.", q.notes)
    if len(q.groups) > 1 or len(q.stats) > 1:
        return _unsupported(f"Ask for one {'position' if len(q.groups) > 1 else 'stat to rank by'} at a time.", q.notes)
    return None


def _settle_stats(q: ManyGames, group: str | None, place: str | None) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """The stats asked about, with "yards", "TDs", "sacks" and "interceptions" settled from who is asked about and the
    other words, and the readings to offer for a word that could have meant the other thing."""
    sides = {s for s, _ in q.asked if s != "?"}
    family = {k.split("_")[0] for s, k in q.asked if s == "offence" and k.split("_")[0] in ("passing", "rushing", "receiving")}
    verb = next((f for p, f in _VERBS if p.search(q.text)), None)
    kind = _BY_GROUP.get(group) or (family.pop() if len(family) == 1 else None) or verb
    readings: list[tuple[str, str]] = []

    def settle(stat):
        s, key = stat
        if s != "?":
            return stat
        if key in ("sacks", "interceptions"):
            if place == "offence" or sides == {"offence"} or (key == "interceptions" and verb == "passing"):
                return "offence", key
            if place is None and not sides and not any("thrown" in words for words, _ in readings):
                q.notes.append(f"{key} read as a defender's" + (", not the ones a quarterback throws" if key == "interceptions" else ""))
                readings.append((re.sub(r"\b(?:interceptions?|ints?)\b", "interceptions thrown", q.text, count=1), "interceptions thrown by quarterbacks")
                                if key == "interceptions" else (re.sub(r"\bsacks?\b", "sacks taken", q.text, count=1), "sacks taken by quarterbacks"))
            return "defence", key
        if place in SIDES:
            yards, tds = {"punting": ("punt_yards", "punt_yards"), "return": tuple(f"{RETURN_OF.get(group, '')}return_{x}" for x in ("yards", "tds"))}.get(place, ("interception_yards", "defensive_tds"))
            return place, tds if key == "tds" else yards
        if kind:
            said = f"'{key.replace('tds', 'TDs')}' read as {kind} {key.replace('tds', 'TDs')}"
            if said not in q.notes:
                q.notes.append(said)
            return "offence", f"{kind}_{key}"
        return "offence", "total_tds" if key == "tds" else "yards"
    return [settle(stat) for stat in q.asked], readings


def _level_and_span(q: ManyGames, stat: finder.Stat, pid: str, table: str, ctx: Context,
                    readings: list[tuple[str, str]]) -> tuple[str, tuple[int, int]]:
    """Whether to look at games, seasons or careers, and from which season to which. What the question leaves out is
    chosen here, and said in the notes."""
    level, span, notes = q.level, q.span, q.notes
    if level is None and q.limits:
        words = set(q.rest.split()) | set(re.sub(r"\b(?:this|last|current) season\b", "", q.text).split())
        level = "game" if words & {"game", "games", "times"} else "season" if words & {"season", "seasons", "years"} else None
        if level is None:
            extreme = any(key == "passer_rating" and v in (0, 158.3) for (_, key), _, v in q.limits)  # nobody has a perfect season
            level = "game" if pid and q.year or stat.peak or extreme else "season"
            notes.append(f"read as {'in one game' if level == 'game' else 'in one season'}: no games, seasons or careers named")
    if level is None and stat.key == "passer_rating" and pid and not q.year:
        level = "career"  # one figure for all of those games
    if level is None:
        level = "game" if stat.peak else "season" if q.year or pid or q.special and span is None else "career"
        if not pid and span and not q.year and level == "career":
            readings += [(f"{q.text} in a season", "in one season")] + ([] if stat.is_rate else [(f"{q.text} in a game", "in one game")])
            notes.append("over all of those games together" if stat.is_rate else "added up over those seasons")
        if q.special and span is None and level == "season" and not (pid and table == "return"):
            span = (ctx.current_season,) * 2
            notes.append(f"no season given: using {ctx.current_season}")
    if level == "career" and q.year:
        level = "season"
    if span is None:
        span = (finder.FIRST_SEASON, ctx.current_season)
        notes.append(f"no season given: every season since {span[0]}")
    return level, span


PASSER_KEYS = {"passing_yards", "passing_tds", "completions", "attempts", "interceptions", "sacks", "completion_pct", "yards_per_attempt", "passer_rating"}


def _say(stat: finder.Stat) -> str:
    """A stat inside a sentence. Only a kicker's points are held, so they are never just "points"."""
    return "kicking points" if stat.key == "points" else finder._lower_label(stat)


def _limits(q: finder.Query) -> list[str]:
    """The filters inside a sentence: "300+ pass yards", "no interceptions thrown"."""
    out = []
    for text, (key, op, v) in zip(finder.filter_text(q), q.filters):
        stat = q.subject.stats[key]
        if op == "lte" and not stat.is_rate and not stat.peak:
            text = f"no {_say(stat)}" if v == 0 else f"{v:,g} or fewer {_say(stat)}"
        out.append(text.replace("+ points", "+ kicking points"))
    return out


def _title(q: finder.Query) -> str:
    return re.sub(r"(?<!kicking )\bpoints\b", "kicking points", finder.title(q))


def _during(q: finder.Query, r: finder.Result) -> str:
    when = f"in {r.seasons[0]}" if r.seasons[0] == r.seasons[1] else \
        f"since {r.seasons[0]}" if q.last == 9999 else f"from {r.seasons[0]} to {r.seasons[1]}"
    return ("in the playoffs " if q.season_type == "POST" else "") + when


def _finder_answer(q: finder.Query, n: int, total: bool, ctx: Context, notes: list[str], readings: list[tuple[str, str]]) -> Answer:
    r = ctx.loaders.find(q) if ctx.loaders.find else None
    links = {"player": q.player} if q.player else {}
    if r is None:
        return _not_in_snapshot("finder", "Games since 1999", [_title(q), *notes], {})
    stat, name = q.sort_stat, ctx.name(q.player) if q.player else ""
    notes = [_title(q), finder.scope(q, r, ctx.teams["team_name"].to_dict()), *r.gaps[:1], *notes]
    when, label = _during(q, r), _say(stat)
    if "points" in (stat.key, *(k for k, _, _ in q.filters)):
        notes.append("points are a kicker's, from field goals and extra points: touchdown scorers aren't in this list")
    team = f" for the {ctx.teams.at[q.team, 'team_name']}" if q.team else ""
    team += f" against the {ctx.teams.at[q.opponent, 'team_name']}" if q.opponent else ""
    if not r.total:
        what = f"{q.subject.one} {q.level}s" if q.level != "career" else q.subject.label.lower()
        return Answer("finder", interpretation=notes, links=links, query=q, readings=readings,
                      headline=f"{name or 'Nobody'} has no {what} {'with ' + ' and '.join(_limits(q)) + ' ' if q.filters else ''}{when}{team}."
                      if name else f"No {what}{' with ' + ' and '.join(_limits(q)) if q.filters else ''} {when}{team}.")
    d = r.rows.copy()
    first, v = d.iloc[0], finder.value_text(stat, d.iloc[0][stat.key])

    def spot(x):
        if q.level == "career":
            return f"in {int(x['games'])} games"
        if q.level == "season":
            return "" if r.seasons[0] == r.seasons[1] else f"in {x['season']}"
        week = f"week {int(x['week'])}" if x["season_type"] == "REG" else "the playoffs"
        return f"in {week} of {x['season']} against {x['opponent_then']}"
    # only the first rows are held here: `tied` was counted over all of them
    tied = int(first["tied"]) if "tied" in d else int((d["rank"] == 1).sum())
    sharing = f"{tied:,} {'players' if q.level == 'career' else q.level + 's'}"
    if q.filters:
        noun = f"{'' if q.player else q.subject.one + ' '}{q.level}{'' if r.total == 1 else 's'}" if q.level != "career" else (
            q.subject.one if r.total == 1 else q.subject.label.removeprefix("All ").lower())
        conds = " and ".join(_limits(q))
        head = f"{name} has {r.total:,} {noun} with {conds} {when}{team}." if name else \
            f"{r.total:,} {noun} {'has' if r.total == 1 and q.level == 'career' else 'have' if q.level == 'career' else 'with'} {conds} {when}{team}."
        best = "longest" if stat.peak else "highest" if q.descending else "lowest"
        head += f" The {best}: {v} {'yards' if stat.peak else label}"
        head += (f", {'by' if q.level == 'career' else 'in'} {sharing}." if tied > 1 else
                 f"{'' if name else ' by ' + first['player_name']} {spot(first)}.".replace(" .", "."))
    elif total and q.level == "season":
        games = int(d["games"].sum())
        if stat.is_rate or stat.peak:
            head = f"{name}'s {'' if stat.peak else 'best '}{label} {when}{team} is {v}{' yards' if stat.peak else ''}, {spot(first)}."
        else:
            head = f"{name} has {_qty(format(d[stat.key].sum(), stat.fmt), label)} in {_qty(str(games), 'games')} {when}{team}."
            head += f" The {'best' if stat.better >= 0 else 'highest'} season: {v} in {first['season']}." if len(d) > 1 else ""
        d = d.sort_values("season")
    elif name:  # the player's own best, which is not the league's
        end = ("highest" if stat.is_rate else "most") if q.descending else "lowest"
        inside = "" if stat.peak else {"game": " in a game", "career": ""}.get(q.level, "" if r.seasons[0] == r.seasons[1] else " in a season")
        what = f"{name}'s {label}" if stat.peak or q.level == "career" else f"{name}'s {end} {label}"
        head = f"{what}{inside} {when}{team}: {v}{' yards' if stat.peak else ''}{f', in {sharing}' if tied > 1 else ', ' + spot(first) if spot(first) else ''}."
    else:
        what = (f"the {label}" if stat.peak else f"the {('highest' if stat.is_rate else 'most') if q.descending else 'lowest'} {label}")
        inside = {"game": " in a game", "season": "" if r.seasons[0] == r.seasons[1] else " in a season", "career": ""}[q.level]
        inside = "" if stat.peak else inside
        people = list(dict.fromkeys(d.loc[d["rank"] == 1, "player_name"].astype(str)))
        if len(people) > 1 or tied > len(d):
            who = _names_text(people) if len(people) <= 3 and tied <= len(d) else sharing
            head = f"{who} share {what}{inside} {when}{team}: {v}{' yards' if stat.peak else ''}."
        else:
            head = f"{first['player_name']} has {what}{inside} {when}{team}: {v}{' yards' if stat.peak else ''}{f', in {sharing}' if tied > 1 else ', ' + spot(first) if spot(first) else ''}."
    return Answer("finder", interpretation=notes, headline=head, table=d.head(n), links=links, query=q, readings=readings,
                  columns=[("player_name", "Player", ""), (stat.key, stat.label, stat.fmt)], ranked=(d, stat.key, not q.descending))


# --- defenders and the kicking game, one season at a time --------------------------------------------

@dataclass
class SpecialistQuestion:
    """What a question says, once every phrase about defenders, kickers, punters and returners has been found in it."""
    text: str
    asked: list[str]  # the phrases that belong to them: "field goals", "punters"
    stats: list[tuple[str, str]]  # (table, key) of each stat among those
    groups: list[str]  # positions among those: "P"
    stat_words: list[str]  # stats of the offence: "passing yards", and "interceptions", which could be either's
    offence: str | None  # a position of the offence
    teams: list[str]
    sides: list[str]  # "defense", "offense"
    players: list[tuple[str, set]]  # (the words, the ids they fit)
    unused: list[str]
    per_game: bool
    season: int | None
    series: str | None  # "by season"
    notes: list[str]

    @property
    def team(self) -> str | None:
        return self.teams[0] if self.teams else None

    @property
    def table(self) -> str | None:
        """Where the numbers are, by the stat or the position named: "defence", "kicking", "punting" or "return"."""
        return self.stats[0][0] if self.stats else defence.GROUP_RULES[self.groups[0]] if self.groups else None

    @property
    def defends(self) -> bool:
        return bool(set(self.sides) & {"defense", "defence"})

    @property
    def caught(self) -> bool:
        """The first offensive stat is "interceptions", which a defender has too."""
        return bool(self.stat_words) and self.stat_words[0] in INTERCEPTIONS


def _specialist_question(text, season, series, n, ctx, notes) -> Answer | None:
    """A question about defenders, kickers, punters or returners, or a name that belongs to one. None leaves it to the offence."""
    q = _read_specialists(text, season, series, ctx, list(notes))
    if q is None:
        return None
    if len(q.players) > 1 or len(q.teams) > 1:
        return None if not q.asked else _unsupported("One player or team at a time for defenders, kickers, punters and returners.", q.notes)
    if len(q.stats) > 1 or q.stats and q.stat_words:
        return _unsupported("Ask for one stat at a time: that names "
                            + " and ".join(f"'{p}'" for p in [*[a for a in q.asked if a in SPECIALIST_STATS], *q.stat_words]) + ".", q.notes)
    if not q.players:
        return _specialist_ranking(q, n, ctx)
    a = _specialist_player(q, ctx)
    if a and q.per_game and a.kind.startswith("specialist"):
        return _unsupported("Defenders, kickers, punters and returners are shown on season totals here, not per game.", q.notes,
                            [(re.sub(r" +", " ", PER_GAME_WORDS.sub(" ", text)).strip() + (f" {season}" if season else ""), "the season's total")])
    return a


def _read_specialists(text: str, season: int | None, series: str | None, ctx: Context, notes: list[str]) -> SpecialistQuestion | None:
    """Take out of the text, one kind of phrase after another, what it says. None when it compares, or only ranks the offence."""
    if VS.search(f" {text} "):
        return None
    # one pass over every phrase, longest first, so "sacks taken" isn't read as sacks
    vocabulary = {**STATS, **SPECIALIST_STATS, **SPECIALISTS}
    words, plain = _take(text, vocabulary, ctx)
    if all(p in STATS and p not in INTERCEPTIONS for p in words) and not [
            w for w in _take(plain, {**POSITIONS, **ctx.team_words, **TEAM_SIDES}, ctx)[1].split() if w not in FILLER]:
        return None  # an offensive ranking: no need to know who plays defence
    names = ctx.everyone
    words, rest = _take(text, vocabulary, names)
    asked, stat_words = [p for p in words if p not in STATS], [p for p in words if p in STATS]
    stats = list(dict.fromkeys(SPECIALIST_STATS[p] for p in asked if p in SPECIALIST_STATS))
    groups = list(dict.fromkeys(SPECIALISTS[p] for p in asked if p in SPECIALISTS))
    positions, rest = _take(rest, POSITIONS, names)
    per_game = bool(PER_GAME_WORDS.search(rest))
    teams, rest = _take_teams(PER_GAME_WORDS.sub(" ", rest), ctx, notes)
    sides, rest = _take(rest, TEAM_SIDES, names)
    players, unused = _player_mentions(rest, names)
    unused = [w for w in unused if w not in {"leads", "thrown", "caught", "player", "players", "career", "through"}]
    if not (asked or stat_words or players) and unused:  # "feild goals 2023"
        p, _ = _find_phrase(rest, SPECIALIST_STATS, notes)
        if p and not _find_phrase(rest, STATS, [])[0]:
            stats, asked, unused = [SPECIALIST_STATS[p]], [p], []
    if players and not stats and not stat_words and "safeties" in asked:  # one player's: the score, not the position
        stats, groups = [("defence", "safeties")], []
        notes.append("safeties read as the two-point score, not the position")
    return SpecialistQuestion(text=text, asked=asked, stats=stats, groups=groups, stat_words=stat_words,
                              offence=POSITIONS[positions[0]] if positions else None, teams=teams, sides=sides, players=players,
                              unused=unused + [w for w in rest.split() if w.isdigit()], per_game=per_game, season=season, series=series, notes=notes)


def _specialist_ranking(q: SpecialistQuestion, n: int, ctx: Context) -> Answer | None:
    """A season's leaders in the stat named, or in the one that says most about the position named."""
    words, notes, when = _direction(q.text), q.notes, f" {q.season}" if q.season else ""
    # "most interceptions" is about defenders unless something in it points to the quarterbacks who throw them
    if not q.asked and (not q.caught or q.offence or THROWN.search(q.text) or words & DOWN or q.per_game or ctx.load("defender_seasons") is None):
        return None
    side, key = q.stats[0] if q.stats else (None, None)
    if q.offence:
        if key == "sacks" and q.offence == "QB":
            notes.append("a quarterback's sacks are the ones taken")
            return _leaders(STATS["sacks taken"], q.season, "QB", n, bool(words & DOWN), ctx, notes)
        return _unsupported(f"{defence.STATS[key].label if key else 'That'} is held for {SIDES[q.table][2]}, "
                            f"not {metrics.GROUP_NAMES[q.offence]}.", notes)
    if q.caught:
        side, key = "defence", "interceptions"
    if side == "return" and (not q.groups or defence.GROUP_RULES[q.groups[0]] == side):
        group = _kind(key)  # the stat says which kind
    else:
        group = q.groups[0] if q.groups else {"kicking": "K", "punting": "P"}.get(side, "ALL")
    if not q.stats and any(p in ("returner", "returners") for p in q.asked):
        notes.append("returner read as punt returner: ask for kick returners to rank kickoffs")
    refused = _refuse_ranking(q, side, key, group, words)
    if refused:
        return refused
    if key is None:
        side, key = defence.GROUP_RULES[group], BEST[group]
        notes.append(f"no stat named: read as {_say(defence.STATS[key])}, the first thing the {PAGES[side].capitalize()} page ranks by")
    finer = next((p for p in q.asked if p in FINER), None)
    if finer:
        notes.append(f"{finer} read as {defence.GROUP_NAMES[group]}: positions are grouped")
    readings = []
    if q.caught:
        notes.append("read as interceptions caught by defenders, not the ones quarterbacks throw")
        readings = [(f"most interceptions thrown{when}", f"interceptions thrown by quarterbacks{',' * bool(when)}{when}")]
    if key == "sacks" and group == "ALL" and not q.team:
        readings = [(f"most sacks taken{when}", f"sacks taken by quarterbacks{',' * bool(when)}{when}")]
    return _specialist_leaders(side, key, group, q.season, n, _lowest_first(defence.STATS[key], words), q.team, ctx, notes, readings)


def _refuse_ranking(q: SpecialistQuestion, side: str | None, key: str | None, group: str, words: set[str]) -> Answer | None:
    """What to say when part of the question can't be used: a ranking without that part would answer another question."""
    plays = SIDES[defence.GROUP_RULES[group]]
    if side and defence.GROUP_RULES[group] != side or q.stat_words and not q.caught:
        return _unsupported(f"That stat and that position don't go together: {plays[2]} have {plays[3]}.", q.notes)
    if q.per_game:
        return _unsupported("Defenders, kickers, punters and returners are ranked on season totals here, for example 'most sacks 2024'.", q.notes)
    if q.series:
        one = {"K": "justin tucker field goals", "P": "johnny hekker punts", "PR": "devin hester punt return yards",
               "KR": "devin hester kick return yards"}.get(group, "myles garrett sacks")
        return _unsupported(f"Name a player for season by season, for example '{one} by season'.", q.notes)
    if q.sides and not q.team:
        return _unsupported(f"Teams aren't ranked by {_say(defence.STATS[key]) if key else 'that'} here. Ask for a team's players, for example 'eagles sacks 2024'.", q.notes)
    if q.unused:
        return _unsupported("I couldn't use " + ", ".join(f"'{w}'" for w in q.unused) + ", so I won't guess. Try "
                            f"'{f'best {GROUP_WORDS[group]} 2024' if group in GROUP_WORDS else 'most sacks 2024'}'.", q.notes)
    if key is None and not words & {"best", "top", "worst", "leading", "leader", "leaders"}:
        return _unsupported(f"Say what to rank {plays[2]} by, for example '{plays[4]}', or name one.", q.notes)
    return None


def _lowest_first(stat: finder.Stat, words: set[str]) -> bool:
    """Which end of a ranking is asked for. "worst" and "best" depend on the stat; "fewest" and "most" don't."""
    if words & (DOWN - {"worst"}):
        return True
    if "worst" in words:
        return stat.better >= 0
    if words & {"most", "highest", "more", "max"}:
        return False
    return stat.better < 0 and bool(words & UP)  # bare "touchbacks 2023" asks for the most


def _specialists_compared(parts: list[str], season: int | None, ctx: Context, notes: list[str]) -> Answer | None:
    """Defenders, kickers or punters side by side: a link to Compare with each one's season filled in. None when
    a name is missing, shared or plays offence, or when the two aren't ranked in one group."""
    rows = []
    for p in parts:
        mentions, extra = _player_mentions(p, ctx.everyone)
        if len(mentions) != 1 or len(mentions[0][1]) != 1 or extra:
            return None
        r = ctx.rows(mentions[0][1])
        r = r[(r["side"] != "offence") & r["group"].notna()]
        rows.append(r if season is None else r[r["season"] == season])
    groups = set.intersection(*(set(r["group"]) for r in rows))
    if not groups:
        if any(r.empty for r in rows):
            return None
        last = [r.sort_values("season").iloc[-1] for r in rows]
        listed = " and ".join(f"{x['player_name']} with the {defence.GROUP_NAMES[x['group']]}" for x in last)
        return _unsupported(f"{listed} in {last[0]['season'] if season else 'their latest seasons'}: each group is ranked apart, so they can't "
                            "go side by side. Here is each one's season.", notes,
                            [(f"{x['player_name']} {x['season']}".lower(), f"{x['player_name']}, {x['season']}") for x in last])
    # the group each was in most recently, where they share one
    group = max(groups, key=lambda g: min(int(r.loc[r["group"] == g, "season"].max()) for r in rows))
    last = [r[r["group"] == group].sort_values("season").iloc[-1] for r in rows]
    return Answer("compare", interpretation=[f"Compare · {defence.GROUP_NAMES[group]}", *([] if season else ["no season given: each one's latest"]), *notes],
                  headline=" and ".join(f"{x['player_name']} {x['season']}" for x in last) + " are side by side on the Compare page.",
                  links={"pos": group, "p": ",".join(f"{x['player_id']}:{x['season']}" for x in last)})


def _kind(key: str) -> str:
    return "PR" if key.startswith("punt") else "KR"


def _specialist_player(q: SpecialistQuestion, ctx: Context) -> Answer | None:
    """One person's season, or seasons: who the name means, then which of their jobs is asked about. None leaves it to the offence."""
    word, ids = q.players[0]
    notes, season = q.notes, q.season
    if not ids:
        return _unknown_name(word, ctx, notes) if q.table else None
    if q.unused and len(ids) > 1:  # "myles garet": a last name, or a first name beside a misspelled one?
        whole = f"{word} {q.unused[0]}"
        if difflib.get_close_matches(whole, list(ctx.everyone.full), n=1, cutoff=0.8):
            return _unknown_name(whole, ctx, notes)
    stat = STATS[q.stat_words[0]] if q.stat_words else None
    ids = _who_it_fits(q, stat, word, ids, ctx)
    ids = _narrow(ids, ctx, season, q.offence or (q.groups[0] if q.groups else None), notes, word, q.team)
    if len(ids) > 1:
        return _ambiguous(word, ids, ctx, notes, season)
    pid = next(iter(ids))
    name, side = ctx.name(pid), ctx.side(pid, season)
    if q.table in ("kicking", "punting", "return") and ctx.who_has(q.table, [pid]):
        side = q.table  # a receiver's returns, or the kick a punter made
    if side == "offence" and not q.stats and not q.defends:
        return None
    if q.unused:
        return _unsupported("I couldn't use " + ", ".join(f"'{w}'" for w in q.unused) + f" with {name}, so I won't guess. "
                            f"Ask for a stat, a season or 'by season'.", notes)
    key = q.stats[0][1] if q.stats else None
    if side == "offence":
        if key == "sacks" and ctx.latest.at[pid, "group"] == "QB":
            notes.append("a quarterback's sacks are the ones taken")
            taken = STATS["sacks taken"]
            return _player_seasons(pid, taken, ctx, notes) if q.series else _player_season(pid, season, taken, ctx, notes)
        side = q.stats[0][0] if q.stats else "defence"
        if not ctx.who_has(side, [pid], season):
            a = _player_season(pid, season, None, ctx, notes)
            a.headline = f"{name} has no {_say(defence.STATS[key]) if key else SIDES[q.table][0] if q.groups else 'defensive stats'} here. {a.headline}"
            return a
        notes.append(f"{name} is listed on offence, so this isn't ranked")
    # a stat their job doesn't have is said to be missing
    missing = ""
    if key and q.table != side:
        key, missing = None, _say(defence.STATS[key])
    elif stat:
        key = SAME_WORD.get(stat[0]) if side == "defence" else None
        missing = "" if key else stat[1]
    _note_other_team(pid, q.team, season, ctx, notes)
    kind = _kind(key) if key and side == "return" else next((g for g in q.groups if g in ("PR", "KR")), None)
    return _specialist(pid, side, season, key, q.series, missing, ctx, notes, kind)


def _who_it_fits(q: SpecialistQuestion, stat: tuple | None, word: str, ids: set, ctx: Context) -> set:
    """Of the people who share a name, the ones who could have what is asked about, or all of them if none could."""
    if q.offence or stat and stat[0] not in SAME_WORD:  # only someone who plays offence can answer
        ids = _offence_only(ids, ctx)
    if q.stats and q.stats[0][1] != "sacks" or q.groups or q.defends:
        side = q.table or "defence"
        fits = ctx.who_has(side, ids) if side == "return" else {p for p in ids if side in ctx.roles.get(p, ())}
        among = SIDES[side][2]
    elif q.stats or stat and stat[0] == "interceptions":  # sacks and interceptions belong to both
        fits = {p for p in ids if "defence" in ctx.roles.get(p, ()) or p in ctx.latest.index and ctx.latest.at[p, "group"] == "QB"}
        among = "defenders and quarterbacks"
    else:
        return ids
    if not fits or len(fits) == len(ids):
        return ids
    q.notes.append(f"'{word}' looked up among {among}")
    return fits


def _names_text(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _said(stat: finder.Stat, r: pd.Series) -> str:
    """A stat inside a sentence, with the volume behind a rate: "32 of 36 field goals (88.9%)"."""
    v = defence.text(stat, r[stat.key])
    if stat.key in ("fg_made", "fg_pct", "fg_att"):
        rate = "" if pd.isna(r["fg_pct"]) else f" ({r['fg_pct']:.1f}%)"
        return f"{int(r['fg_made'])} of {_qty(str(int(r['fg_att'])), 'field goals')}{rate}"
    if stat.peak:
        return f"a {_say(stat)} of {v} yards"
    if stat.is_rate:
        n = r[stat.over[1]]
        volume = {"fg_att_under_40": "field goals from under 40 yards", "fg_att_40_49": "field goals from 40–49 yards", "fg_att_50": "field goals from 50+ yards",
                  "pat_att": "extra points"}.get(stat.over[1])
        if volume:
            return f"{int(r[stat.over[0]])} of {int(n)} {volume} ({v}%)"
        return f"{_say(stat)} {v}, on {int(n) if pd.notna(n) else 0} {defence.VOLUME[stat.over[1]]}"
    return _qty(v, _say(stat))


def _specialist_leaders(side, key, group, season, n, low, team, ctx, notes, readings) -> Answer:
    stat = defence.STATS[key]
    season = _season_or_current(season, ctx, notes)
    label, who = _say(stat), defence.GROUP_NAMES[group]
    links = {"season": season, "side": side, "group": group, "by": key, "team_code": team}
    where = f" who played for the {_name_then(team, season) or ctx.teams.at[team, 'team_name']}" if team else ""
    rule = defence.RULES[side]
    # a count needs no minimum: a player with one return and one TD has a TD. A rate does, and so does "fewest"
    counted = not stat.is_rate and not low
    notes.insert(0, f"Leaders · {label} · {season} regular season · {'lowest' if low else 'highest'} first · "
                    + (f"every one of the {who}, with no minimum: only rates need one" if counted else f"qualified {who} ({rule})") + where)
    own = defence.minimum_text(stat)
    if own and own != rule:
        notes.insert(1, f"minimum {own}")
    d = ctx.seasons_of(side)
    if d is None:
        return _not_in_snapshot("specialists", {"defence": "Defensive stats", "return": "Return stats"}.get(side, f"{side.capitalize()} stats"), notes, {})
    if not finder.recorded(stat, season):
        return Answer("specialists", interpretation=notes, links={**links, "by": None}, readings=readings,
                      headline=f"{stat.label}: {defence.missing_text(stat)}, so there is nothing to rank in {season}.")
    d = (defence.everyone if counted else defence.pool)(defence.prepare(d[d["season"] == season], ctx.teams_then), season, group)
    if team:
        d = d[_on_team(d, team)]
        if d.head(n)["teams"].str.contains("/").any():
            notes.append("a player who changed teams is listed with the whole season")
    v = defence.judged(d, stat) if len(d) else pd.Series(dtype=float)
    d = d[v.notna()]
    if d.empty:
        return Answer("specialists", interpretation=notes, links=links, readings=readings,
                      headline=f"No {who}{where} {f'have {label}' if counted else 'qualify'} in {season}{_so_far(season, ctx)} yet{'' if counted else f': the minimum is {own or rule}'}.")
    everyone = len(d)
    if counted and d[key].max() > 0:
        d, v = d[d[key] > 0], v[v > 0]  # those without one aren't worth a row
    d = d.assign(rank=v[v.notna()].rank(method="min", ascending=low).astype(int)).sort_values(["rank", "player_name"], kind="stable")
    d["position"] = [defence.position_text(p, group) for p in d["position"]]
    d["detail"] = [" · ".join([*([p] if group == "ALL" else []), t, _qty(str(int(g)), "games")]) for p, t, g in zip(d["position"], d["teams_then"], d["games"])]
    if side == "kicking":
        d["made"] = defence.made(d, "pat" if key == "pat_pct" else {"fg_pct_50": "_50", "fg_made_50": "_50", "fg_pct_40_49": "_40_49"}.get(key, ""))
    first, tied = d.iloc[0], d[d["rank"] == 1]["player_name"].tolist()
    so_far = _so_far(season, ctx)
    lead = f"the {label}" if stat.peak else f"the {('lowest' if low else 'highest') if stat.is_rate else 'fewest' if low else 'most'} {label}"
    among = f"among {'all ' if counted else ''}{everyone:,} {'' if counted else 'qualified '}{who}{where}"
    worth = f"{defence.text(stat, first[key])}" + (f" ({_said(stat, first).split(' (')[0]})" if side == "kicking" and stat.is_rate else
                                                   f" on {int(first[stat.over[1]])} {defence.VOLUME[stat.over[1]]}" if stat.is_rate else "")
    if len(tied) > 1:
        head = f"{_names_text(tied) if len(tied) <= 3 else f'{len(tied)} {who}'} shared {lead} {among} in {season}{so_far}: {defence.text(stat, first[key])}."
    else:
        head = f"{first['player_name']} had {lead} {among} in {season}{so_far}: {worth}."
    d = d.set_index("player_id", drop=False)
    beside = [("made", "Made", "")] if side == "kicking" and "pat" not in key and key not in ("points", "fg_long", "winning_fg_made") or key == "pat_pct" else []
    # someone who shared the last place shown isn't dropped without a word
    level = int((d["rank"] == d["rank"].iloc[min(n, len(d)) - 1]).sum() - (d["rank"].iloc[:n] == d["rank"].iloc[min(n, len(d)) - 1]).sum())
    if level:
        notes.append(f"{level} more level with the last one listed")
    word = lead.removeprefix("the ")
    tied_team = f"{ctx.teams.at[team, 'team_nick']} " if team else ""
    scope = " · ".join([who[0].upper() + who[1:], f"{season} regular season{so_far}", "no minimum" if counted else f"minimum: {rule}", *([f"at least {own}"] if own and own != rule else []),
                        *([where.removeprefix(" who ")] if team else [])])
    graphic_notes = ("Each stadium's crew counts its own tackles, so small differences between teams mean little.",) if key in ("tackles", "solo_tackles", "tackles_for_loss") else ()
    return Answer("specialists", interpretation=notes, headline=head, table=d.head(n), links=links, readings=readings, ranked=(d, key, low),
                  columns=[("player_name", "Player", ""), *([("position", "Pos", "")] if group == "ALL" else []), ("teams_then", "Team", ""), ("games", "G", ".0f"), *beside,
                           (key, stat.label, stat.fmt)],
                  chart={"kind": "bar", "x": key, "y": "player_name", "title": stat.label},
                  board=Board(f"{word[0].upper() + word[1:]}, {tied_team}{who}, {season}", scope, stat.label, stat.fmt, graphic_notes))


def _specialist(pid, side, season, key, series, missing, ctx, notes, kind=None) -> Answer:
    """One defender's, kicker's, punter's or returner's season, or one stat season by season."""
    kicking, name = side == "kicking", ctx.name(pid)
    d = ctx.seasons_of(side)
    mine = defence.prepare(d[d["player_id"] == pid], ctx.teams_then).sort_values("season")
    if side == "return":  # the kind asked about, or the one done more
        now = mine[mine["season"] == season] if season in set(mine["season"]) else mine
        kind = kind or ("PR" if now["punt_returns"].where(now["position_group"] == "PR", 0).sum() >=
                        now["kickoff_returns"].where(now["position_group"] == "KR", 0).sum() else "KR")
        mine = mine[mine["position_group"] == kind]
        if mine.empty:
            return _unsupported(f"{name} has no {defence.GROUP_NAMES[kind].removesuffix('ers')}s since {finder.FIRST_SEASON}.", notes)
    stat = defence.STATS[key] if key else None
    what, plays = SIDES[side][:2]
    links = {"player": pid, "side": side} | ({"group": kind} if kind else {})
    known = [g for g in mine["position_group"] if isinstance(g, str)]
    lead = f"{name} {plays}, so there are no {missing} to show. " if missing else ""
    if series or stat and season is None:
        stat = stat or defence.STATS["points" if kicking else BEST[known[-1]] if known else "tackles"]
        return _specialist_seasons(pid, mine, stat, bool(series), lead, links, ctx, notes)
    if season is None:
        season = int(mine["season"].max())
        notes.append(f"no season given: using {name}'s latest, {season}")
    links["season"] = season
    row = mine[mine["season"] == season]
    notes.insert(0, f"Player season · {name} · {(_say(stat) + ' · ') if stat else ''}{season} regular season")
    if row.empty:
        return Answer("specialist", interpretation=notes, links=links,
                      headline=f"{lead}{name} has no regular-season {what} in {season}. Seasons with some: {finder.years(int(mine['season'].min()), int(mine['season'].max()))}.")
    r = row.iloc[0]
    group = r["position_group"] if isinstance(r["position_group"], str) else None
    ref = defence.pool(defence.prepare(d[d["season"] == season]), season, group) if group else mine.iloc[:0]
    metrics_ = defence.group_metrics(group or "ALL")
    if stat and not finder.recorded(stat, season):
        head = f"{stat.label}: {defence.missing_text(stat)}, so there is no figure for {name} in {season}."
    else:
        main = [stat] if stat else [defence.STATS[k] for k in HEADLINE[group]] if side != "defence" else \
            list(dict.fromkeys([defence.STATS[BEST.get(group, "tackles")], defence.STATS["tackles"], defence.STATS["sacks"]]))[:2]
        head = f"{name} in {season}{_so_far(season, ctx)}: {' and '.join(_said(s, r) for s in main)} in {_qty(str(int(r['games'])), 'games')}"
        place = defence.rank_text(r, stat, ref, group) if stat and group else ""
        head += f", {place}." if place else "."
    if group:
        notes.append(f"ranks are among qualified {defence.GROUP_NAMES[group]} ({defence.RULES[side]})" if r["is_qualified"]
                     else f"below the qualifier ({defence.RULES[side]}), so not ranked")
    if kicking:  # the kicks made and tried are a tile of their own
        metrics_ = [s for s in metrics_ if s.key not in ("fg_made_50", "winning_fg_made")]
    shown = metrics_ if stat is None or stat in metrics_ or stat.key in ("fg_made", "fg_att") else [stat, *metrics_]
    tiles = [{"stat": "Field goals", "value": defence.made(row, "").iloc[0], "note": "made/tried"}] if kicking else []
    if side in ("punting", "return"):
        tiles = [{"stat": defence.STATS[c].label, "value": f"{r[c]:,}", "note": f"{r[c] / r['games']:.1f} per game"} for c in defence.COUNTS[group][:1]]
    tiles += [{"stat": s.label, "value": defence.text(s, r[s.key]) if finder.recorded(s, season) else "–",
               "note": (defence.rank_text(r, s, ref, group) if group else "") if finder.recorded(s, season) else defence.missing_text(s)} for s in shown]
    return Answer("specialist", interpretation=notes, headline=lead + head, table=pd.DataFrame(tiles), links=links,
                  columns=[("stat", "Stat", ""), ("value", "Value", ""), ("note", "Rank", "")])


def _specialist_seasons(pid, mine, stat, asked, lead, links, ctx, notes) -> Answer:
    name, key = ctx.name(pid), stat.key
    kicking = links["side"] == "kicking"
    mine = mine[[finder.recorded(stat, y) for y in mine["season"]]]
    notes.insert(0, f"By season · {name} · {_say(stat)} · regular season")
    if not asked:
        notes.append("no season given: every season is shown")
    if stat.gaps:
        notes.append(f"{_say(stat)} {defence.missing_text(stat)}")
    mine = mine[mine[key].notna()].set_index("season", drop=False).rename_axis(None)
    if mine.empty:
        return Answer("specialist_seasons", interpretation=notes, headline=f"{lead}No {_say(stat)} recorded for {name}.", links=links)
    low = stat.better < 0
    # a season under a rate's minimum is listed, but isn't anyone's best
    judged = defence.judged(mine, stat)
    pool = judged if judged.notna().any() else mine[key].astype("float64")
    best = int(pool.idxmin() if low else pool.idxmax())
    span = finder.years(int(mine["season"].min()), int(mine["season"].max()))
    years = [int(y) for y in pool.index[pool == pool[best]]]
    when = _names_text([str(y) for y in years]) if len(years) <= 3 else f"{len(years)} seasons"
    if stat.is_rate and stat.key != "fg_pct" or stat.peak:
        head = f"{name}'s best {_say(stat)}, {span}: {defence.text(stat, pool[best])} in {when}."
    else:
        total = mine[[c for c in ("fg_made", "fg_att") if c in mine]].sum() if kicking else None
        if stat.key in ("fg_made", "fg_pct", "fg_att"):
            said = f"{int(total['fg_made'])} of {int(total['fg_att'])} field goals ({100 * total['fg_made'] / total['fg_att']:.1f}%)"
        else:
            said = _qty(format(float(mine[key].sum()), stat.fmt), _say(stat))
        head = f"{name} has {said} in {_qty(str(int(mine['games'].sum())), 'games')}, {span}."
        if pool[best] or low:  # a career without one has no best season
            head += f" Best season: {defence.text(stat, pool[best])}{'%' if stat.is_rate else ''} in {when}."
    if int(mine["season"].min()) == finder.FIRST_SEASON:
        notes.append(f"counted from {finder.FIRST_SEASON}, where this data starts")
    if links["side"] == "defence" and int(mine["season"].min()) < 2012:
        notes.append("before 2012 a game counts only if a stat was recorded in it")
    d = mine.assign(detail=[f"{t} · {_qty(str(int(g)), 'games')}" for t, g in zip(mine["teams_then"], mine["games"])], player_name=mine["season"].astype(str))
    if kicking:
        d["made"] = defence.made(d, "")
    ranked = d.sort_values([key, "season"], ascending=[low, False])
    return Answer("specialist_seasons", interpretation=notes, headline=lead + head, table=d, links=links, ranked=(ranked, key, low),
                  columns=[("season", "Season", "d"), ("teams_then", "Team", ""), ("games", "G", ".0f"), *([("made", "FG", "")] if kicking else []), (key, stat.label, stat.fmt)],
                  chart={"kind": "season_bar", "x": "season", "y": key, "title": stat.label},
                  board=Board(f"{name}: {_say(stat)} by season", f"{name} · {_qty(str(len(d)), 'regular seasons')} · {span}",
                              stat.label, stat.fmt))


# --- seasons and drafts ----------------------------------------------------------------------

def _season(text: str, ctx: Context) -> Answer | None:
    """ "2019 season", "2007 standings", "afc west standings 2023"."""
    year = r"(?:19|20)\d\d"
    whole = re.fullmatch(rf"(?:how did )?(?:the )?(?:nfl )?(?:{year} (?:nfl )?(?:season|playoffs|postseason)|(?:season|playoffs|postseason) {year}|(?:this|last|current) season)(?: go)?", text)
    words, rest = _take(text, STANDINGS, ctx)
    m = DIVISION.search(rest)
    if m:
        rest = f"{rest[:m.start()]} {rest[m.end():]}"
    if not (words or whole or m):
        return None
    notes: list[str] = []
    season, err, rest = _find_season(rest, ctx, notes)
    _, rest = _take(rest, FILLER | GAME_FILLER | PLAYOFFS | {"super bowl", "team", "teams", "record", "records", "division", "conference", "go", "final", "end"}, ctx)
    if rest.strip():
        return None  # a team or a player too: another kind of question
    if err:
        return _unsupported(err, notes)
    season = _season_or_current(season, ctx, notes)
    records, played, ahead = ctx.load("team_records"), ctx.load("games"), ctx.load("upcoming_games")
    links = {"season": season}
    notes.insert(0, f"Season · {season} regular season records" + (" and the champion" if not m else ""))
    if records is None or played is None:
        return _not_in_snapshot("season", "Season records", notes, {})
    ahead = pd.DataFrame() if ahead is None else ahead
    d = hub.standings(records, played, season)
    if d.empty:
        return Answer("season", interpretation=notes, headline=f"No season records for {season}.", links=links)
    conf, div = (m["conf"].upper(), m["div"]) if m else ("", None)
    place = f"{conf} {div.title()}" if div else conf
    if place:
        d = d[(d["division"] == place) if div else (d["conference"] == conf)]
        if d.empty:
            return _unsupported(f"There was no {place} in {season}.", notes)
        links |= {"conf": conf, "div": place if div else ""}
    called = {c: _name_then(c, season) or ctx.teams["team_name"].get(c, c) for c in d["team"]}
    d = d.sort_values(["win_pct", "diff", "team"], ascending=[False, False, True])
    d = d.assign(name=d["team"].map(called), rank=d["win_pct"].round(6).rank(method="min", ascending=False).astype(int)).set_index("team", drop=False)
    if div:
        d = d.sort_values("place").assign(rank=lambda x: x["place"])
    top = d[d["rank"] == 1]
    best = f"{'the ' + top['name'].iloc[0] if len(top) == 1 else _names_text(['the ' + x for x in top['name']]) if len(top) <= 3 else f'{len(top)} teams'} at {top['record'].iloc[0]}"
    post = hub.playoffs(season, played, ahead)
    won = hub.champion(post)
    # is_complete waits for the Super Bowl; playoff games played or scheduled mean the regular season is over
    done = bool(d["is_complete"].all()) or len(post) > 0
    if place:
        said = "Best record:" if not div else "Won by" if done else "First place:"
        head = f"The {place} in {season}{'' if done else f' through {hub.progress(season, played, ahead)}'}. {said} {best}."
    elif won:
        full = lambda c: _name_then(c, season) or ctx.teams["team_name"].get(c, c)  # noqa: E731
        head = (f"The {full(won['team'])} won the {season} season, beating the {full(won['loser'])} {won['score']} in {won['name']}"
                f"{' after overtime' if won['overtime'] else ''}. Best record: {best}.")
    else:
        head = (f"The {season} regular season is through {hub.progress(season, played, ahead)}. Best record so far: {best}." if not done else
                f"The {season} regular season is over and the playoffs are still being played. Best record: {best}.")
    if not done and not div and {"playoff picture", "playoff teams", "playoff seeds"} & set(words) and d["games"].min() >= hub.PICTURE_FROM:
        picture = hub.playoff_picture(hub.standings(records, played, season), played, season, {}, extra=0)
        seeds = [f"{c}: {', '.join(called[t] for t in rows['team'])}" for c, rows in picture.groupby("conference") if conf in ("", c)]
        head = f"If the {season} season ended now, the playoff seeds, first to last, would be {'; '.join(seeds)}."
    if any(_name_then(c, season) for c in d.index):
        notes.append(f"franchises are shown by their {season} names")
    notes.append("in the order the NFL's tiebreakers put them" if div else
                 "ordered by win %, then point difference; the Season page has each division's order by the NFL's tiebreakers")
    cols = [("name", "Team", ""), ("record", "W–L", ""), ("win_pct", "Win %", ".3f"), ("diff", "Point difference", "+.0f")]
    return Answer("season", interpretation=notes, headline=head, table=d if place else d.head(10), links=links, ranked=(d, "win_pct", False),
                  columns=cols + ([("exit", "Playoffs", "")] if d["exit"].notna().any() else []))


def _draft(text: str, ctx: Context) -> Answer | None:
    """ "2021 draft", "Chiefs draft", "best draft picks 2017": the Draft page's own judgement, a class or a team at a time."""
    m = DRAFT.search(text)
    if not m:
        return None
    notes: list[str] = []
    rest = f"{text[:m.start()]} {text[m.end():]}"
    years = sorted({int(y) for y in re.findall(r"\b(?:19|20)\d\d\b", rest)})
    rest = re.sub(r"\b(?:19|20)\d\d\b", " ", rest)
    # drafts are older than the games, and so are some of the names teams had
    older = {**{normalize(name): code for code, name, _, last in OLD_NAMES if last < 1999}, "oilers": "TEN"}
    if years and years[0] <= 1987:
        older["st louis"] = "ARI"
    phrases, rest = _take(rest, older, ctx)
    notes += [f"'{p}' → the franchise now called the {ctx.teams.at[older[p], 'team_name']}" for p in phrases]
    codes, rest = _take_teams(rest, ctx, notes)
    codes = list(dict.fromkeys([older[p] for p in phrases] + codes))
    worst = bool(_direction(rest) & (DOWN | {"bust", "busts"}))
    if m2 := re.search(r"\b(this|last) (?:season|year)s?\b", rest):
        years = years or [ctx.current_season - (m2[1] == "last")]
        rest = f"{rest[:m2.start()]} {rest[m2.end():]}"
    ever = EVER.search(rest) or re.search(r"\bsince\b", rest)
    _, left = _take(rest, FILLER | DRAFT_FILLER | {"nfl", "year", "years", "selections", "selection", "players", "player"}, ctx)
    if len(years) > 1 or len(codes) > 1 or ever:
        return _unsupported("Drafts are answered one class or one team at a time, for example '2017 draft' or 'chiefs draft'. The Draft page "
                            "takes any span of classes.", notes)
    if left.strip():
        return _unsupported("I couldn't use " + ", ".join(f"'{w}'" for w in left.split()) + " in a draft question, so I won't guess. Name a class or "
                            "a team, for example '2017 draft' or 'chiefs draft'.", notes)
    picks = ctx.load("draft_picks")
    if picks is None:
        return _not_in_snapshot("draft", "Draft picks", notes, {})
    d = hub.draft_table(picks)
    first_, last_ = int(d["season"].min()), int(d["season"].max())
    if years and not first_ <= years[0] <= last_:
        return _unsupported(f"Drafts {first_}–{last_} are loaded; {years[0]} isn't.", notes)
    judged = sorted(int(y) for y in d.loc[d["judged"], "season"].unique())
    team = codes[0] if codes else None
    if team and not years:
        end = judged[-1] if judged else last_
        over = (max(end - 9, first_), end)  # the Draft page's own span
        notes.append(f"no class given: the last ten old enough to judge, {finder.years(*over)}")
    elif not years:
        over = (hub.default_class(d),) * 2
        notes.append(f"no class given: using {over[0]}, the newest with about five seasons behind it")
    else:
        over = (years[0], years[0])
    one = over[0] == over[1]
    c = d[d["season"].between(*over) & (d["team"] == team if team else True)]
    links = {"season": over[0]} if one and not team else {"team": team, "from": over[0], "to": over[1]}
    called = lambda code, y: _name_then(code, y) or ctx.teams["team_name"].get(code, code)  # noqa: E731
    who = f"the {called(team, over[0]) if one else ctx.teams.at[team, 'team_name']}" if team else "every team"
    span = finder.years(*over)
    notes.insert(0, f"Draft · {span} · {who} · {'furthest below' if worst else 'best against'} what the pick usually returns")
    if c.empty:
        return Answer("draft", interpretation=notes, headline=f"No picks by {who} in the {span} draft.", links=links)
    known, valued = bool(c["judged"].any()), bool(c["valued"].any())
    by = "over" if known else "career_value" if valued else "pick"
    c = (c[c["judged"]] if known else c[c[by].notna()]).sort_values([by, "pick"], ascending=[worst or by == "pick", True])
    if team and not one:
        c = c.sort_values([by, "pick"], ascending=[worst, True])
    c = c.assign(team_name=[called(t, y) for t, y in zip(c["team"], c["season"])], rank=c[by].round().rank(method="min", ascending=worst or by == "pick").astype(int))
    c["detail"] = [f"{f'{y}, ' if team else ''}pick {p} · {'' if team else _nick_then(t, y, ctx) + ' · '}{pos} · value {v}"
                   for y, p, t, pos, v in zip(c["season"], c["pick"], c["team"], c["position"], c["value_text"])]
    r = c.iloc[0]
    pick = f"{r['player_name']} ({r['position']}, pick {r['pick']}{f' in {r.season}' if team and not one else ''}{'' if team else ', ' + r['team_name']})"
    title = f"the {over[0]} draft" if one else f"drafts from {over[0]} to {over[1]}"
    title = f"{who}' picks in {title}" if team else title
    if valued:
        notes.append("career value is Pro Football Reference's Approximate Value, via nflverse: one number for how much a player contributed")
    if known:
        value = "never played" if r["never"] else f"career value {r['value_text']}"
        head = f"The {'most disappointing' if worst else 'best'} of {title} for the place taken: {pick}, {value} where that pick usually returns {r['slot_value']:.0f}."
    elif valued:
        head = f"It is too early to judge {title}. Most career value so far: {pick}, {r['value_text']}."
    else:
        head = f"{title[0].upper() + title[1:]}: too early for any career value, which is worked out after a season ends. The first pick was {pick}."
    table = c.head(10).reset_index(drop=True)
    cols = [("player_name", "Player", ""), *([("season", "Class", "d")] if team and not one else []), ("pick", "Pick", "d"), ("position", "Pos", ""),
            *([] if team else [("team_name", "Team", "")]), ("value_text", "Career value", "")]
    cols += [("slot_value", "Expected", ".0f"), ("over", "Vs expected", "+.0f")] if known else []
    return Answer("draft", interpretation=notes, headline=head, table=table, columns=cols, links=links, graphic=known or valued and not worst,
                  ranked=(c, by, worst or by == "pick"), pages=_award_pages(table, ctx),
                  board=Board(f"{title[0].upper() + title[1:]}: furthest below their place", f"{span} draft{'' if one else 's'} · {len(c)} picks{f' by {who}' if team else ''}",
                              "value against expected", "+.0f") if known and worst else None)


# --- answers ------------------------------------------------------------------------

def _unknown_name(words: str, ctx: Context, notes: list[str]) -> Answer:
    words = normalize(words)
    names = ctx.everyone
    found, rest = _player_mentions(words, names)
    known = {i for w, ids in found for i in ids}
    if known and not rest and not known & {i for w, ids in _player_mentions(words, ctx)[0] for i in ids}:
        # a real name, of someone this kind of question doesn't cover
        one = next(iter(known))
        who = f"{ctx.name(one)} {SIDES[ctx.side(one)][1]}" if len(known) == 1 else \
            f"The players named '{words}' play defence or in the kicking game"
        return _unsupported(f"{who}, and this kind of question covers passers, runners and receivers.", notes,
                            [(words, f"{words.title()}'s own numbers")])
    close = difflib.get_close_matches(_name_key(words), list(names.full), n=4, cutoff=0.75)
    lasts = difflib.get_close_matches(words.split()[-1] if words.split() else "", list(names.last), n=2, cutoff=0.8)
    pids = [pid for key in close for pid in sorted(names.full[key])]
    for w in lasts:
        recent = _newest(names.last[w], ctx).sort_values(["season", "plays"], ascending=False)
        pids += list(recent.index[:3])
    pids = list(dict.fromkeys(pids))[:5]
    if pids:
        rows = _newest(pids, ctx)
        notes.insert(0, f"Player lookup · '{words}' · no exact match")
        return Answer("unknown_name", interpretation=notes,
                      headline=f"No player matches '{words}'. Did you mean one of these?", options=[(pid, _label(rows.loc[pid], ctx)) for pid in pids],
                      links={"word": words})
    return _unsupported(f"I couldn't match '{words}' to a player, team or stat.", notes)


def _ambiguous(word: str, ids: set, ctx: Context, notes: list[str], season: int | None = None) -> Answer:
    # the stated season's rows label and order the options; otherwise each player's latest
    rows = _newest(ids, ctx)
    if season is not None:
        s = ctx.rows(ids)
        s = s[s["season"] == season].drop_duplicates("player_id", keep="last")
        if set(s["player_id"]) == ids:
            rows = s.set_index("player_id", drop=False)
    # most played first. offence before the rest within a season: its plays and a defender's tackles aren't one count
    rows = rows.assign(pid=rows.index, off=rows["side"] == "offence")
    if season is None:
        rows["plays"] = ctx.rows(ids).groupby("player_id")["plays"].sum().reindex(rows.index)
    rows = rows.sort_values((["season", "off"] if season else []) + ["plays", "pid"], ascending=([False, False] if season else []) + [False, True])
    opts = [(pid, _label(r, ctx)) for pid, r in rows.iterrows()]
    notes.insert(0, f"Player lookup · '{word}' · more than one player fits")
    more = len(opts) - MAX_OPTIONS
    return Answer("ambiguous", interpretation=notes,
                  headline=f"'{word}' matches {len(opts)} players. Which one?"
                  + (f" The {MAX_OPTIONS} with the most plays are listed; {more} more "
                     f"match, so add a first name, team{'' if season else ', season'} or position." if more > 0 else ""),
                  options=opts[:MAX_OPTIONS], links={"word": word})


def _season_or_current(season, ctx, notes):
    if season is None:
        notes.append(f"no season given: using {ctx.current_season}")
        return ctx.current_season
    return season


def _so_far(season, ctx):
    return f" (through {ctx.week_words})" if season == ctx.current_season else ""


def _leaders(stat, season, group, n, down, ctx, notes) -> Answer:
    col, label, fmt, stat_group = stat
    season = _season_or_current(season, ctx, notes)
    asked_group = group is not None
    group = group or stat_group
    d = ctx.seasons[ctx.seasons["season"] == season]
    if group:
        d = d[d["group"] == group]
    # a rate, or a "fewest" list, only means something among players with real volume
    qualified_only = col in RATES or col.endswith("_pg") or down
    if qualified_only:
        d = d[d["qualified"]]
    # "most" sorts high to low and "fewest" low to high, whatever the stat: "most
    # interceptions" means the most thrown
    d = d.dropna(subset=[col]).sort_values(col, ascending=down)
    who = metrics.GROUP_NAMES[group] if group else "players"
    notes.insert(0, f"Leaders · {label} · {season} regular season · {'bottom' if down else 'top'} {n} · "
                    f"{who}{' (qualified)' if qualified_only else ''}")
    if d.empty:
        return Answer("leaders", interpretation=notes, headline=f"No {who} with {label} in {season}.")
    top = d.head(n).set_index("player_id", drop=False)
    first = top.iloc[0]
    among = who if asked_group else "the league"
    if down:
        head = (f"{first['player_name']} had the {'lowest' if col in RATES else 'fewest'} {label} among qualified {who} in {season}"
                f"{_so_far(season, ctx)}: {format(first[col], fmt)}.")
    else:
        head = (f"{first['player_name']} led {among} in {label} in {season}{_so_far(season, ctx)} with "
                f"{format(first[col], fmt)}.")
    return Answer("leaders", interpretation=notes, headline=head, table=top,
                  columns=[("player_name", "Player", ""), ("teams_then", "Team", ""), ("games", "G", ".0f"),
                           (col, label.capitalize(), fmt)],
                  chart={"kind": "bar", "x": col, "y": "player_name", "title": label},
                  links={"season": season}, ranked=(d, col, down))


def _player_seasons(pid, stat, ctx, notes) -> Answer:
    col, label, fmt, _ = stat or STATS["total epa"]
    d = ctx.seasons[ctx.seasons["player_id"] == pid].sort_values("season").set_index("season", drop=False)
    name = ctx.latest.at[pid, "player_name"]
    notes.insert(0, f"By season · {name} · {label} · regular season")
    if "epa" in col and d["season"].min() <= 2000:
        notes.append("EPA runs on a slightly wider scale in 1999–2000, so compare those within a season")
    best = d[col].idxmax() if d[col].notna().any() else None
    head = (f"{name}'s {label} by season: best was {best} with {format(d.at[best, col], fmt)}"
            f"{_so_far(int(d['season'].max()), ctx) if best == d['season'].max() else ''}."
            if best is not None else f"No {label} for {name}.")
    return Answer("player_seasons", interpretation=notes, headline=head, table=d,
                  columns=[("season", "Season", "d"), ("teams_then", "Team", ""), ("games", "G", ".0f"),
                           (col, label.capitalize(), fmt)],
                  chart={"kind": "season_bar", "x": "season", "y": col, "title": label},
                  links={"player": pid})


def career_totals(rows: pd.DataFrame) -> pd.Series:
    """One player's seasons added up, with every rate worked out again as a total over a total. The Player page's career
    row is this too."""
    d = rows.sort_values("season")
    total = d[[*metrics.COUNT_COLS, "team_games"]].sum().to_frame().T
    r = metrics.prepare(total.assign(player_name=d["player_name"].iloc[-1], position=d["position"].iloc[-1])).iloc[0].copy()
    for col in PER_GAME:
        r[f"{col}_pg"] = r[col] / r["games"] if r["games"] else float("nan")
    return r


def career_gap(rows: pd.DataFrame, picks: pd.DataFrame | None) -> str:
    """What is missing when a career began before the data. The year drafted settles it; for an undrafted player whose first
    season here is the data's first, nothing here can."""
    pid, name, start = rows["player_id"].iloc[0], rows["player_name"].iloc[-1], finder.FIRST_SEASON
    drafted = None if picks is None or picks.empty else picks.loc[picks["player_id"] == pid, "season"].min()
    if drafted is not None and pd.notna(drafted):
        return f"{name} was drafted in {int(drafted)}, so seasons before {start} are missing." if drafted < start else ""
    return f"The data starts in {start}, so any earlier seasons are missing." if rows["season"].min() == start else ""


# position -> the yards and TDs a career or a season is summed up by
MAIN = {"QB": ("passing yards", "passing tds"), "RB": ("rushing yards", "rushing tds")}


def _career_said(rows: pd.DataFrame, r: pd.Series, stat: tuple | None, ctx: Context) -> str:
    """ "89,214 passing yards and 649 passing TDs in 335 games, 2000–2022"."""
    stats = [stat] if stat else [STATS[p] for p in MAIN.get(r["group"], ("receiving yards", "receiving tds"))]
    said = " and ".join(_qty("–" if pd.isna(r[col]) else format(r[col], fmt), label) for col, label, fmt, _ in stats)
    return f"{said} in {_qty(str(int(r['games'])), 'games')}, {finder.years(int(rows['season'].min()), int(rows['season'].max()))}{_so_far(rows['season'].max(), ctx)}"


def _career_table(totals: dict[str, pd.Series], group: str | None) -> pd.DataFrame:
    """The totals, then the rates, one column for each player."""
    counts = {"QB": ("passing yards", "passing tds", "interceptions", "rushing yards"),
              "RB": ("rushing yards", "rushing tds", "receiving yards", "receptions")}.get(group, ("receiving yards", "receiving tds", "receptions", "targets"))
    rows = [(STATS[p][1][0].upper() + STATS[p][1][1:], STATS[p][0], lambda v, f=STATS[p][2]: format(v, f)) for p in counts]
    rows += [(metrics.METRICS[k].label, k, metrics.METRICS[k].fmt_value) for k in metrics.POSITION_METRICS.get(group, ["total_epa", "epa_per_play"])]
    return pd.DataFrame({"stat": ["Games", *(label for label, _, _ in rows)],
                         **{pid: [f"{int(r['games'])}", *(say(r[key]) for _, key, say in rows)] for pid, r in totals.items()}})


CAREER_NOTE = "regular-season totals, over games with a dropback, carry or target; a rate is a career total over a career total"


def _player_career(pid: str, stat: tuple | None, ctx: Context, notes: list[str]) -> Answer:
    """A career added up. With a stat, its total and then every season of it."""
    rows = ctx.seasons[ctx.seasons["player_id"] == pid]
    r, gap = career_totals(rows), career_gap(rows, ctx.load("draft_picks"))
    head = " ".join(filter(None, [f"{ctx.name(pid)}'s career: {_career_said(rows, r, stat, ctx)}.", gap]))
    if stat:
        a = _player_seasons(pid, stat, ctx, notes)
        a.headline = f"{head} {a.headline}"
        a.interpretation.insert(1, CAREER_NOTE)
        return a
    notes[:0] = [f"Career · {ctx.name(pid)} · since {finder.FIRST_SEASON}", CAREER_NOTE]
    return Answer("career", interpretation=notes, headline=head, table=_career_table({"value": r}, r["group"]), graphic=False,
                  columns=[("stat", "Stat", ""), ("value", "Value", "")], links={"player": pid},
                  readings=[(f"{_name_key(ctx.name(pid))} {MAIN.get(r['group'], ('receiving yards',))[0]} by season", "season by season")])


def _compare_careers(sides, group, stat, ctx, notes) -> Answer:
    """Careers side by side, the most of the stat first."""
    s, pids = ctx.seasons, []
    for word, ids, team in sides:
        ids = _narrow(ids, ctx, None, group, notes, word, team)
        if len(ids) > 1:
            return _ambiguous(word, ids, ctx, notes)
        pids.append(next(iter(ids)))
    if len(set(pids)) < len(pids):
        return _unsupported("Both names point to the same player; name different players.", notes)
    rows = {p: s[s["player_id"] == p] for p in pids}
    totals = {p: career_totals(rows[p]) for p in pids}
    groups = {r["group"] for r in totals.values()}
    notes[:0] = [f"Compare careers · {' vs '.join(ctx.name(p) for p in pids)} · since {finder.FIRST_SEASON}", CAREER_NOTE]
    links = {"players": pids, "career": True}
    if len(groups) != 1:
        return Answer("compare", interpretation=notes, links=links, graphic=False,
                      headline="These players play different positions, so their careers aren't comparable side by side. Open each player's page instead.")
    g = groups.pop()
    stat = _main_yards(stat, g, notes)
    col = (stat or STATS[MAIN.get(g, ("receiving yards",))[0]])[0]
    order = sorted(pids, key=lambda p: totals[p][col], reverse=col not in LOWER_IS_BETTER)
    picks = ctx.load("draft_picks")
    said = [f"{ctx.name(p)}: {_career_said(rows[p], totals[p], stat, ctx)}." for p in order]
    head = " ".join([*said, *dict.fromkeys(gap for p in order if (gap := career_gap(rows[p], picks)))])
    return Answer("compare", interpretation=notes, headline=head, table=_career_table(totals, g), graphic=False, links={**links, "pos": g},
                  columns=[("stat", "Stat", ""), *((p, ctx.name(p), "") for p in pids)])


def _qty(text: str, label: str) -> str:
    """A formatted count and its label, singular when the count reads exactly 1."""
    if text in ("1", "-1"):
        label = " ".join(SINGULAR.get(w, w) for w in label.split())
    return f"{text} {label}"


def _games_or_stats(pid: str, season: int, ctx: Context) -> str:
    """ "games", or "stats" for a blocker who played and has none."""
    d = ctx.load("roster_seasons") if pid in ctx.blockers else None
    return "stats" if d is not None and (d.loc[(d["player_id"] == pid) & (d["season"] == season), "games"] > 0).any() else "games"


def _player_season(pid, season, stat, ctx, notes) -> Answer:
    d = ctx.seasons[ctx.seasons["player_id"] == pid]
    name = ctx.latest.at[pid, "player_name"]
    if season is None:
        season = int(d["season"].max())
        notes.append(f"no season given: using {name}'s latest, {season}")
    row = d[d["season"] == season]
    if row.empty:
        return Answer("player_season", interpretation=notes,
                      headline=f"{name} has no regular-season {_games_or_stats(pid, season, ctx)} in {season}.",
                      links={"player": pid})
    r = row.iloc[0]
    group = r["group"]
    if stat:
        col, label, fmt, _ = stat
        notes.insert(0, f"Player season · {name} · {label} · {season}")
        head = f"{name} in {season}{_so_far(season, ctx)}: {_qty(format(r[col], fmt), label)} in {_qty(str(int(r['games'])), 'games')}."
        if pd.isna(r[col]):
            head = f"{name} has no {label} in {season}{_so_far(season, ctx)}: there is nothing to work it out from."
    else:
        notes.insert(0, f"Player season · {name} · {season}")
        yards, tds = {"QB": (("passing_yards", "pass yards"), ("passing_tds", "pass TD")),
                      "RB": (("rushing_yards", "rush yards"), ("rushing_tds", "rush TD"))}.get(
            group, (("receiving_yards", "rec yards"), ("receiving_tds", "rec TD")))
        head = (f"{name} in {season}{_so_far(season, ctx)}: {_qty(format(r[yards[0]], ',.0f'), yards[1])} and "
                f"{_qty(format(r[tds[0]], '.0f'), tds[1])} in {_qty(str(int(r['games'])), 'games')}.")
    # the count the headline leaves out, then the rates
    label, count, fmt = {"QB": ("INT", "interceptions", ".0f"), "RB": ("Rec yards", "receiving_yards", ",.0f")}.get(
        group, ("Receptions", "receptions", ".0f"))
    keys = metrics.POSITION_METRICS.get(group, ["total_epa", "epa_per_play"])
    table = pd.DataFrame({"stat": [label, *(metrics.METRICS[k].label for k in keys)],
                          "value": [format(r[count], fmt), *(metrics.METRICS[k].fmt_value(r[k]) for k in keys)]})
    return Answer("player_season", interpretation=notes, headline=head, table=table,
                  columns=[("stat", "Stat", ""), ("value", "Value", "")],
                  links={"player": pid, "season": season})


def _compare(sides, season, group, stat, ctx, notes) -> Answer:
    s = ctx.seasons
    narrowed = [(word, _narrow(ids, ctx, season, group, notes, word, team)) for word, ids, team in sides]
    # a compare stays within one position. A name still shared by several players
    # resolves only if exactly one of them qualified that season at the position of
    # the players already identified; otherwise the options are listed
    known = [next(iter(ids)) for _, ids in narrowed if len(ids) == 1]
    pids = []
    for word, ids in narrowed:
        if len(ids) > 1:
            fit = set()
            if season is not None and known:
                rows = s[(s["season"] == season) & s["player_id"].isin(known)]
                groups = set(rows["group"].dropna())
                if len(groups) == 1:
                    g = groups.pop()
                    q = s[(s["season"] == season) & s["player_id"].isin(ids) & (s["group"] == g) & s["qualified"]]
                    fit = set(q["player_id"])
            if len(fit) != 1:
                return _ambiguous(word, ids, ctx, notes, season)
            ids = fit
            notes.append(f"'{word}' → {ctx.latest.at[next(iter(ids)), 'player_name']} (the only qualified "
                         f"{g} of that name in {season}, the position being compared)")
        pids.append(next(iter(ids)))
    if len(set(pids)) < len(pids):
        return _unsupported("Both names point to the same player; name different players.", notes)
    if season is None:
        common = set.intersection(*(set(s.loc[s["player_id"] == p, "season"]) for p in pids))
        if not common:
            return _unsupported("These players never played in the same season; add a season to each "
                                "on the Compare page.", notes)
        season = max(common)
        notes.append(f"no season given: using the latest season all played, {season}")
    rows = s[(s["season"] == season) & s["player_id"].isin(pids)].set_index("player_id")
    missing = [p for p in pids if p not in rows.index]
    if missing:
        return Answer("compare", interpretation=notes,
                      headline=f"{ctx.latest.at[missing[0], 'player_name']} has no regular-season games in {season}.")
    groups = set(rows["group"].dropna())
    names = [rows.at[p, "player_name"] for p in pids]
    notes.insert(0, f"Compare · {' vs '.join(names)} · {season} regular season")
    if len(groups) != 1:
        return Answer("compare", interpretation=notes,
                      headline="These players play different positions, so their stats aren't comparable "
                               "side by side. Open each player's page instead.",
                      links={"players": pids, "season": season})
    g = groups.pop()
    col, label, fmt, _ = _main_yards(stat, g, notes) or STATS["total epa"]
    fewer = col in LOWER_IS_BETTER
    order = rows.loc[pids].sort_values(col, ascending=fewer)
    lead = order.iloc[0]
    head = (f"{lead['player_name']} {'has the fewest' if fewer else 'leads in'} {label}, "
            f"{season}{_so_far(season, ctx)}: "
            + " vs ".join(f"{r['player_name']} {format(r[col], fmt)}" for _, r in order.iterrows()) + ".")
    keys = ["games"] + metrics.POSITION_METRICS[g]
    table = pd.DataFrame({"stat": ["Games"] + [metrics.METRICS[k].label for k in keys[1:]]})
    for p in pids:
        table[p] = [format(rows.at[p, "games"], ".0f")] + [metrics.METRICS[k].fmt_value(rows.at[p, k]) for k in keys[1:]]
    return Answer("compare", interpretation=notes, headline=head, table=table,
                  columns=[("stat", "Stat", "")] + [(p, rows.at[p, "player_name"], "") for p in pids],
                  links={"players": pids, "season": season, "pos": g})


def _over_years(t: pd.DataFrame) -> pd.DataFrame:
    """Team seasons added up, one row a team: EPA per play is the total over the total number of plays."""
    t = t.groupby("team", as_index=False)[["games", "epa", "plays", "def_epa", "def_plays"]].sum()
    t["off_epa_play"], t["def_epa_play"] = t["epa"] / t["plays"], t["def_epa"] / t["def_plays"]
    return t.assign(net_epa_play=t["off_epa_play"] - t["def_epa_play"])


def _team_rank(side, down, season, n, ctx, notes, span=None) -> Answer:
    """The teams of a season in order, or of several added up (`span`)."""
    if span:
        season, when = span[1], f"over {finder.years(*span)} together"
        t = _over_years(ctx.team_seasons[ctx.team_seasons["season"].between(*span)])
    else:
        season = _season_or_current(season, ctx, notes)
        when, t = f"in {season}", ctx.team_seasons[ctx.team_seasons["season"] == season].copy()
    col, label = {"off": ("off_epa_play", "offence"), "def": ("def_epa_play", "defence"),
                  "net": ("net_epa_play", "team (net EPA per play)")}[side]
    # best first means highest EPA per play, except for defence, which is EPA allowed
    ascending = (not down) if side == "def" else down
    t = t.sort_values(col, ascending=ascending)
    notes.insert(0, f"Team ranking · {label} · {finder.years(*span) if span else season} regular season{'s' if span else ''} · {'worst' if down else 'best'} first"
                    + (" · defence = EPA per play allowed (lower is better)" if side == "def" else ""))
    if t.empty:
        return Answer("team_rank", interpretation=notes, headline=f"No team games {when}.")
    first = t.iloc[0]
    def called(code):
        return _name_then(code, season) or ctx.teams.at[code, "team_name"]
    name = called(first["team"])
    word = "worst" if down else "best"
    unit = "EPA per play allowed" if side == "def" else "EPA per play"
    head = (f"The {name} had the {word} {label.split(' (')[0]} {when}{_so_far(season, ctx)}: "
            f"{first[col]:+.3f} {unit}.")
    t["name"] = [called(c) for c in t["team"]]
    t = t.set_index("team", drop=False)
    notes.append(f"{len(t)} teams")
    if any(_name_then(c, season) for c in t.index[:n]):
        notes.append(f"franchises are shown by their {season} names")
    return Answer("team_rank", interpretation=notes, headline=head, table=t.head(n),
                  columns=[("name", "Team", ""), ("off_epa_play", "Off EPA/play", "+.3f"),
                           ("def_epa_play", "Def EPA/play allowed", "+.3f"), ("net_epa_play", "Net", "+.3f")],
                  links={} if span else {"season": season}, ranked=(t, col, ascending), graphic=not span)


def _team_season(code, season, ctx, notes) -> Answer:
    season = _season_or_current(season, ctx, notes)
    name = ctx.teams.at[code, "team_name"]
    t = ctx.team_seasons[(ctx.team_seasons["season"] == season) & (ctx.team_seasons["team"] == code)]
    notes.insert(0, f"Team season · {name} · {season} regular season")
    if t.empty:
        first = ctx.team_seasons.loc[ctx.team_seasons["team"] == code, "season"].min()
        began = f" They first played in {first:.0f}." if first > max(season, ctx.first_season) else ""
        return Answer("team_season", interpretation=notes, headline=f"No games for the {name} in {season}.{began}")
    _note_names_then([code], season, ctx, notes)
    r = t.iloc[0]
    n_teams = int((ctx.team_seasons["season"] == season).sum())
    head = (f"The {name} in {season}{_so_far(season, ctx)}: offence {r['off_epa_play']:+.3f} EPA per play "
            f"({int(r['off_rank'])} of {n_teams}), defence {r['def_epa_play']:+.3f} allowed "
            f"({int(r['def_rank'])} of {n_teams}).")
    table = pd.DataFrame({"stat": ["Offence EPA/play", "Defence EPA/play allowed", "Net EPA/play", "Games"],
                          "value": [f"{r['off_epa_play']:+.3f}", f"{r['def_epa_play']:+.3f}",
                                    f"{r['net_epa_play']:+.3f}", f"{int(r['games'])}"]})
    return Answer("team_season", interpretation=notes, headline=head, table=table,
                  columns=[("stat", "Stat", ""), ("value", "Value", "")],
                  links={"team": code, "season": season})


def _with_record(a: Answer, ctx: Context) -> Answer:
    r = ctx.load("team_records")
    r = r[(r["team"] == a.links.get("team")) & (r["season"] == a.links.get("season"))]
    if len(r):
        r = r.iloc[0]
        record, result = hub.record(r["wins"], r["losses"], r["ties"]), r["playoff_result"]
        a.headline = f"Record: {record}{', ' + result[0].lower() + result[1:] if isinstance(result, str) else ''}. {a.headline}"
        a.table = pd.concat([pd.DataFrame({"stat": ["Record"], "value": [record]}), a.table], ignore_index=True)
    return a


def _not_in_snapshot(kind: str, what: str, notes: list[str], links: dict) -> Answer:
    return Answer(kind, interpretation=notes, headline=f"{what} aren't in this data snapshot yet.", links=links)


def _not_recorded(season: int, notes: list[str], kind: str, what: str, links: dict) -> Answer:
    return Answer(kind, interpretation=notes, links=links,
                  headline=f"{what} not recorded before {AIR_YARDS_FROM}, so there is nothing to show for {season}.")


def _passing_map(pid, season, depth, direction, roles, ctx, notes) -> Answer:
    name, links = ctx.latest.at[pid, "player_name"], {"player": pid, "season": season}
    if "rushing" in roles:
        return _unsupported("A passing map covers throws only, not runs.", notes)
    group = ctx.seasons.loc[(ctx.seasons["player_id"] == pid) & (ctx.seasons["season"] == season), "group"].iloc[0]
    passer = group == "QB" and "receiving" not in roles
    unit = "throw" if passer else "target"
    zone = " ".join(w for w in (
        depth if depth in ("short", "medium", "deep") else "" if depth or direction else "all", f"{unit}s",
        "behind the line" if depth == "behind" else "",
        {"left": "to the left", "middle": "over the middle", "right": "to the right"}.get(direction, "")) if w)
    notes.insert(0, f"Passing map · throws {'by' if passer else 'to'} {name} · {zone}"
                 + (f" ({DEPTHS[depth]})" if depth and depth != "behind" else "") + f" · {season} regular season")
    if season < AIR_YARDS_FROM:
        return _not_recorded(season, notes, "passing_map", "Throw depth and direction were", links)
    z = ctx.load("passing_zones", season)
    if z is None:
        return _not_in_snapshot("passing_map", f"Passing zones for {season}", notes, links)
    z = z[z["role"] == ("passer" if passer else "receiver")]
    mine, league = z[z["player_id"] == pid], z[z["player_id"] == "LEAGUE"]
    notes.append(f"league = every {'throw' if passer else 'target'} in {season}, same zone")
    # throws with no zone recorded (throwaways) count in "all" but not in a zone's share
    zoned = int(mine.loc[mine["depth"] != "unknown", "attempts"].sum())

    def cell(d, dep, dirn):
        part = d[(d["depth"] == dep if dep else True) & (d["direction"] == dirn if dirn else True)] if dep or dirn else d
        c = part[["attempts", "completions", "yards", "touchdowns", "interceptions", "epa"]].sum()
        att = c["attempts"] or float("nan")
        return {**c, "comp_pct": 100 * c["completions"] / att, "ypa": c["yards"] / att, "epa_att": c["epa"] / att}

    def row(label, dep, dirn):
        p, lg = cell(mine, dep, dirn), cell(league, dep, dirn)
        return {"zone": label, **p, "share": p["attempts"] / zoned if zoned and (dep or dirn) else None,
                "lg_comp_pct": lg["comp_pct"], "lg_ypa": lg["ypa"], "lg_epa_att": lg["epa_att"]}

    asked = row(zone.capitalize(), depth, direction)
    if not asked["attempts"]:
        return Answer("passing_map", interpretation=notes, links=links,
                      headline=f"{name} has no {zone.removeprefix('all ')} recorded in {season}{_so_far(season, ctx)}.")
    rows = [asked]
    if not (depth and direction):
        rows += [row(f"{dep} {dirn}".capitalize(), dep, dirn) for dep in ([depth] if depth else DEPTHS)
                 for dirn in ([direction] if direction else DIRECTIONS)]
    n, c = int(asked["attempts"]), int(asked["completions"])
    caught = f"{c} of {n} completed" if passer else f"{_qty(str(c), 'receptions')} on {_qty(str(n), 'targets')}"
    head = (f"{name} on {zone} in {season}{_so_far(season, ctx)}: {caught}, {asked['epa_att']:+.2f} EPA per {unit} "
            f"against the league's {asked['lg_epa_att']:+.2f}.")
    return Answer("passing_map", interpretation=notes, headline=head, table=pd.DataFrame(rows), links=links,
                  columns=[("zone", "Zone", ""), ("attempts", f"{unit}s".capitalize(), ".0f"), ("share", "Share", ".0%"),
                           ("yards", "Yards", ",.0f"),
                           ("comp_pct", "Comp %", ".1f"), ("lg_comp_pct", "League comp %", ".1f"),
                           ("ypa", f"Yds/{unit}", ".1f"), ("lg_ypa", f"League yds/{unit}", ".1f"),
                           ("epa_att", f"EPA/{unit}", "+.2f"), ("lg_epa_att", f"League EPA/{unit}", "+.2f"),
                           ("touchdowns", "TD", ".0f"), ("interceptions", "INT", ".0f")])


def _split_table(rows: pd.DataFrame, roles: list[str], split: str, value: str) -> pd.DataFrame:
    """Every value of one split for each role, and their total; `asked` marks the question's."""
    sums = ["plays", "epa", "successes", "yards", "touchdowns", "first_downs", "pass_attempts", "completions",
            "interceptions", "sacks"]
    out = []
    for role in roles:
        r = rows[rows["role"] == role].set_index("value")
        for v in (v for sp, v in SPLIT_TEXT if sp == split and v in r.index):
            out.append({"role": role, "value": v, "label": SPLIT_TEXT[split, v][0], "split": split, **r.loc[v, sums]})
        out.append({"role": role, "value": "all", "label": "All plays", **r[sums].sum()})
    t = pd.DataFrame(out)
    t["epa_play"], t["success"] = t["epa"] / t["plays"], 100 * t["successes"] / t["plays"]
    t["yards_play"], t["asked"] = t["yards"] / t["plays"], t["value"] == value
    t["role_label"] = t["role"].str.capitalize()
    return t


def _split_answer(who, links, entity, entity_id, season, situation, roles, ctx, notes, none_text) -> Answer:
    split, value = situation
    phrase = SPLIT_TEXT[situation][1]
    notes.insert(0, f"Split by {SPLIT_NAMES[split]} · {who} · {phrase} · {season} regular season")
    if split == "score" and value != "within 8":
        notes.append("the score split has three bands: behind by 9+, within 8 points either way, ahead by 9+")
    d = ctx.load("splits", season)
    if d is None:
        return _not_in_snapshot("split", f"Splits for {season}", notes, links)
    d = d[(d["entity"] == entity) & (d["entity_id"] == entity_id) & (d["split"] == split)]
    order = [r for r in SPLIT_UNITS if (d["role"] == r).any() and (not roles or r in roles)]
    if not order:
        return Answer("split", interpretation=notes, headline=none_text, links=links)
    if entity == "player":
        order.sort(key=lambda r: -d.loc[d["role"] == r, "plays"].sum())
    t = _split_table(d, order, split, value)
    clauses = []
    for role in order:
        one, many = SPLIT_UNITS[role]
        hit = t[(t["role"] == role) & t["asked"]]
        if hit.empty:
            clauses.append(f"{role} 0 {many}")
            continue
        r = hit.iloc[0]
        plays = int(r["plays"])
        text = (f"{role} {plays:,} {one if plays == 1 else many}, {r['epa_play']:+.2f} EPA per play"
                f"{' allowed' if role == 'defence' else ''}, {r['success']:.0f}% success")
        clauses.append(text)
    head = f"{who} {phrase} in {season}{_so_far(season, ctx)}: {'; '.join(clauses)}."
    # a run has no completions: only a table with passes or catches in it gets the column
    caught = [("completions", "Rec" if order == ["receiving"] else "Cmp", ",.0f")] if set(order) - {"rushing"} else []
    if "passing" in order or entity == "team":
        caught += [("pass_attempts", "Att", ",.0f"), ("interceptions", "INT", ".0f")]
    if "passing" in order:
        notes.append("yards on passing plays have sack yards subtracted")
    cols = [("label", "Situation", "")] + ([("role_label", "Role", "")] if len(order) > 1 else [])
    return Answer("split", interpretation=notes, headline=head, table=t, links=links,
                  columns=cols + [("plays", "Plays", ",.0f"), ("epa_play", "EPA/play", "+.3f"),
                                  ("success", "Success %", ".1f"), ("yards", "Yards", ",.0f"),
                                  ("yards_play", "Yards/play", ".1f"), ("touchdowns", "TD", ".0f"), ("first_downs", "First downs", ".0f"), *caught])


def _player_split(pid, season, situation, roles, stat, ctx, notes) -> Answer:
    name = ctx.latest.at[pid, "player_name"]
    kind = f"{' or '.join(sorted(roles))} " if roles else "passing, rushing or receiving "
    return _split_answer(name, {"player": pid, "season": season}, "player", pid, season, situation, roles, ctx, notes,
                         f"{name} has fewer than 20 {kind}plays in {season}, the minimum for a split.")


def _team_split(code, side, situation, season, stat, ctx, notes) -> Answer:
    season = _season_or_current(season, ctx, notes)
    name = ctx.teams.at[code, "team_name"]
    roles = {"off": {"offence"}, "def": {"defence"}}.get(side, set())
    if not roles:
        notes.append("no side given: offence and defence both shown")
    _note_names_then([code], season, ctx, notes)
    if side != "off":
        notes.append("defence = what opponents did (lower EPA is better)")
    return _split_answer(f"The {name}", {"team": code, "season": season}, "team", code, season, situation, roles, ctx,
                         notes, f"No games for the {name} in {season}.")


def _usage_rows(col, season, ctx, notes, links, kind="usage") -> pd.DataFrame | Answer:
    """Receiver usage joined to names and games, or the answer that says why there is none."""
    if col != "target_share" and season is not None and season < AIR_YARDS_FROM:
        return _not_recorded(season, notes, kind, "Air yards were", links)
    u = ctx.load("receiver_usage")
    if u is None:
        return _not_in_snapshot(kind, "Receiver usage figures", notes, links)
    if season is not None:
        u = u[u["season"] == season]
    who = ctx.seasons[["player_id", "season", "player_name", "teams", "teams_then", "games", "group", "qualified"]]
    return u.merge(who, on=["player_id", "season"], how="inner")


def _usage_note(col) -> str:
    return {"target_share": "share of the team's targets in games the player had a target in",
            "air_yards_share": "share of the team's air yards in games the player had a target in",
            "depth_of_target": "air yards per target, caught or not",
            "air_yards": "air yards on every target, caught or not"}[col]


def _usage_leaders(col, season, group, n, down, ctx, notes) -> Answer:
    label, fmt = USAGE_COLS[col]
    season = _season_or_current(season, ctx, notes)
    if group == "QB":
        return _unsupported(f"{label.capitalize()} is for players who are thrown to, not QBs.", notes)
    who = f"qualified {metrics.GROUP_NAMES[group]}" if group else "qualified WRs and TEs"
    notes.insert(0, f"Leaders · {label} · {season} regular season · {'bottom' if down else 'top'} {n} · {who} "
                    f"({metrics.qualifier_text(group or 'WR')})")
    notes.append(_usage_note(col))
    d = _usage_rows(col, season, ctx, notes, {"season": season}, "leaders")
    if isinstance(d, Answer):
        return d
    d = d[d["qualified"] & d["group"].isin([group] if group else ["WR", "TE"])]
    d = d.dropna(subset=[col]).sort_values(col, ascending=down).set_index("player_id", drop=False)
    if d.empty:
        return Answer("leaders", interpretation=notes, headline=f"No {who} in {season}.", links={"season": season})
    top = d.head(n)
    first = top.iloc[0]
    unit = " yards" if col == "depth_of_target" else ""
    head = (f"{first['player_name']} had the {'lowest' if down else 'highest'} {label} among {len(d)} {who} in "
            f"{season}{_so_far(season, ctx)}: {format(first[col], fmt)}{unit} on "
            f"{_qty(str(int(first['targets'])), 'targets')} in {_qty(str(int(first['games_with_target'])), 'games')}.")
    return Answer("leaders", interpretation=notes, headline=head, table=top,
                  columns=[("player_name", "Player", ""), ("teams_then", "Team", ""), ("games_with_target", "G", ".0f"),
                           ("targets", "Targets", ".0f"), (col, label.capitalize(), fmt)],
                  chart={"kind": "bar", "x": col, "y": "player_name", "title": label,
                         "format": ".0%" if fmt.endswith("%") else ""},
                  links={"season": season}, ranked=(d, col, down))


USAGE_TABLE = [("season", "Season", "d"), ("teams_then", "Team", ""), ("games_with_target", "G", ".0f"),
               ("targets", "Targets", ".0f"), ("target_share", "Target share", ".1%"), ("air_yards", "Air yards", ",.0f"),
               ("air_yards_share", "Air-yards share", ".1%"), ("depth_of_target", "Avg depth of target", ".1f")]


def _usage(pid, season, col, ctx, notes) -> Answer:
    label, fmt = USAGE_COLS[col]
    name, links = ctx.latest.at[pid, "player_name"], {"player": pid, "season": season}
    notes.insert(0, f"Receiver usage · {name} · {label} · {season} regular season")
    notes.append(_usage_note(col))
    d = _usage_rows(col, season, ctx, notes, links)
    if isinstance(d, Answer):
        return d
    d = d[d["player_id"] == pid]
    if d.empty:
        return Answer("usage", interpretation=notes, headline=f"{name} was not targeted in {season}.", links=links)
    r = d.iloc[0]
    if pd.isna(r[col]):
        return Answer("usage", interpretation=notes, headline=f"No {label} recorded for {name} in {season}.", links=links)
    head = (f"{name}'s {label} in {season}{_so_far(season, ctx)}: {format(r[col], fmt)}"
            f"{' yards' if col == 'depth_of_target' else ''} on {_qty(str(int(r['targets'])), 'targets')} in "
            f"{_qty(str(int(r['games_with_target'])), 'games')}")
    head += f" (of {int(r['team_targets'])} team targets in those games)." if col == "target_share" else "."
    return Answer("usage", interpretation=notes, headline=head, table=d.reset_index(drop=True), columns=USAGE_TABLE,
                  links=links)


def _usage_seasons(pid, col, ctx, notes) -> Answer:
    label, fmt = USAGE_COLS[col]
    name = ctx.latest.at[pid, "player_name"]
    notes.insert(0, f"By season · {name} · {label} · regular season")
    notes.append(_usage_note(col))
    d = _usage_rows(col, None, ctx, notes, {"player": pid})
    if isinstance(d, Answer):
        return d
    d = d[d["player_id"] == pid].sort_values("season").set_index("season", drop=False)
    if d[col].isna().any():
        notes.append(f"air yards were not recorded before {AIR_YARDS_FROM}")
    d = d.dropna(subset=[col])
    if d.empty:
        return Answer("player_seasons", interpretation=notes, headline=f"No {label} recorded for {name}.",
                      links={"player": pid})
    best = d.loc[d[col].idxmax()]
    head = (f"{name}'s {label} by season: highest was {int(best['season'])} with {format(best[col], fmt)} on "
            f"{_qty(str(int(best['targets'])), 'targets')}{_so_far(int(best['season']), ctx)}.")
    return Answer("player_seasons", interpretation=notes, headline=head, table=d, columns=USAGE_TABLE,
                  chart={"kind": "season_bar", "x": "season", "y": col, "title": label,
                         "format": ".0%" if fmt.endswith("%") else ""},
                  links={"player": pid})


def _similar(pid, season, ctx, notes) -> Answer:
    s = ctx.seasons
    me = s[(s["player_id"] == pid) & (s["season"] == season)].iloc[0]
    name, links = me["player_name"], {"player": pid, "season": season}
    notes.insert(0, f"Similar seasons · {name} {season} · same position, any season since {ctx.first_season}")
    if not me["qualified"]:
        years = s.loc[(s["player_id"] == pid) & s["qualified"], "season"].astype(int).tolist()
        rule = f" ({metrics.qualifier_text(me['group'])})" if me["group"] in metrics.QUALIFIER else ""
        return Answer("similar", interpretation=notes, links=links,
                      headline=f"{name}'s {season} is below the volume needed for a comparison{rule}. "
                      + (f"Qualified seasons: {', '.join(map(str, sorted(years)))}." if years else "No season qualifies."))
    d = ctx.load("similar_seasons")
    if d is None:
        return _not_in_snapshot("similar", "Similar seasons", notes, links)
    d = d[(d["player_id"] == pid) & (d["season"] == season)].sort_values("similarity_rank")
    d = d[["similar_player_id", "similar_season", "distance"]].rename(
        columns={"similar_player_id": "player_id", "similar_season": "season"})
    d = d.merge(s, on=["player_id", "season"], how="inner")
    if d.empty:
        return Answer("similar", interpretation=notes, headline=f"No similar seasons are held for {name} {season}.",
                      links=links)
    notes.append("distance = typical gap in standard deviations, each season measured against its own year; 0 is identical")
    g = me["group"]
    stats = {"QB": [("attempts", "Att", ".0f"), ("passing_yards", "Pass yards", ",.0f"), ("passing_tds", "Pass TD", ".0f")],
             "RB": [("carries", "Carries", ".0f"), ("rushing_yards", "Rush yards", ",.0f"), ("rushing_tds", "Rush TD", ".0f")]
             }.get(g, [("targets", "Targets", ".0f"), ("receiving_yards", "Rec yards", ",.0f"), ("receiving_tds", "Rec TD", ".0f")])
    d.index = d["player_id"] + ":" + d["season"].astype(str)
    first = d.iloc[0]

    def line(r):
        return ", ".join(f"{format(r[c], f)} {lab[0].lower() + lab[1:]}" for c, lab, f in stats[1:])

    notes.insert(1, f"{name} {season}: {line(me)} in {_qty(str(int(me['games'])), 'games')}")
    head = (f"The season most like {name}'s {season} is {first['player_name']}'s {int(first['season'])}: "
            f"distance {first['distance']:.2f}, where 0 is identical.")
    return Answer("similar", interpretation=notes, headline=head, table=d,
                  columns=[("player_name", "Player", ""), ("season", "Season", "d"), ("teams_then", "Team", ""),
                           ("distance", "Distance", ".2f"), ("games", "G", ".0f"), *stats, ("total_epa", "Total EPA", ".1f")],
                  links={**links, "pos": g, "closest": d.index[0]})


def _game_table(g: pd.DataFrame, ctx: Context) -> pd.DataFrame:
    nick = ctx.teams["team_nick"]
    out = []
    for r in g.itertuples():
        gap = int(r.home_score - r.away_score)
        winner = "Tie" if gap == 0 else f"{nick[r.home_team if gap > 0 else r.away_team]} by {abs(gap)}"
        out.append({"game_id": r.game_id, "stage": GAME_STAGES.get(r.game_type, f"Week {int(r.week)}"),
                    "date": f"{pd.Timestamp(r.gameday):%-d %b %Y}",
                    # a Super Bowl's home team is only a designation
                    "matchup": f"{nick[r.away_team]} {'vs' if r.game_type == 'SB' else 'at'} {nick[r.home_team]}",
                    "score": f"{int(r.away_score)}–{int(r.home_score)}",
                    "result": winner + (" (OT)" if r.overtime else "")})
    return pd.DataFrame(out).set_index("game_id")


GAME_COLUMNS = [("stage", "Game", ""), ("date", "Date", ""), ("matchup", "Matchup", ""), ("score", "Score", ""),
                ("result", "Result", "")]


def _team_games(codes, season, playoffs, ctx, notes, coming=False) -> Answer:
    a, b = codes
    names = [ctx.teams.at[c, "team_name"] for c in codes]
    asked = season
    kind = "playoff games" if playoffs else "games"
    g = ctx.load("games")
    if g is not None:
        g = g[g["home_team"].isin(codes) & g["away_team"].isin(codes)]
        if playoffs:
            g = g[g["season_type"] == "POST"]
        if season is None and not g.empty:
            season = int(g["season"].max())
            notes.append(f"no season given: using the latest season they met, {season}")
    season = _season_or_current(season, ctx, notes)
    links = {"teams": codes, "season": season}
    ahead = ctx.load("upcoming_games") if asked in (None, ctx.current_season) else None
    if ahead is not None:
        ahead = ahead[ahead["home_team"].isin(codes) & ahead["away_team"].isin(codes)].sort_values("gameday")
        if len(ahead):
            nxt = ahead.iloc[0]
            links["matchup"] = nxt["game_id"]
            when = GAME_STAGES.get(nxt["game_type"], f"week {int(nxt['week'])}").lower()
            if coming:
                away, home = (ctx.teams.at[nxt[c], "team_name"] for c in ("away_team", "home_team"))
                notes = [f"Next game · {names[0]} and {names[1]}", *[x for x in notes if not x.startswith("no season given")]]
                return Answer("games", interpretation=notes, links={**links, "season": int(nxt["season"])}, headline=(
                    f"The {away} {'meet' if nxt['neutral'] else 'visit'} the {home} in {when} of {int(nxt['season'])}, on {pd.Timestamp(nxt['gameday']):%-d %B %Y}."))
            notes.append(f"they are due to play in {when} of {int(nxt['season'])}, on {pd.Timestamp(nxt['gameday']):%-d %B %Y}: see the preview")
    if coming:
        notes.append("no game to come between them is on the schedule loaded")
    notes.insert(0, f"Games · {names[0]} and {names[1]} · {season} season · "
                    + ("playoffs only" if playoffs else "regular season and playoffs"))
    _note_names_then(codes, season, ctx, notes)
    if g is None:
        return _not_in_snapshot("games", "Game results", notes, links)
    g = g[g["season"] == season].sort_values(["gameday", "game_id"])
    if g.empty:
        return Answer("games", interpretation=notes, links=links,
                      headline=f"The {names[0]} and {names[1]} have no {kind} against each other in {season}"
                               f"{' so far' if season == ctx.current_season else ''}.")
    table = _game_table(g, ctx)
    if len(g) == 1:
        r = g.iloc[0]
        score = {r["home_team"]: int(r["home_score"]), r["away_team"]: int(r["away_score"])}
        one = table.iloc[0]
        return Answer("games", interpretation=notes, table=table, columns=GAME_COLUMNS, links={**links, "game": r["game_id"]},
                      headline=f"The {names[0]} and {names[1]} played once in the {season} season ({one['stage']}, "
                               f"{one['date']}): " + ", ".join(
                                   f"{ctx.teams.at[c, 'team_nick']} {score[c]}" for c in sorted(codes, key=lambda c: -score[c]))
                               + (" after overtime." if r["overtime"] else "."))
    margin = (g["home_score"] - g["away_score"]).where(g["home_team"] == a, g["away_score"] - g["home_score"])
    nicks = [ctx.teams.at[c, "team_nick"] for c in codes]
    ties = int((margin == 0).sum())
    post = int((g["season_type"] == "POST").sum())
    head = (f"The {names[0]} and {names[1]} played {_qty(str(len(g)), kind)} in the {season} season"
            + (f", {post} of them in the playoffs" if post and not playoffs else "")
            + f": {nicks[0]} won {int((margin > 0).sum())}, {nicks[1]} won {int((margin < 0).sum())}"
            + (f", {ties} tied" if ties else "") + ".")
    return Answer("games", interpretation=notes, headline=head, table=table, columns=GAME_COLUMNS, links=links)


def _forecast(text: str, ctx: Context) -> Answer | None:
    """The model's estimate for a game to come: two teams', one team's next, or the next to be played."""
    codes, rest = _take_teams(text, ctx, [])
    _, rest = _take(rest, FILLER | GAME_FILLER | FORECAST_FILLER, ctx)
    if rest.strip() or len(codes) > 2 or len(codes) == 2 and not re.search(r"\b(?:win|wins|beat|predict\w*)\b", text):
        return None  # "bills chiefs next game" asks when it is
    names = " and ".join(f"the {ctx.teams.at[c, 'team_name']}" for c in codes)
    ahead = _to_come(codes, ctx)
    if ahead is None:
        return _unsupported("No games to come are in the data loaded here.")
    if ahead.empty:
        return _unsupported(f"{names[0].upper() + names[1:]} have no game left {'against each other ' if len(codes) == 2 else ''}on the schedule loaded, "
                            "so there is nothing to estimate.",
                            readings=[(" vs ".join(ctx.teams.at[c, "team_nick"].lower() for c in codes), "games already played")] if len(codes) == 2 else [])
    ahead = ahead.head(1) if codes else ahead[ahead["gameday"] == ahead["gameday"].iloc[0]]
    chance = _chances(ctx)
    day = pd.Timestamp(ahead["gameday"].iloc[0])
    known = [g for g in ahead["game_id"] if g in chance]
    shown = " · ".join(_estimated(g, chance, ctx) for g in ahead.head(4).itertuples()) + (f" · and {len(ahead) - 4} more" if len(ahead) > 4 else "")
    shown += f" (model estimate{'' if len(ahead) == 1 else 's'})" if known else ""
    lead = "No game is on today. " if re.search(r"\bto(?:night|day)", text) and day.date() != _today() else ""
    links = {"matchup": ahead["game_id"].iloc[0]} if len(ahead) == 1 else {"week": int(ahead["week"].iloc[0])}
    return Answer("games", links=links, graphic=False, headline=f"{lead}{day:%-d %B %Y}: {shown}.",
                  interpretation=[f"Next game{'' if len(ahead) == 1 else 's'}{' · ' + names if names else ''}", ESTIMATE_NOTE])


ESTIMATE_NOTE = "the percentage is a model estimate of that team's chance of winning, not a certainty"


def _today() -> dt.date:
    return dt.datetime.now(ZoneInfo("America/New_York")).date()


def _to_come(codes: list[str], ctx: Context) -> pd.DataFrame | None:
    """The games to come that all these teams are in, the first one first. None without a schedule."""
    ahead = ctx.load("upcoming_games")
    if ahead is None:
        return None
    days = pd.to_datetime(ahead["gameday"]).dt.date
    ahead = ahead[days >= _today()] if (days >= _today()).any() else ahead  # an old copy still has a next game
    for c in codes:
        ahead = ahead[(ahead["home_team"] == c) | (ahead["away_team"] == c)]
    return ahead.sort_values(["gameday", "gametime", "game_id"], kind="stable")


def _chances(ctx: Context) -> dict[str, float]:
    """game_id -> the model's estimate that the home team wins."""
    estimates = ctx.load("game_estimates")
    return {} if estimates is None else dict(zip(estimates["GAME_ID"], estimates["HOME_WIN_PROB"]))


def _estimated(g, chance: dict[str, float], ctx: Context, when: str = "") -> str:
    """ "Giants at Lions, Lions 76%"; with `when`, "Giants at Lions (week 16), Lions 76%"."""
    away, home = (ctx.teams.at[c, "team_nick"] for c in (g.away_team, g.home_team))
    p = chance.get(g.game_id)
    return f"{away} at {home}{when and f' ({when})'}, " + ("no estimate yet" if p is None else "even" if hub.percent(p)[0] == 50 else hub.estimate_words(p, away, home))


def _when(g) -> str:
    return f"{GAME_STAGES.get(g.game_type, f'week {int(g.week)}').lower()}, {pd.Timestamp(g.gameday):%-d %B %Y}"


def _result_said(code: str, r, ctx: Context) -> str:
    """ "The Detroit Lions beat the Chicago Bears 31–20 (week 15, 20 December 2026)", the winner's score first."""
    mine, theirs, other = (r.home_score, r.away_score, r.away_team) if r.home_team == code else (r.away_score, r.home_score, r.home_team)
    verb = "beat" if mine > theirs else "lost to" if mine < theirs else "tied with"
    return (f"The {ctx.teams.at[code, 'team_name']} {verb} the {ctx.teams.at[other, 'team_name']} {int(max(mine, theirs))}–{int(min(mine, theirs))}"
            f"{' after overtime' if r.overtime else ''} ({_when(r)})")


def _next_said(g, ctx: Context, notes: list[str]) -> str:
    chance = _chances(ctx)
    if g.game_id in chance:
        notes.append(ESTIMATE_NOTE)
    return f"Next: {_estimated(g, chance, ctx, _when(g))}{' (model estimate)' if g.game_id in chance else ''}."


def _last_and_next(code: str, mine: pd.DataFrame, coming: bool, ctx: Context, notes: list[str]) -> Answer:
    """A team's last result and its next game; the next one first when the question asks for it."""
    notes.insert(0, f"Last result and next game · {ctx.teams.at[code, 'team_name']}")
    links: dict = {"teams": [code]}
    ahead, parts, table = _to_come([code], ctx), [], None
    if len(mine):
        last = mine.iloc[-1]
        links |= {"season": int(last["season"]), "game": last["game_id"]}
        parts.append(f"{_result_said(code, last, ctx)}.")
        table = _game_table(mine[mine["season"] == last["season"]].iloc[::-1], ctx)
    if ahead is not None and len(ahead):
        nxt = next(ahead.head(1).itertuples())
        links["matchup"] = nxt.game_id
        parts.insert(0 if coming else len(parts), _next_said(nxt, ctx, notes))
    else:
        parts.append("No game to come is on the schedule loaded.")
    return Answer("games", interpretation=notes, headline=" ".join(parts), table=table, columns=GAME_COLUMNS, links=links)


def _team_week(code: str, season: int, week: int, mine: pd.DataFrame, ctx: Context, notes: list[str]) -> Answer:
    """A team's game in one week of a season, played or to come."""
    name = ctx.teams.at[code, "team_name"]
    notes.insert(0, f"One game · {name} · week {week} of {season}")
    links = {"teams": [code], "season": season}
    g = mine[(mine["season"] == season) & (mine["week"] == week)]
    if len(g):
        return Answer("games", interpretation=notes, headline=f"{_result_said(code, g.iloc[0], ctx)}.", table=_game_table(g, ctx), columns=GAME_COLUMNS,
                      links={**links, "game": g["game_id"].iloc[0]})
    ahead = _to_come([code], ctx)
    ahead = ahead[(ahead["season"] == season) & (ahead["week"] == week)] if ahead is not None else mine.iloc[:0]
    if len(ahead):
        nxt = next(ahead.itertuples())
        return Answer("games", interpretation=notes, headline=_next_said(nxt, ctx, notes).removeprefix("Next: "), links={**links, "matchup": nxt.game_id})
    return Answer("games", interpretation=notes, headline=f"The {name} have no game in week {week} of {season}.", links=links)


def _team_results(code: str, season: int, g: pd.DataFrame, ctx: Context, notes: list[str]) -> Answer:
    """A past season's results, counted from the games themselves."""
    name = _name_then(code, season) or ctx.teams.at[code, "team_name"]
    notes.insert(0, f"Results · {name} · {season} season, playoffs included")
    if g.empty:
        return Answer("games", interpretation=notes, headline=f"No games for the {name} in {season}.", links={"teams": [code], "season": season})
    margin = (g["home_score"] - g["away_score"]).where(g["home_team"] == code, g["away_score"] - g["home_score"])

    def record(rows):
        return hub.record((rows > 0).sum(), (rows < 0).sum(), (rows == 0).sum())
    post = g["season_type"] == "POST"
    return Answer("games", interpretation=notes, table=_game_table(g, ctx), columns=GAME_COLUMNS, links={"teams": [code], "season": season}, headline=(
        f"The {name} went {record(margin[~post])} in the {season} regular season" + (f" and {record(margin[post])} in the playoffs" if post.any() else "") + "."))


def _super_bowl(season, ctx, notes) -> Answer:
    if season is None:
        return _unsupported("Say which season's Super Bowl, for example 'super bowl 2016' (the season, not the "
                            "calendar year it was played in).", notes)
    notes.insert(0, f"Game · Super Bowl of the {season} season (seasons are named by the year they start)")
    g = ctx.load("games")
    if g is None:
        return _not_in_snapshot("games", "Game results", notes, {"season": season})
    g = g[(g["season"] == season) & (g["game_type"] == "SB")]
    if len(g) != 1:
        return Answer("games", interpretation=notes, headline=f"The {season} season's Super Bowl isn't in the data"
                      f"{' yet' if season == ctx.current_season else ''}.", links={"season": season})
    r = g.iloc[0]
    day = pd.Timestamp(r["gameday"])
    readings = []
    if season > ctx.first_season:
        readings = [(f"super bowl {season - 1}", f"the Super Bowl played in early {season}")]
        notes.append(f"the one played in early {season} belongs to the {season - 1} season")
    sides = sorted([(r["home_score"], r["home_team"]), (r["away_score"], r["away_team"])], reverse=True)
    codes = [c for _, c in sides]
    _note_names_then(codes, season, ctx, notes)
    head = (f"Super Bowl of the {season} season, played {day:%-d %B %Y}: "
            + ", ".join(f"{ctx.teams.at[c, 'team_name']} {int(score)}" for score, c in sides)
            + (" after overtime." if r["overtime"] else "."))
    return Answer("games", interpretation=notes, headline=head, table=_game_table(g, ctx), columns=GAME_COLUMNS,
                  links={"teams": codes, "season": season, "game": r["game_id"]}, readings=readings)
