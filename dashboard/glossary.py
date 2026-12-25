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
    "sack_rate": "Sack %: how often a dropback ended in a sack. Lower is better.",
    "int_rate": "INT %: how often a pass was intercepted. Lower is better.",
    "wp": "Win probability: how often teams in this situation (score, time, field position) went on to win. "
          "An estimate by nflverse's model. It doesn't know how strong the teams are.",
    "gap": "Typical gap: how far apart two seasons are on an average stat, in standard deviations. 0 is identical, "
           "and lower is closer.",
    "estimate": "Model estimate: what a statistical model trained on past seasons expects. Not a poll, not betting odds.",
    "range80": "80% range: the range the model aims to have contain the real total 80% of the time. In past seasons some stats' "
               "ranges held less often than that and some more; the Methods page has each figure.",
    "logloss": "Log loss: how surprised the model was by the real winners. Lower is better; guessing at random "
               "scores about 3 to 5.",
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
}

ALIASES = {
    "epa": ["total epa", "proj. epa", "epa so far", "epa / target", "epa/tgt", "epa / carry", "epa"],
    "epa_play": ["epa/play", "epa / play", "epa per play", "off epa/play", "offence epa / play", "epa/play before",
                 "epa/play recent", "offence epa/play"],
    "epa_dropback": ["epa/db", "epa / dropback", "epa per dropback"],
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
}
_LOOKUP = {alias: key for key, names in ALIASES.items() for alias in names}


def find(label: str) -> str | None:
    """The glossary entry for a label as shown on a page, or None if it needs no explaining."""
    return _LOOKUP.get(label.strip().lower())
