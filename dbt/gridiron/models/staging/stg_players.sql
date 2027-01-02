-- one row per player for all time. covers players the season rosters miss, and carries a
-- rookie season for everyone (1999-2001 rosters have none)
select
    gsis_id,
    pfr_id,
    display_name,
    position,
    birth_date::date as birth_date,
    college_name as college,
    height,
    weight,
    rookie_season,
    last_season,
    draft_year,
    draft_round,
    draft_pick,
    draft_team
from {{ source('nflverse', 'players') }}
-- a third of the rows are pre-1999 players under other id formats
where regexp_like(gsis_id, '00-[0-9]{7}')
