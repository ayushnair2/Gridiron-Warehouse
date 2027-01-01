-- one row per player and game with a punt or kickoff return. a player handed the ball on a
-- lateral gets the yards, and any touchdown, without a return
with return_tds as (

    -- player stats only has special-teams touchdowns, which mix in blocked kicks and fumbles, so
    -- returns are counted from the plays. the returning team is defteam on a punt and posteam on
    -- a kickoff; a touchdown by the other team, or off a blocked punt, isn't a return
    select
        s.player_id,
        s.game_id,
        count_if(p.play_type = 'punt') as punt_return_tds,
        count_if(p.play_type = 'kickoff') as kickoff_return_tds
    from {{ ref('stg_pbp') }} p
    join {{ ref('stg_player_stats') }} s
        on s.game_id = p.game_id and s.player_id = p.td_player_id
    where p.touchdown = 1
      and (
          (p.play_type = 'punt' and p.defteam = {{ current_team('s.team') }} and p.description not like '%BLOCKED%')
          or (p.play_type = 'kickoff' and p.posteam = {{ current_team('s.team') }})
      )
    group by 1, 2

)

select
    s.player_id,
    s.game_id,
    s.season,
    s.week,
    s.season_type,
    {{ current_team('s.team') }} as team,
    {{ current_team('s.opponent_team') }} as opponent,
    s.punt_returns,
    s.punt_return_yards,
    coalesce(t.punt_return_tds, 0) as punt_return_tds,
    s.kickoff_returns,
    s.kickoff_return_yards,
    coalesce(t.kickoff_return_tds, 0) as kickoff_return_tds
from {{ ref('stg_player_stats') }} s
left join return_tds t on t.player_id = s.player_id and t.game_id = s.game_id
where (s.punt_returns > 0 or s.kickoff_returns > 0 or s.punt_return_yards <> 0 or s.kickoff_return_yards <> 0
       or t.player_id is not null)
  and {{ real_player_id('s.player_id') }} is not null
