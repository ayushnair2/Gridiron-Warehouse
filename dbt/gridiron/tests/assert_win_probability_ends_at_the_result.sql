-- the line must run in clock order, join up from play to play, and end at the result
with steps as (

    select
        p.*,
        lead(home_wp) over (partition by game_id order by play_number) as next_wp,
        lead(elapsed_seconds) over (partition by game_id order by play_number) as next_elapsed,
        case when g.home_score > g.away_score then 1.0 when g.home_score < g.away_score then 0.0 else 0.5 end as result
    from {{ ref('fct_game_play') }} p
    join {{ ref('dim_game') }} g using (game_id)

)

select game_id, play_number, home_wp_after, next_wp, result
from steps
where next_elapsed < elapsed_seconds
   or home_wp_after is distinct from coalesce(next_wp, result)
