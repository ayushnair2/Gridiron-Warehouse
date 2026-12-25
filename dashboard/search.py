"""Plain-question search, rule-based, over data the app has already loaded.

A question is parsed into one of a fixed set of query types and answered with pandas
from the cached season and team tables. No SQL is built from user text; nothing here
runs a query at all. The larger datasets (splits, passing zones, receiver usage, similar
seasons, games) come in as Loaders, called only inside the answer that needs one.

Never guess: a name resolves only by exact full name, or by a last name that leaves one
player after narrowing by the stated season, the position in play, and qualification
(each narrowing is reported). Otherwise the options are listed. Misspelled names get
"did you mean", not an answer. Stat phrases are a closed vocabulary, so a near-miss
there ("pasing yards") is corrected and the correction shown. The newer question types
(passing map, splits, usage, similar seasons, games) refuse when a word is left over; the
older ones answer and list the words they didn't use.
"""

import difflib
import re
from dataclasses import dataclass, field
from typing import Callable

import pandas as pd

import metrics

MAX_LEN = 160

# stat phrase -> (season-table column, label, format, position group it belongs to)
STATS = {
    "passing yards": ("passing_yards", "passing yards", ",.0f", "QB"),
    "pass yards": ("passing_yards", "passing yards", ",.0f", "QB"),
    "passing touchdowns": ("passing_tds", "passing TDs", ".0f", "QB"),
    "passing tds": ("passing_tds", "passing TDs", ".0f", "QB"),
    "pass tds": ("passing_tds", "passing TDs", ".0f", "QB"),
    "touchdown passes": ("passing_tds", "passing TDs", ".0f", "QB"),
    "interceptions": ("interceptions", "interceptions thrown", ".0f", "QB"),
    "sacks taken": ("sacks", "sacks taken", ".0f", "QB"),
    "completion percentage": ("completion_pct", "completion %", ".1f", "QB"),
    "completion rate": ("completion_pct", "completion %", ".1f", "QB"),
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
# rates need a volume floor to mean anything; leaders for these use qualified players
RATES = {"completion_pct", "yards_per_attempt", "epa_per_dropback", "yards_per_carry",
         "rush_epa_per_carry", "yards_per_target", "catch_rate", "rec_epa_per_target", "epa_per_play"}
LOWER_IS_BETTER = {"interceptions", "sacks", "interceptions_pg", "sacks_pg"}
# counting stats that can be shown per game (season total / games played), and the format
PER_GAME = {"passing_yards": ".1f", "passing_tds": ".2f", "interceptions": ".2f", "sacks": ".2f",
            "rushing_yards": ".1f", "rushing_tds": ".2f", "carries": ".1f", "receiving_yards": ".1f",
            "receiving_tds": ".2f", "receptions": ".1f", "targets": ".1f", "total_epa": ".2f",
            "total_tds": ".2f"}
# plural nouns in stat labels, for counts of exactly one ("1 receiving TD", "1 game")
SINGULAR = {"TDs": "TD", "yards": "yard", "carries": "carry", "receptions": "reception",
            "targets": "target", "interceptions": "interception", "sacks": "sack", "games": "game"}
PER_GAME_WORDS = re.compile(r"\b(?:per game|a game|each game|per contest|per g)\b")
POSITIONS = {"qb": "QB", "qbs": "QB", "quarterback": "QB", "quarterbacks": "QB", "rb": "RB",
             "rbs": "RB", "running back": "RB", "running backs": "RB", "wr": "WR", "wrs": "WR",
             "receiver": "WR", "receivers": "WR", "wide receiver": "WR", "wide receivers": "WR",
             "te": "TE", "tes": "TE", "tight end": "TE", "tight ends": "TE"}
UP = {"most", "top", "best", "highest", "leader", "leaders", "led", "lead", "leading", "max", "more"}
DOWN = {"fewest", "least", "lowest", "worst", "min"}
SERIES = {"by season", "per season", "each season", "every season", "career", "by year", "per year"}
TEAM_SIDES = {"offense": "off", "offence": "off", "offenses": "off", "offences": "off",
              "defense": "def", "defence": "def", "defenses": "def", "defences": "def",
              "team": "net", "teams": "net"}
VS = re.compile(r"\s+(?:vs\.?|versus|v\.?)\s+")
OUT_OF_SCOPE = {"kicker", "kickers", "punter", "punters", "field goal", "field goals", "tackles",
                "tackle", "defender", "defenders", "defensive player", "super bowl", "odds",
                "bet", "betting", "salary", "contract", "injury", "injured", "fantasy", "draft",
                "playoff", "playoffs", "postseason", "weather", "coach", "coaches"}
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

# names a franchise used since 1999; its data is held under the current team code
FORMER_NAMES = [("LA", "St. Louis Rams", 1999, 2015), ("LAC", "San Diego Chargers", 1999, 2016),
                ("LV", "Oakland Raiders", 1999, 2019), ("WAS", "Washington Redskins", 1999, 2019),
                ("WAS", "Washington Football Team", 2020, 2021)]
FORMER_SHORT = {"st louis": "LA", "san diego": "LAC", "oakland": "LV", "redskins": "WAS"}

# award phrase -> the race that answers it (views/awards.py)
AWARDS = {**{p: "MVP" for p in ("mvp", "most valuable player")},
          **{p: "OPOY" for p in ("opoy", "offensive player of the year", "offensive player of year")},
          **{p: "OROY" for p in ("oroy", "offensive rookie of the year", "offensive rookie of year", "rookie of the year")}}
AWARD_NAMES = {"MVP": "Most Valuable Player", "OPOY": "Offensive Player of the Year", "OROY": "Offensive Rookie of the Year"}
AWARD_FILLER = {"will", "race", "races", "odds", "favourite", "favorite", "favourites", "favorites", "award", "awards", "going",
                "should", "candidates", "chances", "predictions", "prediction"}

PLAYOFFS = {"playoff", "playoffs", "postseason"}
GAME_RANKINGS = {"comeback", "comebacks", "upset", "upsets", "blowout", "blowouts", "closest game",
                 "closest games", "highest scoring", "game winning drive", "game winning drives"}
GAME_FILLER = {"play", "played", "meet", "met", "beat", "won", "win", "winner", "score", "scores",
               "result", "results", "matchup", "matchups", "against", "between", "vs", "versus", "v",
               "or", "at"}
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
                                    # team_rank | team_season | passing_map | split | usage |
                                    # similar | games | award | ambiguous | unknown_name | unsupported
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


@dataclass(frozen=True)
class Loaders:
    """The datasets only some questions need, as functions that load them (see warehouse.py)."""
    splits: Callable[[int], pd.DataFrame] | None = None
    passing_zones: Callable[[int], pd.DataFrame] | None = None
    receiver_usage: Callable[[], pd.DataFrame] | None = None
    similar_seasons: Callable[[], pd.DataFrame] | None = None
    games: Callable[[], pd.DataFrame] | None = None


class Context:
    """Lookups built once from the loaded tables."""

    def __init__(self, seasons: pd.DataFrame, teams: pd.DataFrame, team_seasons: pd.DataFrame,
                 current: tuple[int, int], loaders: Loaders = Loaders()):
        seasons = seasons.copy()
        for col in PER_GAME:
            seasons[f"{col}_pg"] = seasons[col] / seasons["games"].where(seasons["games"] > 0)
        for col in ("teams", "last_team"):  # what an answer prints: the codes of that season
            if f"{col}_then" not in seasons:
                seasons[f"{col}_then"] = seasons[col]
        self.seasons = seasons
        self.teams = teams
        self.team_seasons = team_seasons
        self.current_season, self.current_week = current
        self.loaders = loaders
        self.first_season = int(seasons["season"].min()) if not seasons.empty else current[0]
        latest = seasons.sort_values("season").groupby("player_id").tail(1).set_index("player_id")
        self.latest = latest
        self.full: dict[str, set] = {}
        self.last: dict[str, set] = {}
        for pid, name in latest["player_name"].items():
            key = _name_key(name)
            self.full.setdefault(key, set()).add(pid)
            toks = key.split()
            # "A.J. Brown" is usually typed "aj brown"
            if len(toks) >= 3 and len(toks[0]) == len(toks[1]) == 1:
                self.full.setdefault(" ".join([toks[0] + toks[1], *toks[2:]]), set()).add(pid)
            if len(toks) >= 2:
                self.last.setdefault(toks[-1], set()).add(pid)
                if len(toks) >= 3:
                    self.last.setdefault(" ".join(toks[-2:]), set()).add(pid)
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

    def load(self, name: str, *args) -> pd.DataFrame | None:
        """One optional dataset, or None if this snapshot doesn't have it."""
        loader = getattr(self.loaders, name)
        df = None if loader is None else loader(*args)
        return None if df is None or df.empty else df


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


def _name_spans(text: str, ctx: Context) -> list[tuple[int, int]]:
    """Where full player names sit, so no other vocabulary reads into one ("Patrick Pass")."""
    toks = [(m.group(), m.start(), m.end()) for m in re.finditer(r"\S+", text)]
    return [(toks[i][1], toks[i + n - 1][2]) for n in (4, 3, 2) for i in range(len(toks) - n + 1)
            if " ".join(w for w, _, _ in toks[i:i + n] if w not in SUFFIXES) in ctx.full]


def _take(text: str, vocab, ctx: Context) -> tuple[list[str], str]:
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
    return next((name for c, name, first, last in FORMER_NAMES if c == code and first <= season <= last), None)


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


def _player_mentions(text: str, ctx: Context) -> tuple[list[tuple[str, set]], list[str]]:
    """Name mentions in order: (matched words, candidate ids). Also unmatched name-like words.

    A last name with an unmatched word right before it ("patrik mahomes", "kyle mahomes")
    is not a match: that word is probably a first name that doesn't fit, so the mention
    comes back with no candidates and the caller suggests names instead of answering.
    """
    toks = [t for t in text.replace("-", " ").split()]
    used = [False] * len(toks)
    found = []
    for table in (ctx.full, ctx.last):
        for n in range(4, 0, -1):
            for i in range(len(toks) - n + 1):
                if any(used[i:i + n]):
                    continue
                words = toks[i:i + n]
                # a full name is exact, so "A.J. Brown" and "Max Hall" keep their common words
                if table is ctx.last and any(w in FILLER for w in words):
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


def _narrow(ids: set, ctx: Context, season: int | None, group: str | None, notes: list[str],
            word: str, team: str | None = None) -> set:
    """Narrow a shared name by what the question states: the season, a team and a position word.

    Nothing is inferred: not the stat's usual position, not the other player in a
    compare, not who qualified. If more than one player is left, the caller lists them.
    """
    s = ctx.seasons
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
        sub = s[s["player_id"].isin(ids) & (s["group"] == group)]
        if season is not None:
            sub = sub[sub["season"] == season]
        if not sub.empty:
            ids, steps = set(sub["player_id"]), steps + [f"at {group}, as asked"]
    if len(ids) == 1 and steps:
        pid = next(iter(ids))
        notes.append(f"'{word}' → {ctx.latest.at[pid, 'player_name']} (the only one {', '.join(steps)})")
    return ids


def _label(pid: str, ctx: Context, row: pd.Series | None = None) -> str:
    r = ctx.latest.loc[pid] if row is None else row
    return f"{r['player_name']} · {r['position']} · {r['last_team_then']} {r['season']}"


def _unsupported(reason: str, notes: list[str] | None = None) -> Answer:
    return Answer("unsupported", interpretation=notes or [], headline=reason)


def parse(question: str, ctx: Context) -> Answer:
    a = _parse(question, ctx)
    # each listed player also gets the question back with the full name in place of the
    # shared one, unless the full name is shared too
    word = a.links.get("word")
    if word:
        text = _words(question)
        for pid, _ in a.options:
            key = _name_key(ctx.latest.at[pid, "player_name"])
            if key != word and len(ctx.full[key]) == 1 and re.search(rf"\b{re.escape(word)}\b", text):
                a.followups[pid] = re.sub(rf"\b{re.escape(word)}\b", key, text, count=1)
    return a


def _words(question: str) -> str:
    return re.sub(r"\s+", " ", normalize(question).replace("-", " ")).strip()


def _parse(question: str, ctx: Context) -> Answer:
    if not question or not question.strip():
        return _unsupported("Ask a question, for example one of these.")
    if len(question) > MAX_LEN:
        return _unsupported(f"That's longer than {MAX_LEN} characters; try a short question.")
    text = _words(question)
    if not re.search(r"[a-z]", text):
        return _unsupported("I couldn't find any words to work with.")
    text = re.sub(r"\btop ten\b", "top 10", text)
    notes: list[str] = []
    season, err, dated = _find_season(text, ctx, notes)

    # --- games: a Super Bowl, or two teams ------------------------------------------
    for word in sorted(GAME_RANKINGS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(word)}\b", text):
            return _unsupported(f"Games aren't ranked in search, so '{word}' has no answer here. Name two teams "
                                "and a season to list their games; each game's page shows its win probability.")
    out = [w for w in sorted(OUT_OF_SCOPE, key=len, reverse=True) if re.search(rf"\b{re.escape(w)}\b", text)]
    if out == ["super bowl"]:
        _, rest = _take(dated, FILLER | GAME_FILLER | {"super bowl"}, ctx)
        if not rest.strip():
            return _unsupported(err, notes) if err else _super_bowl(season, ctx, notes)
    award = _award(dated, season, err, ctx, notes) if set(out) <= {"odds"} else None
    if award:
        return award
    team_notes: list[str] = []
    codes, rest = _take_teams(dated, ctx, team_notes)
    parts = VS.split(rest)
    players = len(parts) > 1 and all(_player_mentions(p, ctx)[0] for p in parts)  # "eagles brown vs bengals chase"
    if len(codes) > 1 and set(out) <= PLAYOFFS and not players:
        if err:
            return _unsupported(err, notes)
        _, rest = _take(rest, FILLER | GAME_FILLER | PLAYOFFS, ctx)
        if len(codes) > 2 or rest.strip():
            extra = " ".join(rest.split())
            return _unsupported("With two teams, search lists the games between them in a season, for example "
                                "'bills vs chiefs 2021'. Stats against one opponent aren't available"
                                + (f"; I couldn't use '{extra}'." if extra else "."), notes)
        return _team_games(codes, season, bool(out), ctx, notes + team_notes)

    if out:
        return _unsupported(
            f"'{out[0]}' is outside what this warehouse holds: regular-season offensive stats for "
            "QBs, RBs, WRs and TEs, team offence and defence EPA, and model estimates."
            + (" For one game, ask 'super bowl 2016' (the season, not the calendar year)."
               if out[0] == "super bowl" else ""))

    if re.search(r"\bsacks?\b", text) and not re.search(r"\bsacks taken\b", text):
        return _unsupported("Defensive stats aren't loaded, so there are no sacks by defenders. For "
                            "sacks a quarterback took, ask 'most sacks taken 2024'.")
    if err:
        return _unsupported(err, notes)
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
    group = None
    pos_word, text = _find_phrase(text, POSITIONS, notes, fuzzy=False)
    if pos_word:
        group = POSITIONS[pos_word]
    per_game = PER_GAME_WORDS.search(text)
    if per_game:
        text = (text[:per_game.start()] + " " + text[per_game.end():]).strip()
    stat_word, text = _find_phrase(text, STATS, notes, fuzzy=topic is None)
    stat = STATS[stat_word] if stat_word else None
    if topic:
        return _answer_topic(topic, text, season, series, many, group, bool(per_game), stat, n, ctx, notes)
    if per_game:
        if stat is None:
            return _unsupported("Say which stat to show per game, e.g. 'passing yards per game 2024'.", notes)
        col, label, _, sgroup = stat
        if col not in PER_GAME:
            return _unsupported(f"'{label}' is already a rate, so it can't be shown per game. Ask for "
                                f"'{label}' on its own.", notes)
        stat = (f"{col}_pg", f"{label} per game", PER_GAME[col], sgroup)
        notes.append("per game = season total ÷ games played")
    # read beside the team names, so "washington football team" keeps its last word
    side_word, _ = _find_phrase(_take(text, ctx.team_words, ctx)[1], TEAM_SIDES, notes, fuzzy=False)
    if side_word:
        text = re.sub(rf"\b{side_word}\b(?!.*\b{side_word}\b)", " ", text)  # the last one
    toks = set(text.split())
    down = bool(toks & DOWN)
    up = bool(toks & UP)

    # --- compare: "A vs B" -------------------------------------------------------
    parts = VS.split(text)
    if codes and (len(parts) >= 2 or "against" in toks):
        sides = [_take(p, ctx.team_words, ctx)[1] for p in parts]
        if len(parts) < 2 or not all(_player_mentions(p, ctx)[0] for p in sides):
            return _unsupported("Stats against one opponent aren't available. Name two players to compare, or two "
                                "teams to list their games.", notes)
    if len(parts) >= 2:
        if len(parts) > 4:
            return _unsupported("Compare at most four players at a time.", notes)
        sides, unused = [], []
        for p in parts:
            on, p = _take_teams(p, ctx, notes)
            mentions, extra = _player_mentions(p, ctx)
            if not mentions or not mentions[0][1]:
                return _unknown_name(mentions[0][0] if mentions else p, ctx, notes)
            sides.append((*mentions[0], on[0] if on else None))
            unused += [w for w, _ in mentions[1:]] + extra
        _note_unused(unused, notes)
        return _compare(sides, season, group, stat, ctx, notes)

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
        return _team_rank(TEAM_SIDES[side_word], down, season, n, ctx, notes)
    mentions, leftover = _player_mentions(rest, ctx)
    if team and not mentions:
        if stat and stat[0] not in ("total_epa", "epa_per_play"):
            leftover = [stat_word, *leftover]
        _note_unused(leftover, notes)
        return _team_season(team, season, ctx, notes)

    # --- players ----------------------------------------------------------------------
    if mentions:
        word, ids = mentions[0]
        if not ids:
            return _unknown_name(word, ctx, notes)
        ids = _narrow(ids, ctx, season, group, notes, word, team)
        if len(ids) > 1:
            return _ambiguous(word, ids, ctx, notes, season)
        pid = next(iter(ids))
        if len(mentions) > 1:
            return _unsupported("That names " + " and ".join(f"'{w}'" for w, _ in mentions) + ". To compare players, "
                                "put 'vs' between them.", notes)
        _note_unused(leftover, notes)
        if series:
            return _player_seasons(pid, stat, ctx, notes)
        _note_other_team(pid, team, season, ctx, notes)
        return _player_season(pid, season, stat, ctx, notes)
    if stat is None and group and up and not leftover and not per_game:
        # "best quarterback" names no stat; the site's own measure of a season stands in, and says so
        stat = STATS["total epa"]
        notes.append(f"no stat named: 'best {pos_word}' read as most total EPA, a season's points added; "
                     f"ask for 'EPA per {SPLIT_UNITS[{'QB': 'passing', 'RB': 'rushing'}.get(group, 'receiving')][0]}' to rank by play")
    if stat and (up or down or not leftover):
        if many:
            return _unsupported(ONE_SEASON, notes)
        _note_unused(leftover, notes)
        return _leaders(stat, season, group, n, down, ctx, notes)
    if leftover:
        return _unknown_name(" ".join(leftover), ctx, notes)
    return _unsupported("I couldn't tell what to look up.", notes)


ONE_SEASON = ("Rankings cover one season at a time, not several added together. Name a season, for example "
              "'most passing yards 2013', or a player with 'by season'.")


def _award(text, season, err, ctx, notes) -> Answer | None:
    """An award question points to Award Races. No estimate is quoted here, and no winner: the site
    holds neither past winners nor a race other than this season's."""
    phrases, rest = _take(text, AWARDS, ctx)
    if not phrases:
        return None
    if re.search(r"\bdefensive\b", rest):
        return _unsupported("Award Races covers offensive awards only: MVP, Offensive Player and Offensive Rookie of the Year.", notes)
    if err:
        return _unsupported(err, notes)
    award = AWARDS[phrases[0]]
    name = AWARD_NAMES[award]
    _, rest = _take(rest, FILLER | GAME_FILLER | AWARD_FILLER, ctx)
    _note_unused(rest.split(), notes)
    current = ctx.current_season
    notes.insert(0, f"Award race · {name} · {season or current}")
    if season and season != current:
        head = f"The {season} {name} isn't something search can answer: past winners aren't held here. Award Races covers {current}."
    else:
        head = f"Award Races has a model's estimate for every {current} {name} candidate. The winner is only announced after the season."
    return Answer("award", interpretation=notes, headline=head, links={"award": award})


def _note_unused(words: list[str], notes: list[str]) -> None:
    if words:
        notes.append("not used: " + ", ".join(f"'{w}'" for w in words))


def _note_other_team(pid, team, season, ctx, notes) -> None:
    """The question put a player on a team that season's rows don't show."""
    rows = ctx.seasons[(ctx.seasons["player_id"] == pid) & (ctx.seasons["season"] == season)]
    if team and not rows.empty and not _on_team(rows, team).any():
        notes.append(f"{ctx.latest.at[pid, 'player_name']} has no {season} games for the {ctx.teams.at[team, 'team_name']}")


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
    down = bool(re.search(r"\b(?:shortest|shallowest)\b", text)) or bool(set(text.split()) & DOWN)
    up = bool(re.search(r"\b(?:deepest|biggest)\b", text)) or bool(set(text.split()) & UP)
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
    ids = _narrow(ids, ctx, season, group, notes, word, team)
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


# --- answers ------------------------------------------------------------------------

def _unknown_name(words: str, ctx: Context, notes: list[str]) -> Answer:
    words = normalize(words)
    close = difflib.get_close_matches(_name_key(words), list(ctx.full), n=4, cutoff=0.75)
    lasts = difflib.get_close_matches(words.split()[-1] if words.split() else "", list(ctx.last), n=2, cutoff=0.8)
    pids = [pid for key in close for pid in sorted(ctx.full[key])]
    for w in lasts:
        recent = ctx.latest.loc[list(ctx.last[w])].sort_values(["season", "plays"], ascending=False)
        pids += list(recent.index[:3])
    opts = [(pid, _label(pid, ctx)) for pid in dict.fromkeys(pids)]
    if opts:
        notes.insert(0, f"Player lookup · '{words}' · no exact match")
        return Answer("unknown_name", interpretation=notes,
                      headline=f"No player matches '{words}'. Did you mean one of these?", options=opts[:5],
                      links={"word": words})
    return _unsupported(f"I couldn't match '{words}' to a player, team or stat.", notes)


def _ambiguous(word: str, ids: set, ctx: Context, notes: list[str], season: int | None = None) -> Answer:
    # the stated season's rows label and order the options; otherwise each player's latest
    rows = ctx.latest.loc[list(ids)]
    if season is not None:
        s = ctx.seasons[(ctx.seasons["season"] == season) & ctx.seasons["player_id"].isin(ids)]
        if set(s["player_id"]) == ids:
            rows = s.set_index("player_id")
    rows = rows.assign(pid=rows.index).sort_values(["season", "plays", "pid"], ascending=[False, False, True])
    opts = [(pid, _label(pid, ctx, r)) for pid, r in rows.iterrows()]
    notes.insert(0, f"Player lookup · '{word}' · more than one player fits")
    more = len(opts) - MAX_OPTIONS
    return Answer("ambiguous", interpretation=notes,
                  headline=f"'{word}' matches {len(opts)} players. Which one?"
                  + (f" The {MAX_OPTIONS} {'with the most plays' if season else 'most recent'} are listed; {more} more "
                     f"match, so add a first name, team{'' if season else ', season'} or position." if more > 0 else ""),
                  options=opts[:MAX_OPTIONS], links={"word": word})


def _season_or_current(season, ctx, notes):
    if season is None:
        notes.append(f"no season given: using {ctx.current_season}")
        return ctx.current_season
    return season


def _so_far(season, ctx):
    return f" (through week {ctx.current_week})" if season == ctx.current_season else ""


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
        head = (f"{first['player_name']} had the fewest {label} among qualified {who} in {season}"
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


def _qty(text: str, label: str) -> str:
    """A formatted count and its label, singular when the count reads exactly 1."""
    if text in ("1", "-1"):
        label = " ".join(SINGULAR.get(w, w) for w in label.split())
    return f"{text} {label}"


def _player_season(pid, season, stat, ctx, notes) -> Answer:
    d = ctx.seasons[ctx.seasons["player_id"] == pid]
    name = ctx.latest.at[pid, "player_name"]
    if season is None:
        season = int(d["season"].max())
        notes.append(f"no season given: using {name}'s latest, {season}")
    row = d[d["season"] == season]
    if row.empty:
        return Answer("player_season", interpretation=notes,
                      headline=f"{name} has no regular-season games in {season}.",
                      links={"player": pid})
    r = row.iloc[0]
    group = r["group"]
    if stat:
        col, label, fmt, _ = stat
        notes.insert(0, f"Player season · {name} · {label} · {season}")
        head = f"{name} in {season}{_so_far(season, ctx)}: {_qty(format(r[col], fmt), label)} in {_qty(str(int(r['games'])), 'games')}."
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
    col, label, fmt, _ = stat or STATS["total epa"]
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


def _team_rank(side, down, season, n, ctx, notes) -> Answer:
    season = _season_or_current(season, ctx, notes)
    t = ctx.team_seasons[ctx.team_seasons["season"] == season].copy()
    col, label = {"off": ("off_epa_play", "offence"), "def": ("def_epa_play", "defence"),
                  "net": ("net_epa_play", "team (net EPA per play)")}[side]
    # best first means highest EPA per play, except for defence, which is EPA allowed
    ascending = (not down) if side == "def" else down
    t = t.sort_values(col, ascending=ascending)
    notes.insert(0, f"Team ranking · {label} · {season} regular season · {'worst' if down else 'best'} first"
                    + (" · defence = EPA per play allowed (lower is better)" if side == "def" else ""))
    if t.empty:
        return Answer("team_rank", interpretation=notes, headline=f"No team games in {season}.")
    first = t.iloc[0]
    def called(code):
        return _name_then(code, season) or ctx.teams.at[code, "team_name"]
    name = called(first["team"])
    word = "worst" if down else "best"
    unit = "EPA per play allowed" if side == "def" else "EPA per play"
    head = (f"The {name} had the {word} {label.split(' (')[0]} in {season}{_so_far(season, ctx)}: "
            f"{first[col]:+.3f} {unit}.")
    t["name"] = [called(c) for c in t["team"]]
    t = t.set_index("team", drop=False)
    notes.append(f"{len(t)} teams")
    if any(_name_then(c, season) for c in t.index[:n]):
        notes.append(f"franchises are shown by their {season} names")
    return Answer("team_rank", interpretation=notes, headline=head, table=t.head(n),
                  columns=[("name", "Team", ""), ("off_epa_play", "Off EPA/play", "+.3f"),
                           ("def_epa_play", "Def EPA/play allowed", "+.3f"), ("net_epa_play", "Net", "+.3f")],
                  links={"season": season}, ranked=(t, col, ascending))


def _team_season(code, season, ctx, notes) -> Answer:
    season = _season_or_current(season, ctx, notes)
    name = ctx.teams.at[code, "team_name"]
    t = ctx.team_seasons[(ctx.team_seasons["season"] == season) & (ctx.team_seasons["team"] == code)]
    notes.insert(0, f"Team season · {name} · {season} regular season")
    if t.empty:
        return Answer("team_season", interpretation=notes, headline=f"No games for the {name} in {season}.")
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
                    "date": f"{pd.Timestamp(r.gameday):%Y-%m-%d}",
                    # a Super Bowl's home team is only a designation
                    "matchup": f"{nick[r.away_team]} {'vs' if r.game_type == 'SB' else 'at'} {nick[r.home_team]}",
                    "score": f"{int(r.away_score)}–{int(r.home_score)}",
                    "result": winner + (" (OT)" if r.overtime else "")})
    return pd.DataFrame(out).set_index("game_id")


GAME_COLUMNS = [("stage", "Game", ""), ("date", "Date", ""), ("matchup", "Matchup", ""), ("score", "Score", ""),
                ("result", "Result", "")]


def _team_games(codes, season, playoffs, ctx, notes) -> Answer:
    a, b = codes
    names = [ctx.teams.at[c, "team_name"] for c in codes]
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
    if season > ctx.first_season:
        notes.append(f"the one played in early {season} belongs to the {season - 1} season")
    sides = sorted([(r["home_score"], r["home_team"]), (r["away_score"], r["away_team"])], reverse=True)
    codes = [c for _, c in sides]
    _note_names_then(codes, season, ctx, notes)
    head = (f"Super Bowl of the {season} season, played {day:%Y-%m-%d}: "
            + ", ".join(f"{ctx.teams.at[c, 'team_name']} {int(score)}" for score, c in sides)
            + (" after overtime." if r["overtime"] else "."))
    return Answer("games", interpretation=notes, headline=head, table=_game_table(g, ctx), columns=GAME_COLUMNS,
                  links={"teams": codes, "season": season, "game": r["game_id"]})
