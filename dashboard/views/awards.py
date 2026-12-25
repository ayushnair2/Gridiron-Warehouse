"""Award races: each candidate's model estimate, what drives it, and how far to trust it."""

import pandas as pd
import streamlit as st

import awardnotes
import components as ui
from components import Col
from warehouse import latest_snapshot, snapshot_caption, teams

AWARD_LABELS = {"MVP": "Most Valuable Player", "OPOY": "Offensive Player of the Year",
                "OROY": "Offensive Rookie of the Year"}
FACTOR_LABELS = {"epa_z": "EPA vs position", "yards_z": "yards vs position",
                 "tds_z": "TDs vs position", "win_pct": "team win %", "is_qb": "QB",
                 "is_rb": "RB", "is_rookie": "rookie"}
RACING, SHOWN = 6, 12

QB_ONLY_SNAPSHOT = "This snapshot is from an earlier model that considered only quarterbacks for MVP."
MVP_KNOWN_MISS = (
    "**Lamar Jackson, 2023 MVP.** With that season held out the model gave Jackson 2.0% (8th of "
    "78 candidates), and ranked Jackson 10th from week 15. Baltimore's 13–4 was the best record in the "
    "field, but Jackson ranked 9th among quarterbacks in EPA (45), and the model weighs production more "
    "than team record."
)


def main_factors(row: pd.Series, n: int = 2) -> list[str]:
    """The features pushing hardest on this candidate's odds, with their direction."""
    contrib = {c[len("CONTRIB_"):].lower(): row[c] for c in row.index
               if c.startswith("CONTRIB_") and pd.notna(row[c])}
    top = sorted(contrib.items(), key=lambda kv: abs(kv[1]), reverse=True)[:n]
    words = [f"{'+' if v > 0 else '−'} {FACTOR_LABELS.get(k, k)}" for k, v in top]
    return words + ["–"] * (n - len(words))


LEAD = ("Who is likely to win each award if the season finishes as projected, according to a model trained on past "
        "winners. A higher [[estimate|estimate]] means the season looks more like a winning one.")
races = latest_snapshot("AWARD_PROBABILITIES")
if races.empty:
    ui.page("Award Races", LEAD)
    st.info("No award probabilities published yet. The weekly pipeline's project task writes them.")
    st.stop()

ui.page("Award Races", LEAD, f"{snapshot_caption(races)} · <b>percentages are model estimates</b>, not betting odds or polls")
with ui.controls():
    award = st.segmented_control("Award", list(AWARD_LABELS), default="MVP", key="award") or "MVP"
r = races[races["AWARD"] == award].sort_values("PROB", ascending=False)
if r.empty:
    st.info(f"No candidates published for {AWARD_LABELS[award]}.")
    st.stop()

season, week = int(r["SEASON"].iloc[0]), int(r["AS_OF_WEEK"].iloc[0])
old_model = awardnotes.older_model(races)
hist, live = latest_snapshot("AWARD_BACKTEST"), latest_snapshot("AWARD_IN_PROGRESS_BACKTEST")


def player(pid):
    return ui.link("player", player=pid, season=season)


# --- focal point: the race -----------------------------------------------------------------
ui.section(AWARD_LABELS[award], f"top {min(RACING, len(r))} of {len(r)} candidates · bars run from 0 to 100%")
ui.race([(c.PLAYER_NAME, f"{c.POSITION} {c.TEAM}", c.PROB, player(c.PLAYER_ID)) for c in r.head(RACING).itertuples()])
if award == "MVP" and old_model:
    st.info(QB_ONLY_SNAPSHOT)
elif award == "MVP":
    ui.note(awardnotes.POSITION_RULE)
elif award == "OPOY" and not old_model and not hist.empty and (caution := awardnotes.opoy_note(hist)):
    ui.note(caution)

left, right = st.columns([70, 30])

# --- why -----------------------------------------------------------------------------------
with left:
    ui.section("Why", "the two things pushing hardest: + helps, − hurts")
    t = r.head(SHOWN).set_index("PLAYER_ID", drop=False)
    t[["first", "second"]] = [main_factors(row) for _, row in t.iterrows()]
    info = teams()
    ui.table(t, [Col("PLAYER_NAME", "Player", left=True, phone=True), Col("POSITION", "Pos", left=True, kind="dim"),
                 Col("TEAM", "Team", left=True, kind="dim"), Col("PROB", "Model est.", ".1%"),
                 Col("first", "Biggest factor", left=True, phone=True), Col("second", "Next factor", left=True),
                 Col("EPA", "Proj. EPA", ".1f"),
                 Col("YARDS", "Proj. yds", ",.0f"), Col("TDS", "Proj. TD", ".1f"),
                 Col("WIN_PCT", "Team win %", ".0%")],
             rank=True, links=pd.Series({pid: player(pid) for pid in t.index}),
             swatches=pd.Series({pid: ui.team_swatch(c, info) for pid, c in t["TEAM"].items()}))
    ui.note("**Vs position** compares a player with the other candidates at the same position. Stats are projected "
            "season totals: to date, plus the projection for the games left. Each candidate is scored by a logistic "
            "regression, then the scores are scaled so the whole field adds up to 100%.")

# --- how far to trust it ---------------------------------------------------------------------
with right:
    ui.section("How far to trust it", "past races it was tested on")
    if hist.empty:
        ui.note("No backtest published yet.")
    else:
        h = hist[hist["AWARD"] == award].iloc[0]

        def record(label, row, key):
            n = int(row["SEASONS"])
            return label, f"{int(row[f'{key}_MODEL'])} of {n}", f"EPA ranking: {int(row[f'{key}_EPA'])} of {n}"
        tiles, at_week = [], ""
        lw = live[(live["AWARD"] == award) & (live["WEEK"] <= week)] if not live.empty else live
        if not lw.empty:
            lw = lw.sort_values("WEEK").iloc[-1]
            w = int(lw["WEEK"])
            tiles = [record(f"Week {w}: top pick won", lw, "TOP1"), record(f"Week {w}: in its top 3", lw, "TOP3")]
            at_week = f" The week-{w} figures score past races from projected totals, so they are closer to a race in progress."
        tiles += [record("Season end: top pick won", h, "TOP1"), record("Season end: in its top 3", h, "TOP3")]
        ui.stat_tiles(tiles)
        ui.note(f"Each season was scored by a model that never saw it.{at_week} EPA ranking lists the same players by "
                f"[[EPA]] alone. [[Log loss]], lower is better: {h['LOGLOSS_MODEL']:.2f}, against {h['LOGLOSS_EPA']:.2f} for EPA alone.")

# --- what it assumes, and where it went wrong ---------------------------------------------------
missed = award == "MVP" and not old_model
boxes = st.columns(2) if missed else [st.container()]
with boxes[0]:
    ui.section("Assumptions")
    ui.note("**Small sample:** the model is scored on 12 races (2014–2025), so one race moves these figures a lot. "
            "**Winners only:** no reachable source had full voting results, so the model can't tell a landslide from a "
            "near miss. **No missed games:** projected totals assume every remaining game is played.")
if missed:
    with boxes[1]:
        ui.section("Known miss")
        ui.note(MVP_KNOWN_MISS)
