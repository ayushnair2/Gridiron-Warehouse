-- the line must run in clock order, join up from play to play, and end at the result, with
-- the last play's score equal to the schedule's final score
with steps as (

    select
        p.*,
        lead(home_wp) over (partition by game_id order by play_number) as next_wp,
        lead(elapsed_seconds) over (partition by game_id order by play_number) as next_elapsed,
        case when g.home_score > g.away_score then 1.0 when g.home_score < g.away_score then 0.0 else 0.5 end as result,
        g.home_score as final_home,
        g.away_score as final_away
    from {{ ref('fct_game_play') }} p
    join {{ ref('dim_game') }} g using (game_id)

)

select game_id, play_number, home_wp_after, next_wp, result
from steps
where next_elapsed < elapsed_seconds
   or home_wp_after is distinct from coalesce(next_wp, result)
   or (next_wp is null and (home_score <> final_home or away_score <> final_away))
