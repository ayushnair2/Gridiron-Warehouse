"""One game: win-probability line, biggest plays and box scores. Pure pandas and chart specs.

nflverse's estimate is for the moment BEFORE each play, so the line needs the result added as
its last point. Ordering, faulty rows and swings are settled in fct_game_play.sql.
"""

import re
from html import escape

import altair as alt
import pandas as pd

import theme

ROUNDS = {"WC": "Wild Card round", "DIV": "Divisional round", "CON": "Conference championships",
          "SB": "Super Bowl"}
LABELLED = 6  # more numbers than this start to cover the line at phone width


def round_name(week: int, game_type: str) -> str:
    return ROUNDS.get(game_type, f"Week {int(week)}")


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
    final = {"qtr": last["qtr"], "home_wp": last["home_wp_after"],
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


def score_text(away: str, away_score: float, home: str, home_score: float) -> str:
    return f"{away} {int(away_score)}, {home} {int(home_score)}"


def points_moved(swing: float) -> str:
    n = round(100 * abs(swing))
    return f"{n} point{'' if n == 1 else 's'}"


def _place(big: pd.DataFrame, start: float, end: float) -> list[float]:
    """Heights for the number badges so that none overlap at phone width."""
    dx, dy = 22 / 300 * (end - start), 0.08  # a badge's size there, in seconds and probability
    placed: list[tuple[float, float]] = []
    for _, r in big.iterrows():
        way = 1 if r["swing"] > 0 else -1
        tries = [r["home_wp_after"] + s * k * dy for k in range(1, 14) for s in (way, -way)]
        free = [y for y in tries if -0.02 <= y <= 1.02
                and all(abs(r["elapsed_seconds"] - a) >= dx or abs(y - b) >= dy for a, b in placed)]
        placed.append((r["elapsed_seconds"], free[0] if free else r["home_wp_after"]))
    return [y for _, y in placed]


def wp_chart(line: pd.DataFrame, big: pd.DataFrame, home: str, away: str, height: int = 360) -> alt.LayerChart:
    """The home team's win probability over game time, with the biggest plays numbered."""
    d = line.copy()
    d["when"] = ["Final" if f else f"{quarter(q)} {clock(s)}" for f, q, s in
                 zip(d["is_final"], d["qtr"], d["quarter_seconds_remaining"])]
    d["score"] = [score_text(away, a, home, h) for a, h in zip(d["away_score_before"], d["home_score_before"])]
    d["away_wp"] = 1 - d["home_wp"]
    # every row knows when its own period ends, so overtime length needs no rulebook here
    ends = (d["elapsed_seconds"] + d["quarter_seconds_remaining"]).groupby(d["qtr"].astype(int)).max()
    # plays can be missing for a whole period; regulation still has four
    ends = {**{q: 900 * q for q in range(1, 5)}, **{int(q): e for q, e in ends.items() if q > 4}}
    last_q = max(ends)
    # a short overtime still needs room for its label
    stop = max(d["elapsed_seconds"].max(), 3600 if last_q == 4 else ends[last_q - 1] + 240)
    starts = {q: ends[q - 1] if q > 1 else 0 for q in ends}
    mids = {(starts[q] + min(ends[q], stop)) / 2: quarter(q) for q in ends}

    x = alt.X("elapsed_seconds:Q", title=None, scale=alt.Scale(domain=[0, 1.02 * stop], nice=False),
              axis=alt.Axis(values=list(mids), labelOverlap=False, labelExpr="{%s}[datum.value]" % ",".join(
                  f"'{m:g}': '{name}'" for m, name in mids.items())))
    y = alt.Y("home_wp:Q", title=f"{home} win probability", scale=alt.Scale(domain=[-0.12, 1.12], nice=False),
              axis=alt.Axis(values=[0, 0.25, 0.5, 0.75, 1], format=".0%"))
    base = alt.Chart(d).encode(x=x, y=y)

    periods = alt.Chart(pd.DataFrame({"x": [starts[q] for q in ends if q > 1]})).mark_rule(
        color=theme.AXIS, strokeDash=[2, 4]).encode(x="x:Q")
    even = alt.Chart(pd.DataFrame({"y": [0.5]})).mark_rule(color=theme.TEXT_2, strokeDash=[4, 4]).encode(y="y:Q")
    # the names sit above and below the 0-100% range, where the line never runs
    sides = alt.Chart(pd.DataFrame({"x": [0, 0], "y": [1.07, -0.07], "t": [
        f"↑ {home} more likely to win", f"↓ {away} more likely to win"]})).mark_text(
        align="left", fontSize=12, color=theme.TEXT_2).encode(x="x:Q", y="y:Q", text="t:N")

    hover = alt.selection_point(name="wp_hover", nearest=True, on="pointerover", clear="pointerout",
                                encodings=["x"], empty=False)
    # each play moves the line where it was snapped, and the new estimate holds to the next snap
    curve = base.mark_line(color=theme.ACCENT, strokeWidth=2, interpolate="step-before").transform_window(
        row="row_number()").encode(order=alt.Order("row:Q"))
    points = base.mark_point(size=70, filled=True, color=theme.ACCENT).encode(
        opacity=alt.condition(hover, alt.value(1), alt.value(0)),
        tooltip=[alt.Tooltip("when:N", title="Time"), alt.Tooltip("score:N", title="Score"),
                 alt.Tooltip("home_wp:Q", title=home, format=".0%"),
                 alt.Tooltip("away_wp:Q", title=away, format=".0%")]).add_params(hover)
    layers = [periods, even, sides, curve, points]

    if not big.empty:
        b = big.copy()
        b["badge_y"] = _place(b, 0, stop)
        b["when"] = [f"{quarter(q)} {clock(s)}" for q, s in zip(b["qtr"], b["quarter_seconds_remaining"])]
        b["score"] = [score_text(away, a, home, h) for a, h in zip(b["away_score_before"], b["home_score_before"])]
        b["moved"] = [f"{points_moved(s)} toward {home if s > 0 else away}" for s in b["swing"]]
        tip = [alt.Tooltip("when:N", title="Time"), alt.Tooltip("text:N", title="Play"),
               alt.Tooltip("score:N", title="Score before"), alt.Tooltip("moved:N", title="Moved")]
        marks = alt.Chart(b).encode(x=alt.X("elapsed_seconds:Q"), tooltip=tip)
        layers += [
            marks.mark_rule(color=theme.TEXT_2, strokeWidth=1).encode(y="home_wp_after:Q", y2="badge_y:Q"),
            marks.mark_rule(color=theme.TEXT, strokeWidth=3).encode(y="home_wp:Q", y2="home_wp_after:Q"),
            marks.mark_circle(size=300, color=theme.TEXT, opacity=1).encode(y="badge_y:Q"),
            marks.mark_text(fontSize=12, fontWeight="bold", color=theme.BG, baseline="middle").encode(
                y="badge_y:Q", text="number:Q"),
        ]
    return alt.layer(*layers).properties(height=height)


PLAYS_CSS = f"""<style>
.gw-plays {{ list-style: none; margin: 0 0 1rem !important; padding: 0 !important; }}
.gw-plays li {{ display: grid; grid-template-columns: 22px minmax(0, 1fr); gap: 2px 10px; margin: 0;
  padding: 9px 0; border-bottom: 1px solid {theme.LINE}; font-size: {theme.FS['sm']}px; line-height: 1.45; }}
.gw-plays .n {{ width: 20px; height: 20px; border-radius: 50%; background: {theme.TEXT}; color: {theme.BG};
  font-weight: 700; font-size: {theme.FS['xs']}px; display: flex; align-items: center; justify-content: center; }}
.gw-plays .m {{ color: {theme.TEXT_2}; }}
.gw-plays b {{ color: {theme.TEXT}; font-weight: 650; }}
/* on a phone the tooltip is wider than the room beside the pointer and runs off screen: pin it */
@media (max-width: 640px) {{
  #vg-tooltip-element {{ left: 16px !important; right: auto !important; max-width: calc(100vw - 32px) !important; }}
}}
</style>"""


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
        score = score_text(names[away], r["away_score_before"], names[home], r["home_score_before"])
        if (r["home_score"], r["away_score"]) != (r["home_score_before"], r["away_score_before"]):
            score += f" → {int(r['away_score'])}–{int(r['home_score'])}"
        items.append(
            f'<li><span class="n">{int(r["number"])}</span><div>'
            f'<div><b>{points_moved(r["swing"])} toward {swatches.get(side, "")}{escape(names[side])}</b> '
            f'<span class="m">· {quarter(r["qtr"])} {clock(r["quarter_seconds_remaining"])} · '
            f'{escape(_possession(r, names))} · {escape(score)}</span></div>'
            f'<div>{escape(r["text"])}</div></div></li>')
    return f'{PLAYS_CSS}<ol class="gw-plays">{"".join(items)}</ol>'


# --- box scores ---------------------------------------------------------------------

TEAM_ROWS = [("First downs", "first_downs", ".0f"), ("Total yards", "total_yards", ",.0f"),
             ("Passing yards", "passing_yards", ",.0f"), ("Rushing yards", "rushing_yards", ",.0f"),
             ("Plays", "plays", ".0f"), ("Turnovers", "turnovers", ".0f"),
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


def game_label(g, names: dict[str, str]) -> str:
    return f"{names.get(g.away_team, g.away_team)} v {names.get(g.home_team, g.home_team)}"


def result_text(g) -> str:
    margin = int(g.home_score - g.away_score)
    text = f"{g.home_team if margin > 0 else g.away_team} by {abs(margin)}" if margin else "Tie"
    return text + (" (OT)" if g.overtime else "")
