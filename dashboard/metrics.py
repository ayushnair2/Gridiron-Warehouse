"""Season metrics, qualifiers and percentiles for the player and explorer pages.

Every rate is a season total divided by a season total (yards / attempts), never an
average of per-game rates: a 40-attempt game and a 15-attempt game are not equal
evidence. Pure pandas, so it is tested without Streamlit or a database.
"""

import re
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

GROUP_OF = {"QB": "QB", "RB": "RB", "FB": "RB", "WR": "WR", "TE": "TE"}
GROUPS = ["QB", "RB", "WR", "TE"]
GROUP_NAMES = {"QB": "QBs", "RB": "RBs", "WR": "WRs", "TE": "TEs"}

# NFL record-book minimums, per game the player's main team has played
QUALIFIER = {
    "QB": ("attempts", 14.0),
    "RB": ("carries", 6.25),
    "WR": ("receptions", 1.875),
    "TE": ("receptions", 1.875),
}

COUNT_COLS = ["games", "dropbacks", "completions", "passing_yards", "passing_tds", "interceptions",
              "sacks", "carries", "rushing_yards", "rushing_tds", "targets", "receptions",
              "receiving_yards", "receiving_tds", "passing_epa", "rushing_epa", "receiving_epa"]


def _div(a: pd.Series, b: pd.Series) -> pd.Series:
    return a / b.where(b > 0)


def passer_rating(attempts, completions, yards, tds, interceptions) -> pd.Series:
    """The NFL's formula on totals. Each of its four parts is held between 0 and 2.375, so the best there is is 158.3."""
    n = attempts.where(attempts > 0)
    parts = [(completions / n - 0.3) * 5, (yards / n - 3) * 0.25, tds / n * 20, 2.375 - interceptions / n * 25]
    return sum(p.clip(0, 2.375) for p in parts) / 6 * 100


PASSER_RATING = ("attempts", "completions", "passing_yards", "passing_tds", "interceptions")


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    fn: Callable[[pd.DataFrame], pd.Series]
    fmt: str
    higher_is_better: bool = True

    def fmt_value(self, v) -> str:
        return "–" if pd.isna(v) else format(v, self.fmt)


# EPA per play is printed with its sign everywhere, since zero is its middle; a season total only
# where it is drawn against zero
METRICS = {m.key: m for m in [
    Metric("total_epa", "Total EPA", lambda d: d["total_epa"], ".1f"),
    Metric("epa_per_play", "EPA / play", lambda d: _div(d["total_epa"], d["plays"]), "+.3f"),
    Metric("epa_per_dropback", "EPA / dropback", lambda d: _div(d["passing_epa"], d["dropbacks"]), "+.3f"),
    Metric("passer_rating", "Passer rating", lambda d: passer_rating(*(d[c] for c in PASSER_RATING)), ".1f"),
    Metric("yards_per_attempt", "Yards / attempt", lambda d: _div(d["passing_yards"], d["attempts"]), ".2f"),
    Metric("completion_pct", "Completion %", lambda d: 100 * _div(d["completions"], d["attempts"]), ".1f"),
    Metric("td_rate", "TD %", lambda d: 100 * _div(d["passing_tds"], d["attempts"]), ".1f"),
    Metric("int_rate", "INT %", lambda d: 100 * _div(d["interceptions"], d["attempts"]), ".1f", False),
    Metric("sack_rate", "Sack %", lambda d: 100 * _div(d["sacks"], d["dropbacks"]), ".1f", False),
    Metric("pass_yds_pg", "Pass yds / game", lambda d: _div(d["passing_yards"], d["games"]), ".1f"),
    Metric("rush_epa_per_carry", "EPA / carry", lambda d: _div(d["rushing_epa"], d["carries"]), "+.3f"),
    Metric("yards_per_carry", "Yards / carry", lambda d: _div(d["rushing_yards"], d["carries"]), ".2f"),
    Metric("rush_yds_pg", "Rush yds / game", lambda d: _div(d["rushing_yards"], d["games"]), ".1f"),
    Metric("rec_epa_per_target", "EPA / target", lambda d: _div(d["receiving_epa"], d["targets"]), "+.3f"),
    Metric("yards_per_target", "Yards / target", lambda d: _div(d["receiving_yards"], d["targets"]), ".2f"),
    Metric("catch_rate", "Catch %", lambda d: 100 * _div(d["receptions"], d["targets"]), ".1f"),
    Metric("targets_pg", "Targets / game", lambda d: _div(d["targets"], d["games"]), ".1f"),
    Metric("rec_yds_pg", "Rec yds / game", lambda d: _div(d["receiving_yards"], d["games"]), ".1f"),
    Metric("total_tds", "Total TDs", lambda d: d["total_tds"], ".0f"),
]}

POSITION_METRICS = {
    "QB": ["epa_per_dropback", "passer_rating", "yards_per_attempt", "completion_pct", "td_rate", "int_rate",
           "sack_rate", "pass_yds_pg", "total_epa"],
    "RB": ["rush_epa_per_carry", "yards_per_carry", "rush_yds_pg", "targets_pg", "rec_yds_pg",
           "total_tds", "total_epa"],
    "WR": ["rec_epa_per_target", "yards_per_target", "catch_rate", "targets_pg", "rec_yds_pg",
           "total_tds", "total_epa"],
}
POSITION_METRICS["TE"] = POSITION_METRICS["WR"]

# the season volume each position's leaderboard is filtered on
VOLUME = {"QB": ("dropbacks", "Dropbacks"), "RB": ("carries", "Carries"),
          "WR": ("targets", "Targets"), "TE": ("targets", "Targets")}


def prepare(seasons: pd.DataFrame) -> pd.DataFrame:
    """Add derived totals, position group and qualification to season-total rows."""
    d = seasons.copy()
    d[COUNT_COLS] = d[COUNT_COLS].fillna(0)
    d["attempts"] = d["dropbacks"] - d["sacks"]  # nflverse pass_attempt counts sacks
    d["total_epa"] = d["passing_epa"] + d["rushing_epa"] + d["receiving_epa"]
    d["plays"] = d["dropbacks"] + d["carries"] + d["targets"]
    d["total_tds"] = d["passing_tds"] + d["rushing_tds"] + d["receiving_tds"]
    d["group"] = d["position"].map(GROUP_OF)
    d["qualified"] = False
    for grp, (col, rate) in QUALIFIER.items():
        rows = d["group"] == grp
        d.loc[rows, "qualified"] = d.loc[rows, col] >= rate * d.loc[rows, "team_games"]
    for key, m in METRICS.items():
        d[key] = m.fn(d)
    return d


def comparison_group(d: pd.DataFrame, season: int, group: str) -> pd.DataFrame:
    return d[(d["season"] == season) & (d["group"] == group) & d["qualified"]]


def percentile(value: float, reference: pd.Series, higher_is_better: bool = True) -> float:
    """Share of the reference group this value beats (ties count half), 0-100."""
    ref = reference.dropna().to_numpy()
    if pd.isna(value) or len(ref) == 0:
        return np.nan
    below = (ref < value).sum() if higher_is_better else (ref > value).sum()
    return 100.0 * (below + 0.5 * (ref == value).sum()) / len(ref)


def percentiles(rows: pd.DataFrame, reference: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    out = pd.DataFrame(index=rows.index)
    for k in keys:
        m = METRICS[k]
        out[k] = [percentile(v, reference[k], m.higher_is_better) for v in rows[k]]
    return out


def rank_in(value: float, reference: pd.Series, higher_is_better: bool = True) -> int | None:
    """1 + how many in the reference group did better (ties share the better rank)."""
    ref = reference.dropna()
    if pd.isna(value) or ref.empty:
        return None
    return 1 + int((ref > value).sum() if higher_is_better else (ref < value).sum())


def rank_text(row: pd.Series, column: str, reference: pd.DataFrame, group: str,
              higher_is_better: bool = True, *, fmt: str) -> str:
    """ "3rd of 29 QBs" for a qualified player; empty otherwise, since the player isn't in that group.
    `fmt` is how the page prints the number."""
    if not row.get("qualified", False) or reference.empty:
        return ""
    # ranked as printed: two players shown level share a place
    places = int(re.search(r"\.(\d+)", fmt).group(1)) + 2 * fmt.endswith("%")
    r = rank_in(round(row[column], places), reference[column].round(places), higher_is_better)
    if r is None:
        return ""
    suffix = "th" if 10 <= r % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(r % 10, "th")
    return f"{r}{suffix} of {len(reference)} {GROUP_NAMES[group]}"


def qualifier_text(group: str) -> str:
    col, rate = QUALIFIER[group]
    return f"{rate:g} {col} per team game"


# plays per team game for a team's list of top players: one trick play is not a season
TEAM_LIST_MIN = 2


def season_tiles(r: pd.Series, group: str | None, ref: pd.DataFrame) -> list[tuple[str, str, str, str]]:
    """The player page's headline figures: (label, text, rank or context, the column ranked or "")."""
    def n(v, fmt=",.0f"):
        return "–" if pd.isna(v) else format(v, fmt)

    def tile(label, column, fmt, context):
        return label, n(r[column], fmt), (rank_text(r, column, ref, group, fmt=fmt) if group else "") or context, column
    epa = tile("Total EPA", "total_epa", ".1f", f"{n(r['epa_per_play'], '+.3f')} per play")
    scrimmage = n(r["rushing_yards"] + r["receiving_yards"])
    if group == "QB":
        return [
            tile("Pass yards", "passing_yards", ",.0f", f"{n(r['pass_yds_pg'], '.1f')} per game"),
            tile("Pass TD", "passing_tds", ",.0f", f"{n(r['interceptions'])} INT"),
            tile("EPA / dropback", "epa_per_dropback", "+.3f", f"{n(r['dropbacks'])} dropbacks"),
            ("Completion", f"{r['completion_pct']:.1f}%" if r["attempts"] else "–", f"{n(r['completions'])} of {n(r['attempts'])}", ""),
            epa,
            ("Rush yards", n(r["rushing_yards"]), f"{n(r['carries'])} carries · {n(r['rushing_tds'])} TD", ""),
        ]
    if group == "RB":
        return [
            tile("Rush yards", "rushing_yards", ",.0f", f"{n(r['yards_per_carry'], '.2f')} per carry"),
            tile("Rush TD", "rushing_tds", ",.0f", f"{n(r['carries'])} carries"),
            tile("Yards / carry", "yards_per_carry", ".2f", f"{n(r['carries'])} carries"),
            ("Receptions", n(r["receptions"]), f"{n(r['targets'])} targets · {n(r['receiving_yards'])} yds", ""),
            epa,
            ("Scrimmage yards", scrimmage, f"{n(r['total_tds'])} total TD", ""),
        ]
    if group in ("WR", "TE"):
        return [
            tile("Rec yards", "receiving_yards", ",.0f", f"{n(r['rec_yds_pg'], '.1f')} per game"),
            tile("Receptions", "receptions", ",.0f", f"{n(r['targets'])} targets"),
            tile("Rec TD", "receiving_tds", ",.0f", f"{n(r['total_tds'])} total TD"),
            tile("Yards / target", "yards_per_target", ".2f", f"{n(r['receptions'])} of {n(r['targets'])} caught"),
            epa,
            tile("EPA / target", "rec_epa_per_target", "+.3f", "receiving only"),
        ]
    return [("Games", n(r["games"]), "", ""), epa, ("Scrimmage yards", scrimmage, "", "")]


# --- side by side ----------------------------------------------------------------------------

COMPARE_COUNTS = {
    "QB": [("passing_yards", "Pass yards", ",.0f"), ("passing_tds", "Pass TD", ".0f"),
           ("interceptions", "INT", ".0f"), ("rushing_yards", "Rush yards", ",.0f")],
    "RB": [("rushing_yards", "Rush yards", ",.0f"), ("rushing_tds", "Rush TD", ".0f"),
           ("receptions", "Receptions", ".0f"), ("receiving_yards", "Rec yards", ",.0f")],
    "WR": [("receptions", "Receptions", ".0f"), ("receiving_yards", "Rec yards", ",.0f"),
           ("receiving_tds", "Rec TD", ".0f"), ("targets", "Targets", ".0f")],
}
COMPARE_COUNTS["TE"] = COMPARE_COUNTS["WR"]


def compare_rows(group: str) -> list[tuple[str, str, str, bool]]:
    """(column, label, format, higher is better) for each line of a comparison, counts before rates."""
    return ([("games", "Games", ".0f", True)]
            + [(c, label, fmt, c != "interceptions") for c, label, fmt in COMPARE_COUNTS[group]]
            + [(k, METRICS[k].label, METRICS[k].fmt, METRICS[k].higher_is_better) for k in POSITION_METRICS[group]])


def player_index(seasons: pd.DataFrame) -> pd.DataFrame:
    """One row per player for search: latest season's name, position and team.

    The label carries position, team and season so two players with the same name
    (or the same abbreviated name) can be told apart; player_id stays the key.
    """
    latest = seasons.sort_values(["season", "plays"]).groupby("player_id").tail(1)
    latest = latest.sort_values(["season", "plays"], ascending=[False, False]).set_index("player_id")
    label = (latest["player_name"] + " · " + latest["position"].fillna("?") + " · "
             + latest.get("last_team_then", latest["last_team"]) + " " + latest["season"].astype(str))
    dup = label.duplicated(keep=False)
    label[dup] = label[dup] + " · " + label[dup].index
    latest["label"] = label
    return latest
