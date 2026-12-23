"""Small synthetic league so the projection tests need no Snowflake or cache.

Two teams play each other every week. Seasons 2019-2021 are complete (6 regular-
season weeks); 2022 is in progress with weeks 1-4 played. Players:
  QB1  team A, every season, plenty of dropbacks
  WR1  team A, every season
  RB1  team B, debuts in 2021 (no prior season: the missing-history case)
"""

import numpy as np
import pandas as pd
import pytest

SEASONS = [2019, 2020, 2021, 2022]
WEEKS = range(1, 7)
IN_PROGRESS, PLAYED_THROUGH = 2022, 4


@pytest.fixture
def league():
    rng = np.random.default_rng(0)

    sched = []
    for s in SEASONS:
        for w in WEEKS:
            played = s != IN_PROGRESS or w <= PLAYED_THROUGH
            sched.append({
                "game_id": f"{s}_{w:02d}_A_B", "season": s, "week": w, "game_type": "REG",
                "home_team": "A", "away_team": "B",
                "home_score": 20.0 if played else np.nan,
                "away_score": 17.0 if played else np.nan,
            })
    schedules = pd.DataFrame(sched)

    def game(pid, name, team, s, w, **stats):
        row = {"player_id": pid, "player_name": name, "season": s, "week": w,
               "season_type": "REG", "team": team, "game_id": f"{s}_{w:02d}_A_B"}
        for c in ["dropbacks", "sacks", "passing_yards", "passing_tds", "passing_epa",
                  "carries", "rushing_yards", "rushing_tds", "rushing_epa", "targets",
                  "receptions", "receiving_yards", "receiving_tds", "receiving_epa"]:
            row[c] = stats.get(c, 0.0)
        return row

    games = []
    for s in SEASONS:
        last = PLAYED_THROUGH if s == IN_PROGRESS else max(WEEKS)
        for w in range(1, last + 1):
            games.append(game("QB1", "Q.One", "A", s, w, dropbacks=35, sacks=2,
                              passing_yards=240 + rng.normal(0, 30), passing_tds=2,
                              passing_epa=rng.normal(5, 4)))
            games.append(game("WR1", "W.One", "A", s, w, targets=8, receptions=5,
                              receiving_yards=70 + rng.normal(0, 20), receiving_tds=1,
                              receiving_epa=rng.normal(2, 2)))
            if s >= 2021:
                games.append(game("RB1", "R.One", "B", s, w, carries=15,
                                  rushing_yards=65 + rng.normal(0, 15), rushing_tds=1,
                                  rushing_epa=rng.normal(0, 2), targets=3))
    player_games = pd.DataFrame(games)

    rosters = pd.DataFrame([
        {"player_id": pid, "season": s, "position": pos, "full_name": pid,
         "rookie_year": 2021 if pid == "RB1" else 2015, "entry_year": None, "years_exp": None}
        for s in SEASONS for pid, pos in [("QB1", "QB"), ("WR1", "WR"), ("RB1", "RB")]
        if not (pid == "RB1" and s < 2021)
    ])
    return {"player_games": player_games, "rosters": rosters, "schedules": schedules}
