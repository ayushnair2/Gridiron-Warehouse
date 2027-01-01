"""Punters: a season's leaderboard, and with ?player=<id>&season= one punter's page.

The page opens on the net average, which charges a punter for returns and touchbacks: distance
alone rewards outkicking the coverage.
"""

import pandas as pd

import components as ui
import defence
import specialists
from components import Col
from specialists import S

LEAD = ("Who flips the field. The [[net average|net_avg]] is the one to read first: a long punt that is run back, or that rolls into the "
        "end zone, gives most of its yards away.")
TEAM_NOTE = "The coverage team shares the credit for returns, and a punter near midfield has less room to kick far."
ENDS = [("Returned", "punts_returned"), ("Fair catch", "fair_catches"), ("Downed", "downed"), ("Out of bounds", "out_of_bounds"),
        ("Touchback", "touchbacks")]


def with_volume(rows: pd.DataFrame) -> pd.DataFrame:
    return rows.assign(on=rows["punts"].astype(str) + " punt" + (rows["punts"] != 1).map({True: "s", False: ""}))


def board(by: str, group: str) -> list[Col]:
    second = "punt_avg" if by != "punt_avg" else "net_avg"
    return [Col("punts", "Punts", ".0f", kind="dim", phone=True),
            *(Col(s.key, defence.short(s), s.fmt, phone=s.key in (by, second)) for s in defence.group_metrics(group)),
            Col("return_yards_allowed", "Ret yds", ",.0f", kind="dim"), Col("punts_blocked", "Blocked", ".0f", kind="dim")]


def board_notes(qualified: str, everyone: bool) -> list[str]:
    return [f"{qualified} It is the league's own minimum for a punting title."
            + (" Punters below that bar get no percentile for an average or a share." if everyone else "")
            + " Punts and Avg leave blocked punts out; Net avg counts them, as the league does. Ret yds = yards the other team ran punts back.",
            f"In 20 = punts that left the other team inside its own 20. TB % is better low. {TEAM_NOTE}"]


def tiles(row: pd.Series, tile) -> list[tuple[str, str, str]]:
    blocked = f" · {row['punts_blocked']} blocked" if row["punts_blocked"] else ""
    return [tile("net_avg", "yards"), tile("punt_avg", "yards"),
            ("Punts", str(row["punts"]), f"{row['punts'] / row['games']:.1f} per game{blocked}"),
            tile("inside_20", f"of {row['on']}"), tile("touchback_pct", f"{row['touchbacks']} of {row['on']}"), tile("punt_long", "yards")]


def endings(row: pd.Series, ref: pd.DataFrame, league: pd.DataFrame) -> None:
    """How this punter's punts ended beside everyone's."""
    if not row["punts"]:
        return
    ui.section("How the punts ended", "the bar is the share of punts, out of 100%")
    total = league["punts"].sum()
    specialists.beside_league([
        {"name": name, "made": int(row[c]), "pct": 100 * float(row[c]) / row["punts"], "league": 100 * league[c].sum() / total}
        for name, c in [*ENDS, ("Left inside the 20", "inside_20")]], "Ending", "Punts", ".0f", gap="", rank=False)
    back = "No punt was run back."
    if row["punts_returned"]:
        usual = league["return_yards_allowed"].sum() / league["punts_returned"].sum()
        back = (f"Punts run back gained {row['return_yards_allowed'] / row['punts_returned']:.1f} yards each (league {usual:.1f}), "
                f"{int(row['return_tds_allowed']) or 'none'} for a touchdown.")
    lost = int(row["punts"] - sum(row[c] for _, c in ENDS))
    if lost:
        back += f" {lost} {'punt has' if lost == 1 else 'punts have'} no recorded ending."
    ui.note(f"League = every punt in {int(row['season'])}. Vs league is in percentage points. Left inside the 20 overlaps with the "
            f"other endings. {back}")




specialists.show(specialists.Kind(
    page="punters", title="Punters", one="punter", what="punts", stats_name="Punting stats", lead=LEAD, table="punting", who="P",
    groups={"P": "Punters"}, hero={"P": ("net_avg", "punt_avg", "inside_20", "punt_long")},
    behind={s.key: "on" for s in defence.group_metrics("P") if s.is_rate},
    board=board, board_notes=board_notes, tiles=tiles, middle=endings, rows=with_volume,
    volume=lambda r: f"{r['on']} in {r['team_games']} team games, and it takes 2.5 per game",
    log=[Col("punts", "Punts", ".0f", phone=True), Col("punt_yards", "Yards", ",.0f"), Col("punt_avg", "Avg", ".1f", phone=True),
         Col("net_avg", "Net avg", ".1f", phone=True), Col("punt_long", "Longest", ".0f"), Col("inside_20", "In 20", ".0f", phone=True),
         Col("touchbacks", "Touchback", ".0f"), Col("return_yards_allowed", "Ret yds", ".0f")],
    career=[Col("punts", "Punts", ".0f", phone=True), Col("punt_avg", "Avg", ".1f", phone=True), Col("net_avg", "Net avg", ".1f", phone=True),
            Col("inside_20", "In 20", ".0f"), Col("touchback_pct", "TB %", ".1f"), Col("punt_long", "Longest", ".0f"),
            Col("punts_blocked", "Blocked", ".0f")],
    total=lambda t: f"{t['punts']:,.0f} punts, {t['punt_avg']:.1f} yards each and {t['net_avg']:.1f} net, {t['inside_20']:,.0f} inside the 20,",
    peer_note=TEAM_NOTE, log_note="– = every punt in the game was blocked."))
