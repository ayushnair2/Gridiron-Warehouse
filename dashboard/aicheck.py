"""Does the AI's form say what the question says?

One rule: **every word of the question has to be accounted for, and the form may hold nothing more.** check() takes the
question apart one kind of phrase at a time (player, playoffs, team, seasons, numbers, position) and holds the form to each.
What is left has to be a word for a stat the form uses, or a word that changes nothing ("who", "piled up"). Anything else
("at home", "rookie", "mahomes") is a condition the form lost, so the reading is refused and the word is named.

So a question in words nobody listed here is refused even when the model understood it. That is the price of never
answering a different question. Pure Python, no network.
"""

import re
from dataclasses import dataclass

import finder
import search


@dataclass(frozen=True)
class Reading:
    query: finder.Query | None = None
    limit: int = 10
    player: str = ""            # as typed
    missing: str = ""           # why there is no query: a key of ai.MISSING
    left_out: tuple[str, ...] = ()


class Unusable(Exception):
    """The reply isn't a form, or isn't this question's."""


# word -> what it can mean, as a pattern on "table:stat". A word here has to fit a stat the form uses
_THROW = r"offence:(pass|compl|att|interc|sacks|yards_per_att)|passes_defended"
_CATCH = r"offence:(rec|catch|target|yards_per_(catch|target)|scrimmage)|defence:(interc|target)"
_RUN = r"offence:(rush|carr|yards_per_carry|scrimmage)"
MEANS = {w: pattern for words, pattern in {
    "pass passes passing passed threw throw throws thrown throwing": _THROW, "air": rf"{_THROW}|{_CATCH}",
    "rush rushed rushes rushing ran run runs running ground carry carries carried": _RUN,
    "receiving caught catch catches catching reception receptions grab grabs grabbed hauled snagged": _CATCH,
    "target targets targeted": r"target", "scrimmage": r"scrimmage", "yard yards yardage yds": r"yards|avg|long", "totaltds": r"total_tds|return_tds",
    "td tds touchdown touchdowns": r"tds", "score scores scored scoring": r"tds|points", "house": r"tds",
    "pick picks picked interception interceptions int ints intercepted": r"interc",
    "sack sacks": r":sacks", "sacked": r"offence:sacks", "taken took take": r"offence:sacks|return", "complete completed completion completions": r"compl",
    "attempt attempts attempted tries tried": r"att|carries", "percent percentage pct rate accuracy accurate": r"pct|rating",
    "average averages averaged averaging avg per": r"avg|per_|pct", "rating ratings": r"rating", "epa expected": r"epa",
    "play plays": r"per_play", "efficient efficiency": r"per_|pct|rating",
    "tackle tackles tackled stops": r"tackle", "forloss tfl tfls": r"for_loss", "solo": r"solo", "missed": r"missed",
    "qbhits": r"qb_hits", "pressure pressures": r"pressures", "snap snaps": r"snaps", "forced": r"forced|fair", "fumble fumbles": r"fumble",
    "recovery recoveries recovered": r"recover", "defended deflected deflections breakups breakup broken batted swatted": r"passes_defended",
    "allowed allow gave": r"allowed|per_target", "safety safeties": r"safeties", "point points": r"points", "extra pat pats": r"pat|points",
    "field goal goals fg fgs": r"fg_", "fg50": r"_50", "kick kicks kicked kicking": r"kicking:|kickoff",
    "make made makes": r"fg_|pat|rec|tackle|interc|sacks", "long longest": r"long", "gamewinning": r"winning",
    "punt punts punted punting": r"punt", "net": r"net", "inside20": r"inside_20", "touchback touchbacks": r"touchback", "fair": r"fair",
    "blocked": r"blocked", "kickoff kickoffs": r"kickoff", "return returns returned returning": r"return|defence:interception_yards|defensive_tds",
}.items() for w in words.split()}
# two or more words with one meaning, read before the single ones
PHRASES = [(r"(?:qb|quarterback) hits?", "qbhits"), (r"(?:qb|quarterback|passer|passing) ratings?", "rating"), (r"(?:through|in) the air", "air"),
           (r"on the ground", "ground"), (r"(?:from|yards from) (?:the line of )?scrimmage", "scrimmage"), (r"to the house", "house"), (r"(?:a|per) pop", "per"), (r"yards an? (?=(?:carry|catch|target|attempt|rush|reception)\b)", "yards per"),
           (r"(?:inside|within) (?:the )?20(?: yard line)?", "inside20"), (r"pick (?:6|six)(?:es)?", "pick tds"), (r"picked off", "picked"),
           (r"for (?:a )?loss(?:es)?", "forloss"), (r"extra points?", "pat"), (r"total (?:tds?|touchdowns?)", "totaltds"), (r"(?:end zone|endzone)", "tds"), (r"gave up|given up", "allowed"), (r"points added", "expected"),
           (r"game (?:winning|winners?)", "gamewinning"), (r"broke(?:n)? up", "broken"), (r"hauls? in", "hauled")]

NEUTRAL = frozenset((" ".join(search.FILLER | search.SMALL_TALK) + """
    nfl football stat stats player players guy guys man men anybody anyone somebody someone people which whose whoever that those these there
    ever all time alltime history whole entire overall total totals combined together altogether single just only even
    i im we us my our if so as up with within through thru out off into where when but w than much how's vs times time ones each other another went go goes gone going get gets getting got gotten been being be
    put puts posted post had having has hit hits rack racked racks racking pile piled piles piling tally tallied compile compiled amass amassed
    record recorded records register registered notch notched manage managed log logged produce produced deliver delivered collect
    collected nailed booted drilled converted connected gain gained rolled rolling come came finish finished end ended hold holds holder own owns number numbers amount
    list rank ranked ranking rankings name names tell pull look looking wondering curious pls plz hey ok yo
    ball balls day days outing outings performance performances showing showings effort efforts stretch campaign campaigns
    while also same both any some lots ton tons big bigger biggest huge monster crazy insane great good well really very
    leading leader leaders league leagues passer passers""").split())
NEUTRAL -= {"than", "other", "another", "each", "every", "more", "over", "per", "min", "max", "last", "current", "worst", "fewest", "lowest", "least", "throw", "now", "right"} | set(MEANS)
DIRECTION = [(r"(?:fewest|lowest|(?<!at )least|smallest|bottom|shortest)", "low"), (r"worst", "worst"), (r"(?:best|top|finest)", "best"),
             (r"(?:most|highest|biggest|greatest|largest|more)", "high")]

# position word -> the values of `who` that hold it. cornerbacks and the like are only held in a wider group
POSITIONS = {**{p: {w} for p, w in search.POSITIONS.items()}, "receiver": {"WR", "ANY"}, "receivers": {"WR", "ANY"},
             **{p: {{"ALL": "DEF", "PR": "RET", "KR": "RET"}.get(g, g)} for p, g in search.SPECIALISTS.items()},
             **dict.fromkeys(["back", "backs", "halfback", "halfbacks", "tailback", "tailbacks"], {"RB"}),
             **dict.fromkeys(["rusher", "rushers", "runner", "runners"], {"RB", "ANY"}), **dict.fromkeys(["wideout", "wideouts"], {"WR"}),
             **dict.fromkeys(["signal caller", "signal callers", "passer", "passers"], {"QB"}),
             **dict.fromkeys(["d lineman", "d linemen", "interior lineman"], {"DL"}), **dict.fromkeys(["corner", "corners", "cb", "cbs", "secondary"], {"DB"}),
             **dict.fromkeys(["placekicker", "placekickers"], {"K"}), **dict.fromkeys(["edge rusher", "edge rushers", "pass rusher", "pass rushers"], {"DEF"}),
             **dict.fromkeys(["return man", "return men"], {"RET"})}
WIDER = search.FINER | {"edge rusher", "edge rushers", "pass rusher", "pass rushers", "secondary", "corner", "corners", "cb", "cbs", "interior lineman"}
IMPLIED = {"rusher": "rushing", "runner": "rushing", "passer": "passing", "receiver": "receiving"}  # "leading rushers" names the stat too
UNNAMED = {"QB", "ANY", "DEF", "K", "P", "RET"}  # what a question that names no position can be about

# words around a number: (pattern, which side, whether the number itself counts)
BEFORE = [(r"(?:no|not) (?:more|greater|higher|better) than|at most|(?:a )?max(?:imum)?(?: of)?|up to|(?:no|not) (?:over|above)", "lte", True),
          (r"(?:no|not) (?:less|fewer|lower|worse) than|at least|(?:a )?min(?:imum)?(?: of)?|(?:no|not) (?:under|below)", "gte", True),
          (r"more than|greater than|better than|higher than|over|above|beyond|exceed(?:ed|ing|s)?|topp(?:ed|ing)|tops|north of|upwards of", "gte", False),
          (r"less than|fewer than|lower than|worse than|under|below|south of", "lte", False)]
AFTER = [(r"or (?:more|better|higher|over|above|greater)|plus|and up", "gte"), (r"or (?:less|fewer|lower|worse|under|below)", "lte")]
STEPS = (0, 1, 0.5, 0.1, 0.01)  # "more than 300" is 301 or more; of a rate it may be 300.1
NONE = r"(?:no|zero|without|never|didnt|not)(?: (?:a|an|any|one|single|throwing|threw|thrown|throw|taking|making|missing|allowing|getting|had|have))*"
EVENT = r"(?:sack|pick|interception|int|touchdown|td|catch|reception|tackle|fumble|safety|field goal|punt|return|kick|pressure)"
PLAYOFFS = r"(?:the |a )?(?:playoffs?|post ?seasons?)"
BOTH = rf"(?:regular season and {PLAYOFFS}|{PLAYOFFS} and (?:the )?regular season|{PLAYOFFS} (?:included|too|combined)|(?:including|counting|plus|with) {PLAYOFFS})"
ROUNDS = r"super ?bowls?|wild ?card|divisional|championship games?|title games?"
SLANG = {"philly": "PHI", "vikes": "MIN", "skins": "WAS", "bolts": "LAC", "fins": "MIA"}
SHARED_CITIES = {"new york", "los angeles"}

_ONES = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
                                    "seventeen eighteen nineteen".split())} | {"dozen": 12}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2)}
_WORD = rf"(?:{'|'.join([*_ONES, *_TENS, 'hundred', 'thousand'])})"


def _digits(m: re.Match) -> str:
    """ "a hundred", "five hundred", "twenty five" as digits."""
    total = part = 0
    for w in m[0].split():
        if w == "hundred":
            part = (part or 1) * 100
        elif w == "thousand":
            total, part = total + (part or 1) * 1000, 0
        else:
            part += _ONES.get(w, 0) + _TENS.get(w, 0)
    return str(total + part)


def plain(question: str) -> str:
    """Lower case, with every number in digits ("1,000", "4k", "a hundred", "'07"), "12.5" as "12p5", and no punctuation."""
    t = question.lower().replace("’", "'")
    t = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", t, flags=re.ASCII)
    t = re.sub(r"\b((?:19|20)\d\d)\s*[-–—/]\s*((?:19|20)?\d\d)\b(\s+season\b)?", search._year_pair, t, flags=re.ASCII)
    t = re.sub(r"(?<![\d'])'(\d\d)\b", lambda m: ("20" if int(m[1]) < 50 else "19") + m[1], t, flags=re.ASCII)
    t = re.sub(r"\b(\d+(?:\.\d+)?)k\b", lambda m: f"{float(m[1]) * 1000:g}", t, flags=re.ASCII)
    t = re.sub(r"(?<=\d)\.(?=\d)", "p", t, flags=re.ASCII)
    for sign, words in ((">=", " at least "), ("≥", " at least "), ("<=", " at most "), ("≤", " at most "), (">", " over "), ("<", " under "),
                        ("+", " or more "), ("%", " percent ")):
        t = t.replace(sign, words)
    t = search.normalize(re.sub(r"'s\b", "", t)).replace("-", " ").replace("%", " ")
    t = re.sub(r"\bor more or more\b", "or more", re.sub(rf"\b(?:a )?{_WORD}(?: (?:and )?{_WORD})*\b", _digits, t))
    for words, number in ((r"double digits?", "10"), (r"triple digits?", "100"), (r"perfect(?= (?:\w+ )?rating)", "158p3")):
        t = re.sub(rf"\b{words}\b", number, t)
    return " ".join(t.split())


class Words:
    """The question, with phrases taken out as they are dealt with."""

    def __init__(self, text: str):
        self.text = text

    def take(self, pattern: str, put: str = " ") -> list[re.Match]:
        found = list(re.finditer(rf"\b(?:{pattern})\b", self.text))
        self.text = " ".join(re.sub(rf"\b(?:{pattern})\b", f" {put} ", self.text).split())
        return found


def _respell(text: str, ctx: search.Context) -> str:
    """The question with its slips put right, by the rules' own test: one letter off one word, and nobody's name."""
    def right(m):
        w = m[0]
        if w in MEANS or w in NEUTRAL or w in search._known_words() or w in ctx.name_words or w in ctx.team_vocabulary:
            return w
        near = search._one_edit([w]) & (NEUTRAL | set(MEANS) | search._known_words())
        return near.pop() if len(near) == 1 else w
    return re.sub(r"\b[a-z]{5,}\b", right, text)


def _any(words) -> str:
    return "|".join(sorted(map(re.escape, words), key=len, reverse=True))


def _player(w: Words, typed: str, ctx: search.Context) -> str:
    """Take the form's player out of the question. A nickname on either side stands for the name."""
    name = " ".join(search.normalize(typed).replace("-", " ").split())
    for nick, full in search.NICKNAMES.items():
        key = search._name_key(full)
        if key in ctx.everyone.full and key not in w.text:
            w.take(rf"(?:the )?{nick.removeprefix('the ')}s?", key)
            name = key if re.fullmatch(rf"(?:the )?{nick.removeprefix('the ')}s?", name) else name
    if name and not w.take(rf"{re.escape(name)}s?"):
        raise Unusable("a name nobody typed")
    return name


def _season_type(w: Words) -> str:
    if w.take(BOTH):
        return "ALL"
    w.take(r"in the regular season|regular season")
    if re.search(rf"\b(?:make|makes|made|making|reach|reached|reaching|miss|missed|missing)(?: it)?(?: to)? {PLAYOFFS}\b", w.text):
        raise Unusable("the playoffs are not the games asked about")
    return "POST" if w.take(rf"(?:in |during )?{PLAYOFFS}") else "REG"


def _teams(w: Words, ctx: search.Context) -> tuple[str, str]:
    """(team, opponent): the opponent is the one after "against"."""
    names = dict(ctx.team_words)
    for code, r in ctx.teams.iterrows():
        city = search.normalize(r["team_name"].removesuffix(r["team_nick"]))
        one = search.normalize(r["team_nick"]).removesuffix("s")
        names |= ({city: code} if city not in SHARED_CITIES else {}) | ({one: code} if one not in {"brown", "bill"} else {})
    names = {n: c for n, c in {**names, **SLANG}.items() if n and c in ctx.teams.index}
    against = w.take(rf"(?:against|versus|vs|v|facing|faced|beating) (?:the )?(?P<t>{_any(names)})")
    if re.search(rf"\b(?:on|at|in|over) (?:the )?(?:{_any(names)})\b", w.text):
        raise Unusable("for a team or against it")  # "sacks on the cowboys"
    own = w.take(rf"(?:(?:for|with|as) )?(?:the |a )?(?P<t>{_any(names)})")
    teams, opponents = {names[m["t"]] for m in own}, {names[m["t"]] for m in against}
    if len(teams) > 1 or len(opponents) > 1:
        raise Unusable("more than one team")
    return "".join(teams), "".join(opponents)


def _seasons(w: Words, now: int) -> set[tuple[int, int]]:
    """The spans the question can mean, (first, last). "After 2015" is 2016 on to most, and 2015 on to some."""
    start, year = finder.FIRST_SEASON, r"((?:19|20)\d\d)(?! (?:or more )?(?:\w+ )?(?:yards?|yds|yarders?)\b)"
    decade = lambda m: int(m[1]) if len(m[1]) == 4 else (1900 if m[1] == "90" else 2000) + int(m[1])  # noqa: E731
    kinds = [
        (rf"(?:from )?{year} (?:to|through|thru|until) {year}|between {year} and {year}",
         lambda m: {tuple(sorted(int(y) for y in m.groups() if y))}),
        (rf"(?:since|from|starting(?: in)?|beyond) (?:the )?{year}(?: on| onwards?)?|{year} (?:on|onwards?)", lambda m: {(int(m[1] or m[2]), now)}),
        (rf"after {year}", lambda m: {(int(m[1]) + 1, now), (int(m[1]), now)}),
        (rf"(?:before|until|till|through|thru|prior to|up to) {year}", lambda m: {(start, int(m[1]) - 1), (start, int(m[1]))}),
        (r"(?:the )?((?:19|20)\d0|[0129]0)s", lambda m: {(decade(m), decade(m) + 9)}),
        (r"this decade|the current decade", lambda m: {(now // 10 * 10, now)}), (r"last decade", lambda m: {(now // 10 * 10 - 10, now // 10 * 10 - 1)}),
        (r"this century|since the turn of the century", lambda m: {(2000, now)}), (r"since last (?:season|year)", lambda m: {(now - 1, now)}),
        (r"last (?:season|year)", lambda m: {(now - 1, now - 1)}),
        (r"(?:this|the current|current) (?:season|year)|so far|right now|currently", lambda m: {(now, now)}),
        # "the last five years" can start with this season or the one before it
        (r"(?:(?:over|during|within) )?(?:the )?(?:last|past|previous) (\d\d?) (?:seasons|years)", lambda m: {(now - int(m[1]) + a, now - b) for a, b in ((1, 0), (0, 0), (0, 1))}),
        (rf"(?:(?:in|during|of|for) )?(?:the )?{year}(?: (?:nfl )?(?:season|year))?", lambda m: {(int(m[1]), int(m[1]))})]
    found = [spans(m) for pattern, spans in kinds for m in w.take(pattern)]
    if len(found) > 1 and any(x != found[0] for x in found):
        raise Unusable("more than one span of seasons")
    return found[0] if found else {(start, now)}


@dataclass(frozen=True)
class Limit:
    op: str
    values: tuple[float, ...]
    needed: bool = True


def _limits(w: Words) -> list[Limit]:
    """The numbers in the question and what each allows, leaving "#0", "#1" where they stood."""
    stat = rf"(?:{_any(MEANS)})"
    w.take(rf"{NONE}(?= (?:\w+ )?{stat}\b)(?! (?:more|less|fewer|over|under|above|below)\b)", "0")
    w.take(rf"(?:with|and) an?(?= {EVENT}\b)", "and 1")  # "with a sack and a pick"
    w.take(rf"(?<!in )an?(?= {EVENT}\b)", "a1")  # "had a sack": at least one, or only a way of speaking
    w.text = re.sub(rf"\b(\d+(?:p\d+)?) ({stat}(?: {stat})?) ({'|'.join(p for p, _ in AFTER)})\b", r"\1 \3 \2", w.text)  # "95 percent or better"
    limits = []
    pattern = re.compile(rf"\b(?:(?P<before>{'|'.join(p for p, _, _ in BEFORE)}) )?(?:a )?(?:(?P<one>a1)|(?P<n>\d+(?:p\d+)?))"
                         rf"(?: (?P<after>{'|'.join(p for p, _ in AFTER)}))?\b")

    def read(m):
        if m["one"]:
            limits.append(Limit("gte", (1.0,), needed=False))
            return f"#{len(limits) - 1}"
        v = float(m["n"].replace("p", "."))
        op, exact = "gte" if v else "lte", True
        for p, side, itself in BEFORE:
            if m["before"] and re.fullmatch(p, m["before"]):
                op, exact = side, itself
        for p, side in AFTER:
            if m["after"] and re.fullmatch(p, m["after"]):
                op = side
        limits.append(Limit(op, (v,) if exact else tuple(round(v + s * (1 if op == "gte" else -1), 4) for s in STEPS)))
        return f"#{len(limits) - 1}"
    w.text = pattern.sub(read, w.text)
    return limits


def _about(tokens: list[str], i: int) -> list[str]:
    """The stat words that go with a number: the run after it ("300 passing yards"), or before it ("rating over 110")."""
    def run(words):
        out = []
        for t in words:
            if t in MEANS and not (out and t.startswith("averag")):
                out.append(t)
            elif out or t.startswith("#") or t in {"and", "with", "but", "in", "by", "while"}:
                break
        return out
    return run(tokens[i + 1:]) or run(tokens[:i][::-1])


def _pair(limits: list[Limit], filters: list[tuple[str, str, float]], near: list[list[str]], table: str) -> bool:
    """Whether each limit in the question is one filter of the form, and no filter is left over."""
    if not limits:
        return not filters
    (limit, *limits), (words, *near) = limits, near
    for k, (key, op, v) in enumerate(filters):
        if op == limit.op and any(abs(v - x) < 1e-6 for x in limit.values) and all(re.search(MEANS[t], f"{table}:{key}") for t in words) \
                and _pair(limits, filters[:k] + filters[k + 1:], near, table):
            return True
    return not limit.needed and _pair(limits, filters, near, table)


def _levels(w: Words) -> set[str]:
    """The levels the question's words allow: "in a game" and "300 yard games" say games, and so on. None if the answer would
    be a count of games or an average."""
    if re.search(rf"\b(?:most|more) (?:(?:\d+(?:p\d+)?|or|more|plus|{_any(MEANS)}) )*(?:games|seasons|years)\b", w.text):
        return set()  # "the most 300 yard games"
    w.take(r"career (?:high|best|long|day)s?")  # one game or one season
    if w.take(r"(?<!in )(?<!during )(?<!for )(?<!over )(?<!in 1 )(?:a|each|every|per) (?:game|contest|season|year)"):
        return set()  # an average
    found = {k for k, p in search.LEVELS.items() if re.search(p, w.text)}
    nouns = {"game": r"games?|matchups?|contests?|week", "season": r"seasons?|years?", "career": r"careers?"}
    found = found or {k for k, p in nouns.items() if re.search(rf"\b(?:{p})\b", w.text)}
    w.take("|".join([*(p for p in nouns.values()), r"in (?:a|1)(?= |$)"]))
    return found if len(found) == 1 else set(finder.LEVELS)


def check(form: dict, question: str, ctx: search.Context) -> Reading:
    """The form as a Reading, or Unusable. `form` has already been held to the schema (ai.fits)."""
    now, who = ctx.current_season, finder.WHO[form["who"]]
    filters = [(f["stat"], f["op"], float(f["value"])) for f in form["filters"]]
    used = [form["sort"], *(k for k, _, _ in filters)]
    if any(k not in who.stats for k in used):
        raise Unusable("a stat of another position")
    w = Words(_respell(plain(question), ctx))
    if w.take(ROUNDS):
        return Reading(missing="situation")

    # each kind of phrase in turn, and the form held to it
    player = _player(w, form["player"], ctx)
    if _season_type(w) != form["season_type"]:
        raise Unusable("not the games asked")
    for pattern, word in PHRASES:
        w.take(pattern, word)
    if {"fg_made_50", "fg_pct_50"} & set(used):
        w.take(r"(?:from )?50 (?:or more |plus )?(?:yards?|yarders?)?(?: field goals?| fgs?| kicks?)?", "fg50")
    if _teams(w, ctx) != (form["team"], form["opponent"]):
        raise Unusable("not the teams asked")
    top = w.take(r"(?:top|best|first|leading) (\d\d?)(?! (?:or|plus))|(\d\d?)(?= (?:best|most|highest|lowest|leading|biggest)\b)", "best")
    limit = min(max(int(top[0][1] or top[0][2]), 1), 25) if top else 10
    spans = _seasons(w, now)
    if min(a for a, _ in spans) < finder.FIRST_SEASON:
        return Reading(missing="before_1999")
    if max(b for _, b in spans) > now and min(a for a, _ in spans) > now:
        return Reading(missing="future")
    if (form["first"], min(form["last"], now)) not in {(a, min(b, now)) for a, b in spans}:
        raise Unusable("not the seasons asked")
    last = 9999 if form["last"] >= now else form["last"]

    level = form["level"] if form["first"] != min(last, now) or form["level"] != "career" else "season"
    levels = _levels(w)
    if not levels:
        return Reading(missing="arithmetic")
    if level not in levels:
        raise Unusable("not the games, seasons or careers asked")
    limits = _limits(w)
    if m := re.search(rf"\bto (?:the |a )?(?:{_any(POSITIONS)})\b", w.text):  # "passes to tight ends"
        return Reading(left_out=(m[0],))
    named = w.take(_any(POSITIONS)) if not player else []
    if player:
        w.take(_any(p for p in POSITIONS if p not in MEANS))
    for m in named:
        if who.key not in POSITIONS[m[0]]:
            raise Unusable("not the position asked")
    if not named and not player and who.key not in UNNAMED:
        raise Unusable("a position nobody named")
    said = next((says for pattern, says in DIRECTION if w.take(pattern)), None)
    for pattern, _ in DIRECTION:
        w.take(pattern)
    good = who.stats[form["sort"]].better >= 0
    if form["descending"] != {"low": False, "worst": not good, "best": good}.get(said, True):
        raise Unusable("the other end of the list")

    # what is left: numbers beside their stats, words for a stat that is used, words that change nothing
    tokens = w.text.split()
    near = [_about(tokens, tokens.index(f"#{i}")) for i in range(len(limits))]
    if not _pair(limits, filters, near, who.table):
        raise Unusable("not the limits stated")
    limited = [k for k, _, _ in filters]

    def fits(t, k):
        # "yards" are a field goal's length only beside a number: "field goals of 50 yards"
        return bool(re.search(MEANS[t], f"{who.table}:{k}")) and not (k.endswith("_long") and t != "yard" and t.startswith("y") and k not in limited)
    for part, word in (("_tds", "tds"), ("forced", "forced"), ("recover", "recover")):  # "fumbles" alone could be either kind
        if any(part in k for k in used) and not any(word in MEANS.get(t, "") for t in tokens):
            raise Unusable("a stat nobody named")
    stats = [t for t in tokens if t in MEANS]
    for words in near if filters else []:  # the ones beside a limit are spoken for
        for t in words:
            stats.remove(t) if t in stats else None
    stats += [IMPLIED[m[0].rstrip("s")] for m in named if m[0].rstrip("s") in IMPLIED]
    if form["sort"] not in limited and not any(fits(t, form["sort"]) for t in stats):
        raise Unusable("a stat nobody named")
    lost = [t for t in tokens if not t.startswith("#") and not (
        any(fits(t, k) for k in used) if t in MEANS else t in NEUTRAL)]
    lost += [t for x in form["left_out"] for t in plain(x).split() if t in tokens and t not in NEUTRAL | set(MEANS)]
    if lost:
        return Reading(left_out=tuple(dict.fromkeys(lost)))
    q = finder.Query(who=who.key, level=level, first=form["first"], last=last, season_type=form["season_type"], filters=tuple(filters),
                     sort=form["sort"], descending=form["descending"], team=form["team"], opponent=form["opponent"])
    # the same road an address takes, so a form can't hold what a link couldn't
    if finder.parse(q.params(), teams=tuple(ctx.teams.index)) != q:
        raise Unusable("not a question the Stat Finder can hold")
    return Reading(q, limit, player)


def wider(question: str) -> str:
    """ "corners" when the question names a position held only as part of a wider group, or nothing."""
    m = re.search(rf"\b(?:{_any(WIDER)})\b", plain(question))
    return m[0] if m else ""
