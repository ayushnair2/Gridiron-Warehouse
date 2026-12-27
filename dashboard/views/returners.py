"""Returners: a season's leaderboard for punts or kickoffs, and with ?player=<id>&season= one player's page.

Punt and kickoff returns are different jobs, so each has its own qualifier, ranks and percentiles.
"""

import pandas as pd

import components as ui
import defence
import specialists
from components import Col
from specialists import S

LEAD = ("Who runs kicks back. A punt returner fields the ball with tacklers arriving and a kickoff returner has a running start, so "
        "the two are ranked apart. [[Return TDs]] are the rare plays that turn games.")
KINDS = {"PR": ("punt", "Punt returns"), "KR": ("kickoff", "Kickoff returns")}
RULES_NOTE = ("Kickoff rules have changed often: kickoffs moved up to the 35 in 2011, touchbacks came out to the 25 in 2016, and "
              "the new kickoff of 2024, adjusted in 2025, brought returns back. Compare kickoff averages within a season first.")
TD_NOTE = "Touchdowns are counted from the play-by-play; blocked kicks, missed field goals and fumbles run back aren't in them."


def with_volume(rows: pd.DataFrame) -> pd.DataFrame:
    """Each kind's volume as text, for beside its average."""
    text = {}
    for kind, _ in KINDS.values():
        n = rows[f"{kind}_returns"]
        text[f"{kind}_on"] = n.astype(str) + " return" + (n != 1).map({True: "s", False: ""})
    return rows.assign(**text)


def board(by: str, group: str) -> list[Col]:
    kind = KINDS[group][0]
    second = f"{kind}_return_yards" if by != f"{kind}_return_yards" else f"{kind}_return_avg"
    return [Col("position", "Pos", defence.position_text, left=True, kind="dim"), Col(f"{kind}_returns", "Returns", ".0f", kind="dim", phone=True),
            *(Col(s.key, {"avg": "Avg", "yards": "Yards", "tds": "TD"}[s.key.split("_")[-1]], s.fmt, phone=s.key in (by, second),
                  term={"avg": "return_avg", "tds": "return_tds"}.get(s.key.split("_")[-1])) for s in defence.group_metrics(group))]


def board_notes(qualified: str, everyone: bool) -> list[str]:
    return [f"{qualified} The league's own bar is 1.25 per team game, but it would leave two kickoff returners in 2023 and in 2024."
            + (" Returners below the bar get no percentile for an average." if everyone else "") + " Fair catches and touchbacks aren't returns.",
            f"{TD_NOTE} {RULES_NOTE}"]


def tiles(row: pd.Series, tile) -> list[tuple[str, str, str]]:
    kind, other = ("punt", "kickoff") if row["position_group"] == "PR" else ("kickoff", "punt")
    return [tile(f"{kind}_return_avg", "yards"), tile(f"{kind}_return_yards", "yards"), tile(f"{kind}_return_tds", f"on {row[f'{kind}_on']}"),
            (f"{kind.capitalize()} returns", str(row[f"{kind}_returns"]), f"{row[f'{kind}_returns'] / row['team_games']:.1f} per team game"),
            (S[f"{other}_return_yards"].label, f"{row[f'{other}_return_yards']:,}", f"on {row[f'{other}_on']}"),
            (S[f"{other}_return_tds"].label, str(row[f"{other}_return_tds"]), "")]


def middle(row: pd.Series, ref: pd.DataFrame, league: pd.DataFrame) -> None:
    kind = KINDS[row["position_group"]][0]
    n, yards = league[f"{kind}_returns"].sum(), league[f"{kind}_return_yards"].sum()
    if not n:
        return
    ui.note(f"The league averaged {yards / n:.1f} yards on {n:,} {kind} returns in {int(row['season'])}, with "
            f"{league[f'{kind}_return_tds'].sum()} run back for a touchdown." + (f" {RULES_NOTE}" if kind == "kickoff" else ""))


def cols(kind: str, short: str, phone: tuple[str, ...]) -> list[Col]:
    return [Col(f"{kind}_{c}", f"{short}{label}", fmt, phone=c in phone)
            for c, label, fmt in (("returns", "", ".0f"), ("return_yards", " yds", ",.0f"), ("return_avg", " avg", ".1f"), ("return_tds", " TD", ".0f"))]


specialists.show(specialists.Kind(
    page="returners", title="Returners", one="returner", what="returns", stats_name="Return stats", lead=LEAD, table="return", who="RET",
    groups={g: label for g, (_, label) in KINDS.items()}, main={g: f"{k}_return_yards" for g, (k, _) in KINDS.items()},
    hero={g: (f"{k}_return_avg", f"{k}_return_yards", f"{k}_return_tds") for g, (k, _) in KINDS.items()},
    behind={f"{k}_return_avg": f"{k}_on" for k, _ in KINDS.values()},
    board=board, board_notes=board_notes, tiles=tiles, middle=middle, rows=with_volume,
    volume=lambda r: (f"{r[KINDS[r['position_group']][0] + '_on']} in {r['team_games']} team games, and it takes three for every four games"),
    log=[*cols("punt", "PR", ("return_yards",)), *cols("kickoff", "KR", ("return_yards",))],
    career=[*cols("punt", "PR", ("return_yards", "return_tds")), *cols("kickoff", "KR", ("return_yards", "return_tds"))],
    total=lambda t: (f"{t['punt_returns']:,.0f} punt returns for {t['punt_return_yards']:,.0f} yards, {t['kickoff_returns']:,.0f} kickoff returns "
                     f"for {t['kickoff_return_yards']:,.0f}, {t['return_tds']:,.0f} touchdowns"),
    peer_note="Averages swing on a single long run.", log_note="PR = punt returns, KR = kickoff returns. A lateral gives yards without a return."))
