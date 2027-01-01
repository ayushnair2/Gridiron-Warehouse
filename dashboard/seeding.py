"""Playoff seeds from regular-season results, by the NFL's own tiebreakers.

https://www.nfl.com/standings/tie-breaking-procedures. The last two steps there, net touchdowns
and a coin toss, are left out: no season since 1999 has needed them.
"""

from collections import defaultdict

import pandas as pd

Games = dict[str, list[tuple[str, float, int, int]]]  # team -> (opponent, 1 / 0.5 / 0, points for, points against)


def places(season: int) -> int:
    """Playoff places in each conference."""
    return 7 if season >= 2020 else 6


def results(games: pd.DataFrame) -> Games:
    out = defaultdict(list)
    for home, away, h, a in games[["home_team", "away_team", "home_score", "away_score"]].itertuples(index=False):
        won = 1.0 if h > a else 0.0 if h < a else 0.5
        out[home].append((away, won, h, a))
        out[away].append((home, 1 - won, a, h))
    return out


def _share(games: list) -> float:
    return sum(g[1] for g in games) / len(games) if games else 0.0


def _net(games: list) -> float:
    return sum(g[2] - g[3] for g in games)


class League:
    """One season's results and who plays where, with each tiebreaker as a method: the tied teams
    go in, a figure for each comes out, and the highest wins."""

    def __init__(self, played: Games, division: dict[str, str], conference: dict[str, str]):
        self.played, self.division, self.conference = played, division, conference

    def win_share(self, teams):
        return {t: _share(self.played[t]) for t in teams}

    def head_to_head(self, teams):
        return {t: _share([g for g in self.played[t] if g[0] in teams]) for t in teams}

    def sweep(self, teams):
        """Between divisions, games among the teams only count for one that beat, or lost to, every other."""
        out = {}
        for t in teams:
            met = [g for g in self.played[t] if g[0] in teams]
            everyone = {g[0] for g in met} == set(teams) - {t}
            out[t] = (1 if _share(met) == 1 else -1 if _share(met) == 0 else 0) if everyone else 0
        return out

    def _division_games(self, t):
        return [g for g in self.played[t] if self.division.get(g[0]) == self.division[t]]

    def _conference_games(self, t):
        return [g for g in self.played[t] if self.conference.get(g[0]) == self.conference[t]]

    def _common_games(self, teams):
        shared = set.intersection(*({g[0] for g in self.played[t]} for t in teams))
        return {t: [g for g in self.played[t] if g[0] in shared] for t in teams}

    def division_record(self, teams):
        return {t: _share(self._division_games(t)) for t in teams}

    def conference_record(self, teams):
        return {t: _share(self._conference_games(t)) for t in teams}

    def common_games(self, teams):
        return {t: _share(g) for t, g in self._common_games(teams).items()}

    def common_games_if_four(self, teams):
        common = self._common_games(teams)
        return self.common_games(teams) if min(map(len, common.values())) >= 4 else dict.fromkeys(teams, 0)

    def strength_of_victory(self, teams):
        return {t: _share([g for o, won, *_ in self.played[t] if won == 1 for g in self.played[o]]) for t in teams}

    def strength_of_schedule(self, teams):
        return {t: _share([g for o, *_ in self.played[t] for g in self.played[o]]) for t in teams}

    def _points_rank(self, teams, among):
        scored = {t: sum(g[2] for g in self.played[t]) for t in among}
        allowed = {t: sum(g[3] for g in self.played[t]) for t in among}
        return {t: -sum(v > scored[t] for v in scored.values()) - sum(v < allowed[t] for v in allowed.values()) for t in teams}

    def points_rank_in_conference(self, teams):
        return self._points_rank(teams, [t for t, c in self.conference.items() if c == self.conference[teams[0]]])

    def points_rank(self, teams):
        return self._points_rank(teams, list(self.conference))

    def net_common_points(self, teams):
        return {t: _net(g) for t, g in self._common_games(teams).items()}

    def net_conference_points(self, teams):
        return {t: _net(self._conference_games(t)) for t in teams}

    def net_points(self, teams):
        return {t: _net(self.played[t]) for t in teams}


IN_DIVISION = [League.win_share, League.head_to_head, League.division_record, League.common_games, League.conference_record,
               League.strength_of_victory, League.strength_of_schedule, League.points_rank_in_conference, League.points_rank,
               League.net_common_points, League.net_points]
BETWEEN_DIVISIONS = [League.win_share, League.sweep, League.conference_record, League.common_games_if_four,
                     League.strength_of_victory, League.strength_of_schedule, League.points_rank_in_conference,
                     League.points_rank, League.net_conference_points, League.net_points]


def best(league: League, teams: list[str], steps: list) -> str:
    """The first team by these steps. When a step drops some of them, the rest start again from the top."""
    for step in steps if len(teams) > 1 else []:
        figure = {t: round(v, 9) for t, v in step(league, teams).items()}
        left = [t for t in teams if figure[t] == max(figure.values())]
        if len(left) < len(teams):
            return best(league, left, steps)
    return min(teams)


def ordered(league: League, teams: list[str], steps: list) -> list[str]:
    left, out = list(teams), []
    while left:
        out.append(best(league, left, steps))
        left.remove(out[-1])
    return out


def conference_order(league: League, conference: str) -> tuple[list[str], list[str]]:
    """Division winners in seed order, then everyone else in wild card order."""
    divisions = defaultdict(list)
    for t, c in league.conference.items():
        if c == conference:
            divisions[league.division[t]].append(t)
    standing = [ordered(league, teams, IN_DIVISION) for teams in divisions.values()]
    winners = ordered(league, [d.pop(0) for d in standing], BETWEEN_DIVISIONS)
    others = []
    while any(standing):  # only the best team left in each division is compared
        team = best(league, [d[0] for d in standing if d], BETWEEN_DIVISIONS)
        next(d for d in standing if d and d[0] == team).pop(0)
        others.append(team)
    return winners, others


def seeds(team_seasons: pd.DataFrame, games: pd.DataFrame, season: int) -> dict[str, tuple[list[str], list[str]]]:
    """{conference: (division winners, the others)}, each best first, on the games played so far."""
    s = team_seasons[team_seasons["season"] == season].set_index("team")
    reg = games[(games["season"] == season) & (games["season_type"] == "REG")]
    league = League(results(reg), s["division"].to_dict(), s["conference"].to_dict())
    return {c: conference_order(league, c) for c in sorted(s["conference"].unique())}
