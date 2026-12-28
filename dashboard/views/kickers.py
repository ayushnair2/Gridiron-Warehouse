"""Kickers: a season's leaderboard, and with ?player=<id>&season= one kicker's page.

A percentage never appears without the kicks behind it, and distance bands with a handful of
attempts are shown but not ranked. specialists.py draws the page; this is what is a kicker's own.
"""

import pandas as pd

import components as ui
import defence
import specialists
from components import Col
from specialists import S

LEAD = ("Who makes the kicks, and from how far. Every [[field goal %]] sits beside the kicks made and tried, because a "
        "few long attempts can swing it.")
BANDS = {"_under_40": ("Under 40 yards", "<40"), "_40_49": ("40–49 yards", "40–49"), "_50": ("50 yards and up", "50+")}
POINTS_NOTE = "Points depend on how often the offence gets into range, so they say as much about the team."
MINIMUMS = f"{defence.least(S['fg_pct_40_49'])} kicks ({defence.least(S['fg_pct_50'])} from 50 yards and up)"
KICKS = {"fg_pct": "fg", "pat_pct": "pat", **{f"fg_pct{b}": f"fg{b}" for b in BANDS}}  # the kicks behind each rate


def board(by: str, group: str) -> list[Col]:
    second = "fg_pct" if by != "fg_pct" else "points"

    def col(key, label=None, **kw):
        return Col(key, label or defence.short(S[key]), S[key].fmt, phone=key in (by, second), **kw)

    def tried(key, label):
        """Kicks made and tried, on a phone only beside the percentage they belong to."""
        return Col(key, label, defence.aligned, kind="dim", left=True, phone=KICKS.get(by, "fg") == key)
    return ([col("fg_pct"), tried("fg", "Made")]
            + [c for b, (_, short) in BANDS.items() for c in (col(f"fg_pct{b}", f"{short} %"), tried(f"fg{b}", "Made"))]
            + [col("fg_long"), col("pat_pct"), tried("pat", "Made"), col("winning_fg_made", "GW", term="winning_fg"), col("points")])


def board_notes(qualified: str, everyone: bool) -> list[str]:
    return [f"Made = kicks made out of kicks tried, blocked ones included. {qualified}"
            + (" Kickers below that bar are compared with a group they aren't in, and get no FG % percentile." if everyone else "")
            + " GW = game-winning field goals, as nflverse marks them.",
            f"**Small samples:** a distance band is ranked from {MINIMUMS}, extra points from {defence.least(S['pat_pct'])}."
            " Below that the number is printed plain. Even a full season of 50-yard kicks is a small sample. " + POINTS_NOTE]


def tiles(row: pd.Series, tile) -> list[tuple[str, str, str]]:
    pct = tile("fg_pct", "")
    return [
        ("Field goal %", pct[1] + "%" * bool(row["fg_att"]), pct[2] or f"{row['fg']} made"),
        ("Field goals", str(row["fg"]), "made of tried" + (f" · {row['fg_blocked']} blocked" if row["fg_blocked"] else "")),
        tile("fg_made_50", f"of {row['fg_att_50']} tried"), tile("fg_long", "yards"),
        ("Extra points", str(row["pat"]), f"{defence.text(S['pat_pct'], row['pat_pct'])}%" if row["pat_att"] else "none tried"),
        tile("points", f"{float(row['points']) / int(row['games']):.1f} per game")]


def distances(row: pd.Series, ref: pd.DataFrame, league: pd.DataFrame) -> None:
    """This kicker's percentage in each band beside the whole league's."""
    season = int(row["season"])
    ui.section("By distance", "the bar is the share made, out of 100%", graphic=ui.graphic("kicker", player=row["player_id"], season=season))
    out = []
    for band, name in [*((b, n) for b, (n, _) in BANDS.items()), ("", "All field goals"), ("pat", "Extra points")]:
        a, b = ("pat_made", "pat_att") if band == "pat" else (f"fg_made{band}", f"fg_att{band}")
        stat = S["pat_pct" if band == "pat" else f"fg_pct{band}"]
        out.append({"name": name, "made": f"{row[a]}/{row[b]}", "pct": 100 * float(row[a]) / row[b] if row[b] else float("nan"),
                    "league": 100 * league[a].sum() / league[b].sum() if league[b].sum() else float("nan"),
                    "rank": "few kicks" if 0 < row[b] < defence.least(stat) else
                    defence.rank_text(row, stat, ref, "K").split(" kickers")[0] or "–"})
    specialists.beside_league(out, "Distance", "Made", defence.aligned)
    ui.note(f"League = every kick tried in {season}. Vs league is in percentage points. Few kicks = under {MINIMUMS}, or under {defence.least(S['pat_pct'])} extra points: too few to "
            "rank, and one kick moves the number a lot.")


BY_BAND = [Col(f"fg{b}", short, defence.aligned) for b, (_, short) in BANDS.items()]
WINNERS = Col("winning_fg_made", "GW", ".0f", term="winning_fg")
specialists.show(specialists.Kind(
    page="kickers", title="Kickers", one="kicker", what="kicks", stats_name="Kicking stats", lead=LEAD, table="kicking", who="K",
    groups={"K": "Kickers"}, main={"K": "points"}, hero={"K": ("fg_pct", "fg_made_50", "fg_long", "points")}, behind=KICKS,
    board=board, board_notes=board_notes, tiles=tiles, middle=distances, rows=defence.with_kicks, studio=("kickers", "kicker"),
    volume=lambda r: f"{r['fg_att']} field goal attempts in {r['team_games']} team games, and it takes one per game",
    log=[Col("points", "Pts", ".0f", phone=True), Col("points", "", kind="bar"), Col("fg", "FG", defence.aligned, phone=True), *BY_BAND,
         Col("fg_long", "Long", ".0f", phone=True), Col("pat", "XP", defence.aligned), WINNERS],
    career=[Col("fg", "FG", defence.aligned, phone=True), Col("fg_pct", "FG %", ".1f", phone=True), *BY_BAND, Col("fg_long", "Long", ".0f"),
            Col("pat", "XP", defence.aligned), WINNERS, Col("points", "Pts", ",.0f", phone=True)],
    total=lambda t: f"{t['fg_made']:,.0f} of {t['fg_att']:,.0f} field goals ({t['fg_pct']:.1f}%), {t['points']:,.0f} points",
    peer_note=POINTS_NOTE, log_note="Made/tried. – under Long = no field goal made.", career_note=" · made/tried"))
