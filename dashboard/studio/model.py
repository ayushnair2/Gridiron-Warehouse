"""What a graphic is made of.

Two halves that never mix. A Spec comes from the URL and the person editing: which data, which
template, and words and colours. A Content comes only from the data. Numbers live in Content,
already formatted by the source, so no title, subtitle or setting can change one, and the line that
states the filters, seasons and minimum volume (`scope`) isn't editable at all.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import urlencode

SIZES = {"square": ("Square", 1080, 1080), "wide": ("Wide", 1600, 900), "story": ("Story", 1080, 1920)}
MODES = {"dark": "Dark", "light": "Light"}
# name -> (on dark, on light): every one is at least 4.5:1 on its background
ACCENTS = {"blue": ("#6FB7FF", "#1259A8"), "gold": ("#E3B53C", "#7A5600"), "teal": ("#3FBFA0", "#0B6B56"),
           "violet": ("#C78BFF", "#6B2FB3"), "orange": ("#FF9457", "#A84300"), "plain": ("#E8E8E8", "#1A1A1A")}
TEMPLATES = {"stat": "Big stat", "leaderboard": "Leaderboard", "card": "Player card", "versus": "Head-to-head",
             "trend": "Trend line", "scatter": "Scatter", "map": "Passing map", "winprob": "Win probability"}
ROWS = (3, 15)          # what a person may choose
TITLE_MAX, SUBTITLE_MAX = 90, 140
SITE = "Gridiron Warehouse"
CREDIT = "Data: nflverse (CC BY 4.0)"
PFR_CREDIT = "Data: Pro Football Reference, via nflverse (CC BY 4.0)"


def clean(text, limit: int) -> str:
    """Text a person typed, made safe to draw: one line, no control, bidirectional-override or
    invisible characters, at most `limit` long. It is drawn as pixels, never put into HTML raw."""
    t = unicodedata.normalize("NFC", str(text or ""))
    t = "".join(" " if c.isspace() else c for c in t if c.isspace() or unicodedata.category(c)[0] != "C")
    return re.sub(r" +", " ", t).strip()[:limit].rstrip()


@dataclass(frozen=True)
class Spec:
    """Everything a shared Studio link holds. `source` and `args` name data; the rest is looks."""
    source: str = ""
    args: tuple[tuple[str, str], ...] = ()   # the source's own URL parameters, checked by the source
    template: str = ""                       # "" = the content's own best template
    size: str = "square"
    mode: str = "dark"
    accent: str = "blue"
    rows: int = 10
    title: str = ""                          # "" = the content's title
    subtitle: str = ""

    def params(self) -> dict[str, str]:
        d = {"src": self.source, **dict(self.args)}
        for key, value, default in (("t", self.template, ""), ("size", self.size, "square"),
                                    ("mode", self.mode, "dark"), ("accent", self.accent, "blue"),
                                    ("rows", str(self.rows), "10"), ("title", self.title, ""),
                                    ("sub", self.subtitle, "")):
            if value != default:
                d[key] = value
        return d

    def url(self) -> str:
        return f"/studio?{urlencode(self.params())}"


LOOKS = {"src", "t", "size", "mode", "accent", "rows", "title", "sub"}  # a source can't use these names


def parse(params) -> Spec:
    """A Spec from URL parameters; anything unknown falls back to its default."""
    get = lambda k: str(params.get(k, "") or "")  # noqa: E731
    pick = lambda k, allowed, default: get(k) if get(k) in allowed else default  # noqa: E731
    n = get("rows")
    rows = int(n) if n.isascii() and n.isdigit() and len(n) <= 2 else 10
    return Spec(
        source=get("src")[:20], args=tuple(sorted((k, str(v)[:400]) for k, v in dict(params).items() if k not in LOOKS))[:20],
        template=pick("t", TEMPLATES, ""), size=pick("size", SIZES, "square"), mode=pick("mode", MODES, "dark"),
        accent=pick("accent", ACCENTS, "blue"), rows=min(max(rows, ROWS[0]), ROWS[1]),
        title=clean(get("title"), TITLE_MAX), subtitle=clean(get("sub"), SUBTITLE_MAX))


# --- content: numbers arrive as the text the site prints, beside the raw value for geometry ------

@dataclass(frozen=True)
class Row:
    """One line of a leaderboard."""
    rank: int                 # ties share a rank
    name: str
    detail: str               # "KC · Week 11, 2012 vs JAX"
    value: float
    text: str                 # the value as the site prints it
    color: str = ""           # team colour for the small swatch, "" for none
    extra: tuple[tuple[str, str], ...] = ()  # (label, text) for wide layouts, most useful first


@dataclass(frozen=True)
class Figure:
    """One labelled number on a card or in a head-to-head."""
    label: str
    text: str
    note: str = ""            # "6th of 32 QBs"
    value: float | None = None
    percentile: float | None = None   # already flipped where lower is better
    neutral: bool = False             # neither side is better (games, attempts): never marked in a versus


@dataclass(frozen=True)
class Card:
    name: str
    detail: str               # "Kansas City Chiefs · QB · 2023"
    figures: tuple[Figure, ...]
    color: str = ""
    number: str = ""          # jersey number


@dataclass(frozen=True)
class Line:
    name: str
    points: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class Trend:
    lines: tuple[Line, ...]                 # the first is the subject
    x_title: str
    y_title: str
    y_fmt: str = ".0f"
    x_labels: tuple[tuple[float, str], ...] = ()  # ticks, chosen by the source
    background: tuple[Line, ...] = ()       # everyone else, drawn faint and unnamed
    zero: bool = False                      # draw a line at zero


@dataclass(frozen=True)
class Point:
    name: str
    x: float
    y: float
    named: bool = False                     # worth a label
    color: str = ""


@dataclass(frozen=True)
class Scatter:
    points: tuple[Point, ...]
    x_title: str
    y_title: str
    x_fmt: str
    y_fmt: str
    x_up: bool = True                       # False: lower is better, so the axis is flipped
    y_up: bool = True
    corner: str = ""                        # what the top right means: "good at both"


@dataclass(frozen=True)
class Zone:
    depth: str                              # deep | medium | short | behind
    direction: str                          # left | middle | right
    gap: float | None                       # against the league; None = no throws
    gap_text: str
    lines: tuple[str, ...]                  # "25 throws", "24% complete"
    small: bool = False                     # too few throws to colour


@dataclass(frozen=True)
class PassMap:
    zones: tuple[Zone, ...]
    measure: str                            # "EPA per attempt, against the league"
    steps: tuple[float, float]              # gaps where the colour deepens


@dataclass(frozen=True)
class Game:
    away: str
    home: str
    away_score: str
    home_score: str
    line: tuple[tuple[float, float], ...]   # (elapsed seconds, home win probability 0-1)
    quarters: tuple[tuple[float, str], ...]
    moments: tuple[tuple[float, float, str, str], ...]  # (seconds, probability, "Q4 2:03", what happened)
    away_color: str = ""
    home_color: str = ""
    neutral: bool = False                   # nobody's home ground: don't print "home" and "away"
    status: str = "Final"                   # "Final", "Final/OT"


@dataclass(frozen=True)
class Content:
    """All a graphic may say about the data. Templates are offered for the parts that are filled in."""
    title: str
    subtitle: str
    scope: str                              # filters, seasons, games and minimum volume; always drawn
    updated: str                            # "Data through week 15 of 2026"
    notes: tuple[str, ...] = ()             # "Tackles for loss: not recorded 2003–2011"
    value_label: str = ""                   # what the leaderboard's numbers are: "Pass yards"
    rows: tuple[Row, ...] = ()
    more_rows: int = 0                      # matches beyond the rows held here
    more_tied: int = 0                      # of those, how many tie with the last row here
    rows_lower_better: bool = False         # the ranking runs from the lowest value up
    card: Card | None = None
    versus: tuple[Card, ...] = ()           # two cards with the same labels in the same order
    lower_better: frozenset[str] = frozenset()  # figure labels where less is better, for versus
    trend: Trend | None = None
    scatter: Scatter | None = None
    passmap: PassMap | None = None
    game: Game | None = None
    file: str = "graphic"                   # download name, already safe
    credit: str = CREDIT                    # always drawn

    def templates(self) -> list[str]:
        """What can be drawn, best first."""
        have = {"winprob": self.game, "map": self.passmap, "versus": len(self.versus) == 2, "card": self.card,
                "leaderboard": len(self.rows) > 1, "stat": self.rows or (self.card and self.card.figures),
                "trend": self.trend, "scatter": self.scatter}
        return [t for t, ok in have.items() if ok]


@dataclass
class Drawn:
    """What a template reports back, so tests can check it: every text it drew, and where."""
    texts: list[tuple[str, tuple[float, float, float, float]]] = field(default_factory=list)
    shortened: list[str] = field(default_factory=list)  # texts that had to be cut with "…"
