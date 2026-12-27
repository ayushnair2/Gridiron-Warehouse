-- one row per player and game with a recorded defensive stat or, since 2012, a defensive
-- snap. a column is null, never zero, for a game its source didn't cover:
--   snaps before 2012; tackles for loss 2003-2011; QB hits 2003-2005;
--   coverage, pressures and missed tackles before 2018
-- official tackles are solo + assisted. nflverse splits solo into those made alone and those
-- where someone else also got an assist, so solo here is the sum of the two
with stats as (

    select
        {{ real_player_id('player_id') }} as player_id,
        game_id, season, week, season_type,
        {{ current_team('team') }} as team,
        {{ current_team('opponent_team') }} as opponent,
        def_tackles_solo + def_tackles_with_assist as solo_tackles,
        def_tackle_assists as assisted_tackles,
        def_tackles_for_loss as tackles_for_loss,
        def_sacks as sacks,
        def_qb_hits as qb_hits,
        def_interceptions as interceptions,
        def_interception_yards as interception_yards,
        def_pass_defended as passes_defended,
        def_fumbles_forced as forced_fumbles,
        fumble_recovery_opp as fumble_recoveries,
        def_tds as defensive_tds,
        def_safeties as safeties
    from {{ ref('stg_player_stats') }}
    where {{ real_player_id('player_id') }} is not null
      and (def_tackles_solo > 0 or def_tackles_with_assist > 0 or def_tackle_assists > 0
           or def_tackles_for_loss > 0 or def_sacks > 0 or def_qb_hits > 0
           or def_interceptions > 0 or def_pass_defended > 0 or def_fumbles_forced > 0
           or fumble_recovery_opp > 0 or def_tds > 0 or def_safeties > 0)

),

snaps as (

    select * from {{ ref('stg_snap_counts') }} where defense_snaps > 0

),

coverage as (

    select p.gsis_id as player_id, d.*
    from {{ ref('stg_pfr_defense') }} d
    join {{ ref('stg_players') }} p on p.pfr_id = d.pfr_id

),

covered as (

    select
        g.game_id,
        g.game_id in (select game_id from {{ ref('stg_snap_counts') }}) as has_snaps,
        g.game_id in (select game_id from {{ ref('stg_pfr_defense') }}) as has_coverage
    from {{ ref('dim_game') }} g

),

player_games as (

    select
        coalesce(s.player_id, n.gsis_id) as player_id,
        coalesce(s.game_id, n.game_id) as game_id,
        coalesce(s.season, n.season) as season,
        coalesce(s.week, n.week) as week,
        coalesce(s.team, n.team) as team,
        coalesce(s.opponent, n.opponent) as opponent,
        s.player_id is not null as has_stat,
        n.defense_snaps,
        n.defense_pct,
        s.* exclude (player_id, game_id, season, week, team, opponent, season_type)
    from stats s
    full outer join snaps n on n.gsis_id = s.player_id and n.game_id = s.game_id

)

select
    g.player_id,
    g.game_id,
    g.season,
    g.week,
    d.season_type,
    g.team,
    g.opponent,
    g.has_stat,
    iff(c.has_snaps, coalesce(g.defense_snaps, 0), null) as snaps,
    iff(c.has_snaps, coalesce(g.defense_pct, 0), null) as snap_share,
    coalesce(g.solo_tackles, 0) + coalesce(g.assisted_tackles, 0) as tackles,
    coalesce(g.solo_tackles, 0) as solo_tackles,
    coalesce(g.assisted_tackles, 0) as assisted_tackles,
    iff(g.season not between 2003 and 2011, coalesce(g.tackles_for_loss, 0), null) as tackles_for_loss,
    coalesce(g.sacks, 0) as sacks,
    iff(g.season not between 2003 and 2005, coalesce(g.qb_hits, 0), null) as qb_hits,
    coalesce(g.interceptions, 0) as interceptions,
    coalesce(g.interception_yards, 0) as interception_yards,
    coalesce(g.passes_defended, 0) as passes_defended,
    coalesce(g.forced_fumbles, 0) as forced_fumbles,
    coalesce(g.fumble_recoveries, 0) as fumble_recoveries,
    coalesce(g.defensive_tds, 0) as defensive_tds,
    coalesce(g.safeties, 0) as safeties,
    iff(c.has_coverage, coalesce(v.targets, 0), null) as targets,
    iff(c.has_coverage, coalesce(v.completions_allowed, 0), null) as completions_allowed,
    iff(c.has_coverage, coalesce(v.yards_allowed, 0), null) as yards_allowed,
    iff(c.has_coverage, coalesce(v.tds_allowed, 0), null) as tds_allowed,
    iff(c.has_coverage, coalesce(v.pressures, 0), null) as pressures,
    iff(c.has_coverage, coalesce(v.missed_tackles, 0), null) as missed_tackles
from player_games g
join {{ ref('dim_game') }} d on d.game_id = g.game_id
join covered c on c.game_id = g.game_id
left join coverage v on v.player_id = g.player_id and v.game_id = g.game_id
