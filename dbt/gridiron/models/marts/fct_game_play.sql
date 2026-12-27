-- win probability by play, for the game page. home_wp is nflverse's estimate BEFORE the
-- play, home_wp_after the estimate before the next one (the result, after the last play).
-- swing is how far the play moved it toward the home team (wpa is from the possessing
-- team's side, so it flips when the visitors have the ball)
with plays as (

    select
        p.game_id,
        p.play_id,
        p.season,
        p.week,
        p.season_type,
        p.qtr,
        p.quarter_seconds_remaining,
        -- seconds since kickoff. overtime periods are 15 minutes, 10 in the regular
        -- season from 2017
        case
            when p.qtr <= 4 then (p.qtr - 1) * 900 + 900 - p.quarter_seconds_remaining
            when p.season_type = 'REG' and p.season >= 2017
                then 3600 + (p.qtr - 5) * 600 + 600 - p.quarter_seconds_remaining
            else 3600 + (p.qtr - 5) * 900 + 900 - p.quarter_seconds_remaining
        end as elapsed_seconds,
        p.posteam,
        p.home_wp,
        iff(p.posteam = p.home_team, p.wpa, -p.wpa) as swing,
        p.total_home_score as home_score,
        p.total_away_score as away_score,
        -- the source's own score at the snap; the score after the row before it is wrong
        -- where the clock order is
        iff(p.posteam = p.home_team, p.posteam_score, p.defteam_score) as home_score_at_snap,
        iff(p.posteam = p.home_team, p.defteam_score, p.posteam_score) as away_score_at_snap,
        p.description,
        case
            when g.home_score > g.away_score then 1.0
            when g.home_score < g.away_score then 0.0
            else 0.5
        end as home_result
    from {{ ref('stg_pbp') }} p
    join {{ ref('dim_game') }} g on g.game_id = p.game_id
    where p.home_wp is not null
      and p.qtr is not null
      and p.quarter_seconds_remaining is not null
      -- rows for the end of a quarter or a timeout carry no play of their own
      and p.posteam is not null
      and p.play_type is not null

),

-- by clock, not play_id: ids run out of order in 772 games, and in 27 of them the highest
-- id isn't the last play
neighbours as (

    select
        *,
        coalesce(home_score_at_snap, lag(home_score) over (partition by game_id order by elapsed_seconds, play_id), 0) as home_score_before,
        coalesce(away_score_at_snap, lag(away_score) over (partition by game_id order by elapsed_seconds, play_id), 0) as away_score_before,
        lag(home_wp) over (partition by game_id order by elapsed_seconds, play_id) as wp_before,
        lead(home_wp) over (partition by game_id order by elapsed_seconds, play_id) as wp_next
    from plays

),

usable as (

    select *
    from neighbours
    where not (
            -- 1999-2000: the opening kick-off is rated 0% or 100%
            elapsed_seconds = 0
            and home_score_before + away_score_before = 0
            and home_wp not between 0.02 and 0.98
        )
      and not coalesce(
            -- a penalty on a kick that jumps to the other side for one row and straight back
            abs(home_wp - wp_before) > 0.25
            and abs(home_wp - wp_next) > 0.25
            and abs(wp_next - wp_before) < 0.12
            and contains(description, 'No Play'),
            false
        )

),

lined_up as (

    select
        *,
        row_number() over (partition by game_id order by elapsed_seconds, play_id) as play_number,
        coalesce(lead(home_wp) over (partition by game_id order by elapsed_seconds, play_id), home_result) as home_wp_after
    from usable

),

ranked as (

    select
        *,
        -- about one top-ten play in a thousand has a stated swing that disagrees with the
        -- line by more than 5 points: a fault in the source, so it is never ranked
        iff(abs(home_wp_after - home_wp - swing) <= 0.05,
            row_number() over (
                partition by game_id, abs(home_wp_after - home_wp - swing) <= 0.05
                order by abs(swing) desc, play_number
            ), null) as swing_rank
    from lined_up

)

select
    game_id,
    play_number,
    play_id,
    season,
    week,
    season_type,
    qtr,
    quarter_seconds_remaining,
    elapsed_seconds,
    posteam,
    home_wp,
    home_wp_after,
    swing,
    home_score_before,
    away_score_before,
    home_score,
    away_score,
    swing_rank,
    -- text only for the plays a chart could label, and for made field goals, whose distance is
    -- checked against it: it is most of the table's size
    iff(swing_rank <= 10 or contains(description, 'field goal is GOOD'), description, null) as description
from ranked
