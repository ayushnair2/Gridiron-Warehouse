"""Fake rows for the datasets behind the Stat Finder, defenders, kickers, punters, returners, seasons, matchups and the draft.

Real-looking ids (00-0099001) so URL checks see what production sends. Shapes match the export:
upper-case columns, null where a stat isn't recorded.
"""

import datetime as dt

import pandas as pd

RUSHER, CORNER, KICKER, OLD_LB = "00-0099001", "00-0099002", "00-0099003", "00-0099004"
PUNTER, OTHER_PUNTER, RETURNER = "00-0099005", "00-0099006", "00-0099007"
# on rosters and nowhere else, but for the tackle's draft pick (_draft's third of 2018)
TACKLE, SNAPPER, FORGOTTEN = "00-0020180", "00-0099008", "00-0099009"
TEAMS = {"BUF": ("AFC", "AFC East"), "NYJ": ("AFC", "AFC East"), "KC": ("AFC", "AFC West"), "LAC": ("AFC", "AFC West"),
         "BAL": ("AFC", "AFC North"), "DAL": ("NFC", "NFC East"), "NYG": ("NFC", "NFC East"), "GB": ("NFC", "NFC North")}
DEFENCE = ["TACKLES", "SOLO_TACKLES", "ASSISTED_TACKLES", "SACKS", "INTERCEPTIONS", "INTERCEPTION_YARDS",
           "PASSES_DEFENDED", "FORCED_FUMBLES", "FUMBLE_RECOVERIES", "DEFENSIVE_TDS", "SAFETIES"]
GAPPED = {"TACKLES_FOR_LOSS": lambda y: not 2003 <= y <= 2011, "QB_HITS": lambda y: not 2003 <= y <= 2005,
          "SNAPS": lambda y: y >= 2012, "SNAP_SHARE": lambda y: y >= 2012,
          **{c: (lambda y: y >= 2018) for c in ("TARGETS", "COMPLETIONS_ALLOWED", "YARDS_ALLOWED", "TDS_ALLOWED",
                                               "PRESSURES", "MISSED_TACKLES")}}
KICKS = ["FG_MADE", "FG_ATT", "FG_BLOCKED", "FG_MADE_UNDER_40", "FG_ATT_UNDER_40", "FG_MADE_40_49", "FG_ATT_40_49",
         "FG_MADE_50", "FG_ATT_50", "PAT_MADE", "PAT_ATT", "WINNING_FG_MADE", "WINNING_FG_ATT", "POINTS"]


def _defender(pid, name, pos, season, weeks, team, **per_game):
    rows = []
    for w in range(1, weeks + 1):
        r = {c: 0 for c in DEFENCE} | {c: (0.0 if ok(season) else None) for c, ok in GAPPED.items()}
        r |= {k: v for k, v in per_game.items() if r.get(k, 0) is not None}
        r["SOLO_TACKLES"], r["ASSISTED_TACKLES"] = r["TACKLES"] - r["TACKLES"] // 2, r["TACKLES"] // 2
        rows.append({"PLAYER_ID": pid, "PLAYER_NAME": name, "POSITION": pos, "SEASON": season, "WEEK": w,
                     "SEASON_TYPE": "REG", "GAME_ID": f"{season}_{w:02d}_DAL_{team}", "TEAM": team, "OPPONENT": "DAL",
                     "VENUE": "vs" if w % 2 else "@", "HAS_STAT": True, **r})
    return rows


def _defender_games() -> pd.DataFrame:
    rows = _defender(RUSHER, "Max Rusher", "DE", 2026, 14, "BUF", TACKLES=4, SACKS=1.0, QB_HITS=2.0, PRESSURES=4.0,
                     TACKLES_FOR_LOSS=1.0, SNAPS=50.0, SNAP_SHARE=0.8)
    rows += _defender(RUSHER, "Max Rusher", "OLB", 2025, 17, "BUF", TACKLES=3, SACKS=0.5, SNAPS=45.0, SNAP_SHARE=0.7)
    rows += _defender(CORNER, "Lee Corner", "CB", 2026, 14, "KC", TACKLES=3, PASSES_DEFENDED=1, TARGETS=5.0,
                      COMPLETIONS_ALLOWED=3.0, YARDS_ALLOWED=30.0, SNAPS=60.0, SNAP_SHARE=0.95)
    rows[-1]["INTERCEPTIONS"] = 2
    rows += _defender(OLD_LB, "Old Backer", "LB", 2004, 16, "BAL", TACKLES=9, SACKS=0.25)  # no TFL or snaps then
    for i in range(5):  # a comparison group for each position
        for pos, stat in (("DT", "SACKS"), ("LB", "TACKLES"), ("S", "PASSES_DEFENDED")):
            rows += _defender(f"00-00980{pos[0]}{i}".replace("D", "1").replace("L", "2").replace("S", "3"),
                              f"{pos} Player {i}", pos, 2026, 14, "NYG", **{"TACKLES": 2 + i, "SNAPS": 40.0,
                              "SNAP_SHARE": 0.6} | {stat: (i + 1) * (0.25 if stat == "SACKS" else 1)})
    return pd.DataFrame(rows)


def _seasons(games: pd.DataFrame, sums: list[str], extra) -> pd.DataFrame:
    out = []
    for (pid, season), g in games.groupby(["PLAYER_ID", "SEASON"], sort=False):
        last = g.iloc[-1]
        out.append({"PLAYER_ID": pid, "SEASON": season, "GAMES": len(g),
                    **{c: g[c].sum(min_count=1) for c in sums}, "PLAYER_NAME": last["PLAYER_NAME"], "TEAM": last["TEAM"],
                    "TEAMS": last["TEAM"], "LAST_TEAM": last["TEAM"], "TEAM_GAMES": len(g), "JERSEY_NUMBER": "55", **extra(g)})
    return pd.DataFrame(out)


def _group(pos):
    return {"DE": "DL", "DT": "DL", "OLB": "LB", "LB": "LB", "CB": "DB", "S": "DB"}[pos]


def _kicker_games() -> pd.DataFrame:
    rows = []
    for season, weeks in ((2025, 17), (2026, 14)):
        for w in range(1, weeks + 1):
            r = {c: 0 for c in KICKS} | {"FG_MADE": 2, "FG_ATT": 2, "FG_MADE_UNDER_40": 1, "FG_ATT_UNDER_40": 1,
                                         "FG_MADE_50": 1, "FG_ATT_50": 1, "PAT_MADE": 3, "PAT_ATT": 3, "POINTS": 9}
            if w % 5 == 0:  # a miss from distance
                r |= {"FG_MADE": 1, "FG_MADE_50": 0, "POINTS": 6}
            rows.append({"PLAYER_ID": KICKER, "PLAYER_NAME": "Bud Boots", "SEASON": season, "WEEK": w, "SEASON_TYPE": "REG",
                         "GAME_ID": f"{season}_{w:02d}_DAL_BUF", "TEAM": "BUF", "OPPONENT": "DAL", "VENUE": "vs",
                         "FG_LONG": 38.0 if w % 5 == 0 else 50.0 + w % 9, **r})
    return pd.DataFrame(rows)


PUNTS = ["PUNTS", "PUNTS_BLOCKED", "PUNT_YARDS", "NET_YARDS", "INSIDE_20", "TOUCHBACKS", "FAIR_CATCHES", "DOWNED",
         "OUT_OF_BOUNDS", "PUNTS_RETURNED", "RETURN_YARDS_ALLOWED", "RETURN_TDS_ALLOWED"]
RETURNS = ["PUNT_RETURNS", "PUNT_RETURN_YARDS", "PUNT_RETURN_TDS", "KICKOFF_RETURNS", "KICKOFF_RETURN_YARDS", "KICKOFF_RETURN_TDS"]


def _games(pid, name, team, season, weeks, **per_game):
    return [{"PLAYER_ID": pid, "PLAYER_NAME": name, "SEASON": season, "WEEK": w, "SEASON_TYPE": "REG", "TEAM": team, "OPPONENT": "DAL",
             "GAME_ID": f"{season}_{w:02d}_DAL_{team}", "VENUE": "vs" if w % 2 else "@", **per_game} for w in range(1, weeks + 1)]


def _punter_games() -> pd.DataFrame:
    """Boomer: 5 for 250 a game with 20 returned and a touchback, so 50.0 gross and 42.0 net. Coffin: 4 for 160 and none back."""
    none = dict.fromkeys(PUNTS, 0)
    long = {**none, "PUNTS": 5, "PUNT_YARDS": 250, "NET_YARDS": 210, "INSIDE_20": 1, "TOUCHBACKS": 1, "FAIR_CATCHES": 1, "OUT_OF_BOUNDS": 1,
            "PUNTS_RETURNED": 2, "RETURN_YARDS_ALLOWED": 20, "PUNT_LONG": 61.0}
    rows = _games(PUNTER, "Boomer Legg", "BUF", 2025, 17, **long) + _games(PUNTER, "Boomer Legg", "BUF", 2026, 14, **long)
    # a blocked one in week 14 of 2026: it lowers the net average and leaves the gross alone
    rows[-1] |= {"PUNTS_BLOCKED": 1}
    rows += _games(OTHER_PUNTER, "Al Coffin", "KC", 2026, 14, **{**none, "PUNTS": 4, "PUNT_YARDS": 168, "NET_YARDS": 168, "INSIDE_20": 3,
                                                               "FAIR_CATCHES": 4, "PUNT_LONG": 50.0})
    return pd.DataFrame(rows)


def _returner_games() -> pd.DataFrame:
    """Two punts back for 20 yards every week; one kickoff in each of the first three games."""
    rows = _games(RETURNER, "Zip Dash", "BUF", 2026, 14, **{**dict.fromkeys(RETURNS, 0), "PUNT_RETURNS": 2, "PUNT_RETURN_YARDS": 20})
    for r in rows[:3]:
        r |= {"KICKOFF_RETURNS": 1, "KICKOFF_RETURN_YARDS": 30}
    rows[1] |= {"PUNT_RETURN_YARDS": 90, "PUNT_RETURN_TDS": 1}
    return pd.DataFrame(rows).assign(POSITION="WR")


def _team_seasons() -> pd.DataFrame:
    rows = []
    results = ["Won Super Bowl", "Missed playoffs", "Lost conference championship", "Missed playoffs",
               "Lost wild card round", "Lost Super Bowl", "Missed playoffs", "Lost divisional round"]
    for season, n, done in ((2025, 17, True), (2026, 14, False)):
        for i, (team, (conf, div)) in enumerate(TEAMS.items()):
            wins = n - 2 - i
            rows.append({"SEASON": season, "TEAM": team, "CONFERENCE": conf, "DIVISION": div, "GAMES": n, "WINS": wins,
                         "LOSSES": n - wins, "TIES": 0, "WIN_PCT": wins / n, "POINTS_FOR": 400.0 - 10 * i,
                         "POINTS_AGAINST": 300.0 + 10 * i, "HOME_WINS": wins // 2, "HOME_LOSSES": 8 - wins // 2,
                         "HOME_TIES": 0, "DIVISION_WINS": 4, "DIVISION_LOSSES": 2, "DIVISION_TIES": 0,
                         "CONFERENCE_WINS": 7, "CONFERENCE_LOSSES": 5, "CONFERENCE_TIES": 0, "IS_COMPLETE": done,
                         "PLAYOFF_RESULT": results[i] if done else None})
    return pd.DataFrame(rows)


def _draft() -> pd.DataFrame:
    rows = []
    for season in (1985, 2018, 2025, 2026):
        for pick in range(1, 41):
            played = season < 2026 and pick % 7 != 0
            rows.append({"SEASON": season, "ROUND": 1 if pick <= 32 else 2, "PICK": pick,
                         "TEAM": list(TEAMS)[pick % len(TEAMS)], "PLAYER_ID": None if season < 1999 else f"00-00{season}{pick:02d}"[:10],
                         "PLAYER_NAME": f"Rookie {season} {pick}", "POSITION": ["QB", "DE", "CB", "T"][pick % 4],
                         "POSITION_GROUP": ["QB", "DL", "DB", "OL"][pick % 4], "COLLEGE": "State",
                         "HALL_OF_FAME": season == 1985 and pick == 1, "ALL_PROS": int(pick == 1), "PRO_BOWLS": 3 if pick < 4 else 0,
                         "SEASONS_STARTED": 5 if played else 0, "GAMES": 80.0 if played else None,
                         "LAST_SEASON": (2026.0 if season > 2000 else 1995.0) if played else None,
                         "CAREER_VALUE": 60.0 - pick if played else None,
                         "SLOT_VALUE": 50.0 - pick if season <= 2024 else None})
    rows[0]["PLAYER_NAME"] = "Longest Name-Hyphenated O'Example III"
    return pd.DataFrame(rows)


def _rosters() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Everyone on a roster, and their seasons: a tackle, a long snapper whose first seasons come before
    snap counts, a guard about whom almost nothing is recorded, and two players with a stats page."""
    def player(pid, name, pos, group, team, first, last, **known):
        return {"PLAYER_ID": pid, "PLAYER_NAME": name, "POSITION": pos, "POSITION_GROUP": group, "LAST_TEAM": team, "FIRST_SEASON": first,
                "LAST_SEASON": last, "BIRTH_DATE": None, "HEIGHT": None, "WEIGHT": None, "COLLEGE": None, "DRAFT_STATUS": None,
                "DRAFT_YEAR": None, "DRAFT_ROUND": None, "DRAFT_PICK": None, "DRAFT_TEAM": None, "CAREER_GAMES": None, "SEASONS_STARTED": None, **known}
    people = [
        player(TACKLE, "Rookie 2018 3", "T", "OL", "BUF", 2018, 2026, BIRTH_DATE=dt.date(1996, 3, 9), HEIGHT=77.0, WEIGHT=320, COLLEGE="State; A&M",
               DRAFT_STATUS="Drafted", DRAFT_YEAR=2018, DRAFT_ROUND=1, DRAFT_PICK=3, DRAFT_TEAM="NYG", CAREER_GAMES=80, SEASONS_STARTED=5),
        player(SNAPPER, "J.J. Long-Snapp", "LS", "LS", "BUF", 2010, 2013, HEIGHT=74.0, WEIGHT=240, DRAFT_STATUS="Undrafted"),
        player(FORGOTTEN, "D'Al Olde", "G", "OL", "KC", 1999, 2000),
        player("QB-ALLEN", "Josh Allen", "QB", "QB", "BUF", 2025, 2026, DRAFT_STATUS="Drafted", DRAFT_YEAR=2018, DRAFT_ROUND=1, DRAFT_PICK=7,
               DRAFT_TEAM="BUF", CAREER_GAMES=31, SEASONS_STARTED=2),
        player(RUSHER, "Max Rusher", "DE", "DL", "BUF", 2025, 2026, DRAFT_STATUS="Drafted", DRAFT_YEAR=2012, DRAFT_TEAM="BUF")]
    seasons = []

    def season(who, year, teams=None, games=None, off=None, defence=None, special=None, status="ACT", number="70"):
        p = next(p for p in people if p["PLAYER_ID"] == who)
        teams = teams or p["LAST_TEAM"]
        seasons.append({"PLAYER_ID": who, "SEASON": year, "TEAMS": teams, "LAST_TEAM": teams.split("/")[-1], "POSITION": p["POSITION"],
                        "POSITION_GROUP": p["POSITION_GROUP"], "JERSEY_NUMBER": number, "STATUS": status, "GAMES": games,
                        "OFFENSE_SNAPS": off, "DEFENSE_SNAPS": defence, "SPECIAL_TEAMS_SNAPS": special})
    for y in (1999, 2000):
        season(FORGOTTEN, y, number=None)
    for y in (2010, 2011):
        season(SNAPPER, y, "KC")
    season(SNAPPER, 2012, "KC", 16, 0, 0, 150)
    season(SNAPPER, 2013, "KC/BUF", 9, 0, 0, 77, "CUT")
    for y in range(2018, 2026):
        season(TACKLE, y, games=17, off=1000, defence=0, special=60)
    season(TACKLE, 2026, games=0, off=0, defence=0, special=0, status="RES")
    for y, g in ((2025, 17), (2026, 14)):
        season("QB-ALLEN", y, games=g, off=900, defence=0, special=0, number="17")
        season(RUSHER, y, games=g, off=0, defence=700, special=20, number="55")
    return pd.DataFrame(people), pd.DataFrame(seasons).sort_values(["SEASON", "PLAYER_ID"], ignore_index=True)


def extras(player_games: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """dataset name -> frame, for every dataset test_app's own fakes don't have."""
    d, k, p, r = _defender_games(), _kicker_games(), _punter_games(), _returner_games()
    allen, runner = "QB-ALLEN", "RB1"
    people, roster = _rosters()
    upcoming = [{"GAME_ID": f"2026_{w}_{a}_{h}", "SEASON": 2026, "WEEK": w, "GAME_TYPE": "REG",
                 "GAMEDAY": dt.date(2026, 12, 20 + 7 * (w - 15)), "GAMETIME": dt.time(13, 0), "HOME_TEAM": h, "AWAY_TEAM": a,
                 "NEUTRAL": False, "STADIUM": "Test Field", "ROOF": "outdoors", "HOME_REST": 7, "AWAY_REST": 10}
                for w, a, h in ((15, "KC", "BUF"), (15, "DAL", "NYG"), (16, "BUF", "NYJ"))]
    return {
        "all_player_games": player_games, "defender_games": d, "kicker_games": k,
        "defender_seasons": _seasons(d, [*DEFENCE, *(c for c in GAPPED if c != "SNAP_SHARE")], lambda g: {
            "STAT_GAMES": len(g), "SNAP_SHARE": g["SNAP_SHARE"].mean(), "POSITION": g["POSITION"].iloc[-1],
            "POSITION_GROUP": _group(g["POSITION"].iloc[-1]), "IS_QUALIFIED": len(g) >= 10}),
        "kicker_seasons": _seasons(k, KICKS, lambda g: {"FG_LONG": g["FG_LONG"].max(), "POSITION": "K",
                                                        "IS_QUALIFIED": True}),
        "punter_games": p, "returner_games": r,
        "punter_seasons": _seasons(p, PUNTS, lambda g: {"PUNT_LONG": g["PUNT_LONG"].max(), "POSITION": "P", "IS_QUALIFIED": True}),
        "returner_seasons": _seasons(r, RETURNS, lambda g: {"POSITION": "WR", "IS_QUALIFIED_PUNTS": True, "IS_QUALIFIED_KICKOFFS": False,
                                                             "PUNT_RETURN_GAMES": int((g["PUNT_RETURNS"] > 0).sum()),
                                                             "KICKOFF_RETURN_GAMES": int((g["KICKOFF_RETURNS"] > 0).sum())}),
        "team_seasons": _team_seasons(),
        "award_winners": pd.DataFrame([
            {"SEASON": 2025, "AWARD": "MVP", "PLAYER_ID": allen, "PLAYER_NAME": "Josh Allen", "POSITION": "QB", "TEAM": "BUF"},
            {"SEASON": 2025, "AWARD": "DPOY", "PLAYER_ID": RUSHER, "PLAYER_NAME": "Max Rusher", "POSITION": "OLB", "TEAM": "BUF"},
            {"SEASON": 2025, "AWARD": "OPOY", "PLAYER_ID": runner, "PLAYER_NAME": "Runner 1", "POSITION": "RB", "TEAM": "KC"}]),
        "roster_players": people, "roster_seasons": roster,
        "draft_picks": _draft(), "upcoming_games": pd.DataFrame(upcoming),
        "injuries": pd.DataFrame([
            {"SEASON": 2026, "WEEK": 15, "TEAM": "KC", "PLAYER_ID": CORNER, "PLAYER_NAME": "Lee Corner", "POSITION": "CB",
             "INJURY": "Ankle", "STATUS": "Out", "PRACTICE_STATUS": "Did Not Participate In Practice"},
            {"SEASON": 2026, "WEEK": 15, "TEAM": "BUF", "PLAYER_ID": allen, "PLAYER_NAME": "Josh Allen", "POSITION": "QB",
             "INJURY": "Shoulder", "STATUS": "Questionable", "PRACTICE_STATUS": "Limited Participation in Practice"},
            {"SEASON": 2026, "WEEK": 15, "TEAM": "BUF", "PLAYER_ID": RUSHER, "PLAYER_NAME": "Max Rusher", "POSITION": "DE",
             "INJURY": None, "STATUS": None, "PRACTICE_STATUS": "Full Participation in Practice"}]),
    }
