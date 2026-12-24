-- win probability by play, for the game page. home_wp is nflverse's estimate BEFORE the
-- play; swing is how far the play moved it toward the home team (wpa is from the
-- possessing team's side, so it flips when the visitors have the ball)
with plays as (

    select
        game_id,
        play_id,
        season,
        week,
        season_type,
        qtr,
        quarter_seconds_remaining,
        -- seconds since kickoff. overtime periods are 15 minutes, 10 in the regular
        -- season from 2017
        case
            when qtr <= 4 then (qtr - 1) * 900 + 900 - quarter_seconds_remaining
            when season_type = 'REG' and season >= 2017
                then 3600 + (qtr - 5) * 600 + 600 - quarter_seconds_remaining
            else 3600 + (qtr - 5) * 900 + 900 - quarter_seconds_remaining
        end as elapsed_seconds,
        posteam,
        home_wp,
        iff(posteam = home_team, wpa, -wpa) as swing,
        total_home_score as home_score,
        total_away_score as away_score,
        description
    from {{ ref('stg_pbp') }}
    where home_wp is not null
      and qtr is not null
      and quarter_seconds_remaining is not null
      -- rows for the end of a quarter or a timeout carry no play of their own
      and posteam is not null
      and play_type is not null

),

ranked as (

    select
        *,
        row_number() over (partition by game_id order by abs(swing) desc nulls last, play_id) as swing_rank
    from plays

)

select
    game_id,
    play_id,
    season,
    week,
    season_type,
    qtr,
    quarter_seconds_remaining,
    elapsed_seconds,
    posteam,
    home_wp,
    swing,
    home_score,
    away_score,
    swing_rank,
    -- text only for the plays a chart could label: it is most of the table's size
    iff(swing_rank <= 10, description, null) as description
from ranked
