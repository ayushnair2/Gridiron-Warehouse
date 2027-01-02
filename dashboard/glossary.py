"""Plain-English definitions, shown on hover, focus or tap wherever a term appears.

One entry per idea. ALIASES maps the labels pages and tables use to an entry, so a column
headed "EPA/play" explains itself without the page asking.
"""

TERMS = {
    "epa": "EPA, expected points added: how much a play changed the points a team could expect to score. "
           "A 20-yard gain adds points; a sack takes them away. Above zero is good for the offence.",
    "epa_play": "EPA per play: the average change in expected points on each play. About 0 is an average "
                "offence; +0.10 a play is very good over a season.",
    "epa_dropback": "EPA per dropback: expected points added each time the quarterback drops back to pass, "
                    "sacks included.",
    "epa_defence": "Defence: what the opponents' offence gained per play against this defence. Lower is better.",
    "net": "Net: offence EPA per play minus what the defence allows. Above zero is better than breaking even.",
    "success": "Success rate: the share of plays that improved the team's expected points at all, big or small.",
    "cpoe": "CPOE, completion % over expected: how much more often a passer completes throws than an average "
            "passer would on throws that hard. Recorded since 2006.",
    "percentile": "Percentile: the share of qualified players at the position this one beats. 90 means better than "
                  "90 in 100; 50 is the middle. A player counts as half ahead of themselves, so first of 29 shows 98, not 100.",
    "qualified": "Qualified: played enough to be compared fairly. The NFL's own minimums: 14 pass attempts, 6.25 "
                 "carries or 1.875 catches per team game.",
    "dropback": "Dropback: a play where the quarterback went back to pass. Attempts plus sacks.",
    "target": "Target: a pass thrown to this player, caught or not.",
    "target_share": "Target share: the part of the team's passes thrown to this player, in games they were targeted in.",
    "air_yards": "Air yards: how far past the line of scrimmage the ball travelled in the air. Recorded since 2006.",
    "depth": "Depth of target: how far downfield this player's targets were thrown, on average.",
    "ya": "Yards per attempt: passing yards divided by pass attempts.",
    "passer_rating": "Passer rating: the NFL's own score for passing, from completions, yards, touchdowns and interceptions per attempt. "
                     "It runs from 0 to 158.3, and about 90 is average today. Runs and sacks don't count. It isn't ESPN's QBR.",
    "sack_rate": "Sack %: how often a dropback ended in a sack. Lower is better.",
    "int_rate": "INT %: how often a pass was intercepted. Lower is better.",
    "wp": "Win probability: how often teams in this situation (score, time, field position) went on to win. "
          "An estimate by nflverse's model. It doesn't know how strong the teams are.",
    "gap": "Typical gap: how far apart two seasons are on an average stat, in standard deviations. 0 is identical, "
           "and lower is closer.",
    "estimate": "Model estimate: what a statistical model trained on past seasons expects. Not a poll, not betting odds.",
    "range80": "80% range: the range the model aims to have contain the real total 80% of the time. In past seasons some stats' "
               "ranges held less often than that and some more; the Methods page has each figure.",
    "logloss": "Log loss: how surprised the model was by the real winners. Lower is better; a random guess "
               "scores about 3 to 5 for an award and 0.69 for a game.",
    "mae": "Mean absolute error: how far off a prediction is on average. Lower is better.",
    "pace": "Pace: assume a player keeps doing exactly what they have done so far. The simple rule a model has to beat.",
    "shrunk": "Shrunk pace: pace, pulled toward the average player at the position when there are few games to go on.",
    "coverage": "80% coverage: how often the model's 80% range contained what really happened. Well under 80% means the "
                "ranges are too narrow, well over means they are wider than they need to be.",
    "vs_league": "Vs league: the difference from the league's rate in the same situation and season.",
    "rolling": "Rolling average: the average of this game and the three before it.",
    "peers": "Compared with: how many players at the position played enough to be compared, before and recently.",
    "completions": "Cmp: completions, passes caught. Cmp and Att read as caught/thrown when they share a column.",
    "attempts": "Att: pass attempts, not counting sacks.",
    "carries": "Car: carries, times the player ran with the ball.",
    "receptions": "Rec: receptions, passes this player caught. 5/8 means 5 catches on 8 throws.",
    "sacked": "Sacked: times the quarterback was tackled behind the line before throwing.",
    "wins": "Team win %: the share of its games the player's team has won.",
    "tackles": "Tackles: solo plus assisted. Each stadium's crew counts its own and some are more generous, so small "
               "differences between teams mean little.",
    "solo": "Solo tackles: made alone or with the main credit, not as the assist.",
    "tfl": "TFL, tackles for loss: tackles behind the line of scrimmage. Not recorded 2003 to 2011.",
    "sacks": "Sacks: tackling the quarterback behind the line before a throw. A shared sack is half each.",
    "qb_hits": "QB hits: knocking the quarterback down, sack or not. Not recorded 2003 to 2005.",
    "int": "INT, interceptions: for a defender, passes caught from the other team; for a quarterback, passes thrown to it. "
           "INT yds are the yards a defender ran them back.",
    "completion_allowed": "Completion % allowed: how often a pass at this defender's receiver was caught. Lower is better. Recorded since 2018.",
    "pd": "PD, passes defended: throws a defender knocked away or intercepted.",
    "ff": "FF, forced fumbles: times a defender knocked the ball loose.",
    "fr": "FR, fumble recoveries: loose balls won from the other team.",
    "snaps": "Snaps: defensive plays this player was on the field for. Recorded since 2012.",
    "snap_share": "Snap %: the share of the team's defensive plays this player was on the field for. Recorded since 2012.",
    "pressures": "Pressures: hurries, hits and sacks of the quarterback added up. Recorded since 2018.",
    "coverage_targets": "Targets in coverage: passes thrown at the receiver this defender was covering. Recorded since 2018.",
    "yards_per_target": "Yards allowed per target: yards given up each time a pass was thrown at this defender's receiver. "
                        "Lower is better. Recorded since 2018.",
    "missed_tackles": "Missed tackle %: tackle attempts that failed. Lower is better. Recorded since 2018.",
    "fg_pct": "FG %: field goals made out of field goals tried, blocked ones included.",
    "fg_long": "Longest field goal made, in yards.",
    "pat": "Extra points: the one-point kick after a touchdown. The NFL moved it back to 33 yards in 2015, so it is "
           "missed more often since.",
    "winning_fg": "Game-winning field goals, as nflverse marks them. It misses about one in seven late kicks that turned out to win the game.",
    "punt_avg": "Punt average: how far punts travel from the line of scrimmage, before any return. Blocked punts are left out, as in "
                "the league's own figure.",
    "net_avg": "Net punt average: punt yards minus the return, and minus 20 yards for a touchback, for each punt. Blocked punts count "
               "as punts. It is what the other team really lost.",
    "inside_20": "Inside the 20: punts that left the other team starting inside its own 20-yard line.",
    "touchback": "Touchback: the ball went into the end zone, so the other team starts further up the field. On punts, fewer is better.",
    "fair_catch": "Fair catch: the returner signals and catches the ball without being hit, giving up the return.",
    "return_yards": "Return yards: yards gained running back a punt (PR) or a kickoff (KR).",
    "return_avg": "Return average: yards gained for each punt return (PR) or kickoff return (KR). Fair catches and touchbacks aren't returns.",
    "return_tds": "Return TDs: punts (PR) and kickoffs (KR) run back for a touchdown. Blocked kicks, missed field goals and fumbles aren't counted.",
    "win_pct": "Win %: wins divided by games, with a tie counting as half a win.",
    "point_diff": "Point difference: points scored minus points allowed over the season.",
    "career_value": "Career value: Pro Football Reference's weighted Approximate Value, via nflverse. One number for how much a player "
                    "contributed, comparable across positions. A long-time starter reaches about 50, a great about 100.",
    "slot_value": "Expected: what a player picked at this spot usually returns, scaled to how the class has done so far.",
    "over_slot": "Vs expected: career value minus what the pick's slot usually returns. Above zero is a good pick.",
    "all_pro": "All-Pro: named one of the very best at the position in the league that season.",
    "pro_bowl": "Pro Bowls: selections to the season's all-star team.",
    "rest": "Rest: days since the team's last game. Seven is normal.",
}

ALIASES = {
    "epa": ["total epa", "proj. epa", "epa so far", "epa / target", "epa/tgt", "epa / carry", "rushing epa/play", "epa"],
    "epa_play": ["epa/play", "epa / play", "epa per play", "off epa/play", "offence epa / play", "epa/play before",
                 "epa/play recent", "offence epa/play"],
    "epa_dropback": ["epa/db", "epa / dropback", "epa per dropback", "passing epa/play"],
    "epa_defence": ["def epa/play allowed", "defence epa / play allowed", "defence epa/play allowed", "def epa/play"],
    "net": ["net", "net epa / play", "net epa/play"],
    "success": ["success %", "off success", "def success allowed", "offence success", "defence success allowed", "success rate"],
    "cpoe": ["cpoe (approx.)", "cpoe"],
    "percentile": ["percentile", "pctile"],
    "dropback": ["dropbacks", "db"],
    "target": ["tgt", "targets"],
    "target_share": ["tgt share", "target share"],
    "air_yards": ["air share", "air-yards share", "air yards"],
    "depth": ["depth", "depth of target"],
    "passer_rating": ["passer rating", "rating", "rtg"],
    "ya": ["y/a", "yards / attempt"],
    "sack_rate": ["sack %"],
    "int_rate": ["int %"],
    "gap": ["typical gap (sd)", "gap"],
    "estimate": ["estimate", "model estimate", "model est.", "est."],
    "range80": ["80% range"],
    "logloss": ["log loss", "log loss (lower is better)"],
    "mae": ["ridge mae"],
    "pace": ["pace mae"],
    "shrunk": ["shrunk pace mae", "beats shrunk pace"],
    "coverage": ["80% coverage"],
    "vs_league": ["vs league"],
    "peers": ["compared with", "peers"],
    "wins": ["team win %"],
    "completions": ["cmp"],
    "attempts": ["att"],
    "carries": ["car"],
    "receptions": ["rec"],
    "sacked": ["sacked", "sk"],
    "tackles": ["tackles", "tkl"],
    "solo": ["solo tackles", "solo"],
    "tfl": ["tackles for loss", "tfl"],
    "sacks": ["sacks"],
    "qb_hits": ["qb hits"],
    "int": ["int", "int yds"],
    "completion_allowed": ["completion % allowed", "cmp % allowed"],
    "pd": ["passes defended", "pd"],
    "ff": ["forced fumbles", "ff"],
    "fr": ["fumble recoveries", "fr"],
    "snaps": ["snaps", "defensive snaps"],
    "snap_share": ["snap %"],
    "pressures": ["pressures"],
    "coverage_targets": ["targets in coverage", "cov tgt"],
    "yards_per_target": ["yards allowed per target", "yds/tgt allowed"],
    "missed_tackles": ["missed tackle %", "miss %"],
    "fg_pct": ["fg %", "field goal %"],
    "fg_long": ["long", "longest field goal"],
    "pat": ["extra point %", "extra points made", "xp %", "xp"],
    "winning_fg": ["game-winning field goals", "game-winners"],
    "punt_avg": ["punt average", "avg"],
    "net_avg": ["net punt average", "net avg"],
    "inside_20": ["punts inside the 20", "inside the 20", "inside the 20 %", "in 20", "in 20 %"],
    "touchback": ["touchbacks", "touchback %", "touchback", "tb %"],
    "fair_catch": ["fair catches forced", "fair caught"],
    "return_yards": ["return yards", "punt return yards", "kickoff return yards", "pr yds", "kr yds"],
    "return_avg": ["punt return average", "kickoff return average", "pr avg", "kr avg"],
    "return_tds": ["return tds", "punt return tds", "kickoff return tds", "pr td", "kr td"],
    "win_pct": ["win %", "pct"],
    "point_diff": ["point difference", "diff"],
    "career_value": ["career value", "value"],
    "slot_value": ["expected"],
    "over_slot": ["vs expected"],
    "all_pro": ["all-pro"],
    "pro_bowl": ["pro bowls"],
    "rest": ["rest"],
}
_LOOKUP = {alias: key for key, names in ALIASES.items() for alias in names}


def find(label: str) -> str | None:
    """The glossary entry for a label as shown on a page, or None if it needs no explaining."""
    return _LOOKUP.get(label.strip().lower())
