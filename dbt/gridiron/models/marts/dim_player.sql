-- one row per player. attributes come from the most recent season roster; a player in no
-- roster comes from nflverse's players table, and one in neither (a 1999 receiver, three 1999 defenders)
-- from the name in the game data, so every fact has a player. team is deliberately
-- excluded: it changes per season and the facts carry it per game.
-- rookie_year falls back to the players table, because 1999-2001 rosters don't have it
with ranked as (

    select
        gsis_id as player_id,
        full_name as player_name,
        position,
        birth_date,
        college,
        height,
        weight,
        entry_year,
        rookie_year,
        draft_club,
        draft_number,
        row_number() over (
            partition by gsis_id
            order by season desc, week desc nulls last, team
        ) as rn
    from {{ ref('stg_rosters') }}
    where gsis_id is not null

),

in_plays as (

    select passer_player_id as player_id, passer_player_name as player_name from {{ ref('stg_pbp') }}
    union all
    select rusher_player_id, rusher_player_name from {{ ref('stg_pbp') }}
    union all
    select receiver_player_id, receiver_player_name from {{ ref('stg_pbp') }}
    union all
    select {{ real_player_id('player_id') }}, player_name from {{ ref('stg_player_stats') }}

),

known as (

    select
        coalesce(r.player_id, p.gsis_id) as player_id,
        coalesce(r.player_name, p.display_name) as player_name,
        coalesce(r.position, p.position) as position,
        coalesce(r.birth_date, p.birth_date) as birth_date,
        coalesce(r.college, p.college) as college,
        coalesce(r.height, p.height) as height,
        coalesce(r.weight, p.weight) as weight,
        r.entry_year,
        coalesce(r.rookie_year, p.rookie_season) as rookie_year,
        coalesce(r.draft_club, p.draft_team) as draft_club,
        r.draft_number
    from (select * from ranked where rn = 1) r
    full outer join {{ ref('stg_players') }} p on p.gsis_id = r.player_id

)

select * from known

union all

select player_id, max(player_name), null, null, null, null, null, null, null, null, null
from in_plays
where player_id is not null
  and player_id not in (select player_id from known)
group by player_id
