-- every defensive total in nflverse's player stats must reach the mart: per season, the sums agree
with mart as (

    select season, sum(sacks) as sacks, sum(interceptions) as interceptions, sum(tackles) as tackles,
           sum(passes_defended) as passes_defended, sum(forced_fumbles) as forced_fumbles
    from {{ ref('fct_defender_game') }}
    group by 1

),

source as (

    select season, sum(def_sacks) as sacks, sum(def_interceptions) as interceptions,
           sum(def_tackles_solo + def_tackles_with_assist + def_tackle_assists) as tackles,
           sum(def_pass_defended) as passes_defended, sum(def_fumbles_forced) as forced_fumbles
    from {{ ref('stg_player_stats') }}
    where {{ real_player_id('player_id') }} is not null
    group by 1

)

select *
from mart m full outer join source s using (season)
where m.sacks is distinct from s.sacks
   or m.interceptions is distinct from s.interceptions
   or m.tackles is distinct from s.tackles
   or m.passes_defended is distinct from s.passes_defended
   or m.forced_fumbles is distinct from s.forced_fumbles
