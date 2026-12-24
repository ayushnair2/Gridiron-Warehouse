select
    game_id,
    play_id,
    season,
    week,
    season_type,
    -- 104 administrative rows in 1999-2000 have '' here instead of null
    nullif(posteam, '') as posteam,
    defteam,
    home_team,
    away_team,
    -- in 1999-2000 a pass or run with a penalty tacked on has no play type; the official
    -- stats count it, so the team totals must too
    case
        when play_type is null and pass_attempt = 1 and (complete_pass = 1 or incomplete_pass = 1 or interception = 1 or sack = 1) then 'pass'
        when play_type is null and rush_attempt = 1 and rusher_player_id is not null then 'run'
        else play_type
    end as play_type,
    down,
    ydstogo,
    yardline_100,
    qtr,
    quarter_seconds_remaining,
    goal_to_go,
    drive,
    epa,
    wpa,
    home_wp,
    score_differential,
    posteam_score,
    defteam_score,
    total_home_score,
    total_away_score,
    qb_epa,
    air_epa,
    yac_epa,
    iff(season >= 2006, cpoe, null) as cpoe,
    ep,
    success,
    {{ real_player_id('passer_player_id') }} as passer_player_id,
    passer_player_name,
    passing_yards,
    pass_attempt,
    complete_pass,
    incomplete_pass,
    interception,
    pass_touchdown,
    -- charted for only five games before 2006: unavailable, not a sample to average
    iff(season >= 2006, air_yards, null) as air_yards,
    iff(season >= 2006, pass_location, null) as pass_location,
    iff(season >= 2006, yards_after_catch, null) as yards_after_catch,
    sack,
    qb_hit,
    {{ real_player_id('rusher_player_id') }} as rusher_player_id,
    rusher_player_name,
    rushing_yards,
    rush_attempt,
    rush_touchdown,
    -- 2003-2008 play-by-play leaves receiver_player_id empty on nearly every incompletion
    -- and interception, which would turn targets into catches. receiver_id names the
    -- target on those plays, and agrees with receiver_player_id on 99.98%+ of the plays
    -- that have both. other seasons keep the official column untouched
    coalesce(
        {{ real_player_id('receiver_player_id') }},
        iff(season between 2003 and 2008 and pass_attempt = 1 and sack = 0, {{ real_player_id('receiver_id') }}, null)
    ) as receiver_player_id,
    coalesce(
        receiver_player_name,
        iff(season between 2003 and 2008 and pass_attempt = 1 and sack = 0, receiver, null)
    ) as receiver_player_name,
    receiving_yards,
    {{ real_player_id('lateral_receiver_player_id') }} as lateral_receiver_player_id,
    lateral_receiver_player_name,
    lateral_receiving_yards,
    {{ real_player_id('lateral_rusher_player_id') }} as lateral_rusher_player_id,
    lateral_rusher_player_name,
    lateral_rushing_yards,
    {{ real_player_id('td_player_id') }} as td_player_id,
    yards_gained,
    touchdown,
    first_down,
    fumble_lost,
    fumbled_1_team,
    penalty,
    two_point_attempt,
    "DESC" as description

from {{ source('nflverse', 'pbp') }}
