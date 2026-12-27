"""Situational splits against the league, shared by the player and team pages.

A rate here is the split's total over its plays. The league's is the same division on the
mart's 'LEAGUE' row: every play in that role and season, so a heavy-volume player counts
for more, exactly as in the league's own totals.
"""

import pandas as pd
import streamlit as st

import components as ui
from components import Col

SMALL = 30  # plays; a split under this is marked, not hidden

SITUATIONS = [
    ("down", "1", "1st down"), ("down", "2", "2nd down"), ("down", "3", "3rd down"), ("down", "4", "4th down"),
    ("distance", "short", "1–3 yards to go"), ("distance", "medium", "4–6 yards to go"),
    ("distance", "long", "7+ yards to go"),
    ("red_zone", "inside 20", "Inside the 20"), ("red_zone", "outside 20", "Outside the 20"),
    ("quarter", "1", "1st quarter"), ("quarter", "2", "2nd quarter"), ("quarter", "3", "3rd quarter"),
    ("quarter", "4", "4th quarter"), ("quarter", "OT", "Overtime"),
    ("score", "within 8", "Score within 8"), ("score", "ahead by 9+", "Ahead by 9+"),
    ("score", "behind by 9+", "Behind by 9+"),
]
HEADINGS = {"down": "Down", "distance": "Yards to go", "red_zone": "Field position", "quarter": "Quarter",
            "score": "Score"}
PLAYER_ROLES = {"passing": "Passing", "rushing": "Rushing", "receiving": "Receiving"}
TEAM_ROLES = {"offence": "Offence", "defence": "Defence"}
PLAY_WORD = {"passing": "dropbacks", "rushing": "carries", "receiving": "targets",
             "offence": "plays", "defence": "plays faced"}
PLAY_TERM = {"passing": "dropback", "rushing": "carries", "receiving": "target"}
TOTALS = ["plays", "epa", "successes", "pass_attempts", "completions"]


def roles_of(splits: pd.DataFrame, player_id: str) -> list[str]:
    """The roles a player has splits in, busiest first."""
    if splits.empty:
        return []
    # one split covers every play once, so its sum is the role's volume
    d = splits[(splits["entity"] == "player") & (splits["entity_id"] == player_id) & (splits["split"] == "quarter")]
    return d.groupby("role")["plays"].sum().sort_values(ascending=False).index.tolist()


def _rates(t: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({"epa_play": t["epa"] / t["plays"], "success": 100 * t["successes"] / t["plays"],
                         "cmp": 100 * t["completions"] / t["pass_attempts"].where(t["pass_attempts"] > 0)})


def compare(splits: pd.DataFrame, entity: str, role: str, entity_id: str) -> pd.DataFrame:
    """One row per situation with plays in it, in SITUATIONS order, with gaps to the league."""
    side = splits[(splits["entity"] == entity) & (splits["role"] == role)]
    keys = ["split", "value"]
    league = _rates(side[side["entity_id"] == "LEAGUE"].set_index(keys)[TOTALS])
    mine = side[side["entity_id"] == entity_id].set_index(keys)[TOTALS]
    out = _rates(mine)
    out = out.join((out - league.reindex(out.index)).add_suffix("_diff"))
    out.insert(0, "plays", mine["plays"])
    labels = pd.Series({(s, v): label for s, v, label in SITUATIONS})
    out.insert(0, "situation", labels.reindex(out.index))
    return out.reindex([k for k in labels.index if k in out.index])


def grouped(t: pd.DataFrame, better: int = 1) -> tuple[pd.DataFrame, pd.DataFrame]:
    """The table as printed, a heading above each kind of situation, and which cells are bold.

    `edge` is the EPA gap turned so that right is better: a defence wants a negative one.
    A split under SMALL plays has no bar, or one wild afternoon would set the scale.
    """
    def text(v, fmt):
        return "–" if pd.isna(v) else format(v, fmt)
    blank = dict.fromkeys(["plays", "epa_play", "epa_play_diff", "success", "success_diff", "cmp", "cmp_diff"], "")
    rows = []
    for split, group in t.groupby(level=0, sort=False):
        rows.append({"situation": HEADINGS[split], **blank, "edge": None, "heading": True})
        for r in group.to_dict("records"):
            rows.append({"situation": r["situation"], "plays": f"{r['plays']:,.0f}{'*' if r['plays'] < SMALL else ''}",
                         "epa_play": text(r["epa_play"], "+z.3f"), "epa_play_diff": text(r["epa_play_diff"], "+z.3f"),
                         "success": text(r["success"], ".1f"), "success_diff": text(r["success_diff"], "+z.1f"),
                         "cmp": text(r["cmp"], ".1f"), "cmp_diff": text(r["cmp_diff"], "+z.1f"),
                         "edge": better * r["epa_play_diff"] if r["plays"] >= SMALL else None, "heading": False})
    out = pd.DataFrame(rows)
    out["edge"] = out["edge"].astype(float)
    return out, out[["heading"]].rename(columns={"heading": "situation"})


def ends(big: pd.DataFrame, plays: str) -> list[tuple[str, str, str]]:
    """Tiles for the situations furthest above and below the league. `edge` is positive when
    better, for a defence too. A best that is still behind the league isn't called one."""
    hi, lo = big.loc[big["edge"].idxmax()], big.loc[big["edge"].idxmin()]

    def says(r):
        size = f"{abs(r['edge']):.3f}"
        gap = "level with the league" if not size.strip("0.") else \
            f"{size} EPA a play {'better' if r['edge'] > 0 else 'worse'} than the league"
        return f"{gap}, on {r['plays']} {plays}"
    return [("Best situation" if hi["edge"] > 0 else "Closest to the league", hi["situation"], says(hi)),
            ("Worst situation" if lo["edge"] < 0 else "Smallest edge", lo["situation"], says(lo))]


def render(splits: pd.DataFrame, entity: str, role: str, entity_id: str, season: int) -> None:
    t = compare(splits, entity, role, entity_id)
    if t.empty:
        ui.note(f"No situational splits for {season}.")
        return
    defence = role == "defence"
    rows, bold = grouped(t, -1 if defence else 1)
    # a phone keeps the gap and its bar, which is what the pane is about
    cols = [Col("situation", "Situation", left=True, phone=True), Col("plays", "Plays", phone=True, term=PLAY_TERM.get(role)),
            Col("epa_play", "EPA/play"), Col("epa_play_diff", "vs league", phone=True),
            Col("edge", "← worse, better →", kind="div", phone=True),
            Col("success", "Success %"), Col("success_diff", "vs league")]
    if role != "rushing":
        cols += [Col("cmp", "Cmp %"), Col("cmp_diff", "vs league")]
    table, reading = st.columns([68, 32])
    with table:
        ui.section({**PLAYER_ROLES, **TEAM_ROLES}[role] + " by situation",
                   f"bar = [[EPA per play]] against the league · plays = {PLAY_WORD[role]}" if role in PLAY_TERM else
                   "bar = [[EPA per play]] against the league",
                   graphic=ui.graphic("situations", **{entity: entity_id}, season=season, role=role))
        ui.table(rows, cols, bold=bold)
    with reading:
        ui.section("Reading the splits")
        big = rows.dropna(subset=["edge"])
        if len(big) > 1:
            ui.stat_tiles(ends(big, PLAY_WORD[role]))
            ui.note(f"Picked from situations with at least {SMALL} {PLAY_WORD[role]}.")
        who = f"all {TEAM_ROLES[role].lower()}s" if entity == "team" else f"all {PLAY_WORD[role]}"
        ui.note("Defence rows are what the opponents did, so below the league is better. The bars are turned to match: "
                "**right, in blue, is better than the league**; left, in orange, is worse." if defence else
                "**Bars to the right, in blue, are better than the league**; to the left, in orange, worse.")
        ui.note(
            (f"* under {SMALL} {PLAY_WORD[role]}, so no bar. " if (t["plays"] < SMALL).any() else "")
            + "Small samples are noisy: a few big plays can decide a split, so read these as what happened, "
            "not as a lasting trait.")
        ui.note(
            f"League = {who} that season, total over total. [[Success|success]] = a play with positive EPA. "
            + ("Completion % leaves out sacks. " if role not in ("rushing", "receiving") else "")
            + "Regular season; spikes and kneels left out.")


def render_player(splits: pd.DataFrame, player_id: str, season: int, slot=st) -> None:
    """`slot` is where the role control goes, for a player with more than one."""
    if splits.empty:
        ui.note(f"Situational splits for {season} aren't in the data loaded here yet.")
        return
    roles = roles_of(splits, player_id)
    if not roles:
        ui.note(f"No splits for {season}: they need at least 20 dropbacks, carries or targets in the season.")
        return
    role = roles[0]
    if len(roles) > 1:
        role = slot.segmented_control("Plays", roles, default=roles[0], required=True,
                                      format_func=PLAYER_ROLES.get, key=f"sit_role_{player_id}_{season}")
    render(splits, "player", role, player_id, season)


def render_team(splits: pd.DataFrame, team: str, season: int) -> None:
    if splits.empty:
        ui.note(f"Situational splits for {season} aren't in the data loaded here yet.")
        return
    role = st.segmented_control("Side of the ball", list(TEAM_ROLES), default="offence", required=True,
                                format_func=TEAM_ROLES.get, key=f"sit_side_{team}")
    render(splits, "team", role, team, season)
