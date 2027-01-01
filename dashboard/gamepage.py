"""Games drawn: the week's slate, the scoreline, the win-probability chart and its ledger, box scores.

Pure pandas, chart specs and markup; CSS here is only for these visuals, from theme tokens.

nflverse's estimate is for the moment BEFORE each play, so the line needs the result added as
its last point. Ordering, faulty rows and swings are settled in fct_game_play.sql.
"""

import re
from html import escape

import altair as alt
import pandas as pd

import theme
from charts import spread

ROUNDS = {"WC": "Wild Card round", "DIV": "Divisional round", "CON": "Conference championships",
          "SB": "Super Bowl"}
SHORT_ROUNDS = {"WC": "Wild card", "DIV": "Divisional", "CON": "Conference", "SB": "Super Bowl"}
LABELLED = 6  # more numbers than this start to cover the line at phone width


def round_name(week: int, game_type: str) -> str:
    return ROUNDS.get(game_type, f"Week {int(week)}")


def short_round(week: int, game_type: str) -> str:
    return SHORT_ROUNDS.get(game_type, f"Week {int(week)}")


def quarter(qtr: int) -> str:
    q = int(qtr)
    return f"Q{q}" if q <= 4 else "OT" if q == 5 else f"{q - 4}OT"


def clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


# --- play text ----------------------------------------------------------------------

_FORMATION = re.compile(r"\((?:No Huddle|Shotgun|No Huddle, Shotgun|(?:Punt|Field Goal|Run|Pass|Kick) formation)\)\s*")
_TACKLERS = re.compile(r"\s*\((?:sack split by )?(?:[A-Z]{2,3}-)?(?:\d{1,2}-)?[A-Z][\w']*\.\s?[A-Za-z][^()]*\)")
_NOTES = [
    r"\s*\[[^\]]*\]",  # the pass rusher credited with pressure
    r",? Center-[^,]+, Holder-[^,.]*(?:\.[^,.\s]+)?",
    r", Center-(?:\d{1,2}-)?[\w'\-]+\.[\w'\-]+(?: (?:Jr|Sr|I+)\b)?",
    r"\s*\*\* ?(?i:injury update).*?\w{4,}\.(?=\s|$)",  # "has returned to the game."
    r"\s*Play Challenged by [^.]*Upheld\.",
    r"\s*NOTE:.*$",
    r"\{[^}]*\}\s*",
    r"\s*[^.]*\bchallenged the [^.]*Upheld\.",
    r"\s*The Replay [^.]*Upheld\.",
    r"\s*The ruling on the field was confirmed\.",
    r"\s*\(Timeout #\d[^)]*\)",
    r"\s*Pass -?\d+, YAC -?\d+",
    r"(?:[\w.'\-]+(?:,| and) )*[\w.'\-]+ reported in as eligible\.\s*",
    r"\s*Measurement\b.*$",
    r"\s*[^.]*\.?[^.]*was injured during the play\.(?:\s*(?:His return|He) is [\w ]+\.)?",
]
_SHOUTED = re.compile(r"\b(TOUCHDOWN|INTERCEPTED|FUMBLES|RECOVERED|PENALTY|GOOD|BLOCKED|MUFFS|REVERSED|SAFETY|"
                      r"NULLIFIED|TWO-POINT|CONVERSION|ATTEMPT|DEFENSIVE|SUCCEEDS|FAILS)\b")


def clean_play(text: str | None) -> str:
    """nflverse's play text without jersey numbers, formations, tacklers and officials' notes.

    Only removes and re-cases words. A reversed call keeps the ruling that stood.
    """
    if not isinstance(text, str):
        return ""
    s = text.strip()
    before, sep, after = s.rpartition("REVERSED.")
    # what follows is the corrected play when it names a player or a kick; else keep it all
    reviewed = bool(sep) and re.search(r"\b[A-Z][\w']*\.\s?[A-Z]", after) is not None \
        and re.match(r"\s*(?:PENALTY|Penalty)\b", after) is None
    if reviewed:
        s = after.strip()
    s = re.sub(r"^\(\d*:\d\d\)\s*", "", s)
    s = _FORMATION.sub("", s)
    for pattern in _NOTES:
        s = re.sub(pattern, "", s)
    s = _TACKLERS.sub("", s)
    s = re.sub(r"\b([A-Z]{2,3})-(?:\d{1,2}-)?(?=[A-Z][\w']*\.)", r"\1 ", s)  # ATL-23-R.Alford
    s = re.sub(r"\b\d{1,2}-(?=[A-Z])", "", s)  # 12-T.Brady
    s = _SHOUTED.sub(lambda m: m.group().lower(), s).replace("No Good", "no good")
    s = re.sub(r"\s+([.,])", r"\1", re.sub(r"\s{2,}", " ", s)).replace("..", ".").strip()  # "Beckham Jr.."
    # the first letter, and "touchdown. penalty on" back to a sentence start
    s = re.sub(r"(^|\. )([a-z])", lambda m: m.group(1) + m.group(2).upper(), s)
    return f"After review: {s}" if reviewed and s else s


# --- win probability ----------------------------------------------------------------

def wp_line(plays: pd.DataFrame, home_score: float, away_score: float) -> pd.DataFrame:
    """The estimates in game order with the result appended as the last point."""
    if plays.empty:
        return plays
    p = plays.reset_index(drop=True)
    last = p.iloc[-1]
    tied = home_score == away_score
    # a clock that ran out ends the line at the end of its period; a winning score in
    # overtime ends it on the play itself
    sudden = last["qtr"] > 4 and not tied
    final = {"qtr": last["qtr"], "home_wp": 0.5 if tied else float(home_score > away_score),
             "elapsed_seconds": last["elapsed_seconds"] + (0 if sudden else last["quarter_seconds_remaining"]),
             "quarter_seconds_remaining": last["quarter_seconds_remaining"] if sudden else 0,
             "home_score_before": home_score, "away_score_before": away_score, "is_final": True}
    return pd.concat([p.assign(is_final=False), pd.DataFrame([final])], ignore_index=True)


def biggest_plays(line: pd.DataFrame, n: int = LABELLED) -> pd.DataFrame:
    """The n plays that moved the estimate most, biggest first, numbered from 1."""
    if line.empty:
        return line.assign(number=[])
    d = line[(line["swing_rank"] <= n) & (line["swing"].abs() >= 0.005)].sort_values("swing_rank").reset_index(drop=True)
    d["number"] = d.index + 1
    d["text"] = d["description"].map(clean_play)
    return d


def periods(line: pd.DataFrame) -> tuple[dict[int, float], dict[int, float]]:
    """When each quarter or overtime starts and ends, in seconds played."""
    # every row knows when its own period ends, so overtime length needs no rulebook here
    ends = (line["elapsed_seconds"] + line["quarter_seconds_remaining"]).groupby(line["qtr"].astype(int)).max()
    # plays can be missing for a whole period; regulation still has four
    ends = {**{q: 900 * q for q in range(1, 5)}, **{int(q): e for q, e in ends.items() if q > 4}}
    return {q: ends[q - 1] if q > 1 else 0 for q in ends}, ends


def score_text(away: str, away_score: float, home: str, home_score: float) -> str:
    return f"{away} {int(away_score)}, {home} {int(home_score)}"


def points_moved(swing: float) -> str:
    n = round(100 * abs(swing))
    return f"{n} point{'' if n == 1 else 's'}"


def _place(big: pd.DataFrame, start: float, end: float) -> list[tuple[float, float]]:
    """Where each number badge sits, in seconds and probability, so that none overlap at phone width.

    A badge stands over or under its own play. Plays in the last few minutes crowd together, and
    their badges would hide how the line ends: those stand to the right of it, in the order of
    the heights they point to, each with a line back to its play.
    """
    dx, dy = 22 / 300 * (end - start), 0.08  # a badge's size there
    late = big["elapsed_seconds"] > end - dx
    placed: dict[int, tuple[float, float]] = {}
    for i, r in big[~late].iterrows():
        way = 1 if r["swing"] > 0 else -1
        tries = [r["home_wp_after"] + s * k * dy for k in range(1, 14) for s in (way, -way)]
        free = [y for y in tries if -0.02 <= y <= 1.02
                and all(abs(r["elapsed_seconds"] - a) >= dx or abs(y - b) >= dy for a, b in placed.values())]
        placed[i] = (r["elapsed_seconds"], free[0] if free else r["home_wp_after"])
    beside = big[late].sort_values(["home_wp_after", "elapsed_seconds"], ascending=[False, True])
    ys = spread(beside["home_wp_after"].tolist(), dy)
    if ys:  # pushed apart downwards; if that ran off the foot of the chart, close up from there
        ys[-1] = max(ys[-1], 0)
        for k in range(len(ys) - 2, -1, -1):
            ys[k] = max(ys[k], ys[k + 1] + dy)
    placed |= {i: (end + 0.9 * dx, y) for i, y in zip(beside.index, ys)}
    return [placed[i] for i in big.index]


def wp_chart(line: pd.DataFrame, big: pd.DataFrame, home: str, away: str, height: int = 460) -> alt.LayerChart:
    """The home team's win probability over game time, with the biggest plays numbered.

    The fill runs from the line to 50%, so its side says who was ahead and its depth by how
    much. It is one ink: the halves are named, and no colour stands for a team.
    """
    d = line.copy()
    d["when"] = ["Final" if f else f"{quarter(q)} {clock(s)}" for f, q, s in
                 zip(d["is_final"], d["qtr"], d["quarter_seconds_remaining"])]
    d["score"] = [score_text(away, a, home, h) for a, h in zip(d["away_score_before"], d["home_score_before"])]
    d["away_wp"] = 1 - d["home_wp"]
    starts, ends = periods(d)
    last_q = max(ends)
    # a short overtime still needs room for its label
    stop = max(d["elapsed_seconds"].max(), 3600 if last_q == 4 else ends[last_q - 1] + 240)
    mids = {(starts[q] + min(ends[q], stop)) / 2: quarter(q) for q in ends}

    # badges for the last plays stand beside the end of the line
    places = _place(big, 0, stop)
    x = alt.X("elapsed_seconds:Q", title=None,
              scale=alt.Scale(domain=[0, (1.11 if any(at > stop for at, _ in places) else 1.02) * stop], nice=False),
              axis=alt.Axis(values=list(mids), labelOverlap=False, labelExpr="{%s}[datum.value]" % ",".join(
                  f"'{m:g}': '{name}'" for m, name in mids.items())))
    y = alt.Y("home_wp:Q", title=None, scale=alt.Scale(domain=[-0.12, 1.12], nice=False),
              axis=alt.Axis(values=[0, 0.25, 0.5, 0.75, 1], format=".0%"))
    base = alt.Chart(d).encode(x=x, y=y)

    period_lines = alt.Chart(pd.DataFrame({"x": [starts[q] for q in ends if q > 1]})).mark_rule(
        color=theme.AXIS, strokeDash=[2, 4]).encode(x="x:Q")
    even = alt.Chart(pd.DataFrame({"y": [0.5]})).mark_rule(color=theme.TEXT_2).encode(y="y:Q")
    # the names sit above and below the 0-100% range, where the line never runs
    sides = alt.Chart(pd.DataFrame({"x": [0, 0], "y": [1.07, -0.07], "t": [
        f"{arrow} {side} more likely{' to win' if len(side) <= 9 else ''}" for arrow, side in (("↑", home), ("↓", away))]})).mark_text(
        align="left", dx=6, fontSize=14, fontWeight="bold", color=theme.TEXT).encode(x="x:Q", y="y:Q", text="t:N")
    # (a longer name leaves "to win" out, or it would meet the result on a phone)
    # how it ended, in the same rows at the other end, and a dot where the line stops
    ended = d[d["is_final"]].tail(1)[["elapsed_seconds", "home_wp"]]
    result = ended["home_wp"].iloc[0]
    ended = ended.assign(y=-0.07 if result == 0 else 1.07, t="Tie" if result == 0.5 else f"{home if result else away} win")
    finish = [alt.Chart(ended).mark_circle(size=90, color=theme.TEXT, opacity=1).encode(x="elapsed_seconds:Q", y="home_wp:Q"),
              alt.Chart(ended).mark_text(align="right", fontSize=14, fontWeight="bold", color=theme.TEXT).encode(
                  x=alt.value(alt.expr("width")), y="y:Q", text="t:N")]

    hover = alt.selection_point(name="wp_hover", nearest=True, on="pointerover", clear="pointerout",
                                encodings=["x"], empty=False)
    fill = base.mark_area(color=theme.FIELD, opacity=0.42, interpolate="step-before").encode(y2=alt.datum(0.5))
    # each play moves the line where it was snapped, and the new estimate holds to the next snap
    curve = base.mark_line(color=theme.ACCENT, strokeWidth=2.5, interpolate="step-before").transform_window(
        row="row_number()").encode(order=alt.Order("row:Q"))
    points = base.mark_point(size=70, filled=True, color=theme.ACCENT).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip("when:N", title="Time"), alt.Tooltip("score:N", title="Score"),
                 alt.Tooltip("home_wp:Q", title=home, format=".0%"),
                 alt.Tooltip("away_wp:Q", title=away, format=".0%")]).add_params(hover)
    layers = [fill, period_lines, even, sides, curve, *finish, points]

    if not big.empty:
        b = big.copy()
        b["badge_x"], b["badge_y"] = zip(*places)
        b["when"] = [f"{quarter(q)} {clock(s)}" for q, s in zip(b["qtr"], b["quarter_seconds_remaining"])]
        b["score"] = [score_text(away, a, home, h) for a, h in zip(b["away_score_before"], b["home_score_before"])]
        b["moved"] = [f"{points_moved(s)} toward {home if s > 0 else away}" for s in b["swing"]]
        tip = [alt.Tooltip("when:N", title="Time"), alt.Tooltip("text:N", title="Play"),
               alt.Tooltip("score:N", title="Score before"), alt.Tooltip("moved:N", title="Moved")]
        marks = alt.Chart(b).encode(x=alt.X("elapsed_seconds:Q"), tooltip=tip)
        badges = alt.Chart(b).encode(x=alt.X("badge_x:Q"), y="badge_y:Q", tooltip=tip)
        layers += [
            marks.mark_rule(color=theme.TEXT_2, strokeWidth=1).encode(x2="badge_x:Q", y="home_wp_after:Q", y2="badge_y:Q"),
            marks.mark_rule(color=theme.TEXT, strokeWidth=6).encode(y="home_wp:Q", y2="home_wp_after:Q"),
            badges.mark_square(size=440, color=theme.TEXT, opacity=1, stroke=theme.BG, strokeWidth=2),
            badges.mark_text(fontSize=14, fontWeight="bold", color=theme.BG, baseline="middle").encode(text="number:Q"),
        ]
    return alt.layer(*layers).properties(height=height)


CSS = f"""<style>
/* the scoreline: the winner bright and heavy, the loser grey, a tie bright and light */
.gw-score {{ display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr); align-items: center;
  border-top: 1px solid {theme.BORDER}; padding: 14px var(--pad) 18px; }}
.gw-score .side {{ display: flex; align-items: center; justify-content: flex-end; gap: 32px; color: {theme.TEXT_2}; }}
.gw-score .side.home {{ flex-direction: row-reverse; }}
.gw-score .name {{ font-size: {theme.FS['xxl']}px; line-height: 1.2; letter-spacing: -.01em; }}
.gw-score .name a {{ color: inherit !important; }}
.gw-score .name a:hover, .gw-score .name a:focus-visible {{ color: {theme.BG} !important; }}
.gw-score .name small {{ display: block; font-size: {theme.FS['xs']}px; line-height: 1.6; letter-spacing: 0; color: {theme.TEXT_2};
  font-weight: 400; }}
.gw-score .pts {{ font-size: {2 * theme.FS['hero']}px; line-height: 1; letter-spacing: -.03em; }}
.gw-score .won {{ color: {theme.TEXT}; font-weight: 700; }}
.gw-score .tied, .gw-slate .tied {{ color: {theme.TEXT}; }}
.gw-score .how {{ padding: 0 32px; text-align: center; font-size: {theme.FS['sm']}px; color: {theme.TEXT_2}; line-height: 1.5; }}
.gw-score .how b {{ display: block; color: {theme.TEXT}; text-transform: uppercase; }}
/* the slate: one ruled cell per game, the whole cell a link */
.gw-slate {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(300px, 1fr)); overflow: hidden; margin-bottom: 8px; }}
.gw-slate a {{ display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 0 12px; padding: 12px var(--pad) 11px;
  border-right: 1px solid {theme.BORDER}; border-bottom: 1px solid {theme.BORDER}; margin-right: -1px;
  color: {theme.TEXT_2} !important; font-size: {theme.FS['lg']}px; line-height: 1.5; }}
.gw-slate .p {{ text-align: right; }}
.gw-slate .won {{ color: {theme.TEXT}; font-weight: 700; }}
.gw-slate .m {{ grid-column: 1 / -1; font-size: {theme.FS['xs']}px; margin-top: 3px; }}
.gw-slate a:hover *, .gw-slate a:focus-visible * {{ color: {theme.BG}; }}
/* the ledger the chart's numbers point to */
.gw-plays {{ list-style: none; margin: 0 !important; padding: 0 var(--pad) 10px !important; }}
.gw-plays li {{ display: grid; grid-template-columns: 22px 9ch 32ch minmax(0, 1fr) auto; gap: 2px 16px; margin: 0; padding: 8px 0;
  border-top: 1px solid {theme.LINE}; font-size: {theme.FS['sm']}px; line-height: 1.5; }}
.gw-plays li:first-child {{ border-top: 0; }}
.gw-plays .n {{ width: 21px; height: 21px; background: {theme.TEXT}; color: {theme.BG}; font-weight: 700; line-height: 21px;
  text-align: center; }}
.gw-plays .m {{ color: {theme.TEXT_2}; }}
.gw-plays .s {{ text-align: right; }}
.gw-plays .nb {{ white-space: nowrap; }}
.gw-plays b {{ color: {theme.TEXT}; }}
@media (max-width: 1100px) {{
  .gw-plays li {{ grid-template-columns: 22px auto minmax(0, 1fr); gap: 2px 10px; }}
  .gw-plays .t, .gw-plays .s {{ grid-column: 2 / -1; text-align: left; }}
}}
@media (max-width: 640px) {{
  .gw-score {{ grid-template-columns: minmax(0, 1fr); gap: 8px; padding-block: 12px 14px; }}
  .gw-score .side {{ justify-content: space-between; }}
  .gw-score .side.home {{ flex-direction: row; }}
  .gw-score .name {{ font-size: {theme.FS['xl']}px; }}
  .gw-score .pts {{ font-size: {theme.FS['hero']}px; }}
  .gw-score .how {{ order: 3; padding: 0; text-align: left; }}
  .gw-score .how b {{ display: inline; }}
  .gw-slate a {{ padding-block: 10px; }}
}}
</style>"""


def _won(points: float, other: float) -> str:
    return " won" if points > other else " tied" if points == other else ""


def scoreline_html(g, names: dict[str, str], links: dict[str, str], swatches: dict[str, str]) -> str:
    """The final score, away side first as the schedule has it. Swatches are trusted markup."""
    neutral = g["game_type"] == "SB"
    tags = ("neutral field", "neutral field, listed as home") if neutral else ("away", "home")
    sides = []
    for (side, other), tag in zip((("away", "home"), ("home", "away")), tags):
        code, points = g[f"{side}_team"], g[f"{side}_score"]
        sides.append(f'<div class="side {side}{_won(points, g[f"{other}_score"])}"><div class="name">{swatches.get(code, "")}'
                     f'<a href="{escape(links[code])}" target="_self">{escape(names[code])}</a><small>{tag}</small></div>'
                     f'<div class="pts">{int(points)}</div></div>')
    margin = abs(int(g["home_score"] - g["away_score"]))
    how = "Tie" if not margin else "Final"
    detail = " · ".join(["after overtime"] * bool(g["overtime"]) + [f"won by {margin}"] * bool(margin))
    return f'{CSS}<div class="gw-score gw-bleed">{sides[0]}<div class="how"><b>{how}</b> {detail}</div>{sides[1]}</div>'


def slate_html(rows: list, names: dict[str, str], links: list[str], swatches: dict[str, str]) -> str:
    """Every game of one week as a scoreboard. Rows are games() rows; swatches are trusted markup."""
    cells = []
    for g, href in zip(rows, links):
        lines = "".join(
            f'<span class="{_won(p, q).strip()}">{swatches.get(t, "")}{escape(names.get(t, t))}</span>'
            f'<span class="p{_won(p, q)}">{int(p)}</span>'
            for t, p, q in [(g.away_team, g.away_score, g.home_score), (g.home_team, g.home_score, g.away_score)])
        meta = [result_text(g), f"{pd.Timestamp(g.gameday):%a %-d %b %Y}"] + ["no play-by-play"] * (not g.has_plays)
        cells.append(f'<a href="{escape(href)}" target="_self">{lines}<span class="m">{escape(" · ".join(meta))}</span></a>')
    return f'{CSS}<div class="gw-slate gw-bleed">{"".join(cells)}</div>'


def _possession(r: pd.Series, names: dict[str, str]) -> str:
    """nflverse gives a kick-off to the receiving team."""
    side = names.get(r["posteam"], str(r["posteam"]))
    kick = re.search(r"\bkicks (?:onside )?-?\d", r["description"]) is not None
    return f"{side} {'receiving' if kick else 'ball'}"


def plays_html(big: pd.DataFrame, names: dict[str, str], home: str, away: str,
               swatches: dict[str, str]) -> str:
    """The numbered list the chart's badges refer to. Swatches are trusted markup."""
    items = []
    for _, r in big.iterrows():
        side = home if r["swing"] > 0 else away
        score = escape(score_text(names[away], r["away_score_before"], names[home], r["home_score_before"]))
        if (r["home_score"], r["away_score"]) != (r["home_score_before"], r["away_score_before"]):
            score += f' <span class="nb">→ {int(r["away_score"])}–{int(r["home_score"])}</span>'
        items.append(
            f'<li><span class="n">{int(r["number"])}</span>'
            f'<span class="m">{quarter(r["qtr"])} {clock(r["quarter_seconds_remaining"])}</span>'
            f'<span><b>{points_moved(r["swing"])} toward {swatches.get(side, "")}{escape(names[side])}</b></span>'
            f'<span class="t">{escape(r["text"])}</span>'
            f'<span class="m s">{escape(_possession(r, names))} · {score}</span></li>')
    return f'<ol class="gw-plays gw-bleed">{"".join(items)}</ol>'


# --- box scores ---------------------------------------------------------------------

TEAM_ROWS = [("First downs", "first_downs", ".0f"), ("Total yards", "total_yards", ",.0f"),
             ("Passing yards", "passing_yards", ",.0f"), ("Rushing yards", "rushing_yards", ",.0f"),
             ("Plays", "plays", ".0f"), ("Offence's turnovers", "turnovers", ".0f"),
             ("EPA per play", "epa_per_play", "+.3f"), ("Success rate", "success_rate", ".1%")]


def team_box(rows: pd.DataFrame, away: str, home: str) -> pd.DataFrame:
    """One line per measure with a formatted column per team."""
    # + 0.0 turns a rounded "-0.000" into zero
    t = rows.assign(epa_per_play=(rows["total_epa"] / rows["plays"]).round(3) + 0.0).set_index("team")
    return pd.DataFrame([
        {"measure": label, **{side: format(t.at[code, col], fmt) if code in t.index and pd.notna(t.at[code, col])
                              else "–" for side, code in [("away", away), ("home", home)]}}
        for label, col, fmt in TEAM_ROWS])


def player_box(rows: pd.DataFrame, role: str) -> pd.DataFrame:
    """One team's players in a role, most yards first, indexed by player_id."""
    volume, yards = {"passing": ("dropbacks", "passing_yards"), "rushing": ("carries", "rushing_yards"),
                     "receiving": ("targets", "receiving_yards")}[role]
    # a lateral gives a player yards without a carry or target
    d = rows[(rows[volume] > 0) | (rows[yards] != 0)]
    d = d.sort_values([yards, volume], ascending=False).set_index("player_id")
    return d.assign(attempts=d["dropbacks"] - d["sacks"])  # nflverse pass attempts count sacks


def result_text(g) -> str:
    margin = int(g.home_score - g.away_score)
    away, home = g.game_id.split("_")[2:]  # the id keeps the codes of the time: STL, not LA
    text = f"{home if margin > 0 else away} by {abs(margin)}" if margin else "Tie"
    return text + (" (OT)" if g.overtime else "")
