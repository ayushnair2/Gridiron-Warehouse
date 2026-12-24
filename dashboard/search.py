"""Plain-question search, rule-based, over data the app has already loaded.

A question is parsed into one of a fixed set of query types and answered with pandas
from the cached season and team tables. No SQL is built from user text; nothing here
runs a query at all.

Never guess: a name resolves only by exact full name, or by a last name that leaves one
player after narrowing by the stated season, the position in play, and qualification
(each narrowing is reported). Otherwise the options are listed. Misspelled names get
"did you mean", not an answer. Stat phrases are a closed vocabulary, so a near-miss
there ("pasing yards") is corrected and the correction shown.
"""

import difflib
import re
from dataclasses import dataclass, field

import pandas as pd

import metrics

MAX_LEN = 160
EXAMPLES = ["most passing yards 2024", "Lamar Jackson EPA by season", "Allen vs Mahomes 2025",
            "best offense 2023", "top 5 rushing tds 2022", "Puka Nacua 2025", "worst defense 2024",
            "chiefs 2024"]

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
    "epa per dropback": ("epa_per_dropback", "EPA per dropback", ".3f", "QB"),
    "rushing yards": ("rushing_yards", "rushing yards", ",.0f", None),
    "rush yards": ("rushing_yards", "rushing yards", ",.0f", None),
    "rushing touchdowns": ("rushing_tds", "rushing TDs", ".0f", None),
    "rushing tds": ("rushing_tds", "rushing TDs", ".0f", None),
    "rush tds": ("rushing_tds", "rushing TDs", ".0f", None),
    "carries": ("carries", "carries", ".0f", None),
    "yards per carry": ("yards_per_carry", "yards per carry", ".2f", "RB"),
    "epa per carry": ("rush_epa_per_carry", "EPA per carry", ".3f", "RB"),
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
    "epa per target": ("rec_epa_per_target", "EPA per target", ".3f", None),
    "epa per play": ("epa_per_play", "EPA per play", ".3f", None),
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
          "many", "much"} | UP | DOWN
SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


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
                                    # team_rank | team_season | ambiguous | unknown_name | unsupported
    interpretation: list[str] = field(default_factory=list)
    headline: str = ""
    table: pd.DataFrame | None = None
    columns: list[tuple[str, str, str]] = field(default_factory=list)  # (key, label, fmt)
    chart: dict | None = None        # {"x":..., "y":..., "kind": "bar"} for the view to draw
    options: list[tuple[str, str]] = field(default_factory=list)       # (player_id or team, label)
    suggestions: list[str] = field(default_factory=list)
    links: dict = field(default_factory=dict)


class Context:
    """Lookups built once from the loaded tables."""

    def __init__(self, seasons: pd.DataFrame, teams: pd.DataFrame, team_seasons: pd.DataFrame,
                 current: tuple[int, int]):
        seasons = seasons.copy()
        for col in PER_GAME:
            seasons[f"{col}_pg"] = seasons[col] / seasons["games"].where(seasons["games"] > 0)
        self.seasons = seasons
        self.teams = teams
        self.team_seasons = team_seasons
        self.current_season, self.current_week = current
        self.first_season = int(seasons["season"].min()) if not seasons.empty else current[0]
        latest = seasons.sort_values("season").groupby("player_id").tail(1).set_index("player_id")
        self.latest = latest
        self.full: dict[str, set] = {}
        self.last: dict[str, set] = {}
        for pid, name in latest["player_name"].items():
            key = _name_key(name)
            self.full.setdefault(key, set()).add(pid)
            toks = key.split()
            if len(toks) >= 2:
                self.last.setdefault(toks[-1], set()).add(pid)
                if len(toks) >= 3:
                    self.last.setdefault(" ".join(toks[-2:]), set()).add(pid)
        self.team_words: dict[str, str] = {}
        for code, r in teams.iterrows():
            self.team_words[normalize(r["team_nick"])] = code
            self.team_words[normalize(r["team_name"])] = code
            # codes that are also common words need the team's name instead
            if code.lower() not in {"no", "la", "ne", "lv"}:
                self.team_words[code.lower()] = code


def _find_season(text: str, ctx: Context, notes: list[str]) -> tuple[int | None, str | None, str]:
    """(season, error, text without the season words)."""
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
    return None, None, text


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
                if any(w in FILLER for w in words):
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


def _narrow(ids: set, ctx: Context, season: int | None, group: str | None, notes: list[str],
            word: str) -> set:
    """Narrow a shared name by what the question states: the season and a position word.

    Nothing is inferred: not the stat's usual position, not the other player in a
    compare, not who qualified. If more than one player is left, the caller lists them.
    """
    s = ctx.seasons
    steps = []
    if len(ids) > 1 and season is not None:
        played = set(s.loc[(s["season"] == season) & s["player_id"].isin(ids), "player_id"])
        if played:
            ids, steps = played, steps + [f"with {season} games"]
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


def _label(pid: str, ctx: Context) -> str:
    r = ctx.latest.loc[pid]
    return f"{r['player_name']} · {r['position']} · {r['last_team']} {r['season']}"


def _unsupported(reason: str, notes: list[str] | None = None) -> Answer:
    return Answer("unsupported", interpretation=notes or [], headline=reason, suggestions=EXAMPLES[:5])


def parse(question: str, ctx: Context) -> Answer:
    if not question or not question.strip():
        return _unsupported("Ask a question, for example one of these.")
    if len(question) > MAX_LEN:
        return _unsupported(f"That's longer than {MAX_LEN} characters; try a short question.")
    text = normalize(question)
    if not re.search(r"[a-z]", text):
        return _unsupported("I couldn't find any words to work with.")
    notes: list[str] = []
    for word in sorted(OUT_OF_SCOPE, key=len, reverse=True):
        if re.search(rf"\b{re.escape(word)}\b", text):
            return _unsupported(
                f"'{word}' is outside what this warehouse holds: regular-season offensive stats for "
                "QBs, RBs, WRs and TEs, team offence and defence EPA, and model estimates.")

    if re.search(r"\bsacks?\b", text) and not re.search(r"\bsacks taken\b", text):
        return _unsupported("Defensive stats aren't loaded, so there are no sacks by defenders. For "
                            "sacks a quarterback took, ask 'most sacks taken 2024'.")
    season, err, text = _find_season(text, ctx, notes)
    if err:
        return _unsupported(err, notes)
    m = re.search(r"\btop (\d{1,2})\b", text)
    n = min(max(int(m.group(1)), 1), 25) if m else 10
    if m:
        text = (text[:m.start()] + " top " + text[m.end():]).strip()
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
    stat_word, text = _find_phrase(text, STATS, notes)
    stat = STATS[stat_word] if stat_word else None
    if per_game:
        if stat is None:
            return _unsupported("Say which stat to show per game, e.g. 'passing yards per game 2024'.", notes)
        col, label, _, sgroup = stat
        if col not in PER_GAME:
            return _unsupported(f"'{label}' is already a rate, so it can't be shown per game. Ask for "
                                f"'{label}' on its own.", notes)
        stat = (f"{col}_pg", f"{label} per game", PER_GAME[col], sgroup)
        notes.append("per game = season total ÷ games played")
    side_word, text = _find_phrase(text, TEAM_SIDES, notes, fuzzy=False)
    toks = set(text.split())
    down = bool(toks & DOWN)
    up = bool(toks & UP)

    # --- compare: "A vs B" -------------------------------------------------------
    parts = VS.split(text)
    if len(parts) >= 2:
        if len(parts) > 4:
            return _unsupported("Compare at most four players at a time.", notes)
        sides = []
        for p in parts:
            mentions, _ = _player_mentions(p, ctx)
            if not mentions or not mentions[0][1]:
                return _unknown_name(mentions[0][0] if mentions else p, ctx, notes)
            sides.append(mentions[0])
        return _compare(sides, season, group, stat, ctx, notes)

    # --- team questions ------------------------------------------------------------
    team_code, rest = _find_phrase(text, ctx.team_words, notes, fuzzy=False)
    named, _ = _player_mentions(text, ctx)
    if side_word and not team_code and not named:
        if stat_word:
            return _unsupported("Team questions cover offence and defence EPA per play; ask for "
                                "'best offense 2023' or a team name with a season.", notes)
        return _team_rank(TEAM_SIDES[side_word], down, season, n, ctx, notes)
    if team_code:
        mentions, _ = _player_mentions(rest, ctx)
        if not mentions:
            return _team_season(ctx.team_words[team_code], season, ctx, notes)
        text = rest

    # --- players ----------------------------------------------------------------------
    mentions, leftover = _player_mentions(text, ctx)
    if mentions:
        word, ids = mentions[0]
        if not ids:
            return _unknown_name(word, ctx, notes)
        ids = _narrow(ids, ctx, season, group, notes, word)
        if len(ids) > 1:
            return _ambiguous(word, ids, ctx, notes)
        pid = next(iter(ids))
        if series:
            return _player_seasons(pid, stat, ctx, notes)
        return _player_season(pid, season, stat, ctx, notes)
    if stat and (up or down or not leftover):
        return _leaders(stat, season, group, n, down, ctx, notes)
    if leftover:
        return _unknown_name(" ".join(leftover), ctx, notes)
    return _unsupported("I couldn't tell what to look up.", notes)


# --- answers ------------------------------------------------------------------------

def _unknown_name(words: str, ctx: Context, notes: list[str]) -> Answer:
    words = normalize(words)
    close = difflib.get_close_matches(_name_key(words), list(ctx.full), n=4, cutoff=0.75)
    lasts = difflib.get_close_matches(words.split()[-1] if words.split() else "", list(ctx.last), n=2, cutoff=0.8)
    for w in lasts:
        close += [k for k in ctx.full if k.endswith(" " + w)][:3]
    opts = []
    for key in dict.fromkeys(close):
        for pid in sorted(ctx.full[key]):
            opts.append((pid, _label(pid, ctx)))
    if opts:
        notes.insert(0, f"Player lookup · '{words}' · no exact match")
        return Answer("unknown_name", interpretation=notes,
                      headline=f"No player matches '{words}'. Did you mean one of these?", options=opts[:5])
    return _unsupported(f"I couldn't match '{words}' to a player, team or stat.", notes)


def _ambiguous(word: str, ids: set, ctx: Context, notes: list[str]) -> Answer:
    opts = sorted(((pid, _label(pid, ctx)) for pid in ids),
                  key=lambda o: -int(ctx.latest.at[o[0], "season"]))
    notes.insert(0, f"Player lookup · '{word}' · more than one player fits")
    return Answer("ambiguous", interpretation=notes,
                  headline=f"'{word}' matches {len(opts)} players. Which one?", options=opts[:12])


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
                  columns=[("player_name", "Player", ""), ("teams", "Team", ""), ("games", "G", ".0f"),
                           (col, label.capitalize(), fmt)],
                  chart={"kind": "bar", "x": col, "y": "player_name", "title": label},
                  links={"season": season})


def _player_seasons(pid, stat, ctx, notes) -> Answer:
    col, label, fmt, _ = stat or STATS["total epa"]
    d = ctx.seasons[ctx.seasons["player_id"] == pid].sort_values("season").set_index("season", drop=False)
    name = ctx.latest.at[pid, "player_name"]
    notes.insert(0, f"By season · {name} · {label} · regular season")
    best = d[col].idxmax() if d[col].notna().any() else None
    head = (f"{name}'s {label} by season: best was {best} with {format(d.at[best, col], fmt)}"
            f"{_so_far(int(d['season'].max()), ctx) if best == d['season'].max() else ''}."
            if best is not None else f"No {label} for {name}.")
    return Answer("player_seasons", interpretation=notes, headline=head, table=d,
                  columns=[("season", "Season", "d"), ("teams", "Team", ""), ("games", "G", ".0f"),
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
        bits = {"QB": [("passing_yards", "pass yards", ",.0f"), ("passing_tds", "pass TD", ".0f"),
                       ("interceptions", "INT", ".0f")],
                "RB": [("rushing_yards", "rush yards", ",.0f"), ("rushing_tds", "rush TD", ".0f"),
                       ("receiving_yards", "rec yards", ",.0f")]}.get(
            group, [("receptions", "receptions", ".0f"), ("receiving_yards", "rec yards", ",.0f"),
                    ("receiving_tds", "rec TD", ".0f")])
        head = (f"{name} in {season}{_so_far(season, ctx)}: "
                + ", ".join(_qty(format(r[c], f), lab) for c, lab, f in bits)
                + f", {r['total_epa']:.1f} total EPA in {_qty(str(int(r['games'])), 'games')}.")
    keys = metrics.POSITION_METRICS.get(group, ["total_epa", "epa_per_play"])
    table = pd.DataFrame({"stat": [metrics.METRICS[k].label for k in keys],
                          "value": [metrics.METRICS[k].fmt_value(r[k]) for k in keys]})
    return Answer("player_season", interpretation=notes, headline=head, table=table,
                  columns=[("stat", "Stat", ""), ("value", "Value", "")],
                  links={"player": pid, "season": season})


def _compare(sides, season, group, stat, ctx, notes) -> Answer:
    s = ctx.seasons
    narrowed = [(word, _narrow(ids, ctx, season, group, notes, word)) for word, ids in sides]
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
                return _ambiguous(word, ids, ctx, notes)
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
    name = ctx.teams.at[first["team"], "team_name"]
    word = "worst" if down else "best"
    unit = "EPA per play allowed" if side == "def" else "EPA per play"
    head = (f"The {name} had the {word} {label.split(' (')[0]} in {season}{_so_far(season, ctx)}: "
            f"{first[col]:+.3f} {unit}.")
    t["name"] = [ctx.teams.at[c, "team_name"] for c in t["team"]]
    t = t.set_index("team", drop=False)
    return Answer("team_rank", interpretation=notes, headline=head, table=t.head(n),
                  columns=[("name", "Team", ""), ("off_epa_play", "Off EPA/play", ".3f"),
                           ("def_epa_play", "Def EPA/play allowed", ".3f"), ("net_epa_play", "Net", "+.3f")],
                  links={"season": season})


def _team_season(code, season, ctx, notes) -> Answer:
    season = _season_or_current(season, ctx, notes)
    name = ctx.teams.at[code, "team_name"]
    t = ctx.team_seasons[(ctx.team_seasons["season"] == season) & (ctx.team_seasons["team"] == code)]
    notes.insert(0, f"Team season · {name} · {season} regular season")
    if t.empty:
        return Answer("team_season", interpretation=notes, headline=f"No games for the {name} in {season}.")
    r = t.iloc[0]
    n_teams = int((ctx.team_seasons["season"] == season).sum())
    head = (f"The {name} in {season}{_so_far(season, ctx)}: offence {r['off_epa_play']:+.3f} EPA per play "
            f"({int(r['off_rank'])} of {n_teams}), defence {r['def_epa_play']:+.3f} allowed "
            f"({int(r['def_rank'])} of {n_teams}).")
    table = pd.DataFrame({"stat": ["Offence EPA/play", "Defence EPA/play allowed", "Net EPA/play", "Games"],
                          "value": [f"{r['off_epa_play']:.3f}", f"{r['def_epa_play']:.3f}",
                                    f"{r['net_epa_play']:+.3f}", f"{int(r['games'])}"]})
    return Answer("team_season", interpretation=notes, headline=head, table=table,
                  columns=[("stat", "Stat", ""), ("value", "Value", "")],
                  links={"team": code, "season": season})
