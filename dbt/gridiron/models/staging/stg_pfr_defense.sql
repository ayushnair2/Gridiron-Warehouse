-- 2018 on. charted by Sports Info Solutions for Pro Football Reference; the source only
-- has rows for players with something to record
select
    pfr_player_id as pfr_id,
    game_id,
    season,
    week,
    def_targets as targets,
    def_completions_allowed as completions_allowed,
    def_yards_allowed as yards_allowed,
    def_receiving_td_allowed as tds_allowed,
    def_pressures as pressures,
    def_missed_tackles as missed_tackles,
    -- the same stats as nflverse's, from another source: used only to test them
    def_tackles_combined as pfr_tackles,
    def_sacks as pfr_sacks,
    def_ints as pfr_interceptions
from {{ source('nflverse', 'pfr_defense') }}
