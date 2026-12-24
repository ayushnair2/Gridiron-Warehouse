-- receiver usage per season (regular season). shares are of the team's targets and air
-- yards in the games the player had a target in, so a missed game or a mid-season trade
-- doesn't dilute them. air yards start in 2006 and are null before that
with player_games as (

    select player_id, season, game_id, team, targets, receptions, receiving_yards, receiving_air_yards
    from {{ ref('fct_player_game') }}
    where season_type = 'REG'
      and targets > 0

),

team_games as (

    select game_id, team, sum(targets) as team_targets, sum(receiving_air_yards) as team_air_yards
    from player_games
    group by 1, 2

)

select
    p.player_id,
    p.season,
    count(*) as games_with_target,
    sum(p.targets) as targets,
    sum(p.receptions) as receptions,
    sum(p.receiving_yards) as receiving_yards,
    sum(p.receiving_air_yards) as air_yards,
    sum(t.team_targets) as team_targets,
    sum(t.team_air_yards) as team_air_yards,
    sum(p.targets) / sum(t.team_targets) as target_share,
    -- air yards can be negative (screens), so a share can be slightly below 0
    sum(p.receiving_air_yards) / nullif(sum(t.team_air_yards), 0) as air_yards_share,
    sum(p.receiving_air_yards) / sum(p.targets) as depth_of_target
from player_games p
join team_games t using (game_id, team)
group by 1, 2
