import sys
from pathlib import Path

import altair as alt
import pandas as pd
import statsmodels.api as sm
import streamlit as st
from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]

# ingest/ is a plain directory, not a package: put it on the path and reuse the
# key-pair connection from db.py rather than duplicating the auth here
sys.path.append(str(REPO_ROOT / "ingest"))
# db.py calls load_dotenv() with no path, which resolves against the working
# directory; load the repo .env explicitly so the app works from anywhere
load_dotenv(REPO_ROOT / ".env")

from db import connect  # noqa: E402


@st.cache_data
def query(sql: str) -> pd.DataFrame:
    conn = connect()
    try:
        return conn.cursor().execute(sql).fetch_pandas_all()
    finally:
        conn.close()


def latest_snapshot(table: str) -> pd.DataFrame:
    """The newest published snapshot of a PREDICTIONS table, or empty if none exists.

    A table that was never written (fresh warehouse) raises "does not exist"; treat
    only that as no data, so a permissions or network failure still surfaces.
    """
    try:
        return query(f"""
            select * from NFL_ANALYTICS.PREDICTIONS.{table}
            qualify dense_rank() over (order by season desc, as_of_week desc, run_ts desc) = 1
        """)
    except Exception as e:
        if "does not exist" in str(e):
            return pd.DataFrame()
        raise


def snapshot_caption(df: pd.DataFrame) -> str:
    r = df.iloc[0]
    return (f"{int(r['SEASON'])} season as of week {int(r['AS_OF_WEEK'])} · "
            f"model {r['MODEL_VERSION']} · published {pd.Timestamp(r['RUN_TS']):%Y-%m-%d %H:%M} UTC")


def interval(mid, lo, hi, digits=0) -> str:
    return f"{mid:,.{digits}f} ({lo:,.{digits}f}–{hi:,.{digits}f})"


GROUP_LABELS = {"QB": "QB", "RB": "RB", "WRTE": "WR/TE"}
AWARD_LABELS = {"MVP": "Most Valuable Player", "OPOY": "Offensive Player of the Year",
                "OROY": "Offensive Rookie of the Year"}
FACTOR_LABELS = {"epa_z": "EPA vs position", "yards_z": "yards vs position",
                 "tds_z": "TDs vs position", "win_pct": "team win %", "is_qb": "QB",
                 "is_rb": "RB", "is_rookie": "rookie"}


MVP_ASSUMPTION = (
    "**MVP field: quarterbacks only.** Every MVP from 2014 to 2025 was a quarterback, so "
    "there is no data to estimate another position's chance; the model gives them 0%. "
    "A running back or receiver can still win in reality."
)
MVP_KNOWN_MISS = (
    "Known miss: Lamar Jackson, 2023 MVP. Scored with that season held out, the model gave "
    "him 0.6% (7th of 36 qualifying quarterbacks), and 0.1% (8th) from week 15. Baltimore's "
    "13–4 was the best record in the field, but he ranked 9th in EPA (45), 6th in yards "
    "(4,499) and tied-8th in touchdowns (29), and the model weighs production more than "
    "team record."
)


def main_factors(row: pd.Series, n: int = 2) -> str:
    """The features pushing hardest on this candidate's odds, with their direction."""
    contrib = {c[len("CONTRIB_"):].lower(): row[c] for c in row.index
               if c.startswith("CONTRIB_") and pd.notna(row[c])}
    top = sorted(contrib.items(), key=lambda kv: abs(kv[1]), reverse=True)[:n]
    return ", ".join(f"{'+' if v > 0 else '−'} {FACTOR_LABELS.get(k, k)}" for k, v in top)


st.title("Gridiron Warehouse")

SEASONS = query(
    "select distinct season from NFL_ANALYTICS.ANALYTICS.FCT_TEAM_GAME order by season desc"
)["SEASON"].tolist()

team_tab, qb_tab, reg_tab, proj_tab, award_tab = st.tabs(
    ["Team EPA Rankings", "QB Efficiency", "Early vs Late EPA",
     "Player Projections", "Award Races"]
)

with team_tab:
    season = st.selectbox("Season", SEASONS, index=0, key="season_team")

    # rates are weighted by plays, not averaged across games: a 40-play game and a
    # 75-play game are not equal evidence. success_rate is stored per game, so it is
    # multiplied back by plays to recover the underlying success count.
    teams = query(f"""
        select
            team,
            sum(total_epa) / sum(plays) as epa_per_play,
            sum(success_rate * plays) / sum(plays) as success_rate,
            count(*) as games
        from NFL_ANALYTICS.ANALYTICS.FCT_TEAM_GAME
        where season = {season}
          -- regular season only: playoff games would give contenders more games and
          -- grade them against a tougher field than non-playoff teams
          and season_type = 'REG'
        group by team
        order by epa_per_play desc
    """)
    st.dataframe(
        teams.round({"EPA_PER_PLAY": 3, "SUCCESS_RATE": 3}),
        hide_index=True,
    )

with qb_tab:
    season = st.selectbox("Season", SEASONS, index=0, key="season_qb")

    # cpoe is stored as a per-game mean, so it is reweighted by that game's attempts.
    # this is an approximation: cpoe is undefined on ~9% of dropbacks (sacks,
    # throwaways), so attempts is not exactly its denominator. measured against
    # play-level truth the error averages 0.12 cpoe points; a plain AVG is off by up to 8.
    # nflverse pass_attempt is a pass-PLAY flag, so pass_attempts already counts sacks:
    # it is dropbacks, and epa/dropback needs no adjustment. official attempts, which
    # completion pct is measured against, are dropbacks minus sacks.
    # NFL passer qualifier: 14 official attempts per team game, measured against the
    # team a QB threw the most for, so a mid-season trade doesn't double his bar.
    # grouped by player_id, not name: abbreviated names collide (two J.Daniels in 2026)
    qbs = query(f"""
        with team_games as (
            select team, count(*) as team_games
            from NFL_ANALYTICS.ANALYTICS.FCT_TEAM_GAME
            where season = {season} and season_type = 'REG'
            group by team
        ),
        primary_team as (
            select player_id, team
            from NFL_ANALYTICS.ANALYTICS.FCT_PLAYER_GAME
            where season = {season} and season_type = 'REG'
            group by player_id, team
            qualify row_number() over (
                partition by player_id
                order by sum(pass_attempts) - sum(sacks) desc, team
            ) = 1
        ),
        passers as (
            select
                player_id,
                max(player_name) as player_name,
                sum(passing_epa) / sum(pass_attempts) as epa_per_dropback,
                sum(cpoe * pass_attempts) / sum(pass_attempts) as cpoe,
                sum(completions) / (sum(pass_attempts) - sum(sacks)) * 100 as completion_pct,
                sum(pass_attempts) - sum(sacks) as attempts,
                sum(pass_attempts) as dropbacks,
                count(*) as games
            from NFL_ANALYTICS.ANALYTICS.FCT_PLAYER_GAME
            where season = {season} and season_type = 'REG'
            group by player_id
            having sum(pass_attempts) > 0
        )
        select
            p.player_name, t.team, p.epa_per_dropback, p.cpoe, p.completion_pct,
            p.attempts, p.dropbacks, p.games, g.team_games
        from passers p
        join primary_team t using (player_id)
        join team_games g using (team)
        where p.attempts >= 14 * g.team_games
        order by p.epa_per_dropback desc
    """)
    st.dataframe(
        qbs.drop(columns="TEAM_GAMES").round(
            {"EPA_PER_DROPBACK": 3, "CPOE": 3, "COMPLETION_PCT": 1}
        ),
        hide_index=True,
    )

    # byes leave teams on different game counts mid-season, so the bar can be a range
    lo, hi = qbs["TEAM_GAMES"].min(), qbs["TEAM_GAMES"].max()
    if pd.isna(lo):
        bar = "no qualifying passers yet"
    elif lo == hi:
        bar = f"{14 * lo} attempts through {lo} games"
    else:
        bar = f"{14 * lo}-{14 * hi} attempts through {lo}-{hi} games"
    st.caption(f"Qualifier: 14 attempts per team game (NFL standard): {bar}.")

with reg_tab:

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

with proj_tab:
    proj = latest_snapshot("PLAYER_PROJECTIONS")
    if proj.empty:
        st.info("No projections published yet. The weekly pipeline's project task writes them.")
    else:
        st.caption(snapshot_caption(proj))
        group = st.selectbox("Position", list(GROUP_LABELS), format_func=GROUP_LABELS.get,
                             key="proj_group")
        g = proj[proj["POSITION_GROUP"] == group].sort_values("PROJ_YARDS_TOTAL", ascending=False)
        player = st.selectbox("Player", ["All players"] + g["PLAYER_NAME"].tolist(), key="proj_player")
        if player != "All players":
            g = g[g["PLAYER_NAME"] == player]

        table = pd.DataFrame({
            "Player": g["PLAYER_NAME"], "Team": g["TEAM"], "Games": g["GAMES_TO_DATE"],
            "Yards": g["TOTAL_YARDS"].round(0), "TDs": g["TOTAL_TDS"].round(0),
            "EPA": g["TOTAL_EPA"].round(1), "Team games left": g["TEAM_GAMES_REMAINING"],
            "Proj. yards (80%)": [interval(*v) for v in g[["PROJ_YARDS_TOTAL", "PROJ_YARDS_TOTAL_LO", "PROJ_YARDS_TOTAL_HI"]].to_numpy()],
            "Proj. TDs (80%)": [interval(*v, digits=1) for v in g[["PROJ_TDS_TOTAL", "PROJ_TDS_TOTAL_LO", "PROJ_TDS_TOTAL_HI"]].to_numpy()],
            "Proj. EPA (80%)": [interval(*v, digits=1) for v in g[["PROJ_EPA_TOTAL", "PROJ_EPA_TOTAL_LO", "PROJ_EPA_TOTAL_HI"]].to_numpy()],
        })
        st.dataframe(table, hide_index=True)
        # the season-total ranges under-cover because players miss games; say so next to
        # the numbers, using the latest backtest so the figure stays true after retraining
        totals_bt = latest_snapshot("PROJECTION_BACKTEST_TOTALS")
        coverage = ""
        if not totals_bt.empty:
            lo_cov, hi_cov = totals_bt["COVERAGE_80"].min(), totals_bt["COVERAGE_80"].max()
            coverage = (f" Because players do miss games, these 80% ranges contained the actual "
                        f"season total only {lo_cov:.0%}–{hi_cov:.0%} of the time in past seasons.")
        st.caption(
            "Season totals = stats to date + projected per-game rate × the team's remaining "
            "regular-season games, so **they assume the player misses no games**." + coverage +
            " Yards, TDs and EPA combine passing, rushing and receiving."
        )

        bt = latest_snapshot("PROJECTION_BACKTEST")
        if not bt.empty:
            b = bt[bt["POSITION_GROUP"] == group]
            st.subheader("Held-out error, per game")
            st.dataframe(pd.DataFrame({
                "Target": b["TARGET"], "Ridge MAE": b["MAE_PRED"].round(3),
                "Pace MAE": b["MAE_PACE"].round(3), "Shrunk-pace MAE": b["MAE_SHRUNK"].round(3),
                "Ridge R²": b["R2_PRED"].round(3), "80% interval coverage": b["COVERAGE_80"].round(3),
                "Snapshots": b["N"],
            }), hide_index=True)
            losses = b[b["MAE_PRED"] >= b["MAE_SHRUNK"]]["TARGET"].tolist()
            note = (f" It does not beat shrunk pace on: {', '.join(losses)}." if losses
                    else " It beats both baselines on every target here.")
            st.caption(
                f"Each season {b['SEASONS'].iloc[0]} was predicted by a model trained only on "
                "earlier seasons. Pace = the player's per-game rate so far; shrunk pace pulls "
                "that rate toward the position average." + note
            )

with award_tab:
    races = latest_snapshot("AWARD_PROBABILITIES")
    if races.empty:
        st.info("No award probabilities published yet. The weekly pipeline's project task writes them.")
    else:
        st.caption(snapshot_caption(races))
        award = st.selectbox("Award", list(AWARD_LABELS), format_func=AWARD_LABELS.get, key="award")
        r = races[races["AWARD"] == award].sort_values("PROB", ascending=False).head(10)
        st.dataframe(pd.DataFrame({
            "Rank": r["RACE_RANK"], "Player": r["PLAYER_NAME"], "Pos": r["POSITION"],
            "Team": r["TEAM"], "Proj. EPA": r["EPA"].round(1), "Proj. yards": r["YARDS"].round(0),
            "Proj. TDs": r["TDS"].round(1), "Team win %": (r["WIN_PCT"] * 100).round(0),
            "Probability": (r["PROB"] * 100).round(1).astype(str) + "%",
            "Main factors": [main_factors(row) for _, row in r.iterrows()],
        }), hide_index=True)
        st.caption(
            "Probabilities come from a logistic regression per award, normalized to sum to "
            "100% across the field. Main factors are the two features pushing hardest on a "
            "player's odds (+ helps, − hurts). Stats are projected season totals."
        )
        if award == "MVP":
            mvp_field = races[races["AWARD"] == "MVP"]
            # a snapshot published before award-logit-v2 still has non-QBs in the field
            if (mvp_field["POSITION_GROUP"] == "QB").all():
                st.info(MVP_ASSUMPTION)
            else:
                st.info("This snapshot predates the quarterback-only MVP field; the next "
                        "pipeline run replaces it.")
            st.caption(MVP_KNOWN_MISS)

        hist = latest_snapshot("AWARD_BACKTEST")
        live = latest_snapshot("AWARD_IN_PROGRESS_BACKTEST")
        if not hist.empty:
            h = hist[hist["AWARD"] == award].iloc[0]
            n = int(h["SEASONS"])
            st.subheader("Held-out accuracy")
            c1, c2, c3 = st.columns(3)
            c1.metric("Winner ranked 1st", f"{int(h['TOP1_MODEL'])} of {n}",
                      f"EPA ranking: {int(h['TOP1_EPA'])}", delta_color="off")
            c2.metric("Winner in top 3", f"{int(h['TOP3_MODEL'])} of {n}",
                      f"EPA ranking: {int(h['TOP3_EPA'])}", delta_color="off")
            c3.metric("Log loss (lower is better)", f"{h['LOGLOSS_MODEL']:.2f}",
                      f"EPA baseline: {h['LOGLOSS_EPA']:.2f}", delta_color="off")
            text = (f"Final-season accuracy: each season was scored by a model trained on the "
                    f"other {n - 1}. ")
            if not live.empty:
                week = int(races["AS_OF_WEEK"].iloc[0])
                lw = live[(live["AWARD"] == award) & (live["WEEK"] <= week)]
                if not lw.empty:
                    lw = lw.sort_values("WEEK").iloc[-1]
                    text += (f"From week-{int(lw['WEEK'])} snapshots, which is closer to a race in "
                             f"progress: winner ranked 1st in {int(lw['TOP1_MODEL'])} of "
                             f"{int(lw['SEASONS'])} seasons, top 3 in {int(lw['TOP3_MODEL'])} "
                             f"(EPA ranking: {int(lw['TOP1_EPA'])} and {int(lw['TOP3_EPA'])}). ")
            st.caption(text)
        st.warning(
            "Small sample: each award has only 12 past winners (2014–2025), so one race "
            "changes these accuracy figures a lot. Voting results weren't available, so "
            "the model only knows who won, not how close the votes were."
        )
