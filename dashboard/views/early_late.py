"""Does first-half EPA predict second-half EPA? (moved unchanged from the tab)."""

import altair as alt
import statsmodels.api as sm
import streamlit as st

from warehouse import query

st.title("Early vs Late EPA")

# split at week 9 rather than at a fixed game count: regular seasons ran 17 weeks
# before 2021 and 18 after, so <=9 / >9 halves both eras sensibly
splits = query("""
    select
        team,
        season,
        sum(case when week <= 9 then total_epa end)
            / nullif(sum(case when week <= 9 then plays end), 0) as early_epa,
        sum(case when week >  9 then total_epa end)
            / nullif(sum(case when week >  9 then plays end), 0) as late_epa,
        count_if(week <= 9) as early_games,
        count_if(week >  9) as late_games
    from NFL_ANALYTICS.ANALYTICS.FCT_TEAM_GAME
    where season_type = 'REG'
    group by team, season
""")
splits.columns = [c.lower() for c in splits.columns]
# a team with a nearly empty half would be a high-leverage point built on noise
fit_df = splits[(splits.early_games >= 3) & (splits.late_games >= 3)].dropna(
    subset=["early_epa", "late_epa"]
)
if len(fit_df) < 3:
    # st.stop() would halt every tab after this one, so branch instead
    st.info("Not enough complete team-seasons to fit the regression.")
else:
    st.caption(
        "Does the first half of a season predict the second? One point per team-season, "
        f"pooled across {fit_df.season.nunique()} seasons "
        f"({fit_df.season.min()}–{fit_df.season.max()} regular season). A season in "
        "progress is left out until it has 3 games after week 9."
    )

    model = sm.OLS(
        fit_df.late_epa, sm.add_constant(fit_df.early_epa)
    ).fit()
    slope = model.params["early_epa"]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Slope", f"{slope:.3f}")
    c2.metric("R-squared", f"{model.rsquared:.3f}")
    c3.metric("p-value", f"{model.pvalues['early_epa']:.2e}")
    c4.metric("Team-seasons", f"{len(fit_df)}")

    plot_df = fit_df.assign(fitted=model.fittedvalues)
    base = alt.Chart(plot_df)
    points = base.mark_circle(size=60, opacity=0.55, color="#2a78d6").encode(
        x=alt.X("early_epa:Q", title="EPA per play, weeks 1-9",
                scale=alt.Scale(zero=False)),
        y=alt.Y("late_epa:Q", title="EPA per play, weeks 10-18",
                scale=alt.Scale(zero=False)),
        tooltip=["team:N", "season:O",
                 alt.Tooltip("early_epa:Q", format=".3f"),
                 alt.Tooltip("late_epa:Q", format=".3f")],
    )
    line = base.mark_line(color="#eb6834", size=2).encode(
        x="early_epa:Q", y="fitted:Q"
    )
    st.altair_chart((points + line).properties(height=420), width="stretch")
    st.caption("Blue: one team-season. Orange: fitted OLS line.")

    with st.expander("Full OLS summary"):
        st.text(model.summary())
