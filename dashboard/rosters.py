"""What the All Players page works out: finding someone by name, and a career in words.

Pure pandas: frames come in, nothing is loaded here. A value the sources don't have is said to be
"not recorded", never 0.
"""

import unicodedata

import pandas as pd

MISSING = "not recorded"
SNAPS_FROM = 2012  # the first season of snap counts
GROUPS = {"QB": "Quarterbacks", "RB": "Running backs", "WR": "Wide receivers", "TE": "Tight ends", "OL": "Offensive linemen",
          "DL": "Defensive linemen", "LB": "Linebackers", "DB": "Defensive backs", "K": "Kickers", "P": "Punters",
          "LS": "Long snappers", "Other": "Position not recorded"}
POSITIONS = {"QB": "quarterback", "RB": "running back", "FB": "fullback", "WR": "wide receiver", "TE": "tight end",
             "OL": "offensive lineman", "T": "tackle", "G": "guard", "C": "centre", "DL": "defensive lineman", "DE": "defensive end",
             "DT": "defensive tackle", "NT": "nose tackle", "LB": "linebacker", "ILB": "inside linebacker", "OLB": "outside linebacker",
             "MLB": "middle linebacker", "DB": "defensive back", "CB": "cornerback", "S": "safety", "SS": "strong safety",
             "FS": "free safety", "K": "kicker", "P": "punter", "LS": "long snapper", "PR": "punt returner", "KR": "kick returner"}
STATUS = {"ACT": "Active", "INA": "Inactive", "DEV": "Practice squad", "CUT": "Released", "RET": "Retired", "SUS": "Suspended",
          "TRC": "Left the team", "TRD": "Left the team", "TRT": "Left the team", "UFA": "Free agent", "RFA": "Free agent",
          # injured lists for the most part, but the code doesn't say which
          **dict.fromkeys(["RES", "RSN", "RSR", "PUP", "NWT", "EXE", "E14"], "Reserve list")}


def key(name) -> str:
    """Letters only, so "aj brown" finds A.J. Brown and "amon ra" finds Amon-Ra."""
    plain = unicodedata.normalize("NFKD", str(name)).lower()
    return "".join(c for c in plain if c.isascii() and c.isalnum())


def find(players: pd.DataFrame, name: str = "", group: str | None = None) -> pd.DataFrame:
    """The players whose name contains `name`, exact names first and then the most recent. They need a
    `key` column: key() of the name."""
    want, keys = key(name), players["key"]
    keep = keys.str.contains(want, regex=False)
    if group:
        keep &= players["group"] == group
    d = players[keep]
    return d.assign(exact=keys[keep] == want).sort_values(["exact", "last_season", "player_name"], ascending=[False, False, True])


def years(first, last) -> str:
    return f"{int(first)}" if first == last else f"{int(first)}–{int(last)}"


def draft_text(r) -> str:
    """ "2021, round 1, pick 7", with whatever of it is known."""
    if pd.isna(r.draft_status):
        return MISSING
    if r.draft_status == "Undrafted":
        return "undrafted"
    return ", ".join(t for t in (f"{r.draft_year:.0f}", "" if pd.isna(r.draft_round) else f"round {r.draft_round:.0f}",
                                 "" if pd.isna(r.draft_pick) else f"pick {r.draft_pick:.0f}") if t)


def position(r) -> str:
    return POSITIONS.get(r.position, "position " + MISSING)


def season_text(s, season: int) -> str:
    """ "In 2024: 17 games and 1,104 snaps", or that nothing says."""
    if pd.isna(s["games"]):
        return f"On a roster in {season}; games and snaps are recorded from {SNAPS_FROM} on"
    snaps = s[["offense_snaps", "defense_snaps", "special_teams_snaps"]].sum()
    return f"In {season}: {s['games']:.0f} game{'' if s['games'] == 1 else 's'} and {snaps:,.0f} snaps"


def height_text(inches) -> str:
    return "–" if pd.isna(inches) else f"{int(inches) // 12} ft {int(inches) % 12} in"


def games_tile(r, seasons: pd.DataFrame) -> tuple[str, str]:
    """(games, which games those are): the snap counts for a career they cover, and otherwise the draft
    records, which drafted players have."""
    counted = seasons["games"].sum()
    if r.first_season >= SNAPS_FROM:
        return f"{counted:,.0f}", "regular season"
    if pd.notna(r.career_games):
        return f"{r.career_games:,.0f}", "regular season, career"
    if r.last_season >= SNAPS_FROM:
        return f"{counted:,.0f}", f"since {SNAPS_FROM}; earlier {MISSING}"
    return "–", MISSING
