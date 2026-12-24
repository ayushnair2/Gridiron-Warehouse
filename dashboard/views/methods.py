"""Methods: how the numbers on the other pages are built and how well the models hold up."""

import altair as alt
import statsmodels.api as sm
import streamlit as st

import components as ui
import theme
from components import Col
from warehouse import A, latest_snapshot, query, snapshot_caption

st.title("Methods")
st.markdown('<div class="gw-kicker">Definitions, held-out accuracy of the projection and award '
            'models, and the early-vs-late regression</div>', unsafe_allow_html=True)

ui.section("Definitions")
st.markdown(
    "- **Season rates** are season totals divided by season totals (yards ÷ attempts), never "
    "an average of per-game rates.\n"
    "- **Qualified** players meet the NFL record-book minimums per team game: 14 pass attempts, "
    "6.25 carries, or 1.875 receptions. Percentiles compare a player with the qualified players "
    "at the same position that season.\n"
    "- **Defence** is the opponent's offensive row in the same game, so it is EPA per play "
    "allowed: lower is better.\n"
    "- **Laterals**: yards and touchdowns gained after a lateral go to the player who gained "
    "them; attempts, targets, receptions and the play's EPA stay with the player on the snap. "
    "On plays with two or more laterals, play-by-play names only the last lateral receiver.")

ui.section("Projection backtest", "per-game error; each season predicted by a model trained only on earlier seasons")
bt = latest_snapshot("PROJECTION_BACKTEST")
if bt.empty:
    st.caption("No backtest published yet.")
else:
    st.caption(snapshot_caption(bt))
    b = bt.sort_values(["POSITION_GROUP", "TARGET"]).reset_index(drop=True)
    b["beats"] = b["MAE_PRED"] < b["MAE_SHRUNK"]
    ui.table(b, [Col("POSITION_GROUP", "Group", left=True), Col("TARGET", "Target", left=True),
                 Col("MAE_PRED", "Ridge MAE", ".3f"), Col("MAE_PACE", "Pace MAE", ".3f"),
                 Col("MAE_SHRUNK", "Shrunk pace MAE", ".3f"), Col("R2_PRED", "Ridge R²", ".3f"),
                 Col("COVERAGE_80", "80% coverage", ".1%"), Col("N", "Snapshots", ",.0f"),
                 Col("beats", "Beats shrunk pace", lambda v: "yes" if v else "no")])
    losses = b[~b["beats"]]
    st.caption("Pace = the player's per-game rate so far; shrunk pace pulls it toward the position "
               "average." + (f" Ridge does not beat shrunk pace on {len(losses)} of {len(b)} rows: "
                             + ", ".join(losses["POSITION_GROUP"] + " " + losses["TARGET"]) + "."
                             if not losses.empty else ""))

totals = latest_snapshot("PROJECTION_BACKTEST_TOTALS")
if not totals.empty:
    ui.section("Season totals", "where the projection assumes every remaining game is played")
    t = totals.sort_values(["POSITION_GROUP", "TARGET"]).reset_index(drop=True)
    ui.table(t, [Col("POSITION_GROUP", "Group", left=True), Col("TARGET", "Target", left=True),
                 Col("MAE_PRED", "Ridge MAE", ",.1f"), Col("MAE_SHRUNK", "Shrunk pace MAE", ",.1f"),
                 Col("COVERAGE_80", "80% coverage", ".1%"),
                 Col("MISSED_GAMES_SHARE", "Missed a game", ".0%")])
    st.caption(ui.coverage_note())

ui.section("Award backtest", "leave one season out, 2014–2025")
aw = latest_snapshot("AWARD_BACKTEST")
ip = latest_snapshot("AWARD_IN_PROGRESS_BACKTEST")
if aw.empty:
    st.caption("No award backtest published yet.")
else:
    a = aw.sort_values("AWARD").reset_index(drop=True)
    ui.table(a, [Col("AWARD", "Award", left=True), Col("TOP1_MODEL", "Winner 1st", ".0f"),
                 Col("TOP1_EPA", "EPA ranking 1st", ".0f"), Col("TOP3_MODEL", "Winner top 3", ".0f"),
                 Col("TOP3_EPA", "EPA ranking top 3", ".0f"), Col("LOGLOSS_MODEL", "Log loss", ".3f"),
                 Col("LOGLOSS_EPA", "EPA baseline", ".3f"), Col("SEASONS", "Seasons", ".0f")])
    if not ip.empty:
        i = ip.sort_values(["AWARD", "WEEK"]).reset_index(drop=True)
        ui.table(i, [Col("AWARD", "Award", left=True), Col("WEEK", "From week", ".0f"),
                     Col("TOP1_MODEL", "Winner 1st", ".0f"), Col("TOP3_MODEL", "Winner top 3", ".0f"),
                     Col("TOP1_EPA", "EPA ranking 1st", ".0f"), Col("TOP3_EPA", "EPA ranking top 3", ".0f"),
                     Col("SEASONS", "Seasons", ".0f")])
        st.caption("Week rows score each past race from that week's projected totals, using models "
                   "that never saw that season.")

ui.section("Early vs late EPA", "does the first half of a season predict the second?")
# split at week 9 rather than at a fixed game count: regular seasons ran 17 weeks
# before 2021 and 18 after, so <=9 / >9 halves both eras sensibly
splits = query(f"""
    select
        team,
        season,
        sum(case when week <= 9 then total_epa end)
            / nullif(sum(case when week <= 9 then plays end), 0) as early_epa,
        sum(case when week >  9 then total_epa end)
            / nullif(sum(case when week >  9 then plays end), 0) as late_epa,
        count_if(week <= 9) as early_games,
        count_if(week >  9) as late_games
    from {A}.FCT_TEAM_GAME
    where season_type = 'REG'
    group by team, season
""")
splits.columns = [c.lower() for c in splits.columns]
# a team with a nearly empty half would be a high-leverage point built on noise
fit_df = splits[(splits.early_games >= 3) & (splits.late_games >= 3)].dropna(subset=["early_epa", "late_epa"])
if len(fit_df) < 3:
    st.info("Not enough complete team-seasons to fit the regression.")
else:
    model = sm.OLS(fit_df.late_epa, sm.add_constant(fit_df.early_epa)).fit()
    ui.stat_tiles([("Slope", f"{model.params['early_epa']:.3f}", "late EPA per unit of early"),
                   ("R-squared", f"{model.rsquared:.3f}", "share of variance explained"),
                   ("p-value", f"{model.pvalues['early_epa']:.2e}", "slope vs zero"),
                   ("Team-seasons", f"{len(fit_df)}", f"{fit_df.season.min()}–{fit_df.season.max()}")])
    plot_df = fit_df.assign(fitted=model.fittedvalues)
    base = alt.Chart(plot_df)
    points = base.mark_circle(size=50, opacity=0.6, color=theme.TEXT_2).encode(
        x=alt.X("early_epa:Q", title="EPA per play, weeks 1-9", scale=alt.Scale(zero=False)),
        y=alt.Y("late_epa:Q", title="EPA per play, weeks 10-18", scale=alt.Scale(zero=False)),
        tooltip=["team:N", "season:O", alt.Tooltip("early_epa:Q", format=".3f"),
                 alt.Tooltip("late_epa:Q", format=".3f")])
    line = base.mark_line(color=theme.ACCENT).encode(x="early_epa:Q", y="fitted:Q")
    st.altair_chart((points + line).properties(height=380), theme=None, width="stretch")
    st.caption("One dot per team-season, pooled across seasons; the line is the OLS fit. A season "
               "in progress is left out until it has 3 games after week 9.")
    with st.expander("Full OLS summary"):
        st.text(model.summary())
