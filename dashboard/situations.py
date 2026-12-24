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
PLAYER_ROLES = {"passing": "Passing", "rushing": "Rushing", "receiving": "Receiving"}
TEAM_ROLES = {"offence": "Offence", "defence": "Defence"}
PLAY_WORD = {"passing": "dropbacks", "rushing": "carries", "receiving": "targets",
             "offence": "plays", "defence": "plays faced"}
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


def render(splits: pd.DataFrame, entity: str, role: str, entity_id: str, season: int) -> None:
    t = compare(splits, entity, role, entity_id)
    if t.empty:
        st.info(f"No situational splits for {season}.")
        return
    cols = [Col("situation", "Situation", left=True),
            Col("plays", PLAY_WORD[role].capitalize(), lambda v: f"{v:,.0f}{'*' if v < SMALL else ''}"),
            Col("epa_play", "EPA/play", ".3f"), Col("epa_play_diff", "vs league", "+.3f"),
            Col("success", "Success %", ".1f"), Col("success_diff", "vs league", "+.1f")]
    if role != "rushing":
        cols += [Col("cmp", "Cmp %", ".1f"), Col("cmp_diff", "vs league", "+.1f")]
    ui.table(t.reset_index(drop=True), cols)
    who = f"all {TEAM_ROLES[role].lower()}s" if entity == "team" else f"all {PLAY_WORD[role]}"
    # escaped: a leading asterisk would turn the caption into a bullet
    few = f"\\* under {SMALL} {PLAY_WORD[role]}. " if (t["plays"] < SMALL).any() else ""
    st.caption(
        few + "Small samples are noisy: a few big plays can decide a split, so read these as what happened, "
        f"not as a lasting trait. League = {who} that season, total over total. Success = a play with positive EPA. "
        + ("Defence rows are what the opponents did, so below the league is better. " if role == "defence" else "")
        + ("Completion % leaves out sacks. " if role not in ("rushing", "receiving") else "")
        + "Regular season; spikes and kneels left out.")


def render_player(splits: pd.DataFrame, player_id: str, season: int) -> None:
    if splits.empty:
        st.info(f"Situational splits for {season} aren't in the data loaded here yet.")
        return
    roles = roles_of(splits, player_id)
    if not roles:
        st.info(f"No splits for {season}: they need at least 20 dropbacks, carries or targets in the season.")
        return
    role = roles[0]
    if len(roles) > 1:
        role = st.segmented_control("Role", roles, default=roles[0], required=True,
                                    format_func=PLAYER_ROLES.get, key=f"sit_role_{player_id}_{season}")
    render(splits, "player", role, player_id, season)


def render_team(splits: pd.DataFrame, team: str, season: int) -> None:
    if splits.empty:
        st.info(f"Situational splits for {season} aren't in the data loaded here yet.")
        return
    role = st.segmented_control("Side", list(TEAM_ROLES), default="offence", required=True,
                                format_func=TEAM_ROLES.get, key=f"sit_side_{team}")
    render(splits, "team", role, team, season)
