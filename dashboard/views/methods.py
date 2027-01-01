"""Methods: how well the models hold up, what the terms mean, and the tests behind both."""

import altair as alt
import pandas as pd
import statsmodels.api as sm
import streamlit as st

import awardnotes
import components as ui
import glossary
import seasonhub as hub
import theme
from components import Col
from warehouse import latest_snapshot, snapshot_caption, team_games, team_splits

GROUPS = {"QB": "QB", "RB": "RB", "WRTE": "WR/TE"}
TARGETS = {"epa": "EPA", "yards": "Yards", "tds": "TDs"}
AWARDS = {"MVP": "MVP", "OPOY": "Offensive player", "OROY": "Offensive rookie"}
DEFENCE = {"DPOY": "Defensive player", "DROY": "Defensive rookie"}
# the terms that unlock the rest of the site, by column; every other entry goes under "More terms"
TERM_COLUMNS = [("Measuring a play", ["epa", "epa_play", "success", "wp"]),
                ("Comparing players", ["qualified", "percentile", "cpoe", "target_share"]),
                ("Judging a model", ["estimate", "range80", "mae", "pace"])]

bt, totals = latest_snapshot("PROJECTION_BACKTEST"), latest_snapshot("PROJECTION_BACKTEST_TOTALS")
aw, ip = latest_snapshot("AWARD_BACKTEST"), latest_snapshot("AWARD_IN_PROGRESS_BACKTEST")
# the defensive awards were added later and are held against other baselines, so they get their own tables
aw_d, ip_d = (d if d.empty else d[d["AWARD"].isin(DEFENCE)] for d in (aw, ip))
aw, ip = (d if d.empty else d[d["AWARD"].isin(AWARDS)] for d in (aw, ip))
old_model = awardnotes.older_model(latest_snapshot("AWARD_PROBABILITIES"))
splits = team_splits()  # halves split at week 9: see queries.py
# a team with a nearly empty half would be a high-leverage point built on noise
fit_df = splits[(splits.early_games >= 3) & (splits.late_games >= 3)].dropna(subset=["early_epa", "late_epa"])
model = sm.OLS(fit_df.late_epa, sm.add_constant(fit_df.early_epa)).fit() if len(fit_df) >= 3 else None

ui.page("Methods", "How this site is built, how good its models are, and what its numbers mean. The projection, award and game models were "
        "tested on seasons they had not seen, and the misses are listed beside the hits.",
        f"Projection and award tests: {snapshot_caption(bt)}" if not bt.empty else "")

# --- the pipeline behind the site -------------------------------------------------------------
played = team_games()
ui.section("How it's built", "" if played.empty else
           f"{played['game_id'].nunique():,} games of play-by-play, {played['season'].min()}–{played['season'].max()}")
ui.steps([
    ("Sources", "nflverse's public data: play-by-play and player stats since 1999, rosters, schedules, snap counts, coverage "
                "stats, injuries and the draft."),
    ("Ingest", "Python loads them into the warehouse: Snowflake until December 2026, DuckDB since. Each run checks the rows and columns, "
               "then swaps the data in one transaction, so a failed load changes nothing."),
    ("Layers", "dbt cleans each source in a staging view, then builds tables at one grain each, such as a row per player "
               "per game."),
    ("Tests", "dbt tests each table before building what depends on it: keys, ranges, and totals against nflverse's official "
              "stats, Pro Football Reference and final scores. A failure stops the run before the models."),
    ("Models", "Ridge and logistic regressions are retrained on the tested tables, then scored below."),
    ("Weekly refresh", "Airflow runs the chain every Tuesday on GitHub Actions and publishes a snapshot of the results. The "
                       "hosted site reads only that, so it holds no database login."),
])
ui.note(f"The code, the design decisions and the known limitations are [on GitHub]({ui.REPO_URL}).")

# --- focal point: the scorecard ------------------------------------------------------------
if not bt.empty:
    bt = bt.sort_values(["POSITION_GROUP", "TARGET"]).reset_index(drop=True)
    bt["beats"] = bt["MAE_PRED"] < bt["MAE_SHRUNK"]
score = []
if not aw.empty:
    mvp = aw[aw["AWARD"] == "MVP"].iloc[0]
    score.append(("MVP model: its top pick won", f"{int(mvp['TOP1_MODEL'])} of {int(mvp['SEASONS'])}",
                  f"past seasons, from full-season stats. The winner was in its top 3 in {int(mvp['TOP3_MODEL'])}."))
    opoy, oroy = (aw[aw["AWARD"] == a].iloc[0] for a in ("OPOY", "OROY"))
    score.append(("Offensive player: top pick won", f"{int(opoy['TOP1_MODEL'])} of {int(opoy['SEASONS'])}",
                  f"offensive rookie: {int(oroy['TOP1_MODEL'])} of {int(oroy['SEASONS'])}"))
if len(aw_d) == len(DEFENCE):
    dpoy, droy = (aw_d[aw_d["AWARD"] == a].iloc[0] for a in DEFENCE)
    score.append(("Defensive player: top pick won", f"{int(dpoy['TOP1_MODEL'])} of {int(dpoy['SEASONS'])}",
                  f"ranking by sacks alone: {int(dpoy['TOP1_SACKS'])}. Defensive rookie: {int(droy['TOP1_MODEL'])} of {int(droy['SEASONS'])}, "
                  f"by sacks {int(droy['TOP1_SACKS'])}"))
if not bt.empty:
    score.append(("Projections beat the simple rule", f"{int(bt['beats'].sum())} of {len(bt)}",
                  "position and stat pairs, per game, against a player's own pace adjusted for few games"))
if not totals.empty:
    score.append(("80% ranges held", f"{totals['COVERAGE_80'].min():.0%}–{totals['COVERAGE_80'].max():.0%}",
                  "of the time by position and stat, on past season totals. The aim is 80%"))
if model is not None:
    score.append(("First half explains", f"{model.rsquared:.0%}", "of the differences between teams in the second half of a season"))
if score:
    ui.section("How good are the models?", "awards and projections are tested on seasons they never saw")
    ui.hero(score)


# --- what the words mean ---------------------------------------------------------------------
def entry(key):
    text = glossary.TERMS[key]
    name, _, rest = text.partition(": ")
    ui.note(f"**{name}:** {rest[:1].upper()}{rest[1:]}")


for box, (heading, keys) in zip(st.columns(len(TERM_COLUMNS)), TERM_COLUMNS):
    with box:
        ui.section(heading)
        for key in keys:
            entry(key)
listed = {k for _, keys in TERM_COLUMNS for k in keys}
rest = [k for k in glossary.TERMS if k not in listed]
with st.expander(f"More terms ({len(rest)})"):
    third = -(-len(rest) // 3)
    for i, box in enumerate(st.columns(3)):
        with box:
            for key in rest[i * third:(i + 1) * third]:
                entry(key)
ui.section("How totals are counted")
ui.note("**Season rates** are season totals divided by season totals (yards ÷ attempts), never an average of per-game "
        "rates. **Percentiles** compare a player with the qualified players at the same position that season. "
        "**Defence** is the opponent's offensive row in the same game, so it is EPA per play allowed: lower is better. "
        "**Laterals:** yards and touchdowns gained after a lateral go to the player who gained them; attempts, targets, "
        "receptions and the play's EPA stay with the player on the snap. On plays with two or more laterals, "
        "play-by-play names only the last lateral receiver.")

# --- projection tests ----------------------------------------------------------------------------
per_game, season_totals = st.columns([58, 42])
named = [Col("group", "Position", left=True, phone=True), Col("target", "Stat", left=True, phone=True)]


def labelled(d):
    return d.assign(group=d["POSITION_GROUP"].map(GROUPS), target=d["TARGET"].map(TARGETS))


with per_game:
    ui.section("Projections, per game", "average miss per game, lower is better")
    if bt.empty:
        ui.note("No backtest published yet.")
    else:
        b = labelled(bt)
        ui.table(b, [*named, Col("MAE_PRED", "Ridge MAE", ".3f", phone=True), Col("MAE_SHRUNK", "Shrunk pace MAE", ".3f", phone=True),
                     Col("MAE_PACE", "Pace MAE", ".3f"), Col("beats", "Beats shrunk pace", lambda v: "yes" if v else "no"),
                     Col("R2_PRED", "Ridge R²", ".3f"), Col("COVERAGE_80", "80% coverage", ".1%"),
                     Col("N", "Snapshots", ",.0f", kind="dim")],
                 bold=b[["beats"]].rename(columns={"beats": "MAE_PRED"}))
        losses = b[~b["beats"]]
        lost = (f" Ridge does not beat shrunk pace on {len(losses)} of {len(b)} rows: "
                + ", ".join(losses["group"] + " " + losses["target"]) + "." if not losses.empty else "")
        ui.note(f"**Ridge** is the model on this site; bold where it beats [[shrunk pace|shrunk]].{lost} Each season was "
                "predicted by a model trained only on earlier seasons. R² is the share of the differences between "
                "players it explains: 1 is perfect, 0 is no better than guessing the average. A snapshot is one player "
                "at one week.")
with season_totals:
    ui.section("Projections, season totals", "average miss over a season")
    if totals.empty:
        ui.note("No backtest published yet.")
    else:
        t = labelled(totals.sort_values(["POSITION_GROUP", "TARGET"]).reset_index(drop=True))
        won = t["MAE_PRED"] < t["MAE_SHRUNK"]
        ui.table(t,
                 [*named, Col("MAE_PRED", "Ridge MAE", ",.1f", phone=True), Col("MAE_SHRUNK", "Shrunk pace MAE", ",.1f"),
                  Col("COVERAGE_80", "80% coverage", ".1%", phone=True),
                  *([Col("COVERAGE_80_BEFORE", "If no games missed", ".1%")] if "COVERAGE_80_BEFORE" in t else []),
                  Col("MISSED_GAMES_SHARE", "Missed a game", ".0%")],
                 bold=won.to_frame("MAE_PRED"))
        lost = ", ".join(t.loc[~won, "group"] + " " + t.loc[~won, "target"])
        ui.note((f"Over a season, ridge does not beat shrunk pace on {lost}. " if lost else "") + ui.coverage_note()
                + (" **If no games missed** is how often the older ranges held on the same rows, when totals assumed every game "
                   "was played." if "COVERAGE_80_BEFORE" in t else ""))

# --- game tests ------------------------------------------------------------------------------------
games_bt, games_cal = latest_snapshot("GAME_BACKTEST"), latest_snapshot("GAME_CALIBRATION")
if not games_bt.empty:
    every = games_bt[games_bt["GAMES_IN"] == "all"].set_index("METHOD")
    ui.section("Game estimates", f"{int(every['GAMES'].iloc[0]):,} past games, ties left out · log loss: lower is better")
    names = {"line": "Betting line", "model": "Model on this site", "record": "Better record", "home": "Home team"}
    ui.table(every.loc[list(names)].assign(name=list(names.values())), [
        Col("name", "Method", left=True, phone=True), Col("PICKED_RIGHT", "Picked right", ".1%", phone=True),
        Col("LOG_LOSS", "Log loss", ".3f", phone=True), Col("BRIER", "Brier score", ".3f")])
    ui.note(hub.against_the_line(games_bt) + f" The model had the lower log loss in {int(every.at['line', 'SEASONS_LOWER_LOG_LOSS'])} of "
            f"{int(every.at['line', 'SEASONS'])} seasons against the line, and in {int(every.at['home', 'SEASONS_LOWER_LOG_LOSS'])} "
            "against always giving the home team its usual chance. Each season was predicted by a model trained only on earlier ones, "
            "from games before that week. The line is never an input. Log loss and the Brier score punish a confident wrong estimate most. "
            "Home teams were given a little too much, most of all in close games.")
    fav = games_cal[games_cal["KIND"] == "favourite"] if not games_cal.empty else games_cal
    if len(fav):
        ui.table(fav.assign(given=[f"{lo:.0%} or more" if hi >= 1 else f"{100 * lo:.0f}–{hi:.0%}" for lo, hi in zip(fav["LOW"], fav["HIGH"])]), [
            Col("given", "Chance given", left=True, phone=True), Col("GAMES", "Games", ",.0f", phone=True),
            Col("MEAN_ESTIMATE", "Average estimate", ".1%", phone=True), Col("WON_SHARE", "Really won", ".1%", phone=True)])
        ui.note("For the team the model favoured. Good estimates have the last two columns close together.")

# --- award tests -----------------------------------------------------------------------------------
full, by_week = st.columns([52, 48])
with full:
    ui.section("Awards, full season", "each of 2014–2025 held out in turn")
    if aw.empty:
        ui.note("No award backtest published yet.")
    else:
        a = aw.sort_values("AWARD").reset_index(drop=True).assign(name=lambda d: d["AWARD"].map(AWARDS))
        ui.table(a, [Col("name", "Award", left=True, phone=True), Col("TOP1_MODEL", "Winner 1st", ".0f", phone=True),
                     Col("TOP1_EPA", "EPA 1st", ".0f"), Col("TOP3_MODEL", "Winner top 3", ".0f", phone=True),
                     Col("TOP3_EPA", "EPA top 3", ".0f"), Col("LOGLOSS_MODEL", "Log loss", ".3f"),
                     Col("LOGLOSS_EPA", "EPA baseline", ".3f", term="logloss"), Col("SEASONS", "Seasons", ".0f", phone=True)])
        ui.note("**Winner 1st** counts the seasons in which the model's top pick won; the EPA columns do the same for "
                "ranking by [[EPA]] alone. Each season was scored by a model that never saw it.")
        if not old_model:
            ui.note(awardnotes.POSITION_RULE)
            if caution := awardnotes.opoy_note(aw):
                ui.note(caution)
    if not aw_d.empty:
        a = aw_d.sort_values("AWARD").reset_index(drop=True).assign(name=lambda d: d["AWARD"].map(DEFENCE))
        ui.table(a, [Col("name", "Award", left=True, phone=True), Col("TOP1_MODEL", "Winner 1st", ".0f", phone=True),
                     Col("TOP1_SACKS", "Sacks 1st", ".0f", phone=True), Col("TOP3_MODEL", "Winner top 3", ".0f", phone=True),
                     Col("TOP3_SACKS", "Sacks top 3", ".0f"), Col("LOGLOSS_MODEL", "Log loss", ".3f"),
                     Col("LOGLOSS_STAT_SUM", "Six-stat baseline", ".3f", term="logloss"), Col("SEASONS", "Seasons", ".0f")])
        ui.note("The **sacks** columns rank the same defenders by [[sacks]] alone. The **six-stat baseline** adds up sacks, "
                "interceptions, forced fumbles, tackles, passes defended and defensive TDs, each against the player's position group. "
                "The misses are explained on [Award Races](awards?award=DPOY).")
with by_week:
    ui.section("Awards, during the season", "the same races, called early")
    if ip.empty:
        ui.note("No backtest published yet.")
    else:
        i = ip.sort_values(["AWARD", "WEEK"]).reset_index(drop=True).assign(name=lambda d: d["AWARD"].map(AWARDS))
        ui.table(i, [Col("name", "Award", left=True, phone=True), Col("WEEK", "From week", ".0f", phone=True),
                     Col("TOP1_MODEL", "Winner 1st", ".0f", phone=True), Col("TOP3_MODEL", "Winner top 3", ".0f", phone=True),
                     Col("TOP1_EPA", "EPA 1st", ".0f"), Col("TOP3_EPA", "EPA top 3", ".0f"),
                     Col("SEASONS", "Seasons", ".0f")])
        ui.note("Each row scores past races from that week's projected totals, using models that never saw that season. "
                + awardnotes.FEWER_SEASONS)
    if not ip_d.empty:
        i = ip_d.sort_values(["AWARD", "WEEK"]).reset_index(drop=True).assign(name=lambda d: d["AWARD"].map(DEFENCE))
        ui.table(i, [Col("name", "Award", left=True, phone=True), Col("WEEK", "From week", ".0f", phone=True),
                     Col("TOP1_MODEL", "Winner 1st", ".0f", phone=True), Col("TOP1_SACKS", "Sacks 1st", ".0f", phone=True),
                     Col("TOP3_MODEL", "Winner top 3", ".0f"), Col("TOP3_SACKS", "Sacks top 3", ".0f"),
                     Col("SEASONS", "Seasons", ".0f")])
        ui.note("Defenders are scored on their pace, not a projection, over the same 2016–2025 seasons. The sacks columns rank them by sacks so far.")

# --- does a first half predict a second? --------------------------------------------------------------
if model is None:
    ui.section("Early vs late EPA")
    st.info("Not enough complete team-seasons to fit the regression.")
else:
    chart, stats = st.columns([70, 30])
    with chart:
        ui.section("Early vs late EPA", "one dot = one team in one season")
        base = alt.Chart(fit_df.assign(fitted=model.fittedvalues))
        points = base.mark_circle(size=42, opacity=0.6, color=theme.TEXT_2).encode(
            x=alt.X("early_epa:Q", title="EPA per play, weeks 1–9", scale=alt.Scale(zero=False), axis=alt.Axis(format="+.1f", tickCount=6)),
            y=alt.Y("late_epa:Q", title="EPA per play, weeks 10–18", scale=alt.Scale(zero=False), axis=alt.Axis(format="+.1f", tickCount=6)),
            tooltip=[alt.Tooltip("team:N", title="Team"), alt.Tooltip("season:O", title="Season"),
                     alt.Tooltip("early_epa:Q", title="Weeks 1–9", format="+.3f"),
                     alt.Tooltip("late_epa:Q", title="Weeks 10–18", format="+.3f")])
        line = base.mark_line(color=theme.ACCENT).encode(x="early_epa:Q", y="fitted:Q")
        st.altair_chart((points + line).properties(height=380), theme=None, width="stretch")
    with stats:
        ui.section("What it shows", "does the first half predict the second?")
        ui.stat_tiles([("Slope", f"{model.params['early_epa']:.3f}", "late EPA per unit of early"),
                       ("R-squared", f"{model.rsquared:.3f}", "share of variance explained"),
                       ("p-value", f"{model.pvalues['early_epa']:.2e}", "slope vs zero"),
                       ("Team-seasons", f"{len(fit_df)}", f"{fit_df.season.min()}–{fit_df.season.max()}")])
        ui.note("**Partly.** Good starts tend to be followed by good finishes, but a slope below 1 means both good and bad "
                "starts drift back towards the average.")
        ui.note("The line is an ordinary least squares fit, pooled across seasons. A tiny p-value means a link this strong "
                "would be very unlikely by chance. A season in progress is left out until it has 3 games after week 9.")
    with st.expander("Full OLS summary"):
        st.text(model.summary())

# --- where every number comes from --------------------------------------------------------------
CREDITS = pd.DataFrame([
    ("Play-by-play, EPA, win probability", "1999", "nflverse (nflfastR)"),
    ("Player stats, defence and kicking included", "1999", "nflverse"),
    ("Schedules and results", "1999", "nflverse (Lee Sharpe)"),
    ("Rosters and players", "1999", "nflverse"),
    ("Injury reports", "2009", "nflverse"),
    ("Snap counts", "2012", "Pro Football Reference, via nflverse"),
    ("Coverage, pressures, missed tackles", "2018", "Pro Football Reference, via nflverse"),
    ("Draft picks and career value", "1980", "Pro Football Reference, via nflverse"),
], columns=["data", "first", "source"])
ui.section("Where the data comes from", "all of it CC BY 4.0 from nflverse")
ui.table(CREDITS, [Col("data", "Data", left=True, phone=True), Col("first", "From", phone=True),
                   Col("source", "Source", left=True, phone=True)])
ui.note("nflverse publishes these files under [Creative Commons Attribution 4.0](https://creativecommons.org/licenses/by/4.0/). "
        "They have been reshaped and combined here, and errors made in doing so are this site's. Award winners were read from "
        "Wikipedia and checked on a second page. No share-alike data, such as FTN's play charting, is used.")
ui.note("**Where a stat didn't exist yet**, pages say \"not recorded\" instead of showing zero. This site isn't affiliated with the "
        "NFL, its teams, nflverse or Pro Football Reference.")
