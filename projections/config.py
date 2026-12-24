"""Constants shared by the projection modules. Changing these changes the model."""

# roster positions that map to each modeled group; everything else is out of scope
POSITION_GROUPS = {
    "QB": {"QB"},
    "RB": {"RB", "FB"},
    "WRTE": {"WR", "TE"},
}

# a snapshot is only projected when the player has a real role to date, so the model
# isn't fit on noise from a WR with one target or a QB who threw one pass
MIN_GAMES_TO_DATE = 2
MIN_VOLUME_PER_GAME = {
    "QB": ("dropbacks_pg", 15.0),
    "RB": ("touches_pg", 6.0),
    "WRTE": ("targets_pg", 3.0),
}

# snapshots are taken after each of these regular-season weeks (inclusive)
FIRST_SNAPSHOT_WEEK = 3

TARGETS = ["epa", "yards", "tds"]

FEATURES = [
    "week",
    "team_games_remaining",
    "games_to_date",
    "epa_pg",
    "yards_pg",
    "tds_pg",
    "dropbacks_pg",
    "carries_pg",
    "targets_pg",
    "epa_per_play",
    "has_prior",
    "prior_epa_pg",
    "prior_yards_pg",
    "prior_tds_pg",
    "prior_games",
]

RIDGE_ALPHAS = [0.01, 0.03, 0.1, 0.3, 1.0, 3.0, 10.0, 30.0, 100.0, 300.0, 1000.0]
# pseudo-games of the position mean blended into pace for the shrunk baseline
SHRINK_STRENGTHS = [0.0, 1.0, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0, 16.0, 24.0]

INTERVAL_LEVEL = 0.80
# residual spread depends on how many games are left to average over
REMAINING_BUCKETS = [(1, 3), (4, 7), (8, 99)]

MODEL_VERSION = "proj-ridge-v1"
# v2: MVP field limited to quarterbacks
AWARD_MODEL_VERSION = "award-logit-v2"
# one snapshot key covers both models, since award races consume the projections
SNAPSHOT_VERSION = f"{MODEL_VERSION}+{AWARD_MODEL_VERSION}"
